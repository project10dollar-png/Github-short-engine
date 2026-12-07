# Project10dollar Video Bridge for Android

Android WebView wrapper for the hosted Video Bridge dashboard.

- App label: Video Bridge
- Package: com.project10dollar.videobridge
- Minimum Android: 7.0 (API 24)
- Dashboard: https://project10dollar-video-bridge.the-todays.workers.dev/

The app enables JavaScript and DOM storage, supports Android's document picker for video/file inputs, and requests camera/microphone permissions only when the website asks for them.

Google sign-in is opened in the external browser because Google blocks OAuth sign-in inside embedded WebViews. The Cloudflare Worker remains the backend; the APK does not contain OAuth secrets.

## Build
From this directory, run `gradle assembleDebug`. GitHub Actions builds the APK automatically when files under `android/` change, and publishes it as the `Video-Bridge-APK` workflow artifact.
