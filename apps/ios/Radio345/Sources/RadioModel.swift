import AVFoundation
import MediaPlayer
import UIKit
import UserNotifications

enum PlayerState: Equatable {
    case idle, waiting, connecting, playing, buffering
    case retrying(seconds: Int)
    case failed(String)

    var text: String {
        switch self {
        case .idle: "Не слухаю"
        case .waiting: "Чекаю ефір"
        case .connecting: "Підключаюсь…"
        case .playing: "Слухаю ефір"
        case .buffering: "Буферизація…"
        case .retrying(let s): "Зв'язок втрачено, повтор через \(s) с"
        case .failed(let message): message
        }
    }
}

/// Два незалежні джерела: ефір із передачею та тексти. Кожне має своє опитування, стан і повтори —
/// збій одного не зупиняє інше. Плюс екран блокування.
/// Застосунок живе у фоні, поки грає потік (UIBackgroundModes: audio) — тому
/// опитування списку й локальні сповіщення працюють без push.
@MainActor
@Observable
final class RadioModel {
    let settings = ConnectionSettings()
    let tailnet = EmbeddedTailscale()
    let transmitter = Transmitter()

    private(set) var isListening = false
    private(set) var state: PlayerState = .idle
    private var feed = ClipFeed()
    var clips: [Clip] { settings.isGuest ? [] : feed.clips }
    private(set) var airState: SourceState = .unknown
    private(set) var textState: SourceState = .unknown
    private(set) var replayingId: String?
    private(set) var lastError = ""
    /// Останні рівні звуку для анімації (старі → нові).
    private(set) var levels: [Double] = Array(repeating: 0, count: 36)
    /// Зараз реально звучить передача (а не тиша між фразами).
    var isSoundActive: Bool { (levels.suffix(5).max() ?? 0) > 0.12 }
    /// «Вдома»: звук вимкнено, щоб мікрофон приймача не чув телефон (петля).
    /// Автоматично — за маячком Pi і/або за мережею приймача; кнопка діє вручну до наступної зміни.
    private var manualHome = UserDefaults.standard.bool(forKey: "radio345.manualHome")
    private var beaconPresent = false
    private var networkHome = false
    @ObservationIgnored private var awayPolls = 0
    private var homeOverride: Bool?
    @ObservationIgnored private var lastAutoHome = false
    private(set) var homeBeaconRSSI: Int?
    private(set) var homeBeaconStatus = HomeBeaconStatus.off
    @ObservationIgnored private lazy var homeBeacon = HomeBeacon(onPresence: { [weak self] present in
        guard let self else { return }
        self.beaconPresent = present
        self.autoHomeChanged()
    }, onSignal: { [weak self] signal in
        self?.homeBeaconRSSI = signal
    }, onStatus: { [weak self] status in
        self?.homeBeaconStatus = status
    })

    private var beaconActive: Bool { !settings.isGuest && settings.homeByBeacon && !settings.homeBeaconID.isEmpty }
    private var networkActive: Bool { !settings.isGuest && settings.homeByNetwork }
    var usesAutoHome: Bool { beaconActive || networkActive }
    private var autoHome: Bool { (beaconActive && beaconPresent) || (networkActive && networkHome) }

    var atHome: Bool {
        get { usesAutoHome ? (homeOverride ?? autoHome) : manualHome }
        set {
            if usesAutoHome {
                homeOverride = newValue == autoHome ? nil : newValue
            } else {
                manualHome = newValue
                UserDefaults.standard.set(newValue, forKey: "radio345.manualHome")
            }
            refreshHomeSound()
        }
    }

    /// Чому зараз «Вдома»: для рядка стану.
    var homeReason: String? {
        guard atHome else { return nil }
        if !usesAutoHome || homeOverride != nil { return "вручну" }
        return beaconActive && beaconPresent ? "маячок" : "мережа"
    }

    /// Нова зміна автоматики скасовує ручне перемикання.
    private func autoHomeChanged() {
        let now = autoHome
        if now != lastAutoHome {
            lastAutoHome = now
            homeOverride = nil
        }
        refreshHomeSound()
    }

    private func refreshHomeSound() {
        streamPlayer?.muted = atHome || transmitter.isTransmitting
        updateNowPlaying()
    }

    func setHomeByBeacon(_ enabled: Bool) {
        settings.homeByBeacon = enabled
        refreshHomeBeacon(requestPermission: enabled)
        autoHomeChanged()
    }

    func setHomeByNetwork(_ enabled: Bool) {
        settings.homeByNetwork = enabled
        autoHomeChanged()
    }

    private func updateNetworkHome(_ home: Bool?) {
        guard let home else { return }
        if home {
            awayPolls = 0
            networkHome = true
        } else {
            // Дві відповіді поспіль: коротке перемикання Tailscale на ретранслятор не знімає режим.
            awayPolls += 1
            if awayPolls >= 2 { networkHome = false }
        }
        autoHomeChanged()
    }

    private func acceptHomeBeaconID(_ value: String?) {
        guard let value, let uuid = UUID(uuidString: value),
              uuid.uuidString != settings.homeBeaconID else { return }
        settings.homeBeaconID = uuid.uuidString
        settings.homeBeaconThreshold = nil
        beaconPresent = false
        refreshHomeBeacon()
        autoHomeChanged()
    }

    private func refreshHomeBeacon(requestPermission: Bool = false) {
        let uuid = beaconActive ? UUID(uuidString: settings.homeBeaconID) : nil
        homeBeacon.configure(uuid, threshold: settings.homeBeaconThreshold,
                             foreground: UIApplication.shared.applicationState != .background,
                             listening: isListening, requestPermission: requestPermission)
    }

    func setHomeBeaconCalibration(_ enabled: Bool) {
        homeBeaconRSSI = nil
        homeBeacon.setCalibration(enabled)
        if enabled { refreshHomeBeacon(requestPermission: settings.homeByBeacon) }
    }

    func setHomeBeaconThreshold(_ threshold: Int?) {
        settings.homeBeaconThreshold = threshold
        refreshHomeBeacon()
    }


    var notifyInBackground = UserDefaults.standard.bool(forKey: "radio345.notify") {
        didSet {
            UserDefaults.standard.set(notifyInBackground, forKey: "radio345.notify")
            if notifyInBackground { requestNotificationPermission() }
        }
    }
    var notifyRadioMessages = UserDefaults.standard.bool(forKey: "radio345.notifyRadioMessages") {
        didSet {
            UserDefaults.standard.set(notifyRadioMessages, forKey: "radio345.notifyRadioMessages")
            if notifyRadioMessages {
                requestNotificationPermission()
            }
        }
    }
    private var seenRadioMessages = UserDefaults.standard.stringArray(forKey: "radio345.seenRadioMessages") ?? []

    private var streamPlayer: StreamPlayer?
    private let replayPlayer = AVPlayer()
    private let cache = ClipCache(folder: URL.applicationSupportDirectory.appendingPathComponent("Radio345"))
    private var retries = 0
    private var airTask: Task<Void, Never>?
    private var textTask: Task<Void, Never>?
    private var retryTask: Task<Void, Never>?
    private var airWaitTask: Task<Void, Never>?
    private var airLingerTask: Task<Void, Never>?
    private var lastAir: LiveAirState?
    private var airWaitUnsupported = false

    private var waitsForAir: Bool {
        settings.waitForAir && settings.activeChannel == .live && !airWaitUnsupported
            && UIApplication.shared.applicationState != .background
    }

    init() {
        feed = ClipFeed(cached: cache.load(settings.textReceiver.rawValue))
        transmitter.onEnd = { [weak self] in
            guard let self else { return }
            self.levels = Array(repeating: 0, count: self.levels.count)
            self.streamPlayer?.muted = self.atHome
        }
        let center = NotificationCenter.default
        center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
            let type = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt).flatMap(AVAudioSession.InterruptionType.init)
            Task { @MainActor in if type == .ended { self?.resumeAfterInterruption() } }
        }
        center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.resumeAfterInterruption() }
        }
        center.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                self.refreshHomeBeacon()
                self.startPolling()
                if self.isListening, self.waitsForAir, self.airWaitTask == nil {
                    self.startAirWait(keepStream: true)
                }
            }
        }
        center.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                self.refreshHomeBeacon()
                if self.transmitter.isTransmitting { self.endTransmit() }
                guard self.airWaitTask != nil else { return }
                self.stopAirWait()
                // Аудіо у фоні підтримує безперервний потік.
                if self.isListening, self.streamPlayer == nil { self.connect() }
            }
        }
        refreshHomeBeacon()
        setupRemoteCommands()
        if settings.useEmbeddedTailscale { configureTailnet() }
        startPolling()
    }

    // MARK: Прослуховування

    func toggle() { isListening ? stop() : start() }

    func start() {
        guard settings.isConfigured else {
            state = .failed("Вкажіть адресу \(settings.receiver.title) у налаштуваннях")
            return
        }
        do {
            try AudioSessionSetup.activate()
        } catch {
            state = .failed("Аудіосесія недоступна: \(error.localizedDescription)")
            return
        }
        isListening = true
        refreshHomeBeacon()
        restartPlayback()
        startPolling()
        updateNowPlaying()
    }

    func stop() {
        isListening = false
        refreshHomeBeacon()
        stopAirWait()
        retryTask?.cancel()
        retryTask = nil
        streamPlayer?.stop()
        streamPlayer = nil
        levels = Array(repeating: 0, count: levels.count)
        state = .idle
        updateNowPlaying()
    }

    func switchChannel(_ channel: StreamChannel) {
        guard !settings.isGuest, channel != settings.channel else { return }
        settings.channel = channel
        if isListening { restartPlayback() }
        updateNowPlaying()
    }

    func setWaitForAir(_ enabled: Bool) {
        settings.waitForAir = enabled
        airWaitUnsupported = false
        if isListening, settings.activeChannel == .live { restartPlayback() }
    }

    private func restartPlayback() {
        retries = 0
        stopAirWait()
        if waitsForAir {
            startAirWait()
        } else {
            connect()
        }
    }

    private func connect(fromStart: Bool = false) {
        retryTask?.cancel()
        retryTask = nil
        streamPlayer?.stop()
        streamPlayer = nil
        // Новий запит щоразу: сервер віддає свіжий запас і живий край ефіру.
        var query = [URLQueryItem(name: "s", value: String(Int(Date().timeIntervalSince1970)))]
        if fromStart { query.append(URLQueryItem(name: "from", value: "start")) }
        guard let url = receiverURL(settings.activeChannel.path(), from: settings.streamReceiver, query: query) else {
            if settings.useEmbeddedTailscale && settings.isConfigured {
                state = .connecting
            } else {
                state = .failed("Некоректна адреса \(settings.streamReceiver.title)")
            }
            return
        }
        let maxQueuedSeconds = settings.activeChannel == .live && !fromStart ? 2.5 : 6.0
        let player = StreamPlayer(url: url, maxQueuedSeconds: maxQueuedSeconds) { [weak self] event in
            MainActor.assumeIsolated { self?.handle(event) }
        }
        player.muted = atHome || transmitter.isTransmitting
        var smoother = LevelSmoother()
        player.onLevel = { [weak self] level in
            guard let self else { return }
            guard let column = smoother.add(level) else { return }
            self.levels.removeFirst()
            self.levels.append(column)
        }
        streamPlayer = player
        state = .connecting
        updateNowPlaying()
        player.start()
    }

    private func handle(_ event: StreamPlayer.Event) {
        guard isListening else { return }
        switch event {
        case .playing:
            retries = 0
            state = .playing
        case .failed(let message):
            streamPlayer?.stop()
            streamPlayer = nil
            if airWaitTask != nil, lastAir?.onAir != true {
                enterAirWaiting()
            } else {
                scheduleRetry(reason: message)
            }
        }
    }

    private func scheduleRetry(reason: String = "") {
        guard isListening, retryTask == nil else { return }
        lastError = reason
        retries = min(retries + 1, 6)
        let delay = 1 << (retries - 1)  // 1, 2, 4 … 32 с
        state = .retrying(seconds: delay)
        retryTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(delay))
            guard !Task.isCancelled, let self, self.isListening else { return }
            self.retryTask = nil
            self.connect(fromStart: self.airWaitTask != nil)
        }
    }

    private func resumeAfterInterruption() {
        guard isListening else { return }
        try? AVAudioSession.sharedInstance().setActive(true)
        restartPlayback()
    }

    // MARK: Очікування ефіру

    private func enterAirWaiting() {
        retryTask?.cancel()
        retryTask = nil
        streamPlayer?.stop()
        streamPlayer = nil
        levels = Array(repeating: 0, count: levels.count)
        state = .waiting
        updateNowPlaying()
    }

    private func stopAirWait() {
        airWaitTask?.cancel()
        airWaitTask = nil
        airLingerTask?.cancel()
        airLingerTask = nil
        lastAir = nil
    }

    private func startAirWait(keepStream: Bool = false) {
        if !keepStream || streamPlayer == nil { enterAirWaiting() }
        airWaitTask = Task { [weak self] in
            var failures = 0
            while let self, !Task.isCancelled, self.isListening, self.waitsForAir {
                let (status, next) = await self.fetchLiveAir(after: self.lastAir)
                guard !Task.isCancelled, self.waitsForAir else { return }
                if status == 404 {
                    self.airWaitUnsupported = true
                    self.stopAirWait()
                    if self.streamPlayer == nil { self.connect() }
                    return
                }
                guard let next else {
                    if status == 403, self.streamPlayer == nil {
                        self.state = .failed(SourceState.forbidden.text(self.settings.streamReceiver.title))
                        self.updateNowPlaying()
                    }
                    failures = min(failures + 1, 5)
                    try? await Task.sleep(for: .seconds(1 << (failures - 1)))
                    continue
                }
                failures = 0
                let began = self.lastAir.map { next.seq != $0.seq } ?? false
                self.lastAir = next
                if case .failed = self.state { self.enterAirWaiting() }
                self.applyLiveAir(next, began: began)
            }
        }
    }

    private func fetchLiveAir(after seen: LiveAirState?) async -> (Int?, LiveAirState?) {
        var query = [URLQueryItem(name: "api", value: "1")]
        if let seen {
            query += [URLQueryItem(name: "seq", value: String(seen.seq)),
                      URLQueryItem(name: "on_air", value: seen.onAir ? "1" : "0"),
                      URLQueryItem(name: "events", value: String(seen.events)),
                      URLQueryItem(name: "wait", value: "25")]
        }
        guard let url = receiverURL("/air", from: settings.streamReceiver, query: query) else { return (nil, nil) }
        var request = URLRequest(url: url, timeoutInterval: 40)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        guard let (data, response) = try? await URLSession.shared.data(for: request),
              let status = (response as? HTTPURLResponse)?.statusCode else { return (nil, nil) }
        guard status == 200 else { return (status, nil) }
        return (status, try? JSONDecoder().decode(LiveAirState.self, from: data))
    }

    private func applyLiveAir(_ air: LiveAirState, began: Bool) {
        if air.onAir || began {
            airLingerTask?.cancel()
            airLingerTask = nil
            if streamPlayer == nil, began || retryTask == nil { connect(fromStart: true) }
        }
        guard !air.onAir, airLingerTask == nil, streamPlayer != nil || retryTask != nil else { return }
        airLingerTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(8))
            guard !Task.isCancelled, let self else { return }
            self.airLingerTask = nil
            if self.waitsForAir, self.lastAir?.onAir == false { self.enterAirWaiting() }
        }
    }

    // MARK: Повтор фрази

    func replay(_ clip: Clip) {
        guard canReplay(clip), let url = receiverURL("/clip/\(clip.number).mp3", from: settings.textReceiver) else { return }
        if !isListening {
            try? AudioSessionSetup.activate()
        }
        replayingId = clip.id
        replayPlayer.replaceCurrentItem(with: AVPlayerItem(url: url))
        replayPlayer.play()
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(clip.duration_s + 2))
            if self?.replayingId == clip.id { self?.replayingId = nil }
        }
    }

    // MARK: Опитування джерел

    func canReplay(_ clip: Clip) -> Bool { !settings.isGuest && textState == .ok && feed.canReplay(clip) }

    /// Окремі цикли: тайм-аут вимкненого вузла не затримує інший.
    func startPolling() {
        if airTask == nil {
            airTask = pollLoop { await $0.pollAir() } finished: { $0.airTask = nil }
        }
        if textTask == nil {
            textTask = pollLoop { if $0.settings.hasSeparateTexts && !$0.settings.isGuest { await $0.pollTexts() } } finished: { $0.textTask = nil }
        }
    }

    private func pollLoop(_ step: @escaping @MainActor (RadioModel) async -> Void,
                          finished: @escaping @MainActor (RadioModel) -> Void) -> Task<Void, Never> {
        Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await step(self)
                guard !Task.isCancelled else { return }
                let active = UIApplication.shared.applicationState == .active
                // У фоні без звуку iOS однаково призупинить застосунок.
                if !active && !self.isListening { finished(self); return }
                try? await Task.sleep(for: .seconds(active ? 3 : 5))
            }
        }
    }

    func refreshNow() async {
        let checkTexts = settings.hasSeparateTexts && !settings.isGuest
        async let air: Void = pollAir()
        async let texts: Void = checkTexts ? pollTexts() : ()
        _ = await (air, texts)
    }

    func fetchSelection(since: Date, until: Date, offset: Int) async throws -> SelectionResponse {
        guard !settings.isGuest else { throw URLError(.noPermissionsToReadFile) }
        let query = [URLQueryItem(name: "since", value: String(since.timeIntervalSince1970)),
                     URLQueryItem(name: "until", value: String(until.timeIntervalSince1970)),
                     URLQueryItem(name: "offset", value: String(offset)), URLQueryItem(name: "api", value: "1")]
        guard let url = receiverURL("/selection", from: .pi, query: query) else {
            let message = settings.useEmbeddedTailscale ? tailnet.status : "Адреса радіовузла недоступна"
            throw NSError(domain: "selection", code: 0, userInfo: [NSLocalizedDescriptionKey: message])
        }
        var request = URLRequest(url: url, timeoutInterval: 30)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        let (data, response) = try await URLSession.shared.data(for: request)
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else {
            let reason = code == 422 ? (try? JSONDecoder().decode([String: String].self, from: data))?["error"] : nil
            let message = reason ?? (code == 404 ? "Оновіть Radio 345 на Pi: вибірка ще недоступна" :
                (code == 403 ? "Перевірте доступ Tailscale" : "Не вдалося завантажити вибірку (\(code))"))
            throw NSError(domain: "selection", code: code, userInfo: [NSLocalizedDescriptionKey: message])
        }
        return try JSONDecoder().decode(SelectionResponse.self, from: data)
    }

    private func fetchEvents(_ source: Receiver, after: Int) async -> (SourceState, EventsResponse?) {
        guard let url = receiverURL("/events", from: source, query: [URLQueryItem(name: "after", value: String(after)),
                                                                      URLQueryItem(name: "api", value: "1")]) else {
            return (.unknown, nil)
        }
        var request = URLRequest(url: url, timeoutInterval: 6)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        guard let (data, response) = try? await URLSession.shared.data(for: request) else { return (.offline, nil) }
        let state = SourceState(status: (response as? HTTPURLResponse)?.statusCode)
        guard state == .ok else { return (state, nil) }
        guard let decoded = try? JSONDecoder().decode(EventsResponse.self, from: data) else { return (.offline, nil) }
        return (.ok, decoded)
    }

    private func pollAir() async {
        let generation = routeGeneration
        let source = settings.receiver
        let shared = !settings.hasSeparateTexts
        let (state, response) = await fetchEvents(source, after: shared ? feed.cursor : Int.max)
        // Поки чекали відповіді, користувач міг перемкнути вузол.
        guard !Task.isCancelled, generation == routeGeneration, source == settings.receiver, shared == !settings.hasSeparateTexts else { return }
        airState = state
        if shared { textState = state }
        guard let response else {
            transmitter.serverEnabled = false
            if !isListening, state == .forbidden || state == .outdated { self.state = .failed(state.text(source.title)) }
            return
        }
        if settings.isGuest {
            acceptRadioMessages(response.radio_messages ?? [])
            reconnectNow()
            transmitter.serverEnabled = response.transmit ?? false
            return
        }
        acceptHomeBeaconID(response.home_beacon_id)
        updateNetworkHome(response.at_home)
        acceptRadioMessages(response.radio_messages ?? [])
        transmitter.serverEnabled = response.transmit ?? false
        if settings.streamReceiver == source { reconnectNow() }
        if shared { await accept(response, from: source) }
    }

    private func pollTexts() async {
        let generation = routeGeneration
        let source = settings.textReceiver
        let (state, response) = await fetchEvents(source, after: feed.cursor)
        guard !Task.isCancelled, generation == routeGeneration, settings.hasSeparateTexts, source == settings.textReceiver else { return }
        textState = state
        guard let response else { return }
        if settings.streamReceiver == source { reconnectNow() }
        await accept(response, from: source)
    }

    private func accept(_ response: EventsResponse, from source: Receiver) async {
        var outcome = feed.merge(response)
        if outcome == .restart {
            let (state, again) = await fetchEvents(source, after: 0)
            guard !Task.isCancelled, source == settings.textReceiver, state == .ok, let again else { return }
            outcome = feed.merge(again)
        }
        guard case .added(let fresh) = outcome else { save(); return }
        save()
        updateNowPlaying()
        if notifyInBackground, UIApplication.shared.applicationState != .active {
            fresh.forEach(postLocalNotification)
        }
    }

    private var savedIds: [String] = []
    private func save() {
        let ids = clips.map(\.id)
        guard ids != savedIds else { return }
        savedIds = ids
        cache.save(clips, settings.textReceiver.rawValue)
        updateNowPlaying()
    }

    /// Вузол відповідає: не чекати до 32 с паузи. На кожній успішній відповіді, а не лише на першій після збою:
    /// перша могла прийти, коли невдала спроба ще тривала (стан .connecting).
    private func reconnectNow() {
        guard isListening, airWaitTask == nil, case .retrying = state else { return }
        retries = 0
        connect()
    }

    /// Наскільки зараз «світиться» інтерфейс: рівень звуку, що реально грає.
    var glow: Double {
        guard isListening, !atHome, state == .playing else { return 0 }
        let recent = levels.suffix(4)
        let glow = recent.reduce(0, +) / Double(max(recent.count, 1))
        return glow.isFinite ? glow : 0
    }

    // MARK: Передача

    func beginTransmit() async {
        guard !Task.isCancelled, transmitter.serverEnabled else { return }
        streamPlayer?.muted = true  // не чути себе й не заважати
        await transmitter.begin(url: receiverURL("/transmit", from: settings.receiver))
        if !transmitter.isTransmitting { streamPlayer?.muted = atHome }
    }

    func endTransmit(playRelease: Bool = false) {
        transmitter.end(playRelease: playRelease)
    }

    func setGuestHost(_ input: String) -> Bool {
        guard let host = ConnectionSettings.normalizeGuestHost(input) else { return false }
        if host != settings.guestHost {
            settings.guestHost = host
            refreshHomeBeacon()
            autoHomeChanged()
            configureTailnet()
            tailnetRouteChanged()
            updateNowPlaying()
        }
        return true
    }

    func setEmbeddedTailscale(_ enabled: Bool) {
        guard enabled != settings.useEmbeddedTailscale else { return }
        settings.setEmbeddedTailscale(enabled)
        configureTailnet()
        tailnetRouteChanged()
    }

    private func configureTailnet() {
        tailnet.configure(receiver: settings.useEmbeddedTailscale ? settings.baseURL(.pi) : nil) { [weak self] in
            self?.tailnetRouteChanged()
        }
    }

    private var routeGeneration = 0

    private func tailnetRouteChanged() {
        routeGeneration += 1
        transmitter.end()
        transmitter.serverEnabled = false
        replayPlayer.replaceCurrentItem(with: nil)
        replayingId = nil
        receiverChanged()
    }

    private func receiverURL(_ path: String, from source: Receiver, query: [URLQueryItem] = []) -> URL? {
        guard settings.useEmbeddedTailscale else { return settings.url(path, from: source, query: query) }
        guard let gateway = tailnet.gateway,
              var parts = URLComponents(url: gateway, resolvingAgainstBaseURL: false) else { return nil }
        parts.path += path
        parts.queryItems = query.isEmpty ? nil : query
        return parts.url
    }

    /// Інший вузол ефіру або текстів: свій стан, курсор і кеш; нічого зі старого не змішується.
    func receiverChanged() {
        airWaitUnsupported = false
        airTask?.cancel(); textTask?.cancel()
        airTask = nil; textTask = nil
        feed = ClipFeed(cached: cache.load(settings.textReceiver.rawValue))
        savedIds = clips.map(\.id)
        airState = .unknown
        textState = .unknown
        networkHome = false
        awayPolls = 0
        autoHomeChanged()
        transmitter.serverEnabled = false
        settingsChanged()
        startPolling()
    }

    /// Лише тексти: звук «Наживо» з вузла ефіру не переривається.
    func textSourceChanged() {
        textTask?.cancel()
        textTask = nil
        airTask?.cancel()   // лише опитування; сам потік окремо
        airTask = nil
        feed = ClipFeed(cached: cache.load(settings.textReceiver.rawValue))
        savedIds = clips.map(\.id)
        textState = .unknown
        if settings.channel == .selected { settingsChanged() }
        startPolling()
    }

    /// Адресу вузла змінено: перезапускається лише те, що з нього працює.
    func hostChanged(_ source: Receiver) {
        if settings.receiver == source { receiverChanged() }
        else if settings.textReceiver == source { textSourceChanged() }
    }

    /// Перезапуск потоку після зміни налаштувань (фільтр сигналів).
    func settingsChanged() {
        if isListening { restartPlayback() }
    }

    // MARK: Екран блокування й сповіщення

    private func setupRemoteCommands() {
        let center = MPRemoteCommandCenter.shared()
        center.playCommand.addTarget { [weak self] _ in self?.start(); return .success }
        center.pauseCommand.addTarget { [weak self] _ in self?.stop(); return .success }
        center.stopCommand.addTarget { [weak self] _ in self?.stop(); return .success }
        center.togglePlayPauseCommand.addTarget { [weak self] _ in self?.toggle(); return .success }
    }

    /// Емблема на екрані блокування. MediaPlayer просить зображення не з головного потоку,
    /// тому замикання створюється поза @MainActor.
    private static let artwork = UIImage(named: "NowPlaying").map(makeArtwork)

    private nonisolated static func makeArtwork(_ image: UIImage) -> MPMediaItemArtwork {
        MPMediaItemArtwork(boundsSize: image.size) { _ in image }
    }

    private func updateNowPlaying() {
        guard isListening, airWaitTask == nil || streamPlayer != nil, state != .waiting else {
            MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
            return
        }
        var info: [String: Any] = [
            MPMediaItemPropertyArtist: "Рація 345 · \(settings.activeChannel.title)\(atHome ? " · вдома, без звуку" : "")",
            MPNowPlayingInfoPropertyIsLiveStream: true,
            MPNowPlayingInfoPropertyPlaybackRate: 1.0,
        ]
        info[MPMediaItemPropertyTitle] = clips.first?.text ?? "Ефір"
        if let artwork = Self.artwork { info[MPMediaItemPropertyArtwork] = artwork }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    private func requestNotificationPermission() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    private func postLocalNotification(_ clip: Clip) {
        let content = UNMutableNotificationContent()
        content.title = clip.header.replacingOccurrences(of: "\n", with: " · ")
        content.body = clip.text
        content.threadIdentifier = "radio345.clips"
        UNUserNotificationCenter.current().add(
            UNNotificationRequest(identifier: "clip-\(clip.id)", content: content, trigger: nil))
    }

    private func acceptRadioMessages(_ messages: [String]) {
        for id in messages where !seenRadioMessages.contains(id) {
            seenRadioMessages.append(id)
            if seenRadioMessages.count > 32 { seenRadioMessages.removeFirst() }
            UserDefaults.standard.set(seenRadioMessages, forKey: "radio345.seenRadioMessages")
            guard notifyRadioMessages else { continue }
            let content = UNMutableNotificationContent()
            content.title = "Повідомлення на рації"
            content.body = "На рацію надійшло нове повідомлення."
            content.threadIdentifier = "radio345.radio-messages"
            if !atHome { content.sound = .default }
            UNUserNotificationCenter.current().add(
                UNNotificationRequest(identifier: "radio-message-\(id)", content: content, trigger: nil))
        }
    }
}
