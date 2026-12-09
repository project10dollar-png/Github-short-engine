# GitHub Short Engine

Free, open-source video processing workflow for Project10dollar Video Bridge.

## What it does
- Accepts a YouTube video URL (watch, youtu.be share link) or an authorized HTTPS video URL.
- Downloads the source in GitHub Actions with yt-dlp for YouTube links.
- Runs faster-whisper (base, CPU/int8) locally to transcribe speech with timestamps.
- Scores transcript windows for coherent, engaging passages and selects the requested number of diverse highlights (1–20).
- Uses FFmpeg to render vertical 9:16 H.264/AAC Shorts.
- Publishes only to the connected YouTube channel, with Shorts scheduled one hour apart.
- Saves a highlight-report.json with timestamps, selection scores, language, and transcript excerpts.

## Run
1. Open Actions → Build Shorts → Run workflow.
2. Enter a YouTube video URL or temporary HTTPS video URL.
3. Choose the number of Shorts to create (1–20; default 4).
4. Choose a target clip duration (15–180 seconds).
5. The engine selects the requested highlights automatically; no manual timestamps are needed.
6. The workflow publishes to the authorized YouTube channel and retains a Shorts artifact for 3 days.

## AI selection
Whisper performs speech recognition; a lightweight local scoring algorithm evaluates transcript density, vocabulary variety, complete-thought length, questions, emphasis, numbers, and Indonesian/English hook phrases. No paid AI API is required.

This is an automatic first-pass editor, not a human-level semantic editor. It works best on videos with clear spoken audio. It does not yet analyze visual scenes, detect speaker emotion, or add animated captions.

## Video Bridge
The Cloudflare Video Bridge supports:
- Uploading a local video file to the private R2 bucket.
- Pasting a YouTube video URL or direct HTTPS video URL.
- AI highlight selection, rendering, and YouTube-only publishing.
- Hourly scheduling for the selected number of Shorts.
- Automatic R2 source cleanup after successful scheduling; failed uploads remain subject to the 24-hour lifecycle cleanup.

## Cost and limits
- No paid AI API or separate AI account is required.
- GitHub Actions usage is subject to the repository/account free-minute limits.
- YouTube downloads use yt-dlp; access to private, members-only, age-restricted, or otherwise unavailable videos is not guaranteed.
- Source downloads are limited to 8 GiB by the processing workflow.
- No video is committed to Git. Artifacts expire after 3 days.
- Only process videos you own or are authorized to use.
- Never put OAuth tokens, passwords, or permanent private URLs in workflow inputs.
