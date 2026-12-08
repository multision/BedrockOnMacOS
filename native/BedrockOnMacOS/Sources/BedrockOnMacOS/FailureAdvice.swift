import Foundation

/// A failure the player can fix themselves, recognised in what the backend printed, so the launcher's alert gives
/// the reason and the page to fix it on, not an exit code.
struct FailureAdvice: Equatable {
    let message: String
    let linkTitle: String
    let link: URL

    /// Microsoft's device limit for Store games: the engine's own words ("not entitled to this content: Device group
    /// is full…"), or the backend's sentence for it (launcher_auth.DEVICE_GROUP_FULL).
    static let deviceGroupFull = FailureAdvice(
        message: "Too many devices are linked to this Microsoft account, so Microsoft will not license the game to this Mac.\n\nRemove a device you no longer use in your Microsoft account, then try again.",
        linkTitle: "Manage Devices",
        link: URL(string: "https://account.microsoft.com/devices/content")!)

    static func recognise(_ text: String) -> FailureAdvice? {
        text.contains("Device group is full") || text.contains("account.microsoft.com/devices") ? deviceGroupFull : nil
    }
}
