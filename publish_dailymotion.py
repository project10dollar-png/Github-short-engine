#!/usr/bin/env python3
"""Publish Whisper/FFmpeg outputs to the Dailymotion account authorized by the Worker."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlencode

import requests

API = "https://api.dailymotion.com"

def fresh_oidc():
    request_url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    request_token = os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
    sep = "&" if "?" in request_url else "?"
    response = requests.get(request_url + sep + urlencode({"audience": "mea-cvlpa-dailymotion-upload"}), headers={"Authorization": "Bearer " + request_token}, timeout=30)
    response.raise_for_status()
    return response.json()["value"]

def worker_authorization():
    worker = os.environ["WORKER_URL"].rstrip("/")
    oidc = fresh_oidc()
    result = requests.post(
        worker + "/api/actions/authorize",
        headers={"Authorization": "Bearer " + oidc},
        json={"jobId": os.environ["JOB_ID"]},
        timeout=45,
    )
    result.raise_for_status()
    data = result.json()
    if not data.get("accessToken"):
        raise RuntimeError("Worker did not return a Dailymotion access token.")
    return data["accessToken"], oidc

def upload_video(path: Path, access_token: str, title: str, description: str, tags: str, is_created_for_kids: bool, private: bool = False, channel: str = "people"):
    with requests.get(API + "/file/upload", headers={"Authorization": "Bearer " + access_token}, timeout=45) as r:
        r.raise_for_status()
        upload_url = r.json().get("upload_url")
    if not upload_url:
        raise RuntimeError("Dailymotion did not return an upload URL.")
    with path.open("rb") as stream:
        r = requests.post(upload_url, files={"file": (path.name, stream, "video/mp4")}, timeout=(60, 900))
        r.raise_for_status()
        file_data = r.json()
    file_url = file_data.get("url")
    if not file_url:
        raise RuntimeError("Dailymotion file upload did not return a file URL.")
    data = {
        "url": file_url,
        "title": title[:100],
        "description": description[:5000],
        "tags": tags[:1000],
        "channel": channel,
        "private": "true" if private else "false",
        "published": "true",
        "is_created_for_kids": "true" if is_created_for_kids else "false",
    }
    r = requests.post(
        API + "/me/videos",
        headers={"Authorization": "Bearer " + access_token},
        data=data,
        timeout=90,
    )
    r.raise_for_status()
    result = r.json()
    if not result.get("id"):
        raise RuntimeError("Dailymotion did not return a video ID: " + json.dumps(result))
    print("DAILYMOTION_VIDEO_ID=" + result["id"], flush=True)
    print("DAILYMOTION_VIDEO_URL=https://www.dailymotion.com/video/" + result["id"], flush=True)
    return result["id"]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", default="output")
    parser.add_argument("--title", default="Mea Cvlpa")
    args = parser.parse_args()
    directory = Path(args.directory)
    report_path = directory / "highlight-report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    highlights = report.get("highlights", [])
    files = sorted(directory.glob("short-*.mp4"), key=lambda p: int(p.stem.split("-")[-1]))
    if not files and (directory / "single-short.mp4").is_file():
        files = [directory / "single-short.mp4"]
    expected = int(report.get("shorts_count", len(files)))
    if os.environ.get("MAKE_SHORTS", "true").lower() == "true" and (not files or len(files) != expected):
        raise SystemExit(f"Expected {expected} rendered clips, found {len(files)}.")
    token, oidc_token = worker_authorization()
    # Publish the full-length output (source audio or selected English dub) before generated highlights.
    originals = sorted(directory.glob("full-video.*"))
    if originals and os.environ.get("INCLUDE_ORIGINAL", "true").lower() == "true":
        original_kids = os.environ.get("ORIGINAL_IS_CREATED_FOR_KIDS", "false").lower() == "true"
        original_private = os.environ.get("ORIGINAL_PRIVACY", "public").lower() == "private"
        upload_video(originals[0], token, args.title, os.environ.get("ORIGINAL_DESCRIPTION", "Original full-length video."), os.environ.get("ORIGINAL_TAGS", "video,original"), original_kids, original_private, os.environ.get("ORIGINAL_CHANNEL", "people"))
    for i, path in enumerate(files, 1):
        excerpt = ""
        if i <= len(highlights):
            excerpt = str(highlights[i-1].get("transcript_excerpt", "")).strip()
        label = "Short" if len(files) == 1 else f"Highlight {i}"
        upload_video(path, token, f"{args.title} | {label}", excerpt, "shorts,highlight", os.environ.get("SHORTS_IS_CREATED_FOR_KIDS", "false").lower() == "true")
    complete = requests.post(
        os.environ["WORKER_URL"].rstrip("/") + "/api/actions/complete",
        headers={"Authorization": "Bearer " + fresh_oidc()},
        json={"jobId": os.environ["JOB_ID"]},
        timeout=45,
    )
    if not complete.ok:
        print("WARNING: Worker completion callback failed: " + complete.text[:500], flush=True)
    original_count = 1 if originals and os.environ.get("INCLUDE_ORIGINAL", "true").lower() == "true" else 0
    total_published = len(files) + original_count
    print(f"Published {total_published} video(s) to Dailymotion ({original_count} full-length + {len(files)} Shorts).", flush=True)

if __name__ == "__main__":
    main()
