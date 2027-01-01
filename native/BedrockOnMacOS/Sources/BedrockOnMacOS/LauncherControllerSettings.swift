import SwiftUI

/// General settings → Controllers: the SDL Bluetooth rumble reports Windows games can request.
@MainActor
final class LauncherControllerSettings: ObservableObject {
    private static let preferenceKey = "controllerVibration"
    private static let environmentKey = "BOM_CONTROLLER_VIBRATION"

    static let shared = LauncherControllerSettings()

    private let defaults: UserDefaults

    @Published var bluetoothVibration: Bool {
        didSet { defaults.set(bluetoothVibration, forKey: Self.preferenceKey) }
    }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        bluetoothVibration = defaults.object(forKey: Self.preferenceKey) as? Bool ?? true
    }

    /// Windows launchers inherit this and translate it to SDL's PS4/PS5 rumble hints.
    var environment: [String: String] {
        [Self.environmentKey: bluetoothVibration ? "1" : "0"]
    }

    func reset() { bluetoothVibration = true }
}

