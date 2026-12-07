# GitHub Short Engine

Free, open-source video processing workflow for Project10dollar Video Bridge.

## What it does
- Downloads a YouTube video or authorized HTTPS video URL in GitHub Actions.
- Runs **faster-whisper (base, CPU/int8)** locally in the GitHub runner to transcribe speech with timestamps.
- Scores transcript windows for useful, coherent, engaging passages and selects four diverse highlights.
- Uses FFmpeg to render four vertical 9:16 H.264/AAC Shorts.
- Saves a `highlight-report.json` with timestamps, selection scores, language, and transcript excerpts.
- Publishes the four MP4s and report as a GitHub Actions artifact (3-day retention).

## Run
1. Open **Actions → Build four Shorts → Run workflow**.
2. Enter a YouTube URL or temporary HTTPS URL for a video you own or are authorized to process.
3. Choose a target clip duration (15–180 seconds).
4. The engine selects the four highlights automatically; no manual timestamps are needed.
5. Download the `four-shorts` artifact after the workflow completes.

## AI selection notes
Whisper performs speech recognition; a lightweight local scoring algorithm evaluates transcript density, vocabulary variety, complete-thought length, questions, emphasis, numbers, and Indonesian/English hook phrases. It suppresses heavily overlapping selections. It does not use a paid AI API.

This is an automatic first-pass editor, not a human-level semantic editor. It works best on videos with clear spoken audio. It does not yet analyze visual scenes, detect speaker emotion, add animated captions, or publish/schedule to YouTube.

## Cost and limits
- No paid AI API or separate AI account is required.
- GitHub Actions usage is subject to the repository/account's free-minute limits.
- Whisper model files are downloaded at runtime; first run takes longer.
- No video is committed to Git. Artifacts expire after 3 days.
- Do not submit private videos unless you own them or have permission to process them.
- Never put OAuth tokens, passwords, or permanent private URLs in workflow inputs.


## Multi-platform publishing

The Video Bridge publishing adapter now supports:
- YouTube Shorts scheduled through the YouTube Data API.
- Facebook Reels uploaded through Meta's Page Reels Publishing API and scheduled one hour apart.
- TikTok Direct Post through the Content Posting API. TikTok does not expose a publish-at field, so the GitHub runner waits until each one-hour slot before sending the clip.

Connect Facebook and TikTok from the Video Bridge dashboard after Google/YouTube is connected. The Worker needs these additional Cloudflare secrets:
- `FACEBOOK_APP_ID`
- `FACEBOOK_APP_SECRET`
- `TIKTOK_CLIENT_KEY`
- `TIKTOK_CLIENT_SECRET`

OAuth redirect URLs to register:
- `https://project10dollar-video-bridge.the-todays.workers.dev/oauth/facebook/callback`
- `https://project10dollar-video-bridge.the-todays.workers.dev/oauth/tiktok/callback`

Facebook requires a Page token with `pages_show_list`, `pages_manage_posts`, and `pages_read_engagement`. TikTok requires an approved Content Posting API app and the `video.publish` scope. TikTok's unaudited apps are restricted to private visibility; the workflow defaults to `SELF_ONLY`. After TikTok app audit, set the repository Actions variable `TIKTOK_PRIVACY_LEVEL` to an option returned by TikTok creator-info (for example `PUBLIC_TO_EVERYONE`).

R2 source cleanup runs only after the configured platform uploads/scheduling steps complete successfully. If a platform fails, the workflow fails without deleting the source immediately; the configured R2 lifecycle expiry remains the fallback.
