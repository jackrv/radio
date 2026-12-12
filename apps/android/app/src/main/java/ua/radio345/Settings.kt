package ua.radio345

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/**
 * Адреси Mac і Pi у Tailscale. Токена немає: сервер пускає лише пристрої вашого облікового запису Tailscale.
 * Ключі ті самі, що в iOS-застосунку.
 */
class ConnectionSettings(private val prefs: SharedPreferences) {
    private fun put(key: String, value: String) = prefs.edit().putString(key, value).apply()
    private fun put(key: String, value: Boolean) = prefs.edit().putBoolean(key, value).apply()

    private var _receiver by mutableStateOf(Receiver.PI)
    var receiver: Receiver
        get() = _receiver
        set(v) { _receiver = v; put("radio345.receiver", v.raw) }

    /** Тексти й «Відібрані» — з цього вузла; ефір і передача — завжди з `receiver`. */
    private var _textSource by mutableStateOf(TextSource.SAME)
    var textSource: TextSource
        get() = _textSource
        set(v) { _textSource = v; put("radio345.textSource", v.raw) }

    private var _selectionTerms by mutableStateOf(prefs.getString("radio345.selectionTerms", "") ?: "")
    var selectionTerms: String
        get() = _selectionTerms
        set(v) { _selectionTerms = v; put("radio345.selectionTerms", v) }

    private var _channel by mutableStateOf(StreamChannel.from(prefs.getString("radio345.channel", null)))
    var channel: StreamChannel
        get() = _channel
        set(v) { _channel = v; put("radio345.channel", v.raw) }

    /** «Чекати ефір»: у тиші потоку немає, на початок фрази застосунок підключається сам. */
    private var _waitForAir by mutableStateOf(prefs.getBoolean("radio345.waitForAir", false))
    var waitForAir: Boolean
        get() = _waitForAir
        set(v) { _waitForAir = v; put("radio345.waitForAir", v) }

    /** «Вдома» за Bluetooth-маячком Pi. */
    private var _homeByBeacon by mutableStateOf(prefs.getBoolean("radio345.homeByBeacon", true))
    var homeByBeacon: Boolean
        get() = _homeByBeacon
        set(v) { _homeByBeacon = v; put("radio345.homeByBeacon", v) }

    /** «Вдома», поки телефон у мережі приймача (старий спосіб). */
    private var _homeByNetwork by mutableStateOf(prefs.getBoolean("radio345.homeByNetwork", false))
    var homeByNetwork: Boolean
        get() = _homeByNetwork
        set(v) { _homeByNetwork = v; put("radio345.homeByNetwork", v) }

    private var _homeBeaconID by mutableStateOf(prefs.getString("radio345.homeBeaconID", "") ?: "")
    var homeBeaconID: String
        get() = _homeBeaconID
        set(v) { _homeBeaconID = v; put("radio345.homeBeaconID", v) }

    private var _homeBeaconThreshold by mutableStateOf(
        prefs.getInt("radio345.homeBeaconThreshold", 0).takeIf { it in -100..-35 },
    )
    var homeBeaconThreshold: Int?
        get() = _homeBeaconThreshold
        set(value) {
            _homeBeaconThreshold = value
            prefs.edit().putInt("radio345.homeBeaconThreshold", value ?: 0).apply()
        }

    var useEmbeddedTailscale by mutableStateOf(prefs.getBoolean("radio345.useEmbeddedTailscale", true))
        private set

    fun setEmbeddedTailscale(enabled: Boolean) {
        useEmbeddedTailscale = enabled
        put("radio345.useEmbeddedTailscale", enabled)
    }

    var isGuest by mutableStateOf(false)
    val activeChannel: StreamChannel get() = if (isGuest) StreamChannel.LIVE else channel

    /** Вузол текстів. */
    val textReceiver: Receiver get() = textSource.resolve(receiver)
    /** Чи це два різні вузли (інакше досить одного опитування). */
    val hasSeparateTexts: Boolean get() = textReceiver != receiver
    /** Звідки звук обраного каналу: «Наживо» — з ефіру, «Відібрані» — з вузла текстів. */
    val streamReceiver: Receiver get() = if (activeChannel == StreamChannel.LIVE) receiver else textReceiver

    fun host(source: Receiver): String = "${BuildConfig.RADIO345_HOST}:${BuildConfig.RADIO345_PORT}"

    val isConfigured: Boolean get() = receiverUrl(receiver) != null

    fun receiverUrl(from: Receiver): String? = baseUrl(host(from))

    fun url(path: String, from: Receiver, query: List<Pair<String, String>> = emptyList()): String? =
        receiverUrl(from)?.let { buildUrl(it, path, query) }
}
