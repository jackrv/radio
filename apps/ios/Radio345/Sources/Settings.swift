import Foundation
import Security

/// Куди підключатися: приймач на Mac чи радіовузол на Raspberry Pi.
enum Receiver: String, CaseIterable, Identifiable {
    case mac, pi
    var id: String { rawValue }
    var title: String { self == .mac ? "Mac" : "Pi" }
}

/// Адреси Mac і Pi у Tailscale (UserDefaults). Токена немає: сервер пускає лише
/// пристрої вашого облікового запису Tailscale.
@Observable
final class ConnectionSettings {
    private static let receiverKey = "radio345.receiver"
    private static let channelKey = "radio345.channel"

    var receiver: Receiver { didSet { UserDefaults.standard.set(receiver.rawValue, forKey: Self.receiverKey) } }
    /// Тексти й «Відібрані» — з цього вузла; ефір і передача — завжди з `receiver`.
    var textSource: TextSource { didSet { UserDefaults.standard.set(textSource.rawValue, forKey: "radio345.textSource") } }
    var selectionTerms: String { didSet { UserDefaults.standard.set(selectionTerms, forKey: "radio345.selectionTerms") } }
    private(set) var useEmbeddedTailscale: Bool {
        didSet { UserDefaults.standard.set(useEmbeddedTailscale, forKey: "radio345.useEmbeddedTailscale") }
    }
    var guestHost: String {
        didSet { UserDefaults.standard.set(guestHost, forKey: "radio345.guestHost") }
    }
    var isGuest: Bool { !guestHost.isEmpty }
    var activeChannel: StreamChannel { isGuest ? .live : channel }
    var channel: StreamChannel {
        didSet { UserDefaults.standard.set(channel.rawValue, forKey: Self.channelKey) }
    }
    var waitForAir = UserDefaults.standard.bool(forKey: "radio345.waitForAir") {
        didSet { UserDefaults.standard.set(waitForAir, forKey: "radio345.waitForAir") }
    }

    /// «Вдома» за Bluetooth-маячком Pi.
    var homeByBeacon = UserDefaults.standard.object(forKey: "radio345.homeByBeacon") as? Bool ?? true {
        didSet { UserDefaults.standard.set(homeByBeacon, forKey: "radio345.homeByBeacon") }
    }

    /// «Вдома», поки iPhone у мережі приймача (старий спосіб).
    var homeByNetwork = UserDefaults.standard.bool(forKey: "radio345.homeByNetwork") {
        didSet { UserDefaults.standard.set(homeByNetwork, forKey: "radio345.homeByNetwork") }
    }

    var homeBeaconID = UserDefaults.standard.string(forKey: "radio345.homeBeaconID") ?? "" {
        didSet { UserDefaults.standard.set(homeBeaconID, forKey: "radio345.homeBeaconID") }
    }

    var homeBeaconThreshold = UserDefaults.standard.object(forKey: "radio345.homeBeaconThreshold") as? Int {
        didSet { UserDefaults.standard.set(homeBeaconThreshold, forKey: "radio345.homeBeaconThreshold") }
    }

    init() {
        let defaults = UserDefaults.standard
        useEmbeddedTailscale = defaults.bool(forKey: "radio345.useEmbeddedTailscale")
        guestHost = Self.normalizeGuestHost(defaults.string(forKey: "radio345.guestHost") ?? "") ?? ""
        selectionTerms = defaults.string(forKey: "radio345.selectionTerms") ?? ""
        receiver = .pi
        textSource = .same
        channel = StreamChannel(rawValue: defaults.string(forKey: Self.channelKey) ?? "") ?? .selected
        // Старий токен із Keychain більше не потрібен.
        SecItemDelete([kSecClass as String: kSecClassGenericPassword,
                       kSecAttrAccount as String: "radio345.streamToken"] as CFDictionary)
    }

    /// Вузол текстів.
    var textReceiver: Receiver { textSource.resolve(air: receiver) }
    /// Чи це два різні вузли (інакше досить одного опитування).
    var hasSeparateTexts: Bool { textReceiver != receiver }
    /// Звідки звук обраного каналу: «Наживо» — з ефіру, «Відібрані» — з вузла текстів.
    var streamReceiver: Receiver { activeChannel == .live ? receiver : textReceiver }

    func host(_ source: Receiver) -> String {
        let host = isGuest ? guestHost : (Bundle.main.object(forInfoDictionaryKey: "Radio345Host") as? String ?? "")
        let port = Bundle.main.object(forInfoDictionaryKey: "Radio345Port") as? String ?? ""
        return host.isEmpty || Int(port) == nil ? "" : "\(host):\(port)"
    }

    var isConfigured: Bool { baseURL(receiver) != nil }

    func setEmbeddedTailscale(_ enabled: Bool) { useEmbeddedTailscale = enabled }

    static func normalizeGuestHost(_ input: String) -> String? {
        let name = input.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if name.isEmpty { return "" }
        let pattern = #"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){2,}ts\.net$"#
        return name.count <= 253 && name.range(of: pattern, options: .regularExpression) != nil ? name : nil
    }

    /// `http://radio345:8346` — без шляху; порт типово 8346.
    func baseURL(_ source: Receiver) -> URL? {
        var text = host(source).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return nil }
        if !text.contains("://") { text = "http://" + text }
        guard var parts = URLComponents(string: text), parts.host?.isEmpty == false else { return nil }
        if parts.port == nil { parts.port = 8346 }
        parts.path = ""
        parts.query = nil
        parts.fragment = nil
        return parts.url
    }

    func url(_ path: String, from source: Receiver, query: [URLQueryItem] = []) -> URL? {
        guard let base = baseURL(source), var parts = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return nil }
        parts.path = path
        parts.queryItems = query.isEmpty ? nil : query
        return parts.url
    }
}

enum StreamChannel: String, CaseIterable, Identifiable {
    case selected, live
    var id: String { rawValue }
    var title: String { self == .selected ? "Відібрані" : "Наживо" }
    func path() -> String {
        switch self {
        case .selected: "/stream.mp3"
        case .live: "/live.mp3"
        }
    }
    var hint: String {
        self == .selected
            ? "Фрази за режимом Telegram, після розпізнавання"
            : "Усе мовлення одразу, без відбору за текстом"
    }
}
