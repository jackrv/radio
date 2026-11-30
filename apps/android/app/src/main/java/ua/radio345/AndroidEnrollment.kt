package ua.radio345

import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

internal val enrollmentToken = Regex("[A-Za-z0-9_-]{43}")

private val enrollmentHttp = OkHttpClient.Builder()
    .followRedirects(false)
    .followSslRedirects(false)
    .retryOnConnectionFailure(false)
    .callTimeout(20, TimeUnit.SECONDS)
    .build()

internal class AndroidActivation private constructor(private val token: String, val authKey: String) {
    companion object {
        fun claim(token: String): AndroidActivation {
            val url = HttpUrl.Builder()
                .scheme("https")
                .host(BuildConfig.ANDROID_ENROLLMENT_HOST)
                .addPathSegments("android/claim")
                .build()
            val request = Request.Builder().url(url)
                .header("Authorization", "Bearer $token")
                .header("ngrok-skip-browser-warning", "1")
                .post(ByteArray(0).toRequestBody())
                .build()
            enrollmentHttp.newCall(request).execute().use { response ->
                if (response.code == 410) throw ExpiredActivation()
                if (!response.isSuccessful) throw IOException()
                val key = JSONObject(response.body?.string().orEmpty()).getString("auth_key")
                if (!key.startsWith("tskey-auth-") || key.length > 256) throw IOException()
                return AndroidActivation(token, key)
            }
        }
    }

    suspend fun bindWhenReady(endpoint: String, ready: () -> Boolean): Boolean =
        withTimeoutOrNull(90_000) {
            val request = Request.Builder().url("$endpoint/android/activate")
                .header("Authorization", "Bearer $token")
                .post(ByteArray(0).toRequestBody())
                .build()
            while (true) {
                if (ready()) {
                    val status = try {
                        enrollmentHttp.newCall(request).execute().use { it.code }
                    } catch (_: IOException) {
                        503
                    }
                    when (status) {
                        204 -> return@withTimeoutOrNull true
                        401, 404, 410 -> return@withTimeoutOrNull false
                    }
                }
                delay(1_500)
            }
            @Suppress("UNREACHABLE_CODE")
            false
        } ?: false
}

internal class ExpiredActivation : IOException()
