import AppKit
import Sparkle
import SwiftUI

// Compile with launcher sources except BedrockOnMacOSApp.swift. This exercises
// actual SwiftUI sheet dismissal; it never downloads or installs an update.
@main struct UpdaterLifecycleProbe {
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
        let updater = LauncherUpdater.shared
        var idle = true
        updater.isIdle = { idle }
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 800, height: 600),
                              styleMask: [.titled, .closable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = NSHostingView(rootView: ProbeHost(updater: updater))
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        defer { window.close() }
        try await Task.sleep(for: .milliseconds(400))
        if case .updated = updater.notice { updater.dismissNotice() }

        func wait(_ what: String, seconds: Double, until done: () -> Bool) async throws {
            let end = Date().addingTimeInterval(seconds)
            while !done() {
                precondition(Date() < end, "Timed out: " + what)
                try await Task.sleep(for: .milliseconds(25))
            }
        }
        func counting() -> Bool { if case .countdown = updater.notice { true } else { false } }
        func download() async throws {
            updater.showDownloadInitiated(cancellation: {})
            try await wait("the production update sheet", seconds: 3) { window.attachedSheet != nil }
            try await Task.sleep(for: .milliseconds(400))
        }
        precondition(NSApp.isActive, "The probe must be the active app to see the countdown")

        // Downloaded on request: the sheet leaves by itself, then the countdown, then one install reply.
        var replies = 0
        let reply: (SPUUserUpdateChoice) -> Void = { choice in
            precondition(choice == .install)
            precondition(window.attachedSheet == nil, "Do not ask Sparkle to quit while the update sheet is attached")
            precondition(updater.isInstalling, "Allow Sparkle's quit through the app delegate")
            replies += 1
        }
        try await download()
        updater.showReady(toInstallAndRelaunch: reply)
        precondition(replies == 0 && !counting(), "Changing the binding is not a completed sheet dismissal")
        try await wait("countdown after the sheet, without another click", seconds: 3, until: counting)
        precondition(window.attachedSheet == nil && replies == 0)
        try await wait("install", seconds: 8) { replies > 0 }
        updater.updateSheetDidDismiss()
        updater.installNow()
        precondition(replies == 1, "Never send an install reply twice")
        updater.dismissUpdateInstallation()

        // A game starts during the download: wait, say so, and keep Sparkle's reply.
        try await download()
        idle = false
        updater.showReady(toInstallAndRelaunch: reply)
        try await wait("explain the wait", seconds: 3) { if case .blocked = updater.notice { true } else { false } }
        precondition(replies == 1 && !updater.isInstalling)
        updater.dismissNotice()
        idle = true
        try await wait("countdown once the game closes", seconds: 17, until: counting)
        updater.postponeInstall()
        precondition(replies == 1 && updater.notice == nil, "Later leaves it for quit")

        // Reproduce the old install callback arriving while a sheet is open.
        var retries = 0
        try await download()
        updater.showInstallingUpdate(withApplicationTerminated: false) {
            precondition(window.attachedSheet == nil)
            retries += 1
        }
        precondition(retries == 0)
        try await wait("retry the previously rejected termination after dismissal", seconds: 3) { retries == 1 }
        updater.dismissUpdateInstallation()

        updater.showInstallingUpdate(withApplicationTerminated: false) { retries += 1 }
        try await Task.sleep(for: .milliseconds(100))
        precondition(retries == 2, "Recover termination when the sheet is already closed")
        updater.dismissUpdateInstallation()
        updater.showInstallingUpdate(withApplicationTerminated: true) { retries += 1 }
        try await Task.sleep(for: .milliseconds(100))
        precondition(retries == 2, "Never retry termination of an already terminated app")
        updater.dismissUpdateInstallation()
        precondition(replies == 1 && !updater.isInstalling)
        print("Updater lifecycle passed: sheet dismissal, countdown and exactly-once reply without a second click, waiting for a game, termination retry, terminated-host guard")
    }
}

private struct ProbeHost: View {
    @ObservedObject var updater: LauncherUpdater
    var body: some View {
        Text("Updater lifecycle test").frame(width: 800, height: 600)
            .overlay { UpdateNoticeOverlay(updater: updater) }
            .sheet(isPresented: Binding(get: { updater.isPresented }, set: { _ in }),
                   onDismiss: { updater.updateSheetDidDismiss() }) {
                UpdateSheet(updater: updater).interactiveDismissDisabled()
            }
    }
}
