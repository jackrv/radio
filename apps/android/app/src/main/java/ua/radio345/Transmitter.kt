package ua.radio345

import android.annotation.SuppressLint
import android.content.SharedPreferences
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTimestamp
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import java.util.concurrent.TimeUnit
import java.util.concurrent.Executors
import java.util.concurrent.Future
import kotlin.math.ceil
import kotlin.math.log10
import kotlin.math.sqrt

/**
 * Передача з телефона (PTT): мікрофон → PCM16 моно 16 кГц → WebSocket `/transmit` на вузлі.
 * На час передачі вузол не слухає ефір (напівдуплекс), а тут вимикається прийом, щоб не чути себе.
 * Дозвіл на мікрофон запитує інтерфейс; без нього `begin` лише повідомляє про помилку.
 */
class Transmitter(private val client: OkHttpClient, private val prefs: SharedPreferences) {
    /** Вузол дозволяє передачу (`transmit` у /events). */
    var serverEnabled by mutableStateOf(false)
    var isTransmitting by mutableStateOf(false)
        private set
    /** Мікрофон уже йде в ефір (минула затримка після натискання). */
    var micOpen by mutableStateOf(false)
        private set
    val micWarmupProgress: Float
        get() = if (beganAt == 0L) 0f else (SystemClock.elapsedRealtime() - beganAt).toFloat() / plannedDelay
    /** Хід анімації хвиль від натискання (0…1): рівно за паузою мікрофона. */
    val waveProgress: Float
        get() = if (beganAt == 0L) 0f
        else ((SystemClock.elapsedRealtime() - beganAt).toFloat() / plannedDelay).coerceIn(0f, 1f)
    var level by mutableStateOf(0.0)
        private set
    /** Останні рівні голосу для кругових смуг (старі → нові). */
    var levels by mutableStateOf(List(48) { 0.0 })
        private set
    private val history = LevelSmoother()
    var lastError by mutableStateOf<String?>(null)
    var onEnd: (() -> Unit)? = null

    val isAvailable: Boolean get() = serverEnabled
    val unavailableReason = "Передачу на приймачі вимкнено"

    private val main = Handler(Looper.getMainLooper())
    private val audioWorker = Executors.newSingleThreadExecutor { Thread(it, "radio345-ptt") }
    private var socket: WebSocket? = null
    private var captureTask: Future<*>? = null
    private var micReadyTimeout: Runnable? = null

    /** Відлік для індикації й затримки звуку. */
    private var beganAt = 0L
    private var plannedDelay = PttCalibration.INITIAL_DELAY

    private class Press(val calibration: PttCalibration) {
        @Volatile var impactAt = 0L
    }

    fun begin(url: String?, pressFeedback: () -> Unit) {
        if (!serverEnabled || isTransmitting) return
        lastError = null
        if (url == null) { lastError = "Некоректна адреса приймача"; return }
        val wsUrl = url.replaceFirst(Regex("^http"), "ws")
        val calibration = PttCalibration(prefs.getInt(CALIBRATION_KEY, 0))
        val press = Press(calibration)
        plannedDelay = calibration.delay
        beganAt = 0L
        micOpen = false
        isTransmitting = true
        // Повідомлення до завершення рукостискання OkHttp ставить у чергу.
        val ws = client.newWebSocket(Request.Builder().url(wsUrl).build(), object : WebSocketListener() {
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                main.post {
                    if (socket === webSocket) failed(
                        if (response?.code == 409) "Зараз передає інший пристрій" else "Зв'язок із приймачем перервано")
                }
            }
        })
        socket = ws
        val playFeedback = {
            if (socket === ws && press.impactAt == 0L) {
                val now = SystemClock.elapsedRealtimeNanos()
                beganAt = now / 1_000_000
                press.impactAt = now
                pressFeedback()
            }
        }
        if (!calibration.needsSample) playFeedback()
        val timeout = Runnable { if (socket === ws && !micOpen) failed("Мікрофон не надіслав звук. Спробуйте ще раз.") }
        micReadyTimeout = timeout
        main.postDelayed(timeout, 2500)
        captureTask = audioWorker.submit { capture(ws, press, playFeedback) }
    }

    @SuppressLint("MissingPermission")  // дозвіл перевіряє інтерфейс перед викликом
    private fun capture(ws: WebSocket, press: Press, playFeedback: () -> Unit) {
        var record: AudioRecord? = null
        val worker = Thread.currentThread()
        try {
            val buffer = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            val input = AudioRecord(MediaRecorder.AudioSource.MIC, RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, maxOf(buffer * 2, 8192))
            record = input
            check(input.state == AudioRecord.STATE_INITIALIZED) { "Мікрофон недоступний" }
            if (worker.isInterrupted) return
            input.startRecording()
            pump(input, ws, press, playFeedback)
        } catch (_: InterruptedException) {
            worker.interrupt()
        } catch (e: Exception) {
            main.post { if (socket === ws) failed("Не вдалося записати звук: ${e.localizedMessage}") }
        } finally {
            try { record?.stop() } catch (_: IllegalStateException) {}
            record?.release()
        }
    }

    /** 32 мс на повідомлення: як 512 відліків на 16 кГц. */
    private fun pump(record: AudioRecord, ws: WebSocket, press: Press, playFeedback: () -> Unit) {
        val samples = ShortArray(512)
        val bytes = ByteArray(samples.size * 2)
        val timestamp = AudioTimestamp()
        val detector = if (press.calibration.needsSample) PttClickDetector() else null
        var framesRead = 0L
        var feedbackRequested = !press.calibration.needsSample
        var opened = false
        var faded = FADE_IN_SAMPLES   // скільки відліків плавного наростання вже минуло
        var filled = 0
        val worker = Thread.currentThread()
        while (!worker.isInterrupted) {
            val read = record.read(samples, filled, samples.size - filled, AudioRecord.READ_NON_BLOCKING)
            check(read >= 0) { "Помилка читання мікрофона ($read)" }
            filled += read
            if (filled < samples.size) {
                Thread.sleep(5)
                continue
            }
            val n = filled
            filled = 0
            var estimate: Int? = null
            var fadeFrom = 0
            if (!opened) {
                val impact = press.impactAt
                val started = if (impact == 0L) -n / 16.0
                else (firstSampleTime(record, timestamp, framesRead, n) - impact) / 1_000_000.0
                if (detector != null && !detector.finished) {
                    inspectClick(detector, samples, n, started)
                    estimate = detector.estimate
                }
                if (!feedbackRequested) {
                    feedbackRequested = true
                    main.post { playFeedback() }
                }
                val delay = when {
                    detector == null -> press.calibration.delay
                    !detector.finished -> PttCalibration.INITIAL_DELAY
                    else -> detector.estimate?.let { maxOf(press.calibration.delay, it + press.calibration.reserve) }
                        ?: PttCalibration.INITIAL_DELAY
                }
                val muted = if (impact == 0L || detector?.finished == false) n
                else ceil(maxOf(0.0, delay - started) * 16).toInt().coerceAtMost(n)
                samples.fill(0, 0, muted)
                opened = muted < n
                if (opened) { faded = 0; fadeFrom = muted }
            }
            // Мікрофон вмикається плавно: залишок згасання вібрації приглушено, клацання на межі немає.
            if (opened && faded < FADE_IN_SAMPLES) {
                for (i in fadeFrom until n) {
                    if (faded >= FADE_IN_SAMPLES) break
                    val gain = faded.toDouble() / FADE_IN_SAMPLES
                    samples[i] = (samples[i] * gain * gain).toInt().toShort()  // квадратично: перші десятки мс майже тиша
                    faded++
                }
            }
            framesRead += n
            var sum = 0.0
            for (i in 0 until n) {
                val s = samples[i].toInt()
                bytes[2 * i] = (s and 0xFF).toByte()
                bytes[2 * i + 1] = ((s shr 8) and 0xFF).toByte()
                val v = s / 32768.0
                sum += v * v
            }
            if (worker.isInterrupted) break
            if (!ws.send(bytes.toByteString(0, n * 2))) {
                main.post { if (socket === ws) failed("Зв'язок із приймачем перервано") }
                break
            }
            val db = 20 * log10(maxOf(sqrt(sum / n), 1e-6))
            val lvl = ((db + 50) / 40).coerceIn(0.0, 1.0)
            val open = opened
            main.post {
                if (socket === ws) {
                    estimate?.let { prefs.edit().putInt(CALIBRATION_KEY, press.calibration.adding(it).stored).apply() }
                    push(lvl, open)
                }
            }
        }
    }

    private fun inspectClick(detector: PttClickDetector, samples: ShortArray, count: Int, startMs: Double) {
        for (start in 0 until count step 80) {
            val end = minOf(start + 80, count)
            var energy = 0.0
            for (i in start until end) {
                val normalized = samples[i] / 32768.0
                energy += normalized * normalized
            }
            detector.observe(sqrt(energy / (end - start)), startMs + end / 16.0)
            if (detector.finished) break
        }
    }

    private fun firstSampleTime(record: AudioRecord, timestamp: AudioTimestamp, framesRead: Long, count: Int): Long {
        val now = SystemClock.elapsedRealtimeNanos()
        if (record.getTimestamp(timestamp, AudioTimestamp.TIMEBASE_BOOTTIME) == AudioRecord.SUCCESS) {
            val captured = timestamp.nanoTime + (framesRead - timestamp.framePosition) * 1_000_000_000 / RATE
            if (captured in (now - 500_000_000)..now) return captured
        }
        return now - count * 1_000_000_000L / RATE
    }

    fun end() {
        val wasTransmitting = isTransmitting
        captureTask?.cancel(true)
        captureTask = null
        micReadyTimeout?.let(main::removeCallbacks)
        micReadyTimeout = null
        socket?.close(1000, null)
        socket = null
        isTransmitting = false
        micOpen = false
        level = 0.0
        levels = List(levels.size) { 0.0 }
        history.reset()
        if (wasTransmitting) onEnd?.invoke()
    }

    private fun push(raw: Double, open: Boolean) {
        if (!isTransmitting) return
        if (open) {
            micOpen = true
            micReadyTimeout?.let(main::removeCallbacks)
            micReadyTimeout = null
        }
        // Тихий фон кімнати не має запалювати екран.
        val value = if (open) ((raw - NOISE_FLOOR) / (1 - NOISE_FLOOR)).coerceIn(0.0, 1.0) else 0.0
        level = value
        history.add(value)?.let { levels = levels.drop(1) + it }
    }

    private fun failed(message: String) {
        if (!isTransmitting) return
        lastError = message
        end()
    }

    companion object {
        /** v2: нові пороги Android, старі виміри недійсні й калібрування починається заново. */
        private const val CALIBRATION_KEY = "radio345.pttMicCalibration.v4"
        private const val RATE = 16000
        /** 150 мс квадратичного наростання звуку після паузи: глушить рештки згасання вібрації. */
        private const val FADE_IN_SAMPLES = 2400
        /** Рівень тихого фону (≈ −44 дБFS у шкалі −50…−10 дБ): нижче — нуль. */
        private const val NOISE_FLOOR = 0.15

        fun client(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(6, TimeUnit.SECONDS)
            .readTimeout(6, TimeUnit.SECONDS)
            .build()
    }
}
