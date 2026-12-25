import SwiftUI

/// What the launcher says about an automatic update, in a panel over the window (LauncherUpdater.notice).
/// The notification bell already rings while it downloads; the panel waits until there is something to install.
enum UpdateNotice: Equatable {
    /// Downloaded: the launcher restarts when the seconds run out.
    case countdown(version: String, seconds: Int)
    /// The player checked for updates and this one is downloaded, but a restart would interrupt a game or task.
    case blocked(version: String)
    case restarting(version: String)
    /// The first launch of a newer build.
    case updated(name: String)
}

/// Tells the player an automatic update is coming before the launcher restarts, and that it was installed afterwards:
/// a panel in the middle of the window, which dims behind it, in both looks.
struct UpdateNoticeOverlay: View {
    @ObservedObject var updater: LauncherUpdater
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ZStack {
            if let notice = updater.notice {
                Color.black.opacity(0.55)
                    .contentShape(Rectangle())
                    .onTapGesture {
                        switch notice {
                        case .updated, .blocked: updater.dismissNotice()
                        case .countdown, .restarting: break
                        }
                    }
                    .accessibilityHidden(true)
                    .transition(.opacity)
                panel(notice)
                    .transition(reduceMotion ? .opacity : .scale(scale: 0.94).combined(with: .opacity))
            }
        }
        .ignoresSafeArea()
        // Appearing and leaving are animated; the countdown's ticks are not.
        .animation(LauncherMotion.animation(reduceMotion: reduceMotion), value: updater.notice == nil)
        .task(id: updater.notice) {
            guard case .updated = updater.notice else { return }
            do { try await Task.sleep(for: .seconds(6)) } catch { return }
            updater.dismissNotice()
        }
    }

    private func panel(_ notice: UpdateNotice) -> some View {
        VStack(spacing: 20) {
            BedrockMark().frame(width: 48, height: 48).accessibilityHidden(true)
            VStack(spacing: 7) {
                Text(title(notice)).font(.system(size: 18, weight: .bold)).tracking(-0.3).foregroundStyle(LauncherTheme.text)
                Text(detail(notice)).font(.system(size: 12)).monospacedDigit().foregroundStyle(LauncherTheme.muted)
            }.multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
            switch notice {
            case .countdown:
                HStack(spacing: 10) {
                    Button("LATER") { updater.postponeInstall() }.buttonStyle(LauncherButtonStyle(fillWidth: true))
                        .keyboardShortcut(.cancelAction)
                        .help("Install the update when you quit Blockintosh")
                    Button("UPDATE NOW") { updater.installNow() }.buttonStyle(MintButtonStyle(fillWidth: true))
                }
            case .restarting:
                ProgressView().controlSize(.small).frame(height: 34)
            case .updated, .blocked:
                Button("OK") { updater.dismissNotice() }.buttonStyle(MintButtonStyle(fillWidth: true))
                    .keyboardShortcut(.cancelAction)
            }
        }
        .padding(28).frame(width: 360)
        .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(24, 4)))
        .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(24, 4)).strokeBorder(LauncherTheme.border))
        .shadow(color: .black.opacity(0.4), radius: 30, y: 10)
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
    }

    private func title(_ notice: UpdateNotice) -> String {
        switch notice {
        case let .countdown(version, _): "Blockintosh " + version + " is available"
        case let .blocked(version): "Blockintosh " + version + " is ready"
        case let .restarting(version): "Updating to Blockintosh " + version
        case .updated: "Blockintosh was updated"
        }
    }

    private func detail(_ notice: UpdateNotice) -> String {
        switch notice {
        case let .countdown(_, seconds): "Installing and restarting in \(seconds) second\(seconds == 1 ? "" : "s")."
        case .blocked: "It installs once your game or the current task has finished, or when you quit."
        case .restarting: "Blockintosh will reopen in a moment."
        case let .updated(name): "You now have " + name + "."
        }
    }
}
