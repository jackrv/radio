package ua.radio345

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.os.Build
import android.support.v4.media.MediaMetadataCompat
import android.support.v4.media.session.MediaSessionCompat
import android.support.v4.media.session.PlaybackStateCompat
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.ProcessLifecycleOwner
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.CacheControl
import okhttp3.Request
import java.io.File
import java.util.UUID

sealed interface PlayerState {
    data object Idle : PlayerState
    data object Connecting : PlayerState
    data object Playing : PlayerState
    data class Retrying(val seconds: Int) : PlayerState
    data class Failed(val message: String) : PlayerState
    /** «Чекати ефір»: слухаємо, але потоку немає, поки в ефірі тиша. */
    data object Waiting : PlayerState

    val text: String
        get() = when (this) {
            Idle -> "Не слухаю"
            Connecting -> "Підключаюсь…"
            Playing -> "Слухаю ефір"
            Waiting -> "Чекаю ефір"
            is Retrying -> "Зв'язок втрачено, повтор через $seconds с"
            is Failed -> message
        }
}

/**
 * Два незалежні джерела: ефір із передачею та тексти. Кожне має своє опитування, стан і повтори —
 * збій одного не зупиняє інше. Поки грає потік, процес тримає служба переднього плану
 * ([RadioService]), тож опитування й локальні сповіщення працюють у фоні без push.
 */
class RadioModel(private val context: Context) {
    private val prefs = context.getSharedPreferences("radio345", Context.MODE_PRIVATE)
    private val http = Transmitter.client()
    private var androidSlot = prefs.getInt("radio345.androidListenerSlot", 0)

    /** Запасний код із Telegram потрібен лише новому телефону гостя: ще не підключеному й без входу в Tailscale. */
    val needsActivationCode: Boolean
        get() = androidSlot == 0 && settings.useEmbeddedTailscale && tailnet.signInUrl != null
    val settings = ConnectionSettings(prefs).apply { isGuest = androidSlot != 0 && useEmbeddedTailscale }
    val transmitter = Transmitter(http, prefs)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    internal val tailnet = EmbeddedTailscale(context, scope)
    val update = AppUpdate(context, http, scope)
    internal var activationStatus by mutableStateOf<String?>(null)
        private set
    internal var activatingAndroid by mutableStateOf(false)
        private set
    private var routeGeneration = 0

    var isListening by mutableStateOf(false)
        private set
    var state by mutableStateOf<PlayerState>(PlayerState.Idle)
        private set
    private val cache = ClipCache(File(context.filesDir, "Radio345"))
    private var feed = if (settings.isGuest) ClipFeed() else ClipFeed(cache.load(settings.textReceiver.raw))
    var clips by mutableStateOf(feed.clips)
        private set
    var airState by mutableStateOf(SourceState.UNKNOWN)
        private set
    var textState by mutableStateOf(SourceState.UNKNOWN)
        private set
    var replayingId by mutableStateOf<String?>(null)
        private set
    var lastError by mutableStateOf("")
        private set
    /** Останні рівні звуку для анімації (старі → нові). */
    var levels by mutableStateOf(List(36) { 0.0 })
        private set
    /** Зараз реально звучить передача (а не тиша між фразами). */
    val isSoundActive: Boolean get() = isListening && (levels.takeLast(5).maxOrNull() ?: 0.0) > 0.12

    /**
     * «Вдома»: звук вимкнено, щоб мікрофон приймача не чув телефон (петля).
     * Автоматично — за маячком Pi і/або за мережею приймача; кнопка діє вручну до наступної зміни.
     */
    private var manualHome by mutableStateOf(prefs.getBoolean("radio345.manualHome", false))
    private var beaconPresent by mutableStateOf(false)
    private var networkHome by mutableStateOf(false)
    private var awayPolls = 0
    private var homeOverride by mutableStateOf<Boolean?>(null)
    private var lastAutoHome = false
    private var calibratingHomeBeacon = false
    var homeBeaconRSSI by mutableStateOf<Int?>(null)
        private set
    var homeBeaconStatus by mutableStateOf(BeaconStatus.OFF)
        private set
    private val homeBeacon = HomeBeacon(context, scope, onPresence = { present ->
        beaconPresent = present
        autoHomeChanged()
    }, onSignal = { homeBeaconRSSI = it }, onStatus = { homeBeaconStatus = it })

    private val beaconActive get() = !settings.isGuest && settings.homeByBeacon && settings.homeBeaconID.isNotEmpty()
    private val networkActive get() = !settings.isGuest && settings.homeByNetwork
    val usesAutoHome get() = beaconActive || networkActive
    private val autoHome get() = (beaconActive && beaconPresent) || (networkActive && networkHome)

    var atHome: Boolean
        get() = if (usesAutoHome) homeOverride ?: autoHome else manualHome
        set(value) {
            if (usesAutoHome) {
                homeOverride = value.takeIf { it != autoHome }
            } else {
                manualHome = value
                prefs.edit().putBoolean("radio345.manualHome", value).apply()
            }
            refreshHomeSound()
        }

    /** Чому зараз «Вдома»: для рядка стану. */
    val homeReason: String? get() = when {
        !atHome -> null
        !usesAutoHome || homeOverride != null -> "вручну"
        beaconActive && beaconPresent -> "маячок"
        else -> "мережа"
    }

    /** Нова зміна автоматики скасовує ручне перемикання. */
    private fun autoHomeChanged() {
        val now = autoHome
        if (now != lastAutoHome) {
            lastAutoHome = now
            homeOverride = null
        }
        refreshHomeSound()
    }

    private fun refreshHomeSound() {
        streamPlayer?.muted = atHome || transmitter.isTransmitting
        updateNowPlaying()
    }

    fun setHomeByBeacon(enabled: Boolean) {
        settings.homeByBeacon = enabled
        refreshHomeBeacon()
        autoHomeChanged()
    }

    fun setHomeByNetwork(enabled: Boolean) {
        settings.homeByNetwork = enabled
        autoHomeChanged()
    }

    fun homeBeaconBackgroundAllowed() = homeBeacon.canScanInBackground()

    private fun updateNetworkHome(home: Boolean?) {
        if (home == null) return
        if (home) {
            awayPolls = 0
            networkHome = true
        } else {
            // Дві відповіді поспіль: коротке перемикання Tailscale на ретранслятор не знімає режим.
            awayPolls++
            if (awayPolls >= 2) networkHome = false
        }
        autoHomeChanged()
    }

    private fun acceptHomeBeaconID(receivedID: String?) {
        val value = receivedID?.let(::parseBeaconID)?.toString() ?: return
        if (settings.homeBeaconID == value) return
        settings.homeBeaconID = value
        settings.homeBeaconThreshold = null
        beaconPresent = false
        refreshHomeBeacon()
        autoHomeChanged()
    }

    private fun parseBeaconID(text: String): UUID? =
        runCatching { UUID.fromString(text) }.getOrNull()?.takeIf { it.toString().equals(text, ignoreCase = true) }

    fun refreshHomeBeacon() {
        val uuid = if (beaconActive) parseBeaconID(settings.homeBeaconID) else null
        homeBeacon.configure(uuid, isForeground, isListening, settings.homeBeaconThreshold, calibratingHomeBeacon)
    }

    fun setHomeBeaconCalibration(enabled: Boolean) {
        calibratingHomeBeacon = enabled
        homeBeaconRSSI = null
        refreshHomeBeacon()
    }

    fun setHomeBeaconThreshold(threshold: Int?) {
        settings.homeBeaconThreshold = threshold
        refreshHomeBeacon()
    }

    private var _notify by mutableStateOf(prefs.getBoolean("radio345.notify", false))
    /** Перед увімкненням інтерфейс запитує дозвіл на сповіщення (Android 13+). */
    var notifyInBackground: Boolean
        get() = _notify
        set(v) { _notify = v; prefs.edit().putBoolean("radio345.notify", v).apply() }

    var notifyRadioMessages by mutableStateOf(prefs.getBoolean("radio345.notifyRadioMessages", false))
        private set
    private val seenRadioMessages = prefs.getString("radio345.seenRadioMessages", null)
        ?.split(",")?.toCollection(linkedSetOf()) ?: linkedSetOf()

    fun setRadioMessageNotifications(enabled: Boolean) {
        notifyRadioMessages = enabled
        prefs.edit().putBoolean("radio345.notifyRadioMessages", enabled).apply()
    }

    private var streamPlayer: StreamPlayer? = null
    private var replayPlayer: MediaPlayer? = null
    private var retries = 0
    private var airJob: Job? = null
    private var textJob: Job? = null
    private var retryJob: Job? = null
    private var replayJob: Job? = null
    private var airWaitJob: Job? = null
    private var airLingerJob: Job? = null
    private var lastAir: AirState? = null
    /** Вузол без /air (старий): чекати ефір неможливо, лишається звичайний потік. */
    private var airWaitUnsupported = false
    private val airHttp by lazy { http.newBuilder().readTimeout(40, java.util.concurrent.TimeUnit.SECONDS).build() }

    /** Режим «Чекати ефір» діє лише на каналі «Наживо». */
    private val waitsForAir: Boolean
        get() = settings.waitForAir && settings.activeChannel == StreamChannel.LIVE && !airWaitUnsupported

    val session = MediaSessionCompat(context, "Radio345").apply {
        setCallback(object : MediaSessionCompat.Callback() {
            override fun onPlay() = start()
            override fun onPause() = stop()
            override fun onStop() = stop()
        })
    }

    private val isForeground: Boolean
        get() = ProcessLifecycleOwner.get().lifecycle.currentState.isAtLeast(Lifecycle.State.STARTED)

    init {
        transmitter.onEnd = ::refreshHomeSound
        createChannels()
        if (settings.useEmbeddedTailscale) configureTailnet()
        ProcessLifecycleOwner.get().lifecycle.addObserver(LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_START) startPolling()
            if (event == Lifecycle.Event.ON_START || event == Lifecycle.Event.ON_STOP) refreshHomeBeacon()
        })
    }

    // Прослуховування

    fun toggle() = if (isListening) stop() else start()

    fun start() {
        if (!settings.isConfigured) {
            state = PlayerState.Failed("Вкажіть адресу ${settings.receiver.title} у налаштуваннях")
            return
        }
        if (!isListening) levels = List(levels.size) { 0.0 }
        isListening = true
        refreshHomeBeacon()
        retries = 0
        session.isActive = true
        ContextCompat.startForegroundService(context, Intent(context, RadioService::class.java))
        restartPlayback()
        startPolling()
        updateNowPlaying()
    }

    fun stop() {
        isListening = false
        refreshHomeBeacon()
        retryJob?.cancel()
        retryJob = null
        stopAirWait()
        streamPlayer?.stop()
        streamPlayer = null
        // Залишаємо останній кадр, поки смуги згасають. Нове прослуховування почне з тиші.
        state = PlayerState.Idle
        updateNowPlaying()
        session.isActive = false
        context.stopService(Intent(context, RadioService::class.java))
    }

    fun switchChannel(channel: StreamChannel) {
        if (settings.isGuest || channel == settings.channel) return
        settings.channel = channel
        if (isListening) restartPlayback()
        updateNowPlaying()
    }

    /** Звичайний потік або очікування ефіру — за налаштуваннями. */
    private fun restartPlayback() {
        retries = 0
        stopAirWait()
        if (waitsForAir) {
            retryJob?.cancel()
            retryJob = null
            dropStream()
            startAirWait()
        } else {
            connect()
        }
    }

    private fun connect(fromStart: Boolean = false) {
        retryJob?.cancel()
        retryJob = null
        streamPlayer?.stop()
        streamPlayer = null
        // Новий запит щоразу: сервер віддає свіжий запас і живий край ефіру.
        val query = listOf("s" to (System.currentTimeMillis() / 1000).toString()) +
            if (fromStart) listOf("from" to "start") else emptyList()
        val url = receiverUrl(settings.activeChannel.path(), settings.streamReceiver, query)
        if (url == null) {
            state = if (settings.useEmbeddedTailscale && settings.isConfigured) PlayerState.Connecting
                else PlayerState.Failed("Некоректна адреса ${settings.streamReceiver.title}")
            return
        }
        // Підключення на подію приносить запас від початку фрази: його не можна відкидати.
        val maxQueued = if (settings.activeChannel == StreamChannel.LIVE && !fromStart) 2.5 else 6.0
        lateinit var player: StreamPlayer
        player = StreamPlayer(url, maxQueued) { event -> if (streamPlayer === player) handle(event) }
        player.muted = atHome || transmitter.isTransmitting
        val smoother = LevelSmoother()
        player.onLevel = { level -> if (streamPlayer === player) smoother.add(level)?.let { levels = levels.drop(1) + it } }
        streamPlayer = player
        state = PlayerState.Connecting
        RadioService.streaming(true)
        updateNowPlaying()  // сповіщення знову стає плеєром
        player.start()
        if (waitsForAir) lastAir?.let(::airChanged)
    }

    /** Зупиняє потік і лишається в очікуванні ефіру. */
    private fun dropStream() {
        streamPlayer?.stop()
        streamPlayer = null
        state = PlayerState.Waiting
        levels = List(levels.size) { 0.0 }
        RadioService.streaming(false)
        updateNowPlaying()
    }

    // Очікування ефіру

    private fun stopAirWait() {
        airWaitJob?.cancel()
        airWaitJob = null
        airLingerJob?.cancel()
        airLingerJob = null
        lastAir = null
    }

    /** Довге опитування /air: потік відкривається лише на мовлення й закривається після тиші. */
    private fun startAirWait() {
        airWaitJob = scope.launch {
            var seen: AirState? = null
            var failures = 0
            while (isActive && isListening && waitsForAir) {
                val query = mutableListOf("api" to "1")
                seen?.let {
                    query += listOf("seq" to it.seq.toString(), "on_air" to if (it.onAir) "1" else "0",
                        "events" to it.events.toString(), "wait" to "25")
                }
                val result = receiverUrl("/air", settings.streamReceiver, query)?.let { fetchAir(it) }
                if (result is AirResult.Unsupported) {
                    airWaitUnsupported = true
                    connect()
                    return@launch
                }
                val next = (result as? AirResult.Ok)?.state
                if (next == null) {
                    failures = minOf(failures + 1, 5)
                    if (streamPlayer == null) state = PlayerState.Waiting
                    delay((1L shl (failures - 1)) * 1000)
                    continue
                }
                failures = 0
                val previous = seen
                seen = next
                lastAir = next
                if (previous != null && next.events != previous.events) launch { refreshNow() }
                val started = previous != null && next.seq != previous.seq
                if (next.onAir || started) {
                    airLingerJob?.cancel()
                    airLingerJob = null
                    if (streamPlayer == null) connect(fromStart = true)
                }
                airChanged(next)
            }
        }
    }

    /** Після тиші потік ще трохи тримаємо: відповідь у розмові приходить за секунди. */
    private fun airChanged(air: AirState) {
        if (air.onAir) {
            airLingerJob?.cancel()
            airLingerJob = null
            return
        }
        if (streamPlayer == null || airLingerJob != null) return
        airLingerJob = scope.launch {
            delay(AIR_LINGER_MS)
            airLingerJob = null
            if (isListening && waitsForAir && lastAir?.onAir != true) dropStream()
        }
    }

    private sealed interface AirResult {
        data class Ok(val state: AirState) : AirResult
        data object Unsupported : AirResult
        data object Failed : AirResult
    }

    private suspend fun fetchAir(url: String): AirResult = withContext(Dispatchers.IO) {
        try {
            val request = Request.Builder().url(url).cacheControl(CacheControl.FORCE_NETWORK).build()
            airHttp.newCall(request).execute().use { response ->
                when {
                    response.code == 404 -> AirResult.Unsupported
                    !response.isSuccessful -> AirResult.Failed
                    else -> AirState.parse(response.body?.string() ?: "")?.let { AirResult.Ok(it) } ?: AirResult.Failed
                }
            }
        } catch (e: Exception) {
            if (e is kotlinx.coroutines.CancellationException) throw e
            AirResult.Failed
        }
    }

    private fun handle(event: StreamPlayer.Event) {
        if (!isListening) return
        when (event) {
            StreamPlayer.Event.Playing -> { retries = 0; state = PlayerState.Playing }
            is StreamPlayer.Event.Failed -> {
                streamPlayer?.stop()
                streamPlayer = null
                if (waitsForAir && lastAir?.onAir != true) {
                    dropStream()  // ефір уже скінчився: просто чекаємо наступного
                } else {
                    scheduleRetry(event.message)
                }
            }
        }
    }

    private fun scheduleRetry(reason: String) {
        if (!isListening || retryJob != null) return
        lastError = reason
        retries = minOf(retries + 1, 6)
        val delaySeconds = 1 shl (retries - 1)  // 1, 2, 4 … 32 с
        state = PlayerState.Retrying(delaySeconds)
        retryJob = scope.launch {
            delay(delaySeconds * 1000L)
            retryJob = null
            if (isListening) connect()
        }
    }

    // Повтор фрази

    fun canReplay(clip: Clip): Boolean = !settings.isGuest && textState == SourceState.OK && feed.canReplay(clip)

    fun replay(clip: Clip) {
        if (!canReplay(clip)) return
        val url = receiverUrl("/clip/${clip.number}.mp3", settings.textReceiver) ?: return
        replayPlayer?.release()
        replayingId = clip.id
        replayPlayer = MediaPlayer().apply {
            setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            setOnPreparedListener { it.start() }
            setOnCompletionListener { if (replayingId == clip.id) replayingId = null }
            setOnErrorListener { _, _, _ -> if (replayingId == clip.id) replayingId = null; true }
            try { setDataSource(url); prepareAsync() } catch (e: Exception) { replayingId = null }
        }
        replayJob?.cancel()
        replayJob = scope.launch {
            delay(((clip.durationS + 2) * 1000).toLong())
            if (replayingId == clip.id) replayingId = null
        }
    }

    // Опитування джерел

    /** Окремі цикли: тайм-аут вимкненого вузла не затримує інший. */
    fun startPolling() {
        if (airJob?.isActive != true) airJob = pollLoop { pollAir() }
        if (textJob?.isActive != true) textJob = pollLoop { if (settings.hasSeparateTexts && !settings.isGuest) pollTexts() }
    }

    private fun pollLoop(step: suspend () -> Unit): Job = scope.launch {
        while (isActive) {
            step()
            // У фоні без звуку опитування не потрібне: служби немає, Android однаково заморозить процес.
            if (!isForeground && !isListening) return@launch
            // У фоні в очікуванні ефіру нові фрази підказує /air: опитування лише як запасне.
            delay(if (isForeground) 3000 else if (waitsForAir) 60_000 else 5000)
        }
    }

    suspend fun refreshNow() {
        val air = scope.async { pollAir() }
        val texts = scope.async { if (settings.hasSeparateTexts && !settings.isGuest) pollTexts() }
        air.await(); texts.await()
    }

    suspend fun fetchSelection(since: Long, until: Long, offset: Int): SelectionResponse {
        check(!settings.isGuest) { "Гостям доступний лише прямий ефір" }
        val url = receiverUrl("/selection", Receiver.PI, listOf(
            "since" to (since / 1000.0).toString(), "until" to (until / 1000.0).toString(),
            "offset" to offset.toString(), "api" to "1"))
            ?: error(if (settings.useEmbeddedTailscale) tailnet.status else "Адреса радіовузла недоступна")
        return withContext(Dispatchers.IO) { loadSelection(url) }
    }

    private fun loadSelection(url: String): SelectionResponse {
        val request = Request.Builder().url(url).cacheControl(CacheControl.FORCE_NETWORK).build()
        return http.newBuilder().callTimeout(30, java.util.concurrent.TimeUnit.SECONDS).build().newCall(request).execute().use { response ->
            check(response.code == 200) {
                when (response.code) {
                    404 -> "Оновіть Radio 345 на Pi: вибірка ще недоступна"
                    403 -> "Перевірте доступ Tailscale"
                    422 -> runCatching { org.json.JSONObject(response.body?.string() ?: "").getString("error") }.getOrNull() ?: "Pi відхилив запит"
                    else -> "Не вдалося завантажити вибірку (${response.code})"
                }
            }
            SelectionResponse.parse(response.body?.string() ?: error("Порожня відповідь Pi"))
        }
    }

    private suspend fun fetchEvents(source: Receiver, after: Long): Pair<SourceState, EventsResponse?> {
        val url = receiverUrl("/events", source, listOf("after" to after.toString(), "api" to "1"))
            ?: return SourceState.UNKNOWN to null
        return withContext(Dispatchers.IO) {
            try {
                val request = Request.Builder().url(url).cacheControl(CacheControl.FORCE_NETWORK).build()
                http.newCall(request).execute().use { response ->
                    val state = SourceState.from(response.code)
                    if (state != SourceState.OK) return@withContext state to null
                    val decoded = EventsResponse.parse(response.body?.string() ?: "")
                        ?: return@withContext SourceState.OFFLINE to null
                    SourceState.OK to decoded
                }
            } catch (e: Exception) {
                SourceState.OFFLINE to null
            }
        }
    }

    private suspend fun pollAir() {
        val generation = routeGeneration
        val source = settings.receiver
        val shared = !settings.hasSeparateTexts
        val (state, response) = fetchEvents(source, if (shared) feed.cursor.toLong() else Int.MAX_VALUE.toLong())
        // Поки чекали відповіді, користувач міг перемкнути вузол.
        if (generation != routeGeneration || source != settings.receiver || shared == settings.hasSeparateTexts) return
        airState = state
        if (shared) textState = state
        if (response == null) {
            transmitter.serverEnabled = false
            if (!isListening && (state == SourceState.FORBIDDEN || state == SourceState.OUTDATED)) {
                this.state = PlayerState.Failed(state.text(source.title))
            }
            return
        }
        if (settings.isGuest != response.listenerOnly) {
            val previousChannel = settings.activeChannel
            settings.isGuest = response.listenerOnly
            refreshHomeBeacon()
            resetFeed()
            if (settings.isGuest) stopRestrictedPlayback()
            if (previousChannel != settings.activeChannel) settingsChanged()
            streamPlayer?.muted = atHome || transmitter.isTransmitting
            updateNowPlaying()
        }
        checkUpdate()
        if (settings.isGuest) {
            acceptRadioMessages(response.radioMessages)
            transmitter.serverEnabled = response.transmit ?: false
            reconnectNow()
            return
        }
        acceptHomeBeaconID(response.homeBeaconID)
        updateNetworkHome(response.atHome)
        acceptRadioMessages(response.radioMessages)
        transmitter.serverEnabled = response.transmit ?: false
        if (settings.streamReceiver == source) reconnectNow()
        if (shared) accept(response, source)
    }

    private suspend fun pollTexts() {
        val generation = routeGeneration
        val source = settings.textReceiver
        val (state, response) = fetchEvents(source, feed.cursor.toLong())
        if (generation != routeGeneration || settings.isGuest || !settings.hasSeparateTexts || source != settings.textReceiver) return
        textState = state
        if (response == null) return
        if (settings.streamReceiver == source) reconnectNow()
        accept(response, source)
    }

    private suspend fun accept(response: EventsResponse, source: Receiver) {
        val target = feed
        var outcome = target.merge(response)
        if (outcome == ClipFeed.Outcome.Restart) {
            val (state, again) = fetchEvents(source, 0)
            if (source != settings.textReceiver || state != SourceState.OK || again == null || target !== feed) return
            outcome = target.merge(again)
        }
        save()
        if (outcome is ClipFeed.Outcome.Added && notifyInBackground && !isForeground) {
            outcome.clips.forEach(::postClipNotification)
        }
    }

    private var savedIds: List<String> = clips.map { it.id }

    private fun save() {
        clips = feed.clips
        val ids = clips.map { it.id }
        if (ids == savedIds) return
        savedIds = ids
        cache.save(clips, settings.textReceiver.raw)
        updateNowPlaying()
    }

    /** Вузол відповідає: не чекати до 32 с паузи. */
    private fun reconnectNow() {
        if (!isListening || state !is PlayerState.Retrying) return
        retries = 0
        if (waitsForAir) restartPlayback() else connect()
    }

    /** Наскільки зараз «світиться» інтерфейс: рівень звуку, що реально грає. */
    val glow: Double
        get() {
            if (!isListening || atHome || state != PlayerState.Playing) return 0.0
            return levels.takeLast(4).average()
        }

    // Передача

    fun beginTransmit(pressFeedback: () -> Unit) {
        if (!transmitter.serverEnabled) return
        streamPlayer?.muted = true  // не чути себе й не заважати
        transmitter.begin(receiverUrl("/transmit", settings.receiver), pressFeedback)
        if (!transmitter.isTransmitting) streamPlayer?.muted = atHome
    }

    fun endTransmit() {
        transmitter.end()
    }

    fun setEmbeddedTailscale(enabled: Boolean) {
        if (activatingAndroid || enabled == settings.useEmbeddedTailscale) return
        settings.setEmbeddedTailscale(enabled)
        if (androidSlot != 0) settings.isGuest = enabled
        refreshHomeBeacon()
        configureTailnet()
        tailnetRouteChanged()
    }

    private fun configureTailnet() {
        val receiver = if (settings.useEmbeddedTailscale) settings.receiverUrl(Receiver.PI) else null
        tailnet.configure(receiver, androidSlot, changed = ::tailnetRouteChanged)
    }

    internal fun activateAndroid(token: String) {
        if (activatingAndroid || BuildConfig.ANDROID_ENROLLMENT_HOST.isEmpty() || !enrollmentToken.matches(token)) return
        val receiver = settings.receiverUrl(Receiver.PI) ?: return
        activatingAndroid = true
        activationStatus = "Підключаємо телефон до Radio 345…"
        scope.launch {
            val activation = try {
                withContext(Dispatchers.IO) { AndroidActivation.claim(token) }
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                activatingAndroid = false
                activationStatus = if (error is ExpiredActivation)
                    "Посилання вже використано або воно прострочене. Надішліть /start у Telegram."
                else "Сервер підключення недоступний. Спробуйте ще раз або надішліть /start у Telegram."
                return@launch
            }
            val slot = if (androidSlot == 1) 2 else 1
            tailnet.configure(receiver, slot, activation, activated = { bound ->
                if (bound) {
                    androidSlot = slot
                    prefs.edit().putInt("radio345.androidListenerSlot", slot).apply()
                    settings.setEmbeddedTailscale(true)
                    settings.isGuest = true
                    refreshHomeBeacon()
                    activationStatus = "Телефон підключено. Доступний прямий ефір."
                } else {
                    activationStatus = "Не вдалося підключити телефон. Надішліть /start у Telegram для нового посилання."
                }
                activatingAndroid = false
                configureTailnet()
                tailnetRouteChanged()
                if (bound && isForeground && !isListening) start()
            }, changed = ::tailnetRouteChanged)
            tailnetRouteChanged()
        }
    }

    internal fun dismissActivationStatus() {
        if (!activatingAndroid) activationStatus = null
    }

    private fun tailnetRouteChanged() {
        routeGeneration++
        stopRestrictedPlayback()
        receiverChanged()
    }

    private fun stopRestrictedPlayback() {
        if (transmitter.isTransmitting) endTransmit()
        replayJob?.cancel()
        replayPlayer?.release()
        replayPlayer = null
        replayingId = null
    }

    /** Pi відповів — заодно дізнаємося, чи є новіший APK (не частіше ніж раз на пів години). */
    fun checkUpdate(force: Boolean = false) = update.check(receiverUrl("/app/android", Receiver.PI), force)

    fun installUpdate() = update.install(receiverUrl("/app/android.apk", Receiver.PI))

    private fun receiverUrl(path: String, source: Receiver, query: List<Pair<String, String>> = emptyList()): String? =
        if (settings.useEmbeddedTailscale) tailnet.gateway?.let { buildUrl(it, path, query) }
        else settings.url(path, source, query)

    /** Інший вузол ефіру або текстів: свій стан, курсор і кеш; нічого зі старого не змішується. */
    fun receiverChanged() {
        airJob?.cancel(); textJob?.cancel()
        airJob = null; textJob = null
        resetFeed()
        airState = SourceState.UNKNOWN
        textState = SourceState.UNKNOWN
        networkHome = false
        awayPolls = 0
        autoHomeChanged()
        transmitter.serverEnabled = false
        settingsChanged()
        startPolling()
    }

    /** Лише тексти: звук «Наживо» з вузла ефіру не переривається. */
    fun textSourceChanged() {
        airJob?.cancel(); textJob?.cancel()
        airJob = null; textJob = null
        resetFeed()
        textState = SourceState.UNKNOWN
        if (settings.channel == StreamChannel.SELECTED) settingsChanged()
        startPolling()
    }

    private fun resetFeed() {
        feed = if (settings.isGuest) ClipFeed() else ClipFeed(cache.load(settings.textReceiver.raw))
        clips = feed.clips
        savedIds = clips.map { it.id }
    }

    /** Адресу вузла змінено: перезапускається лише те, що з нього працює. */
    fun hostChanged(source: Receiver) {
        if (settings.receiver == source) receiverChanged()
        else if (settings.textReceiver == source) textSourceChanged()
    }

    /** Перезапуск потоку після зміни налаштувань (фільтр сигналів). */
    fun settingsChanged() {
        if (isListening) restartPlayback()
    }

    fun setWaitForAir(enabled: Boolean) {
        settings.waitForAir = enabled
        airWaitUnsupported = false
        if (isListening) restartPlayback()
    }

    // Екран блокування й сповіщення

    private val artwork by lazy { BitmapFactory.decodeResource(context.resources, R.mipmap.ic_launcher) }

    val nowPlayingTitle: String get() = if (settings.isGuest) "Ефір" else clips.firstOrNull()?.text ?: "Ефір"
    val nowPlayingSubtitle: String
        get() = "Рація 345 · ${settings.activeChannel.title}${if (atHome) " · вдома, без звуку" else ""}"

    private fun updateNowPlaying() {
        val playing = isListening
        session.setPlaybackState(PlaybackStateCompat.Builder()
            .setActions(PlaybackStateCompat.ACTION_PLAY or PlaybackStateCompat.ACTION_PAUSE or
                PlaybackStateCompat.ACTION_STOP or PlaybackStateCompat.ACTION_PLAY_PAUSE)
            .setState(if (playing) PlaybackStateCompat.STATE_PLAYING else PlaybackStateCompat.STATE_STOPPED,
                PlaybackStateCompat.PLAYBACK_POSITION_UNKNOWN, 1f)
            .build())
        session.setMetadata(MediaMetadataCompat.Builder()
            .putString(MediaMetadataCompat.METADATA_KEY_TITLE, nowPlayingTitle)
            .putString(MediaMetadataCompat.METADATA_KEY_ARTIST, nowPlayingSubtitle)
            .putBitmap(MediaMetadataCompat.METADATA_KEY_ART, artwork)
            .build())
        if (playing) RadioService.refresh(context, this)
    }

    private fun createChannels() {
        val manager = context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL_LISTEN, "Прослуховування",
            NotificationManager.IMPORTANCE_LOW).apply { setShowBadge(false) })
        manager.createNotificationChannel(NotificationChannel(CHANNEL_CLIPS, "Фрази з ефіру",
            NotificationManager.IMPORTANCE_DEFAULT).apply { setSound(null, null) })
        manager.createNotificationChannel(NotificationChannel(CHANNEL_RADIO_MESSAGES, "Повідомлення на рації",
            NotificationManager.IMPORTANCE_DEFAULT).apply {
            setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION),
                AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION).build())
        })
    }

    fun canNotify(): Boolean = Build.VERSION.SDK_INT < 33 ||
        ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    private fun acceptRadioMessages(messages: List<String>) {
        for (id in messages) {
            if (!seenRadioMessages.add(id)) continue
            if (seenRadioMessages.size > 32) seenRadioMessages.remove(seenRadioMessages.first())
            prefs.edit().putString("radio345.seenRadioMessages", seenRadioMessages.joinToString(",")).apply()
            if (!notifyRadioMessages || !canNotify()) continue
            val open = PendingIntent.getActivity(context, 0, Intent(context, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
            val notification = NotificationCompat.Builder(context, CHANNEL_RADIO_MESSAGES)
                .setSmallIcon(R.drawable.ic_radio)
                .setContentTitle("Повідомлення на рації")
                .setContentText("На рацію надійшло нове повідомлення.")
                .setContentIntent(open)
                .setAutoCancel(true)
                .setSilent(atHome)
                .build()
            context.getSystemService(NotificationManager::class.java).notify("radio-message-$id", 0, notification)
        }
    }

    private fun postClipNotification(clip: Clip) {
        if (!canNotify()) return
        val open = PendingIntent.getActivity(context, 0, Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE)
        val notification = NotificationCompat.Builder(context, CHANNEL_CLIPS)
            .setSmallIcon(R.drawable.ic_radio)
            .setContentTitle(clip.header.replace("\n", " · "))
            .setContentText(clip.text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(clip.text))
            .setGroup("radio345.clips")
            .setWhen(clip.atMillis)
            .setShowWhen(true)
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        context.getSystemService(NotificationManager::class.java).notify(clip.id.hashCode(), notification)
    }

    companion object {
        /** Скільки тримати потік після кінця мовлення (відповідь у розмові). Припущення. */
        private const val AIR_LINGER_MS = 8_000L
        const val CHANNEL_LISTEN = "listen"
        const val CHANNEL_CLIPS = "clips"
        private const val CHANNEL_RADIO_MESSAGES = "radio_messages"
    }
}
