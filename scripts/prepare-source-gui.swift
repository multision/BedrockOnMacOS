import AppKit
import Darwin
import Foundation

final class PrepareSourceGUI: NSObject, NSApplicationDelegate {
    private let scriptPath: String
    private let initialOptions: [String]
    private var window: NSWindow!
    private var developmentButton: NSButton!
    private var bloodBuildButton: NSButton!
    private var intelButton: NSButton!
    private var languageButton: NSButton!
    private var translationEngineLabel: NSTextField!
    private var translationEnginePopup: NSPopUpButton!
    private var startButton: NSButton!
    private var cancelButton: NSButton!
    private var statusIcon: NSImageView!
    private var statusLabel: NSTextField!
    private var progressIndicator: NSProgressIndicator!
    private var elapsedLabel: NSTextField!
    private var remainingLabel: NSTextField!
    private var elapsedTimer: Foundation.Timer?
    private var buildStartedAt: Date?
    private var currentBuildStage = 0
    private var stageLineBuffer = ""
    private var outputLineStart = 0
    private var pendingCarriageReturn = false
    private var totalProgressWeight = 100
    private var stageWeights = [6, 12, 11, 9, 17, 14, 13, 5, 1, 5, 7]
    private var logView: NSTextView!
    private var process: Process?
    private var outputPipe: Pipe?
    private var inputPipe: Pipe?
    private var copyLogButton: NSButton!
    private var languageAnswer = "Y"
    private var languageAnswerSent = false
    private var promptBuffer = ""
    private var cancelRequested = false

    override init() {
        let arguments = CommandLine.arguments
        scriptPath = arguments.count > 1 ? arguments[1] : ""
        initialOptions = arguments.count > 2 ? Array(arguments.dropFirst(2)) : []
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard !scriptPath.isEmpty else {
            showError("The prepare_source.sh path was not provided.")
            NSApp.terminate(nil)
            return
        }

        NSApp.setActivationPolicy(.regular)
        buildWindow()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard process != nil else { return .terminateNow }
        let alert = NSAlert()
        alert.messageText = "Preparation is still running"
        alert.informativeText = "Keep this window open until the build finishes."
        alert.addButton(withTitle: "Keep Running")
        alert.runModal()
        return .terminateCancel
    }

    private func buildWindow() {
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 940, height: 740),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Prepare Blockintosh"
        window.minSize = NSSize(width: 820, height: 650)
        window.center()

        let root = NSView()
        window.contentView = root

        let icon = NSImageView()
        icon.image = NSImage(systemSymbolName: "hammer.fill", accessibilityDescription: "Build")?
            .withSymbolConfiguration(NSImage.SymbolConfiguration(pointSize: 29, weight: .medium))
        icon.contentTintColor = .controlAccentColor
        icon.translatesAutoresizingMaskIntoConstraints = false

        let heading = NSTextField(labelWithString: "Prepare source and build the app")
        heading.font = .systemFont(ofSize: 23, weight: .semibold)
        let description = NSTextField(wrappingLabelWithString:
            "Select build options, then watch the live build log. Preparation downloads and compiles the project’s pinned dependencies.")
        description.font = .systemFont(ofSize: 13)
        description.textColor = .secondaryLabelColor
        let headingStack = NSStackView(views: [heading, description])
        headingStack.orientation = .vertical
        headingStack.alignment = .leading
        headingStack.spacing = 5
        headingStack.translatesAutoresizingMaskIntoConstraints = false

        let separator = NSBox()
        separator.boxType = .separator
        separator.translatesAutoresizingMaskIntoConstraints = false

        developmentButton = NSButton(checkboxWithTitle: "Build the development app", target: nil, action: nil)
        developmentButton.state = initialOptions.contains("--development") || initialOptions.contains("--developement") ? .on : .off
        bloodBuildButton = NSButton(checkboxWithTitle: "Build App in Blood language (experimental)", target: nil, action: nil)
        bloodBuildButton.state = initialOptions.contains("--blood-build") ? .on : .off
        intelButton = NSButton(checkboxWithTitle: "Also build the Intel app", target: nil, action: nil)
        intelButton.state = initialOptions.contains("--intel") ? .on : .off
        languageButton = NSButton(checkboxWithTitle: "Update and verify all language tables", target: nil, action: nil)
        languageButton.state = initialOptions.contains("--skip-language-tables") ? .off : .on
        translationEngineLabel = NSTextField(labelWithString: "Language translation engine")
        translationEngineLabel.font = .systemFont(ofSize: 12, weight: .medium)
        translationEnginePopup = NSPopUpButton(frame: .zero, pullsDown: false)
        translationEnginePopup.addItems(withTitles: [
            "Apple Translate (native, with Argos fallback)",
            "ArgosTranslate (faster)"
        ])
        for (index, option) in initialOptions.enumerated() {
            let requestedEngine: String?
            if option == "--translation-engine", initialOptions.indices.contains(index + 1) {
                requestedEngine = initialOptions[index + 1]
            } else if option.hasPrefix("--translation-engine=") {
                requestedEngine = String(option.dropFirst("--translation-engine=".count))
            } else {
                requestedEngine = nil
            }
            if requestedEngine == "argos" {
                translationEnginePopup.selectItem(at: 1)
            }
        }

        let optionsBox = NSBox()
        optionsBox.title = "Build options"
        optionsBox.boxType = .primary
        optionsBox.titlePosition = .atTop
        optionsBox.contentViewMargins = NSSize(width: 14, height: 10)
        optionsBox.translatesAutoresizingMaskIntoConstraints = false
        let optionsContent = NSView()
        optionsBox.contentView = optionsContent
        for button in [developmentButton!, bloodBuildButton!, intelButton!, languageButton!] {
            button.translatesAutoresizingMaskIntoConstraints = false
            optionsContent.addSubview(button)
        }
        translationEngineLabel.translatesAutoresizingMaskIntoConstraints = false
        translationEnginePopup.translatesAutoresizingMaskIntoConstraints = false
        optionsContent.addSubview(translationEngineLabel)
        optionsContent.addSubview(translationEnginePopup)

        startButton = NSButton(title: "Start preparation", target: self, action: #selector(startBuild))
        startButton.bezelStyle = .rounded
        startButton.keyEquivalent = "\r"
        startButton.translatesAutoresizingMaskIntoConstraints = false
        cancelButton = NSButton(title: "Cancel build", target: self, action: #selector(cancelBuild))
        cancelButton.bezelStyle = .rounded
        cancelButton.isEnabled = false
        cancelButton.translatesAutoresizingMaskIntoConstraints = false

        statusIcon = NSImageView()
        statusIcon.image = NSImage(systemSymbolName: "circle.dashed", accessibilityDescription: "Ready")
        statusIcon.contentTintColor = .secondaryLabelColor
        statusIcon.translatesAutoresizingMaskIntoConstraints = false
        statusLabel = NSTextField(labelWithString: "Ready to build")
        statusLabel.font = .systemFont(ofSize: 12, weight: .medium)
        statusLabel.textColor = .secondaryLabelColor
        statusLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        statusLabel.translatesAutoresizingMaskIntoConstraints = false

        progressIndicator = NSProgressIndicator()
        progressIndicator.style = .bar
        progressIndicator.isIndeterminate = true
        progressIndicator.controlSize = .small
        progressIndicator.isDisplayedWhenStopped = false
        progressIndicator.isHidden = true
        progressIndicator.translatesAutoresizingMaskIntoConstraints = false

        elapsedLabel = NSTextField(labelWithString: "Time Elapsed: 00:00:00")
        elapsedLabel.font = .monospacedDigitSystemFont(ofSize: 11, weight: .regular)
        elapsedLabel.textColor = .secondaryLabelColor
        elapsedLabel.translatesAutoresizingMaskIntoConstraints = false
        remainingLabel = NSTextField(labelWithString: "Time Remaining: Estimating…")
        remainingLabel.font = .monospacedDigitSystemFont(ofSize: 11, weight: .regular)
        remainingLabel.textColor = .secondaryLabelColor
        remainingLabel.alignment = .right
        remainingLabel.translatesAutoresizingMaskIntoConstraints = false

        let outputTitle = NSTextField(labelWithString: "Build output")
        outputTitle.font = .systemFont(ofSize: 14, weight: .semibold)
        outputTitle.translatesAutoresizingMaskIntoConstraints = false
        let outputSubtitle = NSTextField(labelWithString: "Live standard output and errors")
        outputSubtitle.font = .systemFont(ofSize: 11)
        outputSubtitle.textColor = .secondaryLabelColor
        outputSubtitle.translatesAutoresizingMaskIntoConstraints = false
        outputSubtitle.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        copyLogButton = NSButton(title: "Copy log", target: self, action: #selector(copyLog))
        copyLogButton.bezelStyle = .rounded
        copyLogButton.controlSize = .small
        copyLogButton.isEnabled = false
        copyLogButton.translatesAutoresizingMaskIntoConstraints = false

        logView = NSTextView()
        logView.isEditable = false
        logView.isSelectable = true
        logView.drawsBackground = true
        logView.backgroundColor = .textBackgroundColor
        logView.textColor = .textColor
        logView.insertionPointColor = .textColor
        logView.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        logView.textContainerInset = NSSize(width: 12, height: 10)
        logView.string = "Build output will appear here.\n"
        logView.minSize = .zero
        logView.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: CGFloat.greatestFiniteMagnitude)
        logView.textContainer?.containerSize = NSSize(width: 900, height: CGFloat.greatestFiniteMagnitude)
        logView.textContainer?.widthTracksTextView = true
        logView.isVerticallyResizable = true
        logView.isHorizontallyResizable = false
        logView.autoresizingMask = [.width]

        let scrollView = NSScrollView()
        scrollView.hasVerticalScroller = true
        scrollView.autohidesScrollers = true
        scrollView.borderType = .lineBorder
        scrollView.drawsBackground = true
        scrollView.backgroundColor = .textBackgroundColor
        scrollView.contentView.drawsBackground = true
        scrollView.contentView.backgroundColor = .textBackgroundColor
        scrollView.documentView = logView
        scrollView.translatesAutoresizingMaskIntoConstraints = false

        root.addSubview(icon)
        root.addSubview(headingStack)
        root.addSubview(separator)
        root.addSubview(optionsBox)
        root.addSubview(startButton)
        root.addSubview(cancelButton)
        root.addSubview(statusIcon)
        root.addSubview(statusLabel)
        root.addSubview(progressIndicator)
        root.addSubview(elapsedLabel)
        root.addSubview(remainingLabel)
        root.addSubview(outputTitle)
        root.addSubview(outputSubtitle)
        root.addSubview(copyLogButton)
        root.addSubview(scrollView)

        NSLayoutConstraint.activate([
            icon.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 24),
            icon.centerYAnchor.constraint(equalTo: headingStack.centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: 42),
            icon.heightAnchor.constraint(equalToConstant: 42),
            headingStack.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: 16),
            headingStack.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -24),
            headingStack.topAnchor.constraint(equalTo: root.topAnchor, constant: 24),
            description.widthAnchor.constraint(equalTo: headingStack.widthAnchor),

            separator.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 24),
            separator.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -24),
            separator.topAnchor.constraint(equalTo: headingStack.bottomAnchor, constant: 18),

            optionsBox.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 24),
            optionsBox.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -24),
            optionsBox.topAnchor.constraint(equalTo: separator.bottomAnchor, constant: 18),
            optionsBox.heightAnchor.constraint(equalToConstant: 184),
            developmentButton.leadingAnchor.constraint(equalTo: optionsContent.leadingAnchor, constant: 4),
            developmentButton.topAnchor.constraint(equalTo: optionsContent.topAnchor, constant: 4),
            intelButton.leadingAnchor.constraint(equalTo: developmentButton.leadingAnchor),
            intelButton.topAnchor.constraint(equalTo: developmentButton.bottomAnchor, constant: 8),
            languageButton.leadingAnchor.constraint(equalTo: developmentButton.leadingAnchor),
            languageButton.topAnchor.constraint(equalTo: intelButton.bottomAnchor, constant: 8),
            bloodBuildButton.leadingAnchor.constraint(equalTo: developmentButton.leadingAnchor),
            bloodBuildButton.topAnchor.constraint(equalTo: languageButton.bottomAnchor, constant: 8),
            translationEngineLabel.leadingAnchor.constraint(equalTo: developmentButton.leadingAnchor),
            translationEngineLabel.topAnchor.constraint(equalTo: bloodBuildButton.bottomAnchor, constant: 12),
            translationEngineLabel.centerYAnchor.constraint(equalTo: translationEnginePopup.centerYAnchor),
            translationEnginePopup.leadingAnchor.constraint(equalTo: translationEngineLabel.trailingAnchor, constant: 12),
            translationEnginePopup.trailingAnchor.constraint(lessThanOrEqualTo: optionsContent.trailingAnchor, constant: -4),
            translationEnginePopup.topAnchor.constraint(equalTo: bloodBuildButton.bottomAnchor, constant: 7),
            translationEnginePopup.bottomAnchor.constraint(lessThanOrEqualTo: optionsContent.bottomAnchor, constant: -4),

            startButton.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 24),
            startButton.topAnchor.constraint(equalTo: optionsBox.bottomAnchor, constant: 16),
            startButton.heightAnchor.constraint(equalToConstant: 32),
            cancelButton.leadingAnchor.constraint(equalTo: startButton.trailingAnchor, constant: 9),
            cancelButton.centerYAnchor.constraint(equalTo: startButton.centerYAnchor),
            statusLabel.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -24),
            statusLabel.centerYAnchor.constraint(equalTo: startButton.centerYAnchor),
            statusIcon.trailingAnchor.constraint(equalTo: statusLabel.leadingAnchor, constant: -7),
            statusIcon.centerYAnchor.constraint(equalTo: statusLabel.centerYAnchor),
            statusIcon.widthAnchor.constraint(equalToConstant: 16),
            statusIcon.heightAnchor.constraint(equalToConstant: 16),

            progressIndicator.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 24),
            progressIndicator.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -24),
            progressIndicator.topAnchor.constraint(equalTo: startButton.bottomAnchor, constant: 11),
            progressIndicator.heightAnchor.constraint(equalToConstant: 8),
            elapsedLabel.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 24),
            elapsedLabel.topAnchor.constraint(equalTo: progressIndicator.bottomAnchor, constant: 6),
            remainingLabel.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -24),
            remainingLabel.topAnchor.constraint(equalTo: progressIndicator.bottomAnchor, constant: 6),

            outputTitle.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 24),
            outputTitle.topAnchor.constraint(equalTo: elapsedLabel.bottomAnchor, constant: 12),
            outputSubtitle.leadingAnchor.constraint(equalTo: outputTitle.trailingAnchor, constant: 9),
            outputSubtitle.trailingAnchor.constraint(lessThanOrEqualTo: copyLogButton.leadingAnchor, constant: -10),
            outputSubtitle.centerYAnchor.constraint(equalTo: outputTitle.centerYAnchor),
            copyLogButton.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -24),
            copyLogButton.centerYAnchor.constraint(equalTo: outputTitle.centerYAnchor),

            scrollView.leadingAnchor.constraint(equalTo: root.leadingAnchor, constant: 24),
            scrollView.trailingAnchor.constraint(equalTo: root.trailingAnchor, constant: -24),
            scrollView.topAnchor.constraint(equalTo: outputTitle.bottomAnchor, constant: 10),
            scrollView.bottomAnchor.constraint(equalTo: root.bottomAnchor, constant: -22)
        ])
    }

    @objc private func startBuild() {
        guard process == nil else { return }
        if developmentButton.state == .on && bloodBuildButton.state == .on {
            showError("The experimental Blood app requires a packaged app. Uncheck the development-app option to build it.")
            return
        }
        cancelRequested = false
        languageAnswer = languageButton.state == .on ? "Y" : "N"
        languageAnswerSent = false
        promptBuffer = ""
        stageLineBuffer = ""
        outputLineStart = 0
        pendingCarriageReturn = false
        currentBuildStage = 0
        stageWeights = [6, 12, 11, 9, 17, 14, 13, 5, 1, 5, 7]
        if bloodBuildButton.state == .on { stageWeights.append(25) }
        if intelButton.state == .on { stageWeights.append(15) }
        totalProgressWeight = stageWeights.reduce(0, +)
        buildStartedAt = Date()
        elapsedTimer?.invalidate()
        updateTimerDisplay(remainingOverride: "Estimating…")
        logView.string = ""
        copyLogButton.isEnabled = false
        updateStatus("Preparing…", symbol: "gearshape.fill", color: .controlAccentColor)
        progressIndicator.isHidden = false
        progressIndicator.startAnimation(nil)
        startButton.isEnabled = false
        cancelButton.isEnabled = true
        developmentButton.isEnabled = false
        bloodBuildButton.isEnabled = false
        intelButton.isEnabled = false
        languageButton.isEnabled = false
        translationEnginePopup.isEnabled = false
        window.standardWindowButton(.closeButton)?.isEnabled = false

        var arguments = [scriptPath]
        if developmentButton.state == .on { arguments.append("--development") }
        if bloodBuildButton.state == .on { arguments.append("--blood-build") }
        if intelButton.state == .on { arguments.append("--intel") }
        let translationEngine = translationEnginePopup.indexOfSelectedItem == 1 ? "argos" : "apple"
        arguments.append("--translation-engine=\(translationEngine)")

        let task = Process()
        let pipe = Pipe()
        let input = Pipe()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        task.arguments = [
            "python3", "-c",
            "import os, sys; os.setpgid(0, 0); os.execv('/bin/bash', ['/bin/bash'] + sys.argv[1:])"
        ] + arguments
        var environment = ProcessInfo.processInfo.environment
        environment["PREPARE_SOURCE_GUI"] = "1"
        task.environment = environment
        task.standardInput = input
        task.standardOutput = pipe
        task.standardError = pipe
        task.terminationHandler = { [weak self] finishedTask in
            DispatchQueue.main.async {
                self?.finishBuild(exitCode: finishedTask.terminationStatus)
            }
        }
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard !data.isEmpty else {
                handle.readabilityHandler = nil
                return
            }
            let text = String(decoding: data, as: UTF8.self)
            DispatchQueue.main.async {
                self?.appendOutput(text)
            }
        }

        process = task
        outputPipe = pipe
        inputPipe = input
        do {
            try task.run()
            elapsedTimer = Foundation.Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
                self?.updateTimerDisplay()
            }
        } catch {
            process = nil
            elapsedTimer?.invalidate()
            elapsedTimer = nil
            updateTimerDisplay(remainingOverride: "—")
            outputPipe?.fileHandleForReading.readabilityHandler = nil
            outputPipe = nil
            try? inputPipe?.fileHandleForWriting.close()
            inputPipe = nil
            progressIndicator.stopAnimation(nil)
            progressIndicator.isHidden = true
            updateStatus("Could not start preparation.", symbol: "exclamationmark.triangle.fill", color: .systemRed)
            showError("Could not start prepare_source.sh: \(error.localizedDescription)")
            restoreControls()
        }
    }

    @objc private func cancelBuild() {
        guard let task = process else { return }
        cancelRequested = true
        cancelButton.isEnabled = false
        cancelButton.title = "Cancelling…"
        updateStatus("Stopping the build…", symbol: "xmark.circle.fill", color: .systemOrange)

        let processGroup = task.processIdentifier
        if Darwin.kill(-processGroup, SIGTERM) != 0 {
            task.terminate()
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + 5) {
            if task.isRunning {
                _ = Darwin.kill(-processGroup, SIGKILL)
            }
        }
    }

    private func appendOutput(_ text: String) {
        guard let storage = logView.textStorage else { return }
        let followOutput = logView.bounds.maxY - logView.visibleRect.maxY < 40
        let attributes: [NSAttributedString.Key: Any] = [
            .foregroundColor: NSColor.textColor,
            .font: NSFont.monospacedSystemFont(ofSize: 11, weight: .regular)
        ]
        consumeProgressMarkers(text)
        appendTerminalOutput(text, to: storage, attributes: attributes)
        if !languageAnswerSent {
            promptBuffer = String((promptBuffer + text).suffix(256))
            if promptBuffer.contains("Do you want to check & verify Language tables are up-to-date? [Y/n]") {
                languageAnswerSent = true
                let response = languageAnswer + "\n"
                appendTerminalOutput(response, to: storage, attributes: attributes)
                do {
                    try inputPipe?.fileHandleForWriting.write(contentsOf: Data(response.utf8))
                    try inputPipe?.fileHandleForWriting.close()
                    inputPipe = nil
                } catch {
                    appendTerminalOutput("\n[Could not send the language-table choice.]\n", to: storage, attributes: attributes)
                    cancelBuild()
                }
            }
        }
        copyLogButton.isEnabled = !logView.string.isEmpty
        if followOutput {
            let end = logView.string.utf16.count
            logView.scrollRangeToVisible(NSRange(location: end, length: 0))
        }
    }

    /// Carriage returns redraw the active terminal line (for example, curl's progress meter)
    /// instead of turning every refresh into another permanent log line.
    private func appendTerminalOutput(_ text: String, to storage: NSTextStorage,
                                      attributes: [NSAttributedString.Key: Any]) {
        guard !text.isEmpty else { return }
        storage.beginEditing()
        defer { storage.endEditing() }

        let scalars = Array(text.unicodeScalars)
        var index = 0
        var run = ""
        if pendingCarriageReturn {
            pendingCarriageReturn = false
            if scalars.first == "\n" {
                storage.append(NSAttributedString(string: "\n", attributes: attributes))
                outputLineStart = storage.length
                index = 1
            } else {
                let length = storage.length - outputLineStart
                if length > 0 { storage.deleteCharacters(in: NSRange(location: outputLineStart, length: length)) }
            }
        }

        while index < scalars.count {
            let scalar = scalars[index]
            if scalar == "\r" || scalar == "\n" {
                if !run.isEmpty {
                    storage.append(NSAttributedString(string: run, attributes: attributes))
                    run.removeAll(keepingCapacity: true)
                }
                let next = index + 1
                if scalar == "\r", next == scalars.count {
                    pendingCarriageReturn = true
                    index = next
                } else if scalar == "\r", scalars[next] == "\n" {
                    storage.append(NSAttributedString(string: "\n", attributes: attributes))
                    outputLineStart = storage.length
                    index = next + 1
                } else if scalar == "\r" {
                    let length = storage.length - outputLineStart
                    if length > 0 { storage.deleteCharacters(in: NSRange(location: outputLineStart, length: length)) }
                    index = next
                } else {
                    storage.append(NSAttributedString(string: "\n", attributes: attributes))
                    outputLineStart = storage.length
                    index = next
                }
            } else {
                run.unicodeScalars.append(scalar)
                index += 1
            }
        }
        if !run.isEmpty { storage.append(NSAttributedString(string: run, attributes: attributes)) }
    }

    private func consumeProgressMarkers(_ text: String) {
        stageLineBuffer += text
        let lines = stageLineBuffer.components(separatedBy: .newlines)
        stageLineBuffer = lines.last ?? ""
        for line in lines.dropLast() where line.hasPrefix("==> ") {
            let stageText = line.dropFirst(4).prefix { $0.isNumber }
            if let stage = Int(stageText), stage >= 1, stage <= stageWeights.count {
                currentBuildStage = stage
                updateTimerDisplay()
            }
        }
    }

    private func updateTimerDisplay(remainingOverride: String? = nil) {
        guard let buildStartedAt else { return }
        let elapsed = max(0, Int(Date().timeIntervalSince(buildStartedAt)))
        elapsedLabel.stringValue = "Time Elapsed: \(formatDuration(elapsed))"

        let remainingText: String
        if let remainingOverride {
            remainingText = remainingOverride
        } else if currentBuildStage > 1 {
            let completedWeight = stageWeights.prefix(currentBuildStage - 1).reduce(0, +)
            if completedWeight > 0 {
                let remaining = max(0, elapsed * (totalProgressWeight - completedWeight) / completedWeight)
                remainingText = formatDuration(remaining)
            } else {
                remainingText = "Estimating…"
            }
        } else {
            remainingText = "Estimating…"
        }
        remainingLabel.stringValue = "Time Remaining: \(remainingText)"
    }

    private func formatDuration(_ seconds: Int) -> String {
        String(format: "%02d:%02d:%02d", seconds / 3600, (seconds % 3600) / 60, seconds % 60)
    }

    @objc private func copyLog() {
        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        guard pasteboard.setString(logView.string, forType: .string) else { return }
        copyLogButton.title = "Copied"
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in
            self?.copyLogButton.title = "Copy log"
        }
    }

    private func finishBuild(exitCode: Int32) {
        outputPipe?.fileHandleForReading.readabilityHandler = nil
        outputPipe = nil
        try? inputPipe?.fileHandleForWriting.close()
        inputPipe = nil
        process = nil
        elapsedTimer?.invalidate()
        elapsedTimer = nil
        progressIndicator.stopAnimation(nil)
        progressIndicator.isHidden = true
        updateTimerDisplay(remainingOverride: cancelRequested || exitCode != 0 ? "—" : "00:00:00")
        if cancelRequested {
            updateStatus("Preparation cancelled.", symbol: "xmark.circle.fill", color: .systemOrange)
        } else if exitCode == 0 {
            updateStatus("Preparation completed successfully.", symbol: "checkmark.circle.fill", color: .systemGreen)
        } else {
            updateStatus("Preparation failed (exit code \(exitCode)).", symbol: "exclamationmark.triangle.fill", color: .systemRed)
        }
        startButton.title = "Run again"
        restoreControls()
    }

    private func updateStatus(_ text: String, symbol: String, color: NSColor) {
        statusLabel.stringValue = text
        statusIcon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: text)
        statusIcon.contentTintColor = color
    }

    private func restoreControls() {
        startButton.isEnabled = true
        cancelButton.isEnabled = false
        cancelButton.title = "Cancel build"
        developmentButton.isEnabled = true
        bloodBuildButton.isEnabled = true
        intelButton.isEnabled = true
        languageButton.isEnabled = true
        translationEnginePopup.isEnabled = true
        window.standardWindowButton(.closeButton)?.isEnabled = true
    }

    private func showError(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "Prepare Blockintosh"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "OK")
        alert.runModal()
    }
}

let application = NSApplication.shared
let delegate = PrepareSourceGUI()
application.delegate = delegate
application.run()
