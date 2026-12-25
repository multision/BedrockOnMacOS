import Combine
import Sparkle
import SwiftUI

/// Sparkle's standard windows do not match the launcher, so the launcher drives
/// the update flow itself and presents it as a sheet in the launcher's own style.
/// Builds without an appcast configured (SUFeedURL) keep the flow dormant
/// instead of starting an updater Sparkle would immediately fail to use.
@MainActor
final class LauncherUpdater: NSObject, ObservableObject, SPUUserDriver, SPUUpdaterDelegate {
    enum Stage {
        case idle
        case checking(cancel: () -> Void)
        case found(item: SUAppcastItem, userInitiated: Bool, reply: (SPUUserUpdateChoice) -> Void)
        case downloading(received: UInt64, expected: UInt64, cancel: () -> Void)
        case extracting(progress: Double)
        case message(title: String, detail: String, acknowledge: () -> Void)
    }

    static let shared = LauncherUpdater()
    /// General settings → Install updates automatically. On by default.
    static let automaticKey = "automaticallyInstallUpdates"
    @Published private(set) var stage: Stage = .idle
    @Published private(set) var sparkleCanCheck = false
    /// Check for Updates also works while a silently downloaded update waits: it installs that one.
    var canCheck: Bool { sparkleCanCheck || pendingInstall != nil }
    /// Download new versions without asking, and install them once nothing is running (or at quit).
    @Published var automaticUpdates: Bool {
        didSet {
            guard automaticUpdates != oldValue else { return }
            UserDefaults.standard.set(automaticUpdates, forKey: Self.automaticKey)
            updater?.automaticallyDownloadsUpdates = automaticUpdates
            if automaticUpdates {
                postponed = false
                probe()
            } else {
                requested = false
                cancelCountdown()
            }
        }
    }
    /// The version Sparkle downloaded in the background and will install, now when idle or else at quit.
    @Published private(set) var downloadedVersion: String?
    /// Sparkle's handler that installs the downloaded update and relaunches, without any window.
    private var pendingInstall: (() -> Void)?
    /// True while nothing would be lost by quitting: no game, launch, sign-in or download. Set by the
    /// app delegate once the launcher's models exist; until then an automatic install waits for quit.
    var isIdle: () -> Bool = { false }
    /// The panel that says an update is coming, or was installed (UpdateNotice.swift).
    @Published private(set) var notice: UpdateNotice?
    /// How long the panel warns before the launcher restarts.
    private static let countdownSeconds = 5
    /// The build that ran last, to say so once when a newer one opens.
    private static let lastBuildKey = "lastLaunchedBuild"
    private var countdown: Task<Void, Never>?
    /// Later was chosen: the update waits for quit (or Check for Updates).
    @Published private var postponed = false
    /// The player asked for the update, so it restarts as soon as it can, whatever the automatic setting.
    @Published private var requested = false
    /// The downloaded update restarts nothing by itself.
    var waitsForQuit: Bool { !requested && (postponed || !automaticUpdates) }
    /// The bell's Update was clicked: the found update installs without asking again.
    private var installsWhenFound = false
    /// The update the sheet is downloading.
    private var foundVersion = ""
    /// A silent download failed, so the bell offers the update instead.
    @Published private var silentInstallFailed = false
    private var resignObserver: NSObjectProtocol?
    private var idleTimer: Timer?
    /// Release notes in the launcher's own news shape, published beside the archive.
    @Published private(set) var notes: NewsArticle?
    /// The newer version a silent look at the appcast found, for the notification bell. Nothing is shown or
    /// downloaded for it: the player starts the update from the notifications panel (or Check for Updates).
    @Published private(set) var availableVersion: String?
    /// The version the bell announces: none while an automatic update is on its way, which the countdown will say.
    var announcedVersion: String? {
        let automatic = automaticUpdates && updater?.automaticallyDownloadsUpdates != false
        return automatic && !postponed && !silentInstallFailed ? nil : availableVersion
    }
    private var updater: SPUUpdater?
    private var observation: AnyCancellable?
    private var probeTimer: Timer?
    /// How often an open launcher looks again.
    private static let probeInterval: TimeInterval = 4 * 60 * 60
    private var afterSheetDismissal: (() -> Void)?
    private var dismissalTask: Task<Void, Never>?

    private override init() {
        UserDefaults.standard.register(defaults: [Self.automaticKey: true])
        automaticUpdates = UserDefaults.standard.bool(forKey: Self.automaticKey)
        super.init()
        let previousBuild = UserDefaults.standard.string(forKey: Self.lastBuildKey)
        UserDefaults.standard.set(LauncherRelease.build, forKey: Self.lastBuildKey)
        if let previousBuild, previousBuild.compare(LauncherRelease.build, options: .numeric) == .orderedAscending {
            notice = .updated(name: LauncherRelease.name)
        }
        guard Bundle.main.object(forInfoDictionaryKey: "SUFeedURL") != nil else {
            // A build without an appcast can still show the bell, the panel's row and the update panel (which then
            // installs nothing): BOM_PREVIEW_UPDATE=<version>.
            availableVersion = ProcessInfo.processInfo.environment["BOM_PREVIEW_UPDATE"].flatMap { $0.isEmpty ? nil : $0 }
            if let availableVersion, automaticUpdates { previewNotice(availableVersion) }
            return
        }
        let updater = SPUUpdater(hostBundle: .main, applicationBundle: .main, userDriver: self, delegate: self)
        do { try updater.start() } catch { return }
        self.updater = updater
        // Needs SUAllowsAutomaticUpdates in Info.plist (build_updater.py); Sparkle ignores it otherwise.
        updater.automaticallyDownloadsUpdates = automaticUpdates
        observation = updater.publisher(for: \.canCheckForUpdates).sink { [weak self] canCheck in
            guard let self else { return }
            let first = !self.sparkleCanCheck && canCheck && self.probeTimer == nil
            self.sparkleCanCheck = canCheck
            if first { self.startProbing() }
        }
        // Switching to another app (say, the game) is a good moment: the relaunch goes unnoticed.
        resignObserver = NotificationCenter.default.addObserver(forName: NSApplication.didResignActiveNotification,
                                                                object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.installWhenIdle() }
        }
    }

    /// Look at the appcast without any window: at launch, then every few hours while the launcher is open.
    private func startProbing() {
        probe()
        probeTimer = Timer.scheduledTimer(withTimeInterval: Self.probeInterval, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.probe() }
        }
    }

    private func probe() {
        guard let updater, updater.canCheckForUpdates, !updater.sessionInProgress, !isPresented else { return }
        if automaticUpdates && updater.automaticallyDownloadsUpdates {
            // Sparkle's automatic driver: downloads silently, then asks willInstallUpdateOnQuit below.
            updater.checkForUpdatesInBackground()
        } else {
            updater.checkForUpdateInformation()
        }
    }

    /// True while restarting interrupts nothing: no game or task running, and no sheet or alert open (AppKit
    /// also refuses to quit under one).
    private var canRestart: Bool {
        !isInstalling && !isPresented && isIdle()
            && NSApp.modalWindow == nil && !NSApp.windows.contains { $0.attachedSheet != nil }
    }

    /// The same, once the player asked for the update or automatic updates may install it.
    private var canInstall: Bool { (requested || automaticUpdates && !postponed) && canRestart }

    /// Install the downloaded update if that interrupts nothing: at once behind another app, or after a visible
    /// countdown while the launcher is in front. Otherwise Sparkle installs it when the launcher quits.
    private func installWhenIdle() {
        guard let install = pendingInstall, countdown == nil, canInstall else { return }
        if NSApp.isActive { startCountdown() } else { installPending(install) }
    }

    private func startCountdown() {
        let version = downloadedVersion ?? ""
        countdown = Task { @MainActor [weak self] in
            for seconds in stride(from: Self.countdownSeconds, to: 0, by: -1) {
                // Starting a game or a download, or opening a sheet, calls it off; the idle timer tries again.
                guard let self, self.canInstall else { self?.cancelCountdown(); return }
                self.notice = .countdown(version: version, seconds: seconds)
                do { try await Task.sleep(for: .seconds(1)) } catch { return }
            }
            guard let self, !Task.isCancelled else { return }
            self.installNow()   // looks once more that nothing is running
        }
    }

    /// Stop the countdown and take down its panel; an "updated" one stays.
    private func cancelCountdown() {
        countdown?.cancel()
        countdown = nil
        if case .updated = notice { return }
        notice = nil
    }

    /// The panel's Update Now, and the end of its countdown.
    func installNow() {
        guard let install = pendingInstall, !isInstalling else { return }
        // A game or task can start while the panel is open.
        guard isIdle() else {
            cancelCountdown()
            notice = .blocked(version: downloadedVersion ?? "")
            return
        }
        installPending(install)
    }

    /// The panel's Later: the update installs when the launcher quits.
    func postponeInstall() {
        postponed = true
        requested = false
        cancelCountdown()
    }

    func dismissNotice() { notice = nil }

    private func installPending(_ install: () -> Void) {
        idleTimer?.invalidate()
        idleTimer = nil
        countdown?.cancel()
        countdown = nil
        notice = .restarting(version: downloadedVersion ?? "")
        isInstalling = true
        install()
    }

    private func previewNotice(_ version: String) {
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(2))
            downloadedVersion = version
            pendingInstall = { [weak self] in
                self?.isInstalling = false
                self?.pendingInstall = nil
                self?.downloadedVersion = nil
                Task { @MainActor in
                    try? await Task.sleep(for: .seconds(3))
                    self?.notice = .updated(name: LauncherRelease.name)
                }
            }
            scheduleIdleInstall()
        }
    }

    /// Try now, then keep looking: a game or task may be running at the moment.
    private func scheduleIdleInstall() {
        idleTimer?.invalidate()
        idleTimer = Timer.scheduledTimer(withTimeInterval: 15, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.installWhenIdle() }
        }
        installWhenIdle()
    }

    // MARK: - SPUUpdaterDelegate

    nonisolated func updater(_ updater: SPUUpdater, didFindValidUpdate item: SUAppcastItem) {
        let version = item.releaseName
        Task { @MainActor in
            self.availableVersion = version
            self.silentInstallFailed = false
        }
    }

    nonisolated func updaterDidNotFindUpdate(_ updater: SPUUpdater) {
        Task { @MainActor in self.availableVersion = nil }
    }

    nonisolated func updater(_ updater: SPUUpdater, willInstallUpdateOnQuit item: SUAppcastItem,
                             immediateInstallationBlock immediateInstallHandler: @escaping () -> Void) -> Bool {
        let version = item.releaseName
        MainActor.assumeIsolated {
            downloadedVersion = version
            pendingInstall = immediateInstallHandler
            scheduleIdleInstall()
        }
        // Keep the handler: Sparkle holds this update (and still installs it at quit).
        return true
    }

    /// The silent download or install ended without a restart: take down its panel, and let a later probe try again.
    nonisolated func updater(_ updater: SPUUpdater, didFinishUpdateCycleFor updateCheck: SPUUpdateCheck, error: (any Error)?) {
        let failed = error != nil
        Task { @MainActor in
            self.silentInstallFailed = failed
            guard failed, self.pendingInstall != nil else { return }
            self.requested = false
            self.idleTimer?.invalidate()
            self.idleTimer = nil
            self.pendingInstall = nil
            self.downloadedVersion = nil
            self.isInstalling = false
            self.cancelCountdown()
        }
    }

    var isPresented: Bool { if case .idle = stage { false } else { true } }

    /// Set once Sparkle starts installing, so the quit it sends is allowed through.
    @Published private(set) var isInstalling = false

    /// `installing`: the bell already said which version is out, so its Update button is the only click.
    func check(installing: Bool = false) {
        if pendingInstall != nil {
            // Already downloaded: the countdown, or why it can't restart now.
            guard !isInstalling, countdown == nil else { return }
            requested = true
            postponed = false
            if canRestart { startCountdown() } else { notice = .blocked(version: downloadedVersion ?? "") }
            return
        }
        installsWhenFound = installing
        updater?.checkForUpdates()
    }

    private func finish() {
        dismissalTask?.cancel()
        dismissalTask = nil
        afterSheetDismissal = nil
        stage = .idle
        notes = nil
        isInstalling = false
        installsWhenFound = false
    }

    /// The update the player asked for is downloaded: close the sheet, then count down like an automatic one.
    /// Sparkle keeps the reply, and installs the update by itself if the launcher quits first.
    /// Wait for SwiftUI's actual dismissal, rather than just changing its binding: Sparkle can send the quit
    /// event before the dismissal animation finishes.
    private func installRequested(reply: @escaping (SPUUserUpdateChoice) -> Void) {
        requested = true
        postponed = false
        downloadedVersion = foundVersion
        pendingInstall = { reply(.install) }
        afterSheetDismissal = isPresented ? { [weak self] in self?.restartOrExplain() } : nil
        stage = .idle
        notes = nil
        scheduleIdleInstall()   // also covers a window closed under the sheet, which never dismisses it
    }

    /// A game may have started while the update downloaded: say that it waits.
    private func restartOrExplain() {
        guard pendingInstall != nil, countdown == nil, !isInstalling else { return }
        if canRestart { installWhenIdle() } else { notice = .blocked(version: downloadedVersion ?? "") }
    }

    func updateSheetDidDismiss() {
        guard afterSheetDismissal != nil, dismissalTask == nil else { return }
        dismissalTask = Task { @MainActor [weak self] in
            // SwiftUI's onDismiss can run before AppKit detaches the sheet.
            // Wait for the native modal state too, rather than guessing an
            // animation duration or sending another quit on the same run loop.
            while NSApp.modalWindow != nil || NSApp.windows.contains(where: { $0.attachedSheet != nil }) {
                do { try await Task.sleep(for: .milliseconds(25)) } catch { return }
                guard !Task.isCancelled else { return }
            }
            guard !Task.isCancelled, let self else { return }
            let action = self.afterSheetDismissal
            self.afterSheetDismissal = nil
            self.dismissalTask = nil
            action?()
        }
    }

    /// An open sheet keeps the app in a modal session, where AppKit cancels the
    /// quit Sparkle sends before the delegate even runs. Close it and step aside;
    /// Sparkle's own installer shows the remaining progress.
    private func beginInstalling() {
        isInstalling = true
        stage = .idle
        notes = nil
    }

    private func loadNotes(for item: SUAppcastItem) {
        notes = nil
        // generate_appcast links the HTML notes; the JSON beside it carries the
        // same news entry as structured blocks the launcher can render natively.
        guard let link = item.releaseNotesURL else { return }
        let source = link.deletingPathExtension().appendingPathExtension("json")
        Task { [weak self] in
            guard let data = try? await URLSession.shared.data(from: source).0,
                  let article = try? JSONDecoder().decode(NewsArticle.self, from: data) else { return }
            self?.notes = article
        }
    }

    private func acknowledged(title: String, _ error: any Error) async {
        await withCheckedContinuation { continuation in
            stage = .message(title: title, detail: error.localizedDescription) { continuation.resume() }
        }
        finish()
    }

    // MARK: - SPUUserDriver

    func show(_ request: SPUUpdatePermissionRequest, reply: @escaping (SUUpdatePermissionResponse) -> Void) {
        // Sparkle's scheduled checks stay off: the launcher probes the appcast itself (startProbing),
        // and downloads automatically per General settings → Install updates automatically.
        reply(SUUpdatePermissionResponse(automaticUpdateChecks: false, sendSystemProfile: false))
    }

    func showUserInitiatedUpdateCheck(cancellation: @escaping () -> Void) {
        stage = .checking(cancel: cancellation)
    }

    func showUpdateFound(with appcastItem: SUAppcastItem, state: SPUUserUpdateState, reply: @escaping (SPUUserUpdateChoice) -> Void) {
        notice = nil   // the sheet says it from here
        foundVersion = appcastItem.releaseName
        let installs = installsWhenFound && !appcastItem.isInformationOnlyUpdate
        installsWhenFound = false
        switch state.stage {
        case .installing:
            installRequested(reply: reply)   // downloaded before this launch
        case _ where installs:
            reply(.install)
        default:
            loadNotes(for: appcastItem)
            stage = .found(item: appcastItem, userInitiated: state.userInitiated, reply: reply)
        }
    }

    func showUpdateReleaseNotes(with downloadData: SPUDownloadData) {}

    func showUpdateReleaseNotesFailedToDownloadWithError(_ error: any Error) {}

    func showUpdateNotFoundWithError(_ error: any Error) async {
        await withCheckedContinuation { continuation in
            stage = .message(title: "You are up to date",
                             detail: "Blockintosh " + LauncherRelease.name + " is the newest version available.") { continuation.resume() }
        }
        finish()
    }

    func showUpdaterError(_ error: any Error) async {
        await acknowledged(title: "The update could not be completed", error)
    }

    func showDownloadInitiated(cancellation: @escaping () -> Void) {
        stage = .downloading(received: 0, expected: 0, cancel: cancellation)
    }

    func showDownloadDidReceiveExpectedContentLength(_ expectedContentLength: UInt64) {
        guard case let .downloading(_, _, cancel) = stage else { return }
        stage = .downloading(received: 0, expected: expectedContentLength, cancel: cancel)
    }

    func showDownloadDidReceiveData(ofLength length: UInt64) {
        guard case let .downloading(received, expected, cancel) = stage else { return }
        stage = .downloading(received: received + length, expected: expected, cancel: cancel)
    }

    func showDownloadDidStartExtractingUpdate() { stage = .extracting(progress: 0) }

    func showExtractionReceivedProgress(_ progress: Double) { stage = .extracting(progress: progress) }

    func showReady(toInstallAndRelaunch reply: @escaping (SPUUserUpdateChoice) -> Void) {
        installRequested(reply: reply)
    }

    func showInstallingUpdate(withApplicationTerminated applicationTerminated: Bool, retryTerminatingApplication: @escaping () -> Void) {
        let wasPresented = isPresented
        if !applicationTerminated && wasPresented {
            afterSheetDismissal = retryTerminatingApplication
        }
        beginInstalling()
        if !applicationTerminated && !wasPresented {
            // Recover a quit event rejected before this callback arrived. Sparkle
            // permits this retry and does not repeat the installing callback.
            DispatchQueue.main.async { retryTerminatingApplication() }
        }
    }

    func showUpdateInstalledAndRelaunched(_ relaunched: Bool) async {
        finish()
    }

    func dismissUpdateInstallation() { finish() }
}

extension SUAppcastItem {
    /// The version and build an update brings, as LauncherRelease.name writes the installed one.
    var releaseName: String { LauncherRelease.name(version: displayVersionString, build: versionString) }
}

struct CheckForUpdatesButton: View {
    @ObservedObject private var updater = LauncherUpdater.shared
    var body: some View {
        Button("Check for Updates…") { updater.check() }.disabled(!updater.canCheck)
    }
}
