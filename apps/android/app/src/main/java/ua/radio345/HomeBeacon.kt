package ua.radio345

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.SystemClock
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.nio.ByteBuffer
import java.util.UUID

/** Що зараз відомо про маячок: для рядка стану в налаштуваннях. */
enum class BeaconStatus { OFF, NO_PERMISSION, BLUETOOTH_OFF, SEARCHING, VISIBLE }

internal class HomeBeacon(
    private val context: Context,
    private val scope: CoroutineScope,
    private val onPresence: (Boolean) -> Unit,
    private val onSignal: (Int?) -> Unit,
    private val onStatus: (BeaconStatus) -> Unit,
) {
    private var scan: Job? = null
    private var scanUUID: UUID? = null
    private var scanFast = false
    private var uuid: UUID? = null
    private var threshold: Int? = null
    private var calibrating = false
    private var present = false
    private var status = BeaconStatus.OFF
    // Переживають перезапуск сканування: пауза у фоні без прослуховування не скидає «Вдома».
    private var lastSeen: Long? = null
    private var filteredRSSI: Double? = null

    fun configure(uuid: UUID?, foreground: Boolean, listening: Boolean, threshold: Int?, calibrating: Boolean) {
        if (this.uuid != uuid) {
            lastSeen = null
            filteredRSSI = null
            setPresence(false)
            onSignal(null)
        }
        this.uuid = uuid
        this.threshold = threshold
        this.calibrating = calibrating && foreground
        evaluate()
        val permitted = permissions().filterNot { it == Manifest.permission.ACCESS_COARSE_LOCATION }.all(::granted)
        val background = canScanInBackground()
        val wanted = uuid.takeIf { permitted && (foreground || (listening && background)) }
        when {
            uuid == null -> setStatus(BeaconStatus.OFF)
            !permitted -> setStatus(BeaconStatus.NO_PERMISSION)
            status == BeaconStatus.OFF || status == BeaconStatus.NO_PERMISSION -> setStatus(BeaconStatus.SEARCHING)
        }
        // Без сканування стан «Вдома» лишається лише тоді, коли звук однаково не грає.
        if (wanted == null && (foreground || listening)) setPresence(false)
        if (wanted == scanUUID && foreground == scanFast && (wanted == null || scan?.isActive == true)) return
        scan?.cancel()
        scanUUID = wanted
        scanFast = foreground
        scan = wanted?.let { scope.launch { scanFor(it, foreground) } }
    }

    private fun setPresence(value: Boolean) {
        if (value == present) return
        present = value
        onPresence(value)
    }

    private fun setStatus(value: BeaconStatus) {
        if (value == status) return
        status = value
        onStatus(value)
    }

    private fun evaluate() {
        val level = filteredRSSI?.let { kotlin.math.round(it).toInt() } ?: return
        val limit = threshold?.let { it - if (present) HYSTERESIS_DB else 0 }
        setPresence(limit == null || level >= limit)
    }

    fun canScanInBackground() = Build.VERSION.SDK_INT < 29 ||
        granted(Manifest.permission.ACCESS_BACKGROUND_LOCATION)

    private fun granted(permission: String) =
        ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED

    private fun tick() {
        val seen = lastSeen ?: return
        val age = SystemClock.elapsedRealtime() - seen
        if (age >= SIGNAL_STALE_MS) {
            filteredRSSI = null
            if (calibrating) onSignal(null)
            setStatus(BeaconStatus.SEARCHING)
        }
        if (age >= ABSENT_MS) {
            lastSeen = null
            setPresence(false)
        }
    }

    @SuppressLint("MissingPermission") // Дозволи перевіряються перед запуском і під час роботи.
    private suspend fun scanFor(uuid: UUID, fast: Boolean) {
        val adapter = context.getSystemService(BluetoothManager::class.java)?.adapter
        if (adapter == null) {
            setStatus(BeaconStatus.BLUETOOTH_OFF)
            setPresence(false)
            return
        }
        val prefix = ByteBuffer.allocate(18).put(2.toByte()).put(21.toByte())
            .putLong(uuid.mostSignificantBits).putLong(uuid.leastSignificantBits).array()
        val filter = ScanFilter.Builder().setManufacturerData(0x004C, prefix).build()
        // На екрані — швидка відповідь; у фоні — економний режим.
        val mode = if (fast) ScanSettings.SCAN_MODE_LOW_LATENCY else ScanSettings.SCAN_MODE_LOW_POWER
        val settings = ScanSettings.Builder().setScanMode(mode).build()
        if (present) {
            // Після паузи даємо кілька секунд на перший пакет, але не довше: інакше пропустимо ефір надворі.
            val resumed = SystemClock.elapsedRealtime() - ABSENT_MS + RESUME_GRACE_MS
            lastSeen = maxOf(lastSeen ?: resumed, resumed)
        }
        while (true) {
            val scanner = if (adapter.isEnabled) runCatching { adapter.bluetoothLeScanner }.getOrNull() else null
            if (scanner == null) {
                setStatus(BeaconStatus.BLUETOOTH_OFF)
                setPresence(false)
                delay(5_000)
                continue
            }
            if (status != BeaconStatus.VISIBLE || lastSeen == null) setStatus(BeaconStatus.SEARCHING)
            var active = true
            var failed = false
            val callback = object : ScanCallback() {
                override fun onScanResult(callbackType: Int, result: ScanResult) {
                    if (!active || scanUUID != uuid || failed || result.rssi >= 0 || result.rssi == -127) return
                    lastSeen = SystemClock.elapsedRealtime()
                    val sample = result.rssi.toDouble()
                    val next = filteredRSSI?.let { it + (sample - it) / 4 } ?: sample
                    filteredRSSI = next
                    if (calibrating) onSignal(kotlin.math.round(next).toInt())
                    setStatus(BeaconStatus.VISIBLE)
                    evaluate()
                }

                override fun onScanFailed(errorCode: Int) { failed = true }
            }
            try {
                scanner.startScan(listOf(filter), settings, callback)
                while (!failed && adapter.isEnabled) {
                    delay(2_000)
                    tick()
                }
            } catch (_: SecurityException) {
                // Дозвіл могли відкликати після запуску.
            } catch (_: IllegalStateException) {
                // Адаптер могли вимкнути між отриманням сканера і запуском.
            } finally {
                active = false
                runCatching { scanner.stopScan(callback) }
            }
            if (scanUUID == uuid) {
                setPresence(false)
                filteredRSSI = null
                if (calibrating) onSignal(null)
                setStatus(if (adapter.isEnabled) BeaconStatus.SEARCHING else BeaconStatus.BLUETOOTH_OFF)
            }
            delay(10_000)
        }
    }

    companion object {
        private const val HYSTERESIS_DB = 6
        private const val SIGNAL_STALE_MS = 10_000L
        /** Скільки чекати пакетів, перш ніж зняти «Вдома». Припущення; виміряти на телефонах. */
        private const val ABSENT_MS = 45_000L
        private const val RESUME_GRACE_MS = 8_000L

        fun permissions(): Array<String> = if (Build.VERSION.SDK_INT >= 31) {
            arrayOf(Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.ACCESS_FINE_LOCATION)
        } else {
            arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
        }
    }
}
