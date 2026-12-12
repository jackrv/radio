import AVFoundation
import Foundation
import UIKit

/// Передача з iPhone (PTT): мікрофон → PCM16 моно 16 кГц → WebSocket `/transmit` на Mac.
/// Поки до Mac не підключено передавач, Mac відтворює звук на своїх динаміках; з передавачем
/// той самий потік піде на його вхід разом із ключем PTT. На час передачі Mac не слухає
/// мікрофон (напівдуплекс), а тут вимикається прийом, щоб не чути себе.
///
/// Мікрофонний рушій готується заздалегідь (`prepare`), тож натискання лише запускає його:
/// інакше губилися перші ~0,2 с фрази. Індикатор мікрофона горить тільки під час передачі.
///
/// З платним акаунтом можна додати фреймворк PushToTalk (`PTChannelManager`).
@MainActor
@Observable
final class Transmitter {
    /// Mac дозволяє передачу (`transmit` у /events).
    var serverEnabled = false {
        didSet { if serverEnabled && !oldValue { prepare() } }
    }
    private(set) var isTransmitting = false
    private(set) var startedAt: Date?
    private(set) var lastVoiceAt: Date?
    private(set) var micOpen = false
    private(set) var level: Double = 0
    /// Останні рівні голосу для кругових смуг (старі → нові).
    private(set) var levels: [Double] = Array(repeating: 0, count: 48)
    private var history = LevelSmoother()
    var lastError: String?
    @ObservationIgnored var onEnd: (() -> Void)?

    var isAvailable: Bool { serverEnabled }
    var unavailableReason: String { "Передачу на приймачі вимкнено" }
    var micWarmupProgress: Double {
        guard isTransmitting, micWarmupStartedAt > 0 else { return 0 }
        return AVAudioTime.seconds(forHostTime: mach_absolute_time() - micWarmupStartedAt) / currentMicDelay
    }

    /// Хід анімації хвиль від натискання (0…1): рівно за паузою мікрофона.
    var waveProgress: Double {
        guard isTransmitting, micWarmupStartedAt > 0 else { return 0 }
        let elapsed = AVAudioTime.seconds(forHostTime: mach_absolute_time() - micWarmupStartedAt)
        return min(1, elapsed / currentMicDelay)
    }

    private static let calibrationKey = "radio345.pttMicCalibration"
    private let pressFeedback = UIImpactFeedbackGenerator(style: .heavy)
    private let releaseFeedback = UIImpactFeedbackGenerator(style: .light)
    private var currentMicDelay = Double(PTTCalibration.initialDelay) / 1000
    private var micWarmupStartedAt: UInt64 = 0
    private var micReadyTimeout: Task<Void, Never>?
    private var engine: AVAudioEngine?
    private let outlet = SocketOutlet()

    /// Рушій із тапом і конвертером без запуску мікрофона.
    func prepare() {
        guard engine == nil else { return }
        do { try AudioSessionSetup.activate() } catch { return }
        let engine = AVAudioEngine()
        let input = engine.inputNode
        let inFormat = input.outputFormat(forBus: 0)
        guard inFormat.sampleRate > 0,
              let outFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true),
              let converter = AVAudioConverter(from: inFormat, to: outFormat) else { return }
        let outlet = self.outlet
        input.installTap(onBus: 0, bufferSize: 1024, format: inFormat) { [weak self] buffer, time in
            guard let transmission = outlet.transmission else { return }
            let socket = transmission.socket
            let bufferDuration = Double(buffer.frameLength) / buffer.format.sampleRate
            let endTime = mach_absolute_time()
            let bufferTicks = AVAudioTime.hostTime(forSeconds: bufferDuration)
            let firstSample = time.isHostTimeValid ? time.hostTime : endTime - min(endTime, bufferTicks)
            guard let data = Self.convert(buffer, with: converter, to: outFormat, transmission: transmission,
                                          firstSample: firstSample) else { return }
            if data.requestFeedback {
                Task { @MainActor in self?.playPressFeedback(for: transmission) }
            }
            socket.send(.data(data.pcm)) { error in
                if error != nil { Task { @MainActor in self?.failed("Зв'язок із приймачем перервано", socket: socket) } }
            }
            Task { @MainActor in
                self?.push(level: data.level, micOpen: data.open, estimate: data.estimate, transmission: transmission)
            }
        }
        engine.prepare()
        self.engine = engine
    }

    func begin(url: URL?) async {
        guard serverEnabled, !isTransmitting else { return }
        lastError = nil
        switch AVAudioApplication.shared.recordPermission {
        case .granted: break
        case .undetermined:
            // Перший раз: системний запит; передача почнеться з наступного натискання.
            _ = await AVAudioApplication.requestRecordPermission()
            return
        default:
            lastError = "Немає доступу до мікрофона: Налаштування → Рація 345"
            return
        }
        guard let url, var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            lastError = "Некоректна адреса приймача"
            return
        }
        parts.scheme = parts.scheme == "https" ? "wss" : "ws"
        guard let wsURL = parts.url else { return }
        prepare()
        guard let engine else {
            lastError = "Мікрофон недоступний"
            return
        }
        guard !Task.isCancelled, serverEnabled, !isTransmitting,
              UIApplication.shared.applicationState == .active else { return }
        let calibration = PTTCalibration(stored: UserDefaults.standard.integer(forKey: Self.calibrationKey))
        currentMicDelay = Double(calibration.delay) / 1000
        micWarmupStartedAt = 0
        pressFeedback.prepare()
        let socket = URLSession.shared.webSocketTask(with: wsURL)
        socket.resume()        // повідомлення до завершення рукостискання стають у чергу
        startedAt = Date()
        isTransmitting = true
        let transmission = SocketOutlet.Transmission(socket: socket, calibration: calibration)
        outlet.transmission = transmission
        if !calibration.needsSample { playPressFeedback(for: transmission) }
        do {
            try engine.start()
            micReadyTimeout = Task { [weak self] in
                try? await Task.sleep(for: .milliseconds(2500))
                guard !Task.isCancelled else { return }
                self?.failed("Мікрофон не надіслав звук. Спробуйте ще раз.", socket: socket)
            }
        } catch {
            lastError = "Передача не почалася: \(error.localizedDescription)"
            end()
        }
    }

    func end(playRelease: Bool = false) {
        let wasTransmitting = isTransmitting
        micReadyTimeout?.cancel()
        micReadyTimeout = nil
        let transmission = outlet.transmission
        outlet.transmission = nil
        engine?.stop()
        engine?.prepare()
        transmission?.socket.cancel(with: .normalClosure, reason: nil)
        isTransmitting = false
        startedAt = nil
        lastVoiceAt = nil
        micOpen = false
        level = 0
        levels = Array(repeating: 0, count: levels.count)
        history.reset()
        if wasTransmitting {
            if playRelease, transmission?.impactAt != nil {
                releaseFeedback.impactOccurred()
                pressFeedback.prepare()
            }
            onEnd?()
        }
    }

    private func playPressFeedback(for transmission: SocketOutlet.Transmission) {
        guard outlet.transmission === transmission, transmission.impactAt == nil else { return }
        let now = mach_absolute_time()
        transmission.impactAt = now
        micWarmupStartedAt = now
        pressFeedback.impactOccurred()
        releaseFeedback.prepare()
    }

    private func push(level raw: Double, micOpen: Bool, estimate: Int?, transmission: SocketOutlet.Transmission) {
        guard outlet.transmission === transmission else { return }
        if let estimate {
            let calibrated = transmission.calibration.adding(estimate)
            UserDefaults.standard.set(calibrated.stored, forKey: Self.calibrationKey)
        }
        if micOpen {
            self.micOpen = true
            micReadyTimeout?.cancel()
            micReadyTimeout = nil
        }
        // Нижче приблизно −44 дБFS смуги залишаються на нулі.
        let level = max(0, (raw - 0.15) / 0.85)
        if level > 0.05 { lastVoiceAt = Date() }
        self.level = level
        if let column = history.add(level) {
            levels.removeFirst()
            levels.append(column)
        }
    }

    private func failed(_ message: String, socket: URLSessionWebSocketTask) {
        guard outlet.transmission?.socket === socket else { return }
        lastError = message
        end()
    }

    private nonisolated static func convert(
        _ buffer: AVAudioPCMBuffer, with converter: AVAudioConverter, to format: AVAudioFormat,
        transmission: SocketOutlet.Transmission, firstSample: UInt64
    ) -> (pcm: Data, level: Double, open: Bool, requestFeedback: Bool, estimate: Int?)? {
        let ratio = format.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 32
        guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { return nil }
        var provided = false
        var error: NSError?
        converter.convert(to: out, error: &error) { _, status in
            if provided { status.pointee = .noDataNow; return nil }
            provided = true
            status.pointee = .haveData
            return buffer
        }
        guard error == nil, out.frameLength > 0, let samples = out.int16ChannelData?[0] else { return nil }
        let count = Int(out.frameLength)
        let (muted, requestFeedback, estimate) = transmission.inspect(samples, count: count, firstSample: firstSample)
        for i in 0..<muted { samples[i] = 0 }
        var sum: Double = 0
        for i in 0..<count { let v = Double(samples[i]) / 32768; sum += v * v }
        let db = 20 * log10(max(sqrt(sum / Double(count)), 1e-6))
        return (Data(bytes: samples, count: count * 2), min(max((db + 50) / 40, 0), 1), muted < count, requestFeedback, estimate)
    }
}

/// Поточне з'єднання для аудіопотоку (тап працює не в головному потоці).
private final class SocketOutlet: @unchecked Sendable {
    final class Transmission: @unchecked Sendable {
        let socket: URLSessionWebSocketTask
        let calibration: PTTCalibration
        private let clockLock = NSLock()
        private var _impactAt: UInt64?
        var impactAt: UInt64? {
            get { clockLock.withLock { _impactAt } }
            set { clockLock.withLock { _impactAt = newValue } }
        }

        // Стан аналізу звуку належить лише аудіотапу.
        private let detector: PTTClickDetector?
        private var feedbackRequested = false

        init(socket: URLSessionWebSocketTask, calibration: PTTCalibration) {
            self.socket = socket
            self.calibration = calibration
            detector = calibration.needsSample ? PTTClickDetector() : nil
        }

        func inspect(_ samples: UnsafePointer<Int16>, count: Int, firstSample: UInt64)
            -> (mutedFrames: Int, requestFeedback: Bool, estimate: Int?) {
            let impact = impactAt
            let startMs: Double
            if let impact {
                let distance = AVAudioTime.seconds(forHostTime: max(firstSample, impact) - min(firstSample, impact)) * 1000
                startMs = firstSample >= impact ? distance : -distance
            } else {
                startMs = -Double(count) / 16
            }
            var estimate: Int?
            if let detector, !detector.finished {
                for start in stride(from: 0, to: count, by: 80) {
                    let end = min(start + 80, count)
                    var energy = 0.0
                    for i in start..<end {
                        let sample = Double(samples[i]) / 32768
                        energy += sample * sample
                    }
                    detector.observe(level: sqrt(energy / Double(end - start)), ending: startMs + Double(end) / 16)
                    if detector.finished {
                        estimate = detector.estimate
                        break
                    }
                }
            }
            guard impact != nil else {
                let request = !feedbackRequested
                feedbackRequested = true
                return (count, request, nil)
            }
            var delay = calibration.delay
            if let detector {
                guard detector.finished else { return (count, false, nil) }
                delay = detector.estimate.map { max(delay, $0 + calibration.reserve) } ?? PTTCalibration.initialDelay
            }
            let muted = Int(min(Double(count), ceil(max(0, Double(delay) - startMs) * 16)))
            return (muted, false, estimate)
        }
    }

    private let lock = NSLock()
    private var active: Transmission?
    var transmission: Transmission? {
        get { lock.withLock { active } }
        set { lock.withLock { active = newValue } }
    }
}

/// Одна категорія на весь час роботи: зміна категорії посеред прийому перезапускає аудіо.
enum AudioSessionSetup {
    static func activate() throws {
        let session = AVAudioSession.sharedInstance()
        if session.category != .playAndRecord {
            try session.setCategory(.playAndRecord, mode: .default,
                                    options: [.defaultToSpeaker, .allowBluetoothA2DP])
        }
        // Інакше iOS вимикає вібрацію, поки мікрофон готовий до запису.
        try? session.setAllowHapticsAndSystemSoundsDuringRecording(true)
        try session.setActive(true)
    }
}
