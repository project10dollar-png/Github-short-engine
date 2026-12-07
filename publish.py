#!/usr/bin/env python3
"""Publish the four rendered Shorts to the user's connected YouTube channel."""
import argparse
import json
import os
import time
from urllib.parse import urlencode
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

CHUNK_SIZE = 8 * 1024 * 1024
API = "https://www.googleapis.com/upload/youtube/v3/videos"


def get_authorization():
    worker = os.environ["WORKER_URL"].rstrip("/")
    request_url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    request_token = os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
    audience = "project10dollar-video-bridge"
    separator = "&" if "?" in request_url else "?"
    oidc_response = requests.get(
        request_url + separator + urlencode({"audience": audience}),
        headers={"Authorization": "Bearer " + request_token},
        timeout=30,
    )
    oidc_response.raise_for_status()
    oidc_token = oidc_response.json()["value"]
    response = requests.post(
        worker + "/api/shorts/authorize",
        headers={"Authorization": "Bearer " + oidc_token},
        json={"jobId": os.environ["JOB_ID"]},
        timeout=45,
    )
    response.raise_for_status()
    data = response.json()
    if not data.get("accessToken") or not data.get("channelId"):
        raise RuntimeError("Video Bridge did not return a valid YouTube authorization.")
    return data["accessToken"], data["channelId"]


def upload_video(path: Path, access_token: str, title: str, description: str, publish_at: str):
    size = path.stat().st_size
    metadata = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "categoryId": "22",
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at,
            "selfDeclaredMadeForKids": False,
        },
    }
    start = requests.post(
        API + "?uploadType=resumable&part=snippet,status",
        headers={
            "Authorization": "Bearer " + access_token,
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4",
            "X-Upload-Content-Length": str(size),
        },
        json=metadata,
        timeout=60,
    )
    start.raise_for_status()
    upload_url = start.headers.get("Location")
    if not upload_url:
        raise RuntimeError("YouTube did not return a resumable upload URL.")

    offset = 0
    with path.open("rb") as source:
        while offset < size:
            source.seek(offset)
            chunk = source.read(min(CHUNK_SIZE, size - offset))
            if not chunk:
                raise RuntimeError("Unexpected end of rendered MP4.")
            end = offset + len(chunk) - 1
            response = requests.put(
                upload_url,
                headers={
                    "Authorization": "Bearer " + access_token,
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{size}",
                },
                data=chunk,
                timeout=(60, 300),
                allow_redirects=False,
            )
            if response.status_code in (200, 201):
                result = response.json()
                print(f"Published schedule created: {path.name} -> {result.get('id')}", flush=True)
                return result.get("id")
            if response.status_code == 308:
                received = response.headers.get("Range", "")
                if received.startswith("bytes=0-"):
                    offset = int(received.rsplit("-", 1)[1]) + 1
                else:
                    offset = end + 1
                print(f"{path.name}: uploaded {offset}/{size} bytes", flush=True)
                continue
            response.raise_for_status()
    raise RuntimeError(f"YouTube upload did not complete for {path.name}.")


def cleanup_r2_source():
    """Delete the private R2 source only after all four YouTube uploads are scheduled."""
    worker = os.environ["WORKER_URL"].rstrip("/")
    request_url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    request_token = os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
    audience = "project10dollar-video-bridge"
    separator = "&" if "?" in request_url else "?"
    oidc_response = requests.get(
        request_url + separator + urlencode({"audience": audience}),
        headers={"Authorization": "Bearer " + request_token},
        timeout=30,
    )
    oidc_response.raise_for_status()
    oidc_token = oidc_response.json()["value"]
    response = requests.post(
        worker + "/api/shorts/complete",
        headers={"Authorization": "Bearer " + oidc_token},
        json={"jobId": os.environ["JOB_ID"]},
        timeout=45,
    )
    response.raise_for_status()
    print("R2 source object deleted after successful Shorts scheduling.", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", default="output")
    parser.add_argument("--title", default="Video Bridge")
    args = parser.parse_args()

    directory = Path(args.directory)
    files = [directory / f"short-{n}.mp4" for n in range(1, 5)]
    missing = [str(p) for p in files if not p.is_file()]
    if missing:
        raise SystemExit("Missing rendered Shorts: " + ", ".join(missing))

    report_path = directory / "highlight-report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    highlights = report.get("highlights", [])
    access_token, channel_id = get_authorization()
    print(f"Authorized YouTube channel: {channel_id}", flush=True)

    previous_publish = None
    for index, path in enumerate(files, 1):
        now = datetime.now(timezone.utc)
        scheduled = now + timedelta(hours=1) if previous_publish is None else max(
            now + timedelta(minutes=15), previous_publish + timedelta(hours=1)
        )
        previous_publish = scheduled
        publish_at = scheduled.isoformat(timespec="seconds").replace("+00:00", "Z")
        excerpt = ""
        if index <= len(highlights):
            excerpt = str(highlights[index - 1].get("transcript_excerpt", "")).strip()
        title = f"{args.title} | Highlight {index} #Shorts"
        description = (
            f"Cuplikan pilihan otomatis dari video sumber.\n\n"
            f"{excerpt[:1200]}\n\n#Shorts"
        )
        video_id = upload_video(path, access_token, title, description, publish_at)
        if not video_id:
            raise RuntimeError(f"YouTube returned no video ID for {path.name}.")
        print(f"SHORT_{index}_VIDEO_ID={video_id}", flush=True)
        print(f"SHORT_{index}_PUBLISH_AT={publish_at}", flush=True)
        time.sleep(2)

    print("All four Shorts were uploaded and scheduled one hour apart.", flush=True)
    try:
        cleanup_r2_source()
    except Exception as exc:
        # Do not undo a successful YouTube publication; the R2 lifecycle rule is the fallback.
        print(f"WARNING: immediate R2 cleanup failed; lifecycle cleanup will remove it within 24h: {exc}", flush=True)


if __name__ == "__main__":
    main()
