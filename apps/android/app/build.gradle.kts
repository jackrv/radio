import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

val mobileSettings = Properties().apply {
    rootProject.file("../mobile.properties").inputStream().use { load(it) }
}
val radioHost = mobileSettings.getProperty("RADIO345_HOST").trim()
val radioPort = mobileSettings.getProperty("RADIO345_PORT").trim().toInt()
require(radioHost.matches(Regex("[A-Za-z0-9.-]+")) && radioPort in 1..65535)

android {
    namespace = "ua.radio345"
    compileSdk = 35

    defaultConfig {
        applicationId = "ua.radio345"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
        buildConfigField("String", "RADIO345_HOST", "\"$radioHost\"")
        buildConfigField("int", "RADIO345_PORT", radioPort.toString())
    }

    buildTypes {
        release {
            // Ставиться напряму (APK), не через магазин: підпис — локальний debug-ключ.
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true; buildConfig = true }
    testOptions { unitTests.isReturnDefaultValues = true }
}

dependencies {
    val bom = platform("androidx.compose:compose-bom:2024.12.01")
    implementation(bom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.lifecycle:lifecycle-process:2.8.7")
    implementation("androidx.media:media:1.7.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
