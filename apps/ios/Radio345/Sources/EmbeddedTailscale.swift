import Foundation

/// Один вузол Tailscale всередині процесу. Локальна адреса чинна лише до його зупинки.
@MainActor
@Observable
final class EmbeddedTailscale {
    private(set) var gateway: URL?
    private(set) var signInURL: URL?
    private(set) var status = "Вимкнено"

    private let worker = DispatchQueue(label: "radio345.tailnet")
    private var monitor: Task<Void, Never>?

    func configure(receiver: URL?, changed: @escaping @MainActor () -> Void) {
        monitor?.cancel()
        worker.async { radio345_tailnet_stop() }
        gateway = nil
        signInURL = nil
        status = "Вимкнено"
        guard let receiver else { return }
        status = "Підключення…"
        monitor = Task { [weak self] in
            guard let self, !Task.isCancelled else { return }
            let directory = URL.applicationSupportDirectory.appendingPathComponent("Radio345/Tailscale", isDirectory: true)
            do {
                try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                    attributes: [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication,
                                 .posixPermissions: 0o700])
                var location = directory
                var resources = URLResourceValues()
                resources.isExcludedFromBackup = true
                try location.setResourceValues(resources)
            } catch {
                status = "Не вдалося підготувати сховище Tailscale"
                return
            }
            let address = await run {
                Self.takeString(receiver.absoluteString.withCString { receiver in
                    directory.path.withCString { directory in
                        radio345_tailnet_start(UnsafeMutablePointer(mutating: directory),
                                               UnsafeMutablePointer(mutating: receiver))
                    }
                })
            }
            guard !Task.isCancelled else { return }
            guard let address, let endpoint = URL(string: address) else {
                status = "Не вдалося запустити Tailscale"
                return
            }

            while !Task.isCancelled {
                let rawStatus = await run { Self.takeString(radio345_tailnet_status()) }
                guard !Task.isCancelled else { return }
                if let rawStatus, let current = try? JSONDecoder().decode(NodeStatus.self, from: Data(rawStatus.utf8)) {
                    apply(current, endpoint: endpoint, changed: changed)
                }
                try? await Task.sleep(for: .seconds(2))
            }
        }
    }

    private func apply(_ current: NodeStatus, endpoint: URL, changed: @MainActor () -> Void) {
        var signIn: URL?
        switch current.state {
        case "Running": status = "Підключено"
        case "NeedsMachineAuth": status = "Пристрій очікує підтвердження в Tailscale"
        case "NeedsLogin":
            status = "Потрібен вхід у Tailscale"
            if let url = URL(string: current.authURL), url.scheme == "https",
               let host = url.host, host == "tailscale.com" || host.hasSuffix(".tailscale.com") {
                signIn = url
            }
        default: status = "Підключення…"
        }
        if signInURL != signIn { signInURL = signIn }
        let ready = current.state == "Running" ? endpoint : nil
        if gateway != ready {
            gateway = ready
            changed()
        }
    }

    private func run(_ operation: @escaping @Sendable () -> String?) async -> String? {
        await withCheckedContinuation { continuation in
            worker.async { continuation.resume(returning: operation()) }
        }
    }

    private nonisolated static func takeString(_ pointer: UnsafeMutablePointer<CChar>?) -> String? {
        guard let pointer else { return nil }
        defer { free(pointer) }
        return String(cString: pointer)
    }

    private struct NodeStatus: Decodable {
        let state: String
        let authURL: String
    }
}
