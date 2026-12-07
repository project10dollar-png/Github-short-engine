plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.project10dollar.videobridge"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.project10dollar.videobridge"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
    }
}
