# GitHub Short Engine

Private-media processing runner for Project10dollar Video Bridge.

## What this first version does
- Runs FFmpeg on GitHub Actions (not inside Cloudflare Workers).
- Downloads a video from a **temporary, authorized HTTPS media URL** supplied at dispatch time.
- Produces four vertical 9:16 MP4 clips with H.264/AAC.
- Uses four supplied start positions so the owner can review the first cut.
- Publishes the output as a short-lived GitHub Actions artifact.

## Run
1. Open **Actions → Build four Shorts → Run workflow**.
2. Enter a temporary HTTPS URL to a video you own or are authorized to process.
3. Enter four start times in seconds and a clip length.
4. Download the `four-shorts` artifact from the completed run.

Do not put OAuth tokens, passwords, or permanent private URLs in workflow inputs. Workflow inputs may be visible to repository collaborators and run logs. Use short-lived signed URLs and revoke them after the run.

## Important limits
- This is the first processing milestone, not yet an automatic YouTube publisher.
- The four start positions are supplied manually; semantic transcript-based highlight selection is a later stage.
- YouTube OAuth tokens remain in Cloudflare, not in this repository.
- No video is committed to Git. Artifacts expire after 3 days.
- No paid service is provisioned or enabled by this repository.

## Next integration
Cloudflare Video Bridge will submit a one-time job ticket and authorized media URL, then receive the four outputs for user review. Only after approval should YouTube scheduling be requested.
