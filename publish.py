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
    return data["accessToken"], data["channelId"], data.get("facebook"), data.get("tiktok"), data.get("threads")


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



def publish_facebook_reel(path: Path, account: dict, title: str, description: str, publish_at: str):
    """Upload a Reel to the connected Facebook Page and schedule it."""
    page_id, token = account["pageId"], account["accessToken"]
    base = "https://graph.facebook.com/v27.0"
    start = requests.post(
        f"{base}/{page_id}/video_reels",
        params={"upload_phase": "start", "access_token": token},
        timeout=60,
    )
    start.raise_for_status()
    video_id = start.json().get("video_id")
    if not video_id:
        raise RuntimeError("Facebook did not return a Reel video_id.")

    size = path.stat().st_size
    with path.open("rb") as source:
        uploaded = requests.post(
            f"https://rupload.facebook.com/video-upload/v27.0/{video_id}",
            headers={
                "Authorization": "OAuth " + token,
                "offset": "0",
                "file_size": str(size),
                "Content-Type": "application/octet-stream",
            },
            data=source,
            timeout=(60, 600),
        )
    uploaded.raise_for_status()
    if uploaded.json().get("success") is not True:
        raise RuntimeError("Facebook Reel binary upload was not accepted.")

    scheduled_epoch = int(datetime.fromisoformat(publish_at.replace("Z", "+00:00")).timestamp())
    finish = requests.post(
        f"{base}/{page_id}/video_reels",
        data={
            "video_id": video_id,
            "upload_phase": "finish",
            "video_state": "SCHEDULED",
            "scheduled_publish_time": scheduled_epoch,
            "title": title[:100],
            "description": description[:5000],
            "access_token": token,
        },
        timeout=90,
    )
    finish.raise_for_status()
    result = finish.json()
    if result.get("success") is not True:
        raise RuntimeError("Facebook did not confirm Reel scheduling: " + json.dumps(result)[:500])
    print(f"FACEBOOK_REEL_SCHEDULED={video_id} AT={publish_at}", flush=True)
    return video_id


def publish_tiktok_video(path: Path, account: dict, title: str):
    """Direct-post one MP4 to TikTok. TikTok does not expose a publish-at field."""
    token = account["accessToken"]
    api = "https://open.tiktokapis.com"
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json; charset=UTF-8"}

    creator = requests.get(
        api + "/v2/post/publish/creator_info/query/",
        headers={"Authorization": "Bearer " + token},
        timeout=45,
    )
    creator.raise_for_status()
    creator_data = creator.json()
    if creator_data.get("error", {}).get("code") != "ok":
        raise RuntimeError("TikTok creator info failed: " + json.dumps(creator_data)[:500])
    privacy_options = creator_data.get("data", {}).get("privacy_level_options", [])
    privacy = os.environ.get("TIKTOK_PRIVACY_LEVEL", "SELF_ONLY")
    if privacy not in privacy_options:
        raise RuntimeError(
            f"TikTok privacy level {privacy} is unavailable for this account. "
            f"Available choices: {', '.join(privacy_options)}"
        )

    size = path.stat().st_size
    chunk_size = min(10 * 1024 * 1024, size)
    total_chunks = (size + chunk_size - 1) // chunk_size
    init = requests.post(
        api + "/v2/post/publish/video/init/",
        headers=headers,
        json={
            "post_info": {
                "title": title[:2200],
                "privacy_level": privacy,
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": size,
                "chunk_size": chunk_size,
                "total_chunk_count": total_chunks,
            },
        },
        timeout=60,
    )
    init.raise_for_status()
    init_data = init.json()
    if init_data.get("error", {}).get("code") != "ok":
        raise RuntimeError("TikTok post initialization failed: " + json.dumps(init_data)[:500])
    upload_url = init_data.get("data", {}).get("upload_url")
    publish_id = init_data.get("data", {}).get("publish_id")
    if not upload_url or not publish_id:
        raise RuntimeError("TikTok did not return upload_url and publish_id.")

    offset = 0
    with path.open("rb") as source:
        while offset < size:
            chunk = source.read(min(chunk_size, size - offset))
            end = offset + len(chunk) - 1
            response = requests.put(
                upload_url,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{size}",
                },
                data=chunk,
                timeout=(60, 300),
            )
            response.raise_for_status()
            offset = end + 1
            print(f"TIKTOK_UPLOAD={path.name} {offset}/{size}", flush=True)
    print(f"TIKTOK_PUBLISH_ACCEPTED={publish_id}", flush=True)
    return publish_id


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


def publish_threads_video(path: Path, account: dict, title: str):
    """Upload a temporary video to R2, then publish it using the official Threads API."""
    worker = os.environ["WORKER_URL"].rstrip("/")
    job_id = os.environ["JOB_ID"]
    headers = {"Authorization": "Bearer " + github_oidc_token()}
    with path.open("rb") as source:
        uploaded = requests.post(
            f"{worker}/api/threads/media-upload",
            params={"job": job_id, "name": path.name},
            headers={**headers, "Content-Type": "video/mp4"},
            data=source,
            timeout=(60, 600),
        )
    uploaded.raise_for_status()
    media = uploaded.json()
    video_url = media.get("videoUrl")
    if not video_url:
        raise RuntimeError("Video Bridge did not return a temporary Threads media URL.")

    api = "https://graph.threads.net/v1.0"
    token = account["accessToken"]
    user_id = account["userId"]
    created = requests.post(
        f"{api}/{user_id}/threads",
        data={
            "media_type": "VIDEO",
            "video_url": video_url,
            "text": (title[:500] + " #Shorts")[:500],
            "access_token": token,
        },
        timeout=90,
    )
    created.raise_for_status()
    result = created.json()
    container_id = result.get("id")
    if not container_id:
        raise RuntimeError("Threads did not return a media container ID: " + json.dumps(result)[:500])

    # Threads processes video asynchronously; wait for its container to finish.
    ready = False
    for _ in range(30):
        check = requests.get(
            f"{api}/{container_id}",
            params={"fields": "status,error_message", "access_token": token},
            timeout=45,
        )
        check.raise_for_status()
        state = check.json()
        status = state.get("status")
        if status == "FINISHED":
            ready = True
            break
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError("Threads video processing failed: " + json.dumps(state)[:500])
        time.sleep(10)
    if not ready:
        raise RuntimeError("Threads video processing timed out.")

    published = requests.post(
        f"{api}/{user_id}/threads_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=90,
    )
    published.raise_for_status()
    post_id = published.json().get("id")
    if not post_id:
        raise RuntimeError("Threads did not confirm the post: " + published.text[:500])
    print(f"THREADS_VIDEO_PUBLISHED={post_id}", flush=True)
    return post_id


def wait_until(when: datetime):
    while True:
        remaining = (when - datetime.now(timezone.utc)).total_seconds()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 60))


def cleanup_r2_source():
    """Delete the private R2 source only after all configured platforms accept all four Shorts."""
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
    access_token, channel_id, facebook, tiktok, threads = get_authorization()
    print(f"Authorized YouTube channel: {channel_id}", flush=True)

    base_time = datetime.now(timezone.utc) + timedelta(hours=1)
    publish_at = base_time.isoformat(timespec="seconds").replace("+00:00", "Z")
    short_files = []
    if mode == "single_short":
        one = directory / "single-short.mp4"
        if not one.is_file():
            raise SystemExit("Missing single-short.mp4.")
        short_files = [one]
    elif mode in ("four_shorts", "video_and_shorts"):
        short_files = [directory / f"short-{n}.mp4" for n in range(1, 5)]
        missing = [str(path) for path in short_files if not path.is_file()]
        if missing:
            raise SystemExit("Missing rendered Shorts: " + ", ".join(missing))

    report_path = directory / "highlight-report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    highlights = report.get("highlights", [])
    if mode == "auto_short":
        mode = report.get("mode")
        if mode not in ("single_short", "four_shorts"):
            raise SystemExit("Engine did not report a valid automatic publishing mode.")
        print(f"Automatic publishing resolved to: {mode}", flush=True)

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

    if facebook and short_files:
        for index, path in enumerate(short_files, 1):
            slot = schedule[index - 1].isoformat(timespec="seconds").replace("+00:00", "Z")
            excerpt = str(highlights[index - 1].get("transcript_excerpt", "")).strip() if index <= len(highlights) else ""
            label = "Short" if len(short_files) == 1 else f"Highlight {index}"
            publish_facebook_reel(path, facebook, f"{args.title} | {label}",
                                  (excerpt[:1200] + "\n\n" if excerpt else "") + "#Reels", slot)

    if tiktok and short_files:
        print("TikTok has no scheduled-publish field; publishing each Short at its hourly slot.", flush=True)
        for index, path in enumerate(short_files, 1):
            wait_until(schedule[index - 1])
            label = "Short" if len(short_files) == 1 else f"Highlight {index}"
            publish_tiktok_video(path, tiktok, f"{args.title} | {label} #Shorts")

    if threads and short_files:
        print("Threads has no publish-at field; publishing each video at its hourly slot.", flush=True)
        for index, path in enumerate(short_files, 1):
            wait_until(schedule[index - 1])
            label = "Short" if len(short_files) == 1 else f"Highlight {index}"
            publish_threads_video(path, threads, f"{args.title} | {label}")

    print(f"Publishing mode completed: {mode}", flush=True)
    try:
        cleanup_r2_source()
    except Exception as exc:
        print(f"WARNING: immediate R2 cleanup failed; lifecycle cleanup will remove it within 24h: {exc}", flush=True)



if __name__ == "__main__":
    main()
