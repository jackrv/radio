import CoreBluetooth
import CoreLocation

/// Що зараз відомо про маячок: для рядка стану в налаштуваннях.
enum HomeBeaconStatus {
    case off, needsPermission, needsAlways, unavailable, bluetoothOff, searching, visible
}

@MainActor
final class HomeBeacon: NSObject, @preconcurrency CLLocationManagerDelegate, @preconcurrency CBCentralManagerDelegate {
    private let manager = CLLocationManager()
    /// Лише стан Bluetooth: Core Location не каже, що його вимкнено. Створюється на сторінці «Вдома»,
    /// коли маячка не видно, бо iOS тоді питає дозвіл.
    private var bluetooth: CBCentralManager?
    private let onPresence: (Bool) -> Void
    private let onSignal: (Int?) -> Void
    private let onStatus: (HomeBeaconStatus) -> Void
    private let identifier = "radio345.home"
    private static let hysteresis = 6
    /// Скільки секунд без маячка, поки застосунок не спить, означає «пішов з дому».
    /// Подію виходу iOS шле пізно (≈ 30 с на екрані, хвилини у фоні), а вдома звук вимкнено.
    static let lostAfter: TimeInterval = 15

    private var uuid: UUID?
    private var threshold: Int?
    private var calibrating = false
    private var foreground = true
    private var listening = false
    private var entryProbe: Task<Void, Never>?
    private var ranging: CLBeaconIdentityConstraint?
    private var filteredRSSI: Double?
    private var lastSample: TimeInterval?
    private var rangingSince: TimeInterval?
    /// Застосунок сам не чує маячка понад lostAfter, хоча iOS ще вважає, що ми в зоні.
    private var lost = false
    private var inside = false
    private var present = false
    private var status = HomeBeaconStatus.off

    init(onPresence: @escaping (Bool) -> Void, onSignal: @escaping (Int?) -> Void,
         onStatus: @escaping (HomeBeaconStatus) -> Void) {
        self.onPresence = onPresence
        self.onSignal = onSignal
        self.onStatus = onStatus
        super.init()
        manager.delegate = self
    }

    func configure(_ uuid: UUID?, threshold: Int?, foreground: Bool, listening: Bool, requestPermission: Bool = false) {
        if self.uuid != uuid {
            cancelProbe()
            inside = false
            clearSignal()
            setPresence(false)
        }
        self.uuid = uuid
        self.threshold = threshold
        self.foreground = foreground
        self.listening = listening
        if foreground || listening { cancelProbe() }
        evaluate()
        refresh()
        guard uuid != nil, requestPermission else { return }
        switch manager.authorizationStatus {
        case .notDetermined, .authorizedWhenInUse: manager.requestAlwaysAuthorization()
        default: break
        }
    }

    func setCalibration(_ enabled: Bool) {
        calibrating = enabled
        refreshRanging()
    }

    private var alwaysAuthorized: Bool { manager.authorizationStatus == .authorizedAlways }

    private func setPresence(_ value: Bool) {
        guard present != value else { return }
        present = value
        onPresence(value)
    }

    private func updateStatus() {
        let next: HomeBeaconStatus
        if uuid == nil {
            next = .off
        } else {
            switch manager.authorizationStatus {
            case .notDetermined, .denied, .restricted: next = .needsPermission
            case .authorizedWhenInUse: next = lastSample != nil ? .visible : .needsAlways
            default:
                if !CLLocationManager.isMonitoringAvailable(for: CLBeaconRegion.self) {
                    next = .unavailable
                } else {
                    next = (inside && !lost) || lastSample != nil ? .visible
                        : bluetooth?.state == .poweredOff ? .bluetoothOff : .searching
                }
            }
        }
        if next == .searching, calibrating, foreground, bluetooth == nil {
            bluetooth = CBCentralManager(delegate: self, queue: nil,
                                         options: [CBCentralManagerOptionShowPowerAlertKey: false])
        }
        guard next != status else { return }
        status = next
        onStatus(next)
    }

    /// Рішення «Вдома»: у зоні маячка й (якщо задано поріг) із достатнім сигналом.
    private func evaluate() {
        guard inside, alwaysAuthorized, !lost else {
            setPresence(false)
            return
        }
        guard let threshold else {
            setPresence(true)
            return
        }
        // Без свіжого виміру лишаємо попереднє рішення: вихід із зони однаково зніме режим.
        guard let filteredRSSI else { return }
        setPresence(Int(filteredRSSI.rounded()) >= threshold - (present ? Self.hysteresis : 0))
    }

    private func clearSignal() {
        filteredRSSI = nil
        lastSample = nil
        if calibrating { onSignal(nil) }
    }

    private func cancelProbe() {
        entryProbe?.cancel()
        entryProbe = nil
    }

    private func refreshRanging() {
        let status = manager.authorizationStatus
        let authorized = status == .authorizedAlways || (calibrating && foreground && status == .authorizedWhenInUse)
        // У фоні міряємо, поки грає ефір (застосунок не спить), або кілька секунд після входу в зону.
        let awake = foreground || listening || entryProbe != nil
        let canRange = authorized && awake && CLLocationManager.isRangingAvailable()
        // У зоні міряємо завжди, коли можна: так помічаємо вихід раніше за iOS.
        let needed = (calibrating && foreground) || inside
        let wanted = canRange && needed ? uuid : nil
        if ranging?.uuid == wanted {
            if let filteredRSSI, calibrating { onSignal(Int(filteredRSSI.rounded())) }
            return
        }
        if let ranging { manager.stopRangingBeacons(satisfying: ranging) }
        clearSignal()
        ranging = wanted.map { CLBeaconIdentityConstraint(uuid: $0) }
        rangingSince = ranging == nil ? nil : ProcessInfo.processInfo.systemUptime
        if let ranging { manager.startRangingBeacons(satisfying: ranging) }
    }

    private func refresh() {
        refreshRanging()
        defer { updateStatus() }
        let available = CLLocationManager.isMonitoringAvailable(for: CLBeaconRegion.self)
        let desired = available && alwaysAuthorized ? uuid : nil
        let existing = manager.monitoredRegions.compactMap { $0 as? CLBeaconRegion }
            .filter { $0.identifier == identifier }
        for region in existing where region.uuid != desired {
            manager.stopMonitoring(for: region)
        }
        guard let desired else {
            inside = false
            evaluate()
            return
        }
        if let region = existing.first(where: { $0.uuid == desired }) {
            manager.requestState(for: region)
        } else {
            manager.startMonitoring(for: CLBeaconRegion(uuid: desired, identifier: identifier))
        }
    }

    private func matches(_ region: CLRegion?) -> Bool {
        guard let region = region as? CLBeaconRegion else { return false }
        return region.identifier == identifier && region.uuid == uuid && alwaysAuthorized
    }

    func centralManagerDidUpdateState(_ central: CBCentralManager) { updateStatus() }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) { refresh() }

    func locationManager(_ manager: CLLocationManager, didStartMonitoringFor region: CLRegion) {
        if matches(region) { manager.requestState(for: region) }
    }

    func locationManager(_ manager: CLLocationManager, didDetermineState state: CLRegionState, for region: CLRegion) {
        guard matches(region) else { return }
        if state == .inside { enterRegion() } else { leaveRegion() }
    }

    func locationManager(_ manager: CLLocationManager, didEnterRegion region: CLRegion) {
        if matches(region) { enterRegion() }
    }

    func locationManager(_ manager: CLLocationManager, didExitRegion region: CLRegion) {
        if matches(region) { leaveRegion() }
    }

    private func enterRegion() {
        inside = true
        evaluate()
        if threshold != nil, !foreground, !listening, entryProbe == nil {
            entryProbe = Task { [weak self] in
                try? await Task.sleep(for: .seconds(8))
                guard !Task.isCancelled, let self else { return }
                self.entryProbe = nil
                self.refreshRanging()
            }
        }
        refreshRanging()
        updateStatus()
    }

    private func leaveRegion() {
        inside = false
        lost = false
        cancelProbe()
        clearSignal()
        refreshRanging()
        evaluate()
        updateStatus()
    }

    func locationManager(_ manager: CLLocationManager, monitoringDidFailFor region: CLRegion?, withError error: Error) {
        if region == nil || matches(region) { leaveRegion() }
    }

    func locationManager(_ manager: CLLocationManager, didRange beacons: [CLBeacon],
                         satisfying constraint: CLBeaconIdentityConstraint) {
        guard ranging?.uuid == constraint.uuid else { return }
        let now = ProcessInfo.processInfo.systemUptime
        guard let sample = beacons.map(\.rssi).filter({ $0 < 0 }).max() else {
            if let since = lastSample ?? rangingSince, now - since >= Self.lostAfter {
                clearSignal()
                if inside, !lost {
                    lost = true
                    evaluate()
                }
                updateStatus()
            }
            return
        }
        lastSample = now
        lost = false
        let next = filteredRSSI.map { $0 + (Double(sample) - $0) / 4 } ?? Double(sample)
        filteredRSSI = next
        if calibrating { onSignal(Int(next.rounded())) }
        evaluate()
        updateStatus()
    }

    func locationManager(_ manager: CLLocationManager, didFailRangingFor constraint: CLBeaconIdentityConstraint,
                         error: Error) {
        guard ranging?.uuid == constraint.uuid else { return }
        clearSignal()
        // Порогу без вимірів не довіряємо: краще почути петлю, ніж пропустити ефір.
        if threshold != nil { setPresence(false) }
        updateStatus()
    }
}
