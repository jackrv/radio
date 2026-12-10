import SwiftUI
import UserNotifications

private final class RadioNotificationDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                            willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        let content = notification.request.content
        guard content.threadIdentifier == "radio345.radio-messages" else { return [] }
        return content.sound == nil ? [.banner, .list] : [.banner, .list, .sound]
    }
}

@main
struct Radio345App: App {
    @UIApplicationDelegateAdaptor(RadioNotificationDelegate.self) private var notificationDelegate
    @State private var model = RadioModel()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environment(model)
                .preferredColorScheme(.dark)
        }
    }
}
