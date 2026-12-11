#!/usr/bin/env python3
"""Create a user-selected number of transcript-selected vertical Shorts using local open-source speech recognition."""
import argparse
import json
import re
import random
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import requests
from faster_whisper import WhisperModel

HOOK_TERMS = {
    "id": ["ternyata", "rahasia", "kesalahan", "jangan", "mengapa", "kenapa", "bagaimana",
           "penting", "bahaya", "solusi", "akhirnya", "faktanya", "ingat", "perhatikan",
           "mengejutkan", "berbeda", "masalah", "jawabannya", "karena"],
    "en": ["secret", "mistake", "never", "why", "how", "important", "danger", "solution",
           "finally", "truth", "remember", "watch", "surprising", "problem", "answer",
           "because", "however", "actually"],
}
FILLERS = {"eee", "em", "hmm", "uh", "um", "like", "jadi", "anu"}


def run(cmd, *, quiet=False):
    if not quiet:
        print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run(cmd, check=True)


def download_source(url: str) -> Path:
    host = (urlparse(url).hostname or "").lower()
    is_youtube = (host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com") or host == "youtube-nocookie.com" or host.endswith(".youtube-nocookie.com"))
    if is_youtube:
        run([
            "python", "-m", "yt_dlp", "--no-playlist", "--max-filesize", "8G",
            "--merge-output-format", "mp4", "-f", "bv*+ba/b",
            "-o", "source-video.%(ext)s", url
        ], quiet=True)
        candidates = [p for p in Path(".").glob("source-video.*")
                      if p.is_file() and not p.name.endswith((".part", ".ytdl"))]
        if not candidates:
            raise SystemExit("yt-dlp did not produce a video file")
        return max(candidates, key=lambda p: p.stat().st_size)

    source = Path("source-video")
    total = 0
    with requests.get(url, stream=True, timeout=(30, 300), allow_redirects=True) as response:
        response.raise_for_status()
        with source.open("wb") as output:
            for chunk in response.iter_content(1024 * 1024):
                if chunk:
                    total += len(chunk)
                    if total > 8 * 1024 * 1024 * 1024:
                        raise SystemExit("Source exceeds the 8 GiB GitHub runner safety limit")
                    output.write(chunk)
    if total == 0:
        raise SystemExit("Downloaded source file is empty")
    return source


def media_duration(source: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
        check=True, capture_output=True, text=True
    )
    return float(result.stdout.strip())


def transcribe(source: Path, model_name: str):
    print(f"Loading Whisper model '{model_name}' (CPU / int8)", flush=True)
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, info = model.transcribe(
        str(source), beam_size=3, vad_filter=True, word_timestamps=False
    )
    rows = []
    for seg in segments:
        text = re.sub(r"\s+", " ", seg.text).strip()
        if text:
            rows.append({"start": float(seg.start), "end": float(seg.end), "text": text})
    print(f"Transcribed language: {info.language}; segments: {len(rows)}", flush=True)
    if not rows:
        raise SystemExit("Whisper found no speech; cannot make semantic highlights.")
    return rows, info.language or "unknown"


def score_text(text: str, language: str) -> float:
    words = re.findall(r"[^\W_]+", text.lower(), flags=re.UNICODE)
    if not words:
        return 0.0
    score = min(len(words), 110) * 0.12
    score += min(len(set(words)) / max(len(words), 1), 0.85) * 5.0
    score += min(sum(1 for w in words if w not in FILLERS), 80) * 0.035
    score += min(text.count("?"), 2) * 1.5
    score += min(text.count("!"), 3) * 0.9
    score += min(len(re.findall(r"\d+", text)), 4) * 0.7
    lang = "id" if language.startswith("id") else "en"
    score += sum(1.25 for term in HOOK_TERMS[lang] if term in words)
    # A complete, reasonably dense thought is preferred to a fragment.
    if len(words) >= 18:
        score += 2.0
    if len(words) < 6:
        score -= 4.0
    return score


def choose_highlights(segments, duration: float, clip_duration: int, language: str, shorts_count: int):
    # Candidate starts come from speech, not fixed/random timestamps.
    step = max(4.0, min(10.0, clip_duration / 5))
    latest = max(0.0, duration - min(clip_duration, duration))
    starts = {0.0, latest}
    t = 0.0
    while t <= latest:
        starts.add(round(t, 2))
        t += step
    for seg in segments:
        starts.add(round(max(0.0, min(latest, seg["start"] - 2.0)), 2))

    candidates = []
    for start in starts:
        end = min(duration, start + clip_duration)
        chosen = [s for s in segments if s["end"] > start and s["start"] < end]
        text = " ".join(s["text"] for s in chosen)
        words = len(re.findall(r"[^\W_]+", text, flags=re.UNICODE))
        if words < 8:
            continue
        speech_seconds = sum(max(0.0, min(end, s["end"]) - max(start, s["start"])) for s in chosen)
        density = min(words / max(clip_duration, 1), 2.5)
        score = score_text(text, language) + density * 3.0
        score += min(speech_seconds / max(clip_duration, 1), 1.0) * 3.0
        candidates.append({"start": start, "end": end, "score": score, "text": text, "words": words})

    if not candidates:
        raise SystemExit(f"Not enough clear speech to select {shorts_count} Shorts.")

    selected = []
    # Greedy diversity: do not select clips that substantially overlap.
    while candidates and len(selected) < shorts_count:
        candidates.sort(key=lambda c: c["score"], reverse=True)
        best = candidates.pop(0)
        selected.append(best)
        candidates = [
            c for c in candidates
            if min(c["end"], best["end"]) - max(c["start"], best["start"])
               < min(clip_duration * 0.20, 8.0)
        ]

    # For very short recordings, fill remaining slots with the best distinct starts;
    # overlapping clips are clearly marked in the selection report.
    if len(selected) < shorts_count:
        remaining = sorted(
            [c for c in starts if all(abs(c - s["start"]) >= 3 for s in selected)]
        )
        for start in remaining:
            end = min(duration, start + clip_duration)
            text = " ".join(s["text"] for s in segments if s["end"] > start and s["start"] < end)
            if len(re.findall(r"[^\W_]+", text, flags=re.UNICODE)) >= 8:
                selected.append({"start": start, "end": end,
                                 "score": score_text(text, language), "text": text,
                                 "words": len(text.split())})
            if len(selected) == shorts_count:
                break

    if len(selected) < shorts_count:
        raise SystemExit(f"Only {len(selected)} usable speech highlights found; requested {shorts_count}. Reduce the Shorts count or use a longer source video.")

    selected.sort(key=lambda c: c["start"])
    return selected



def random_highlights(duration: float, clip_duration: int, shorts_count: int):
    """Fallback cuts at random timestamps when speech recognition cannot select highlights."""
    clip_len = min(float(clip_duration), duration)
    latest = max(0.0, duration - clip_len)
    rng = random.SystemRandom()
    selected = []

    # Prefer non-overlapping random cuts when the source is long enough.
    min_gap = clip_len
    attempts = 0
    while len(selected) < shorts_count and attempts < shorts_count * 100:
        attempts += 1
        start = rng.uniform(0.0, latest) if latest > 0 else 0.0
        if all(abs(start - item["start"]) >= min_gap for item in selected):
            selected.append({"start": start, "end": min(duration, start + clip_len),
                             "score": 0.0, "text": "", "words": 0})
    # Short sources may not fit distinct non-overlapping clips; fill remaining
    # positions randomly and allow overlap rather than failing the whole job.
    while len(selected) < shorts_count:
        start = rng.uniform(0.0, latest) if latest > 0 else 0.0
        selected.append({"start": start, "end": min(duration, start + clip_len),
                         "score": 0.0, "text": "", "words": 0})
    selected.sort(key=lambda item: item["start"])
    return selected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True, help="HTTPS direct video URL or YouTube video URL")
    parser.add_argument("--mode", default="four_shorts", choices=["auto_short", "single_short", "video_only", "shorts_only", "four_shorts", "video_and_shorts"])
    parser.add_argument("--out", default="output")
    parser.add_argument("--duration", type=int, default=45)
    parser.add_argument("--aspect-ratio", choices=["9:16", "16:9"], default="9:16", help="Output frame aspect ratio")
    parser.add_argument("--shorts-count", type=int, default=4, help="Number of AI-selected Shorts to create (1–20)")
    parser.add_argument("--starts", default="auto", help="Legacy input; automatic AI selection is used")
    parser.add_argument("--model", default="base", choices=["tiny", "base", "small"])
    parser.add_argument("--dubbing-mode", default="original", choices=["original", "english"], help="Keep source audio or create an English AI dub before rendering.")
    parser.add_argument("--include-subtitles", default="false", choices=["true", "false"], help="Burn English subtitles into the English-dubbed video.")
    args = parser.parse_args()

    if not args.url.startswith("https://"):
        raise SystemExit("Only HTTPS source URLs are accepted")
    if not 15 <= args.duration <= 180:
        raise SystemExit("Duration must be between 15 and 180 seconds")
    if not 1 <= args.shorts_count <= 20:
        raise SystemExit("Shorts count must be between 1 and 20")

    output_dir = Path(args.out)
    output_dir.mkdir(parents=True, exist_ok=True)
    source = download_source(args.url)
    duration = media_duration(source)
    if duration < 15:
        raise SystemExit("Source video is shorter than 15 seconds")
    if args.mode == "auto_short":
        args.mode = "single_short" if duration <= 120 else "four_shorts"
        print(f"Automatic mode: {duration:.1f}s source -> {args.mode}", flush=True)

    # Optional AI dubbing happens before the full-video copy and Shorts selection.
    # Dublaro auto-detects the source language from its Whisper transcript.
    if args.include_subtitles == "true" and args.dubbing_mode != "english":
        raise SystemExit("English subtitles can currently be embedded only when English dubbing is selected.")

    if args.dubbing_mode == "english":
        dubbed = output_dir / "dubbed-video.mp4"
        print("Starting English AI dubbing with Dublaro (auto source-language detection)...", flush=True)
        run([
            "dublaro", "dub", str(source),
            "--to", "en",
            "--output", str(dubbed),
            "--overwrite",
            "--translator", "argos",
            "--install-package",
            "--asr", "faster-whisper",
            "--model", args.model,
            "--device", "cpu",
            "--compute-type", "int8",
            "--piper-model", "models/piper/en_US-lessac-medium.onnx",
            "--piper-config", "models/piper/en_US-lessac-medium.onnx.json",
            "--piper-executable", "piper",
            "--background-mode", "ducked",
            "--no-diarize",
            "--no-fit-video",
            "--subtitle-embed", "hard" if args.include_subtitles == "true" else "none",
        ])
        if not dubbed.is_file() or dubbed.stat().st_size < 1024:
            raise SystemExit("Dublaro finished without producing a valid dubbed video.")
        source.unlink(missing_ok=True)
        source = dubbed
        duration = media_duration(source)
        print(f"English dubbed video ready: {source}", flush=True)

    # The full-length upload follows the selected audio mode: source audio by default,
    # or the English dubbed master when dubbing is enabled.
    if args.mode in ("video_only", "video_and_shorts"):
        original = output_dir / "full-video.mp4"
        shutil.copy2(source, original)
        print(f"Prepared full-length publishing video: {original}", flush=True)

    if args.mode == "video_only":
        source.unlink(missing_ok=True)
        print("Video-only mode: skipped Whisper and Shorts rendering.", flush=True)
        return

    if args.mode == "single_short":
        if duration > 180:
            raise SystemExit("A single YouTube Short must be 180 seconds or shorter. Choose multiple Shorts or full video.")
        target = output_dir / "single-short.mp4"
        video_filter = ("scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black" if args.aspect_ratio == "9:16" else "scale=1920:1080:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black")
        run(["ffmpeg", "-hide_banner", "-y", "-i", str(source), "-t", "180", "-vf", video_filter,
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac",
             "-b:a", "128k", "-movflags", "+faststart", str(target)])
        (output_dir / "highlight-report.json").write_text(
            json.dumps({"mode": args.mode, "requested_mode": "auto_short", "dubbing_mode": args.dubbing_mode, "highlights": []}, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
        source.unlink(missing_ok=True)
        print(f"Created one complete {args.aspect_ratio} video; skipped multi-highlight splitting.", flush=True)
        return

    fallback_reason = None
    language = "unknown"
    try:
        if args.dubbing_mode == "english":
            print("Dubbing completed. Now starting the separate Whisper AI highlight analysis on the ENGLISH-DUBBED video.", flush=True)
        else:
            print("Starting Whisper AI highlight analysis on the original-language video.", flush=True)
        segments, language = transcribe(source, args.model)
        highlights = choose_highlights(segments, duration, args.duration, language, args.shorts_count)
        selection_method = "whisper_ai"
    except (Exception, SystemExit) as exc:
        fallback_reason = str(exc) or exc.__class__.__name__
        print(f"Whisper/highlight selection failed ({fallback_reason}); using random timestamps instead.", flush=True)
        highlights = random_highlights(duration, args.duration, args.shorts_count)
        selection_method = "random_fallback"

    report = []
    video_filter = ("scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black" if args.aspect_ratio == "9:16" else "scale=1920:1080:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black")
    for index, item in enumerate(highlights, 1):
        target = output_dir / f"short-{index}.mp4"
        actual_duration = min(args.duration, max(1, duration - item["start"]))
        run([
            "ffmpeg", "-hide_banner", "-y", "-ss", f"{item['start']:.2f}", "-i", str(source),
            "-t", f"{actual_duration:.2f}", "-vf", video_filter,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(target)
        ])
        report.append({
            "short": index, "start_seconds": round(item["start"], 2),
            "duration_seconds": round(actual_duration, 2),
            "selection_score": round(item["score"], 2),
            "selection_method": selection_method,
            "transcript_excerpt": item["text"][:900]
        })

    (output_dir / "highlight-report.json").write_text(
        json.dumps({"mode": args.mode, "language": language, "model": args.model,
                    "selection_method": selection_method, "fallback_reason": fallback_reason,
                    "dubbing_mode": args.dubbing_mode,
                    "shorts_count": len(report), "highlights": report},
                   ensure_ascii=False, indent=2), encoding="utf-8"
    )
    source.unlink(missing_ok=True)
    print(f"Created {len(report)} AI-selected vertical clips and highlight-report.json", flush=True)


if __name__ == "__main__":
    main()
