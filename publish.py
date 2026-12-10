#!/usr/bin/env python3
"""Publish the requested rendered Shorts to the user's connected YouTube channel."""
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
    """Retrieve an upload token for every channel explicitly selected for this job."""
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
        timeout=90,
    )
    response.raise_for_status()
    data = response.json()
    channels = data.get("channels") or ([data] if data.get("accessToken") and data.get("channelId") else [])
    if not channels:
        raise RuntimeError("Video Bridge did not return any selected YouTube authorizations.")
    for channel in channels:
        if not channel.get("accessToken") or not channel.get("channelId"):
            raise RuntimeError("Video Bridge returned an invalid YouTube authorization.")
    return channels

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



def github_oidc_token():
    request_url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    request_token = os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
    separator = "&" if "?" in request_url else "?"
    response = requests.get(
        request_url + separator + urlencode({"audience": "project10dollar-video-bridge"}),
        headers={"Authorization": "Bearer " + request_token},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["value"]


def cleanup_r2_source():
    """Delete the private R2 source only after all requested Shorts have been accepted."""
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
    parser.add_argument("--mode", default=os.environ.get("PUBLISH_MODE", "four_shorts"),
                        choices=["auto_short", "single_short", "video_only", "four_shorts", "video_and_shorts"])
    args = parser.parse_args()
    directory, mode = Path(args.directory), args.mode
    authorizations = get_authorization()
    print(f"Authorized {len(authorizations)} selected YouTube channel(s).", flush=True)

    base_time = datetime.now(timezone.utc) + timedelta(hours=1)
    publish_at = base_time.isoformat(timespec="seconds").replace("+00:00", "Z")
    report_path = directory / "highlight-report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    highlights = report.get("highlights", [])
    if mode == "auto_short":
        mode = report.get("mode")
        if mode not in ("single_short", "four_shorts"):
            raise SystemExit("Engine did not report a valid automatic publishing mode.")
        print(f"Automatic publishing resolved to: {mode}", flush=True)

    short_files = []
    if mode == "single_short":
        one = directory / "single-short.mp4"
        if not one.is_file():
            raise SystemExit("Missing single-short.mp4.")
        short_files = [one]
    elif mode in ("four_shorts", "video_and_shorts"):
        short_files = sorted(directory.glob("short-*.mp4"), key=lambda path: int(path.stem.split("-")[-1]))
        expected_count = int(report.get("shorts_count", len(highlights) or 4))
        if len(short_files) != expected_count:
            raise SystemExit(f"Expected {expected_count} rendered Shorts, found {len(short_files)}.")

    for authorization in authorizations:
        access_token = authorization["accessToken"]
        channel_id = authorization["channelId"]
        print(f"Publishing to selected channel: {channel_id}", flush=True)
        if mode in ("video_only", "video_and_shorts"):
            originals = sorted(directory.glob("full-video.*"))
            if not originals:
                raise SystemExit("Missing original full-video file.")
            video_id = upload_video(originals[0], access_token, args.title[:95],
                                    "Video lengkap.\n\nDipublikasikan melalui Project10dollar Video Bridge.", publish_at)
            if not video_id:
                raise RuntimeError("YouTube returned no video ID for the full video.")
            print(f"FULL_VIDEO_ID={video_id} PUBLISH_AT={publish_at}", flush=True)

        schedule = [base_time + timedelta(hours=i) for i in range(len(short_files))]
        for index, path in enumerate(short_files, 1):
            slot = schedule[index - 1].isoformat(timespec="seconds").replace("+00:00", "Z")
            excerpt = ""
            if mode in ("four_shorts", "video_and_shorts") and index <= len(highlights):
                excerpt = str(highlights[index - 1].get("transcript_excerpt", "")).strip()
            label = "Short" if mode == "single_short" else f"Highlight {index}"
            video_id = upload_video(path, access_token, f"{args.title} | {label} #Shorts",
                                    (excerpt[:1200] + "\n\n" if excerpt else "") + "#Shorts", slot)
            if not video_id:
                raise RuntimeError(f"YouTube returned no video ID for {path.name}.")
            print(f"SHORT_{index}_VIDEO_ID={video_id} PUBLISH_AT={slot}", flush=True)
            time.sleep(2)

    print(f"Publishing mode completed: {mode}", flush=True)
    try:
        cleanup_r2_source()
    except Exception as exc:
        print(f"WARNING: immediate R2 cleanup failed; lifecycle cleanup will remove it within 24h: {exc}", flush=True)



if __name__ == "__main__":
    main()
