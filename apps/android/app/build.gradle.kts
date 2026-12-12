import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

val mobileSettings = Properties().apply {
    rootProject.file("../mobile.properties").inputStream().use { load(it) }
}
val localSettings = Properties().apply {
    rootProject.file("local.properties").takeIf { it.isFile }?.inputStream()?.use { load(it) }
}
val radioHost = localSettings.getProperty("radio345.host", "radio345").trim()
val radioPort = mobileSettings.getProperty("RADIO345_PORT").trim().toInt()
val enrollmentHost = (System.getenv("RADIO345_ANDROID_HOST")
    ?: localSettings.getProperty("radio345.androidHost", "")).trim()
require(radioHost.length <= 253 && radioHost.matches(Regex("[A-Za-z0-9.-]+")) && radioPort in 1..65535)
require(enrollmentHost.isEmpty() || enrollmentHost.length <= 253 &&
    enrollmentHost.matches(Regex("[a-z0-9-]+(\\.[a-z0-9-]+)+")))
val tailnetNdk = "28.2.13676358"
val tailnetAbis = listOf("arm64-v8a")   // лише 64-бітні ARM-телефони: кожна ABI — ще ~22 МБ Tailscale
val tailnetSource = rootProject.file("../tailnet")
val tailnetScript = rootProject.file("tools/build-tailnet.sh")
val tailnetLibraries = layout.buildDirectory.dir("generated/tailnet/jniLibs")

android {
    namespace = "ua.radio345"
    compileSdk = 35
    ndkVersion = tailnetNdk

    defaultConfig {
        applicationId = "ua.radio345"
        minSdk = 26
        targetSdk = 35
        versionCode = 8
        versionName = "0.6.1"
        ndk { abiFilters += tailnetAbis }
        buildConfigField("String", "RADIO345_HOST", "\"$radioHost\"")
        buildConfigField("int", "RADIO345_PORT", radioPort.toString())
        buildConfigField("String", "ANDROID_ENROLLMENT_HOST", "\"$enrollmentHost\"")
        manifestPlaceholders["enrollmentHost"] = enrollmentHost.ifEmpty { "android-enrollment.invalid" }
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
    sourceSets.getByName("main").jniLibs.srcDir(tailnetLibraries)
}

val buildTailnet by tasks.registering(Exec::class) {
    inputs.dir(tailnetSource)
    inputs.file(tailnetScript)
    inputs.property("ndkVersion", tailnetNdk)
    inputs.property("abis", tailnetAbis)
    outputs.dir(tailnetLibraries)
    workingDir(tailnetSource)
    environment("GOCACHE", System.getenv("GOCACHE") ?: layout.buildDirectory.dir("go-cache").get().asFile.path)
    environment("GOMODCACHE", System.getenv("GOMODCACHE") ?: layout.buildDirectory.dir("go-modules").get().asFile.path)
    doFirst {
        val ndk = androidComponents.sdkComponents.sdkDirectory.get().dir("ndk/$tailnetNdk").asFile
        check(ndk.resolve("source.properties").isFile) { "Встановіть Android NDK $tailnetNdk через SDK Manager" }
        commandLine(listOf("bash", tailnetScript.path, ndk.path, tailnetLibraries.get().asFile.path) + tailnetAbis)
    }
}
tasks.named("preBuild") { dependsOn(buildTailnet) }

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
