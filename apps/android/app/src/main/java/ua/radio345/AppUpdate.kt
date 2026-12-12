package ua.radio345

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.os.SystemClock
import android.provider.Settings
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.CacheControl
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/** Опис APK на Pi з `/app/android`. */
data class AppRelease(val versionCode: Int, val versionName: String, val size: Long, val sha256: String) {
    fun isNewerThan(current: Int) = versionCode > current

    companion object {
        fun parse(body: String): AppRelease? = try {
            val json = JSONObject(body)
            val sha = json.getString("sha256").lowercase()
            val release = AppRelease(json.getInt("versionCode"), json.getString("versionName").take(32),
                json.getLong("size"), sha)
            release.takeIf { it.versionCode > 0 && it.size > 0 && SHA.matches(sha) }
        } catch (e: Exception) {
            null
        }

        private val SHA = Regex("[0-9a-f]{64}")
    }
}

/**
 * Оновлення з Pi: версію перевіряємо разом з опитуванням ефіру (не частіше за CHECK_EVERY_MS),
 * APK качаємо лише на прохання, звіряємо SHA-256 і віддаємо системному встановлювачу.
 */
class AppUpdate(private val context: Context, http: OkHttpClient, private val scope: CoroutineScope) {
    private val http = http.newBuilder().readTimeout(20, TimeUnit.SECONDS).build()
    var available by mutableStateOf<AppRelease?>(null)
        private set
    /** Що відбувається зараз: завантаження, помилка; null — нічого. */
    var status by mutableStateOf<String?>(null)
        private set
    var busy by mutableStateOf(false)
        private set
    private var checkedAt = 0L
    private var job: Job? = null

    init {
        instance = this
    }

    fun check(url: String?, force: Boolean = false) {
        url ?: return
        val now = SystemClock.elapsedRealtime()
        if (busy || job?.isActive == true || (!force && checkedAt != 0L && now - checkedAt < CHECK_EVERY_MS)) return
        checkedAt = now
        job = scope.launch {
            val release = withContext(Dispatchers.IO) {
                try {
                    val request = Request.Builder().url(url).cacheControl(CacheControl.FORCE_NETWORK).build()
                    http.newCall(request).execute().use { response ->
                        if (response.isSuccessful) AppRelease.parse(response.body?.string() ?: "") else null
                    }
                } catch (e: Exception) {
                    if (e is CancellationException) throw e
                    null
                }
            }
            available = release?.takeIf { it.isNewerThan(BuildConfig.VERSION_CODE) }
        }
    }

    /** Чи дозволено ставити APK; якщо ні — відкриває системний дозвіл і повертає false. */
    fun ensureAllowed(): Boolean {
        if (Build.VERSION.SDK_INT < 26 || context.packageManager.canRequestPackageInstalls()) return true
        status = "Дозвольте встановлення з Radio 345 і натисніть ще раз"
        context.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
            Uri.parse("package:${context.packageName}")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        return false
    }

    fun install(url: String?) {
        val release = available ?: return
        if (url == null) { status = "Pi недоступний"; return }
        if (busy || !ensureAllowed()) return
        busy = true
        status = "Завантаження…"
        scope.launch {
            try {
                val file = withContext(Dispatchers.IO) { download(url, release) }
                status = "Встановлення…"
                withContext(Dispatchers.IO) { commit(file) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                status = e.message ?: "Не вдалося оновити"
                busy = false
            }
        }
    }

    private fun download(url: String, release: AppRelease): File {
        val file = File(context.cacheDir, "update.apk")
        val request = Request.Builder().url(url).cacheControl(CacheControl.FORCE_NETWORK).build()
        http.newCall(request).execute().use { response ->
            check(response.isSuccessful) { "Pi не віддав APK (${response.code})" }
            val body = response.body ?: error("Порожня відповідь Pi")
            val digest = MessageDigest.getInstance("SHA-256")
            var done = 0L
            var shown = -1
            body.byteStream().use { input ->
                file.outputStream().use { output ->
                    val buffer = ByteArray(64 * 1024)
                    while (true) {
                        val n = input.read(buffer)
                        if (n < 0) break
                        digest.update(buffer, 0, n)
                        output.write(buffer, 0, n)
                        done += n
                        val percent = (done * 100 / release.size).toInt().coerceAtMost(100)
                        if (percent != shown) { shown = percent; status = "Завантаження $percent%" }
                    }
                }
            }
            val sha = digest.digest().joinToString("") { "%02x".format(it) }
            if (sha != release.sha256) {
                file.delete()
                error("APK пошкоджено під час завантаження, спробуйте ще раз")
            }
        }
        return file
    }

    private fun commit(file: File) {
        val installer = context.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(context.packageName)
            // Android 12+: після першого оновлення звідси наступні ставляться без підтвердження.
            if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val id = installer.createSession(params)
        installer.openSession(id).use { session ->
            file.inputStream().use { input ->
                session.openWrite("radio345.apk", 0, file.length()).use { output ->
                    input.copyTo(output)
                    session.fsync(output)
                }
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
            val intent = Intent(context, UpdateReceiver::class.java)
            session.commit(PendingIntent.getBroadcast(context, id, intent, flags).intentSender)
        }
    }

    internal fun finished(code: Int, message: String?) {
        busy = false
        File(context.cacheDir, "update.apk").delete()
        status = when (code) {
            PackageInstaller.STATUS_SUCCESS -> null
            PackageInstaller.STATUS_FAILURE_ABORTED -> null
            PackageInstaller.STATUS_FAILURE_CONFLICT -> "Підпис APK не збігається з установленим"
            PackageInstaller.STATUS_FAILURE_STORAGE -> "Замало місця на телефоні"
            else -> message?.takeIf { it.isNotBlank() } ?: "Не вдалося встановити"
        }
    }

    companion object {
        const val CHECK_EVERY_MS = 30 * 60_000L
        internal var instance: AppUpdate? = null
    }
}

/** Відповідь системного встановлювача: підтвердження користувача або результат. */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val code = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (code == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            @Suppress("DEPRECATION")
            val confirm = (if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                else intent.getParcelableExtra(Intent.EXTRA_INTENT)) ?: return
            context.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return
        }
        AppUpdate.instance?.finished(code, intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE))
    }
}
