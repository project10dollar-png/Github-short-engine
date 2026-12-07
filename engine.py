#!/usr/bin/env python3
import argparse
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import requests


def run(cmd, *, quiet=False):
    if not quiet:
        print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run(cmd, check=True)


def download_source(url: str) -> Path:
    host = (urlparse(url).hostname or "").lower()
    is_youtube = host == "youtu.be" or host.endswith("youtube.com") or host.endswith("youtube-nocookie.com")
    if is_youtube:
        template = "source-video.%(ext)s"
        run([
            "python", "-m", "yt_dlp", "--no-playlist", "--max-filesize", "2G",
            "--merge-output-format", "mp4", "-f", "bv*+ba/b",
            "-o", template, url
        ], quiet=True)
        candidates = [p for p in Path(".").glob("source-video.*") if p.is_file() and not p.name.endswith((".part", ".ytdl"))]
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
                    if total > 2 * 1024 * 1024 * 1024:
                        raise SystemExit("Source exceeds the 2 GiB safety limit")
                    output.write(chunk)
    if total == 0:
        raise SystemExit("Downloaded source file is empty")
    return source


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True, help="HTTPS direct video URL or YouTube video URL")
    parser.add_argument("--out", default="output")
    parser.add_argument("--duration", type=int, default=45)
    parser.add_argument("--starts", required=True, help="Four comma-separated start offsets in seconds")
    args = parser.parse_args()

    if not args.url.startswith("https://"):
        raise SystemExit("Only HTTPS source URLs are accepted")
    try:
        starts = [int(value.strip()) for value in args.starts.split(",")]
    except ValueError:
        raise SystemExit("--starts must contain integer offsets")
    if len(starts) != 4 or any(value < 0 or value > 86400 for value in starts):
        raise SystemExit("--starts must contain exactly four offsets between 0 and 86400 seconds")
    if not 15 <= args.duration <= 180:
        raise SystemExit("Duration must be between 15 and 180 seconds")

    output_dir = Path(args.out)
    output_dir.mkdir(parents=True, exist_ok=True)
    source = download_source(args.url)

    for index, start in enumerate(starts, 1):
        target = output_dir / f"short-{index}.mp4"
        video_filter = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
        run([
            "ffmpeg", "-hide_banner", "-y", "-ss", str(start), "-i", str(source),
            "-t", str(args.duration), "-vf", video_filter,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(target)
        ])

    source.unlink(missing_ok=True)
    print("Created four vertical clips in", output_dir)


if __name__ == "__main__":
    main()
