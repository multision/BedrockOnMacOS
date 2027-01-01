import SwiftUI

// swiftc -parse-as-library native/BedrockOnMacOS/Sources/BedrockOnMacOS/LauncherControllerSettings.swift \\
//   tests/launcher_controller_settings_probe.swift -o /tmp/controller-settings-probe

@main struct LauncherControllerSettingsProbe {
    @MainActor static func main() {
        let suiteName = "BedrockOnMacOS.ControllerSettingsProbe.\(UUID().uuidString)"
        guard let defaults = UserDefaults(suiteName: suiteName) else { fatalError("Could not create isolated defaults.") }
        defaults.removePersistentDomain(forName: suiteName)
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let settings = LauncherControllerSettings(defaults: defaults)
        precondition(settings.bluetoothVibration)
        precondition(settings.environment["BOM_CONTROLLER_VIBRATION"] == "1")

        settings.bluetoothVibration = false
        precondition(defaults.object(forKey: "controllerVibration") as? Bool == false)
        precondition(settings.environment["BOM_CONTROLLER_VIBRATION"] == "0")
        precondition(!LauncherControllerSettings(defaults: defaults).bluetoothVibration)

        settings.reset()
        precondition(defaults.object(forKey: "controllerVibration") as? Bool == true)
        precondition(settings.environment["BOM_CONTROLLER_VIBRATION"] == "1")
        print("Controller preference defaults on, persists, reaches launch environment, and resets.")
    }
}
