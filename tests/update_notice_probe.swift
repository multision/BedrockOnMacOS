import AppKit
import Sparkle
import SwiftUI

// Compile with launcher sources except BedrockOnMacOSApp.swift, and run with
// BOM_PREVIEW_UPDATE=<version>. This drives the production notice, countdown and
// idle checks; its install handler is the preview's, which installs nothing.
// An optional argument names a folder for a picture of each panel.
@main struct UpdateNoticeProbe {
    // A real event loop: a bare async main can be stopped early by AppKit, and would then exit 0 unfinished.
    @MainActor static func main() {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.regular)
        Task { @MainActor in
            do { try await check() } catch { fatalError("\(error)") }
            exit(EXIT_SUCCESS)
        }
        NSApp.run()
        exit(EXIT_FAILURE)
    }

    @MainActor private static func check() async throws {
        func name(_ version: [String: Any]) -> String? {
            // As Sparkle parses an entry of scripts/release_publish.py's appcast.
            let enclosure = ["url": "https://updates.example/Blockintosh.zip"]
            return SUAppcastItem(dictionary: version.merging(["enclosure": enclosure]) { a, _ in a })?.releaseName
        }
        precondition(name(["sparkle:version": "87", "sparkle:shortVersionString": "0.7.1"]) == "0.7.1-b87", "A new build of the same version")
        precondition(name(["sparkle:version": "90", "sparkle:shortVersionString": "0.7.2"]) == "0.7.2-b90", "A new version")
        precondition(name(["sparkle:version": "87"]) == "build 87", "An entry without a version")
        // An unbundled probe is build 0; an empty string sorts before it.
        UserDefaults.standard.set("", forKey: "lastLaunchedBuild")
        UserDefaults.standard.set(true, forKey: LauncherUpdater.automaticKey)
        let updater = LauncherUpdater.shared
        var idle = false
        updater.isIdle = { idle }
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 700, height: 420),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        let host = NSHostingView(rootView: UpdateNoticeOverlay(updater: updater)
            .frame(width: 700, height: 420).background(LauncherTheme.content).preferredColorScheme(.dark))
        window.contentView = host
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        defer { window.close() }

        func picture(_ name: String) {
            guard CommandLine.arguments.count > 1, let bitmap = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
            host.cacheDisplay(in: host.bounds, to: bitmap)
            try? bitmap.representation(using: .png, properties: [:])?
                .write(to: URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent(name + ".png"))
        }
        func wait(_ what: String, seconds: Double, until done: () -> Bool) async throws {
            let end = Date().addingTimeInterval(seconds)
            while !done() {
                precondition(Date() < end, "Timed out: " + what + ", notice is \(String(describing: updater.notice))")
                try await Task.sleep(for: .milliseconds(50))
            }
        }
        func counting() -> Bool { if case .countdown = updater.notice { true } else { false } }

        guard case .updated = updater.notice else { preconditionFailure("Say once that a newer build opened") }
        updater.dismissNotice()
        try await wait("download", seconds: 8) { updater.downloadedVersion != nil }
        precondition(NSApp.isActive, "The probe must be the active app to see the countdown")
        precondition(!counting() && !updater.isInstalling, "Never count down while a game or task runs")

        // Check for Updates with the update already downloaded.
        updater.check()
        guard case .blocked = updater.notice else { preconditionFailure("Never restart over a game or task") }
        updater.installNow()
        precondition(!updater.isInstalling, "Nor from Update Now")
        try await Task.sleep(for: .milliseconds(600))
        picture("4-blocked")
        updater.dismissNotice()
        precondition(updater.announcedVersion == nil, "The bell stays quiet while the countdown will tell")
        idle = true
        updater.postponeInstall()
        precondition(updater.announcedVersion != nil, "The bell keeps the update after Later")
        updater.check()
        try await wait("countdown on request, even after Later", seconds: 1, until: counting)
        updater.postponeInstall()
        try await Task.sleep(for: .seconds(16))   // past one look of the 15-second idle timer
        precondition(updater.notice == nil && !updater.isInstalling, "Later leaves the update waiting")
        updater.automaticUpdates = false
        updater.check()
        try await wait("countdown on request with automatic updates off", seconds: 1, until: counting)
        updater.postponeInstall()
        updater.automaticUpdates = true   // choosing automatic updates again undoes Later

        try await wait("countdown once idle", seconds: 20, until: counting)
        try await Task.sleep(for: .seconds(2))
        picture("1-countdown")
        idle = false   // a game starts during the countdown
        try await wait("countdown called off", seconds: 3) { updater.notice == nil }
        precondition(updater.downloadedVersion != nil && !updater.isInstalling, "The update still waits")

        idle = true
        try await wait("countdown again", seconds: 20, until: counting)
        let started = Date()
        try await wait("installed", seconds: 14) { updater.downloadedVersion == nil }
        precondition(Date().timeIntervalSince(started) > 4, "Warn for the whole countdown")
        guard case .restarting = updater.notice else { preconditionFailure("Say that it is restarting") }
        picture("2-restarting")
        try await wait("updated", seconds: 5) { if case .updated = updater.notice { true } else { false } }
        try await Task.sleep(for: .seconds(1))
        picture("3-updated")
        try await wait("updated panel leaves by itself", seconds: 10) { updater.notice == nil }
        print("Update notice passed: counted down on a manual check, held while busy, called off, counted down, installed once, updated panel dismissed")
    }
}
