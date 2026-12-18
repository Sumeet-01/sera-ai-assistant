import AppKit
import AVFoundation
import ApplicationServices
import Foundation

// MARK: - Config

let backendBase = (ProcessInfo.processInfo.environment["DONNA_BACKEND_URL"] ?? "http://localhost:8000")
let devUserID = "00000000-0000-0000-0000-000000000001"

// MARK: - Owner check (mirrors the strict rule: enrolled + recently seen)

struct OwnerStatus: Decodable {
    let enrolled: Bool
    let owner_recently_seen: Bool?
    let last_owner_seen_at: Double?
}

func fetchOwnerStatusSync(timeout: TimeInterval = 4) -> OwnerStatus? {
    let sem = DispatchSemaphore(value: 0)
    var result: OwnerStatus?
    let url = URL(string: "\(backendBase)/api/v1/owner-face/status")!
    var req = URLRequest(url: url, timeoutInterval: timeout)
    if let token = ProcessInfo.processInfo.environment["DONNA_API_TOKEN"], !token.isEmpty {
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    }
    URLSession.shared.dataTask(with: req) { data, _, _ in
        if let data, let decoded = try? JSONDecoder().decode(OwnerStatus.self, from: data) {
            result = decoded
        }
        sem.signal()
    }.resume()
    _ = sem.wait(timeout: .now() + timeout + 1)
    return result
}

func ownerAllowedSync() -> Bool {
    guard let st = fetchOwnerStatusSync(), st.enrolled else { return false }
    if let recent = st.owner_recently_seen { return recent }
    guard let seen = st.last_owner_seen_at else { return false }
    return Date().timeIntervalSince1970 - seen <= 60
}

// MARK: - Pill panel (Hex-style floating capsule, top-centre)

final class PillView: NSView {
    var level: Double = 0.1
    var tint: NSColor = .white
    override func draw(_ dirtyRect: NSRect) {
        let rect = bounds.insetBy(dx: 0.5, dy: 0.5)
        let path = NSBezierPath(roundedRect: rect, xRadius: rect.height / 2, yRadius: rect.height / 2)
        NSColor(calibratedWhite: 0.05, alpha: 0.88).setFill()
        path.fill()
        NSColor(white: 1, alpha: 0.16).setStroke()
        path.lineWidth = 1
        path.stroke()
        // dot-matrix waveform bars
        let cols = 17
        let w = bounds.width - 20
        let t = Date().timeIntervalSinceReferenceDate * 6
        tint.setFill()
        for i in 0..<cols {
            let wave = 0.5 + 0.5 * sin(t + Double(i) * 0.75)
            let amp = (0.22 + level * 0.95) * (0.45 + wave * 0.55)
            let h = 2.2 + amp * (bounds.height * 0.58)
            let x = 10 + CGFloat(i) * (w / CGFloat(cols - 1))
            let bar = NSBezierPath(roundedRect: NSRect(x: x - 1.3, y: (bounds.height - h) / 2, width: 2.6, height: h),
                                   xRadius: 1.3, yRadius: 1.3)
            bar.fill()
        }
    }
}

final class PillController {
    let panel: NSPanel
    let pillView = PillView(frame: NSRect(x: 0, y: 0, width: 128, height: 30))
    private var timer: Timer?
    private var recorder: AVAudioRecorder?

    init() {
        panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 128, height: 30),
                        styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: false)
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        pillView.wantsLayer = true
        panel.contentView = pillView
        panel.setFrameOrigin(NSPoint(x: (NSScreen.main?.frame.midX ?? 800) - 64,
                                     y: (NSScreen.main?.frame.maxY ?? 800) - 52))
    }

    func show(tint: NSColor = .white) {
        pillView.tint = tint
        panel.orderFrontRegardless()
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 0.08, repeats: true) { [weak self] _ in
            guard let self else { return }
            if let rec = self.recorder, rec.isRecording {
                rec.updateMeters()
                let db = rec.averagePower(forChannel: 0)
                let lin = pow(10.0, db / 20.0) * 3.0
                self.pillView.level = min(1.0, max(0.08, Double(lin)))
            } else {
                self.pillView.level = 0.25 + 0.15 * sin(Date().timeIntervalSinceReferenceDate * 3)
            }
            self.pillView.needsDisplay = true
        }
    }

    func hide() {
        timer?.invalidate()
        timer = nil
        panel.orderOut(nil)
    }

    func flashDenied() {
        pillView.tint = NSColor(calibratedRed: 1, green: 0.45, blue: 0.45, alpha: 1)
        show(tint: NSColor(calibratedRed: 1, green: 0.45, blue: 0.45, alpha: 1))
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.9) { [weak self] in self?.hide() }
    }
}

// MARK: - Audio recording

final class Recorder {
    private var recorder: AVAudioRecorder?
    var meteringRecorder: AVAudioRecorder? { recorder }
    private(set) var fileURL: URL?

    func start(onMeter: ((AVAudioRecorder) -> Void)? = nil) -> Bool {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("donna-\(UUID().uuidString).m4a")
        let settings: [String: Any] = [
            AVFormatIDKey: Int(kAudioFormatMPEG4AAC),
            AVSampleRateKey: 16000.0,
            AVNumberOfChannelsKey: 1,
            AVEncoderBitRateKey: 64000,
            AVLinearPCMBitDepthKey: 16,
        ]
        do {
            recorder = try AVAudioRecorder(url: url, settings: settings)
            recorder?.isMeteringEnabled = true
            fileURL = url
            return recorder?.record() == true
        } catch {
            fputs("record failed: \(error)\n", stderr)
            return false
        }
    }

    func stop() -> URL? {
        recorder?.stop()
        let url = fileURL
        recorder = nil
        return url
    }
}

extension PillController {
    func attachRecorder(_ r: AVAudioRecorder?) { recorder = r }
}

// MARK: - Networking (localhost backend only)

func multipartAudio(fileURL: URL, language: String) -> (Data, String)? {
    guard let fileData = try? Data(contentsOf: fileURL) else { return nil }
    let boundary = "Boundary-\(UUID().uuidString)"
    var body = Data()
    func add(_ s: String) { body.append(s.data(using: .utf8)!) }
    add("--\(boundary)\r\n")
    add("Content-Disposition: form-data; name=\"file\"; filename=\"dictation.m4a\"\r\n")
    add("Content-Type: audio/mp4\r\n\r\n")
    body.append(fileData)
    add("\r\n--\(boundary)\r\n")
    add("Content-Disposition: form-data; name=\"language\"\r\n\r\n")
    add("\(language)\r\n")
    add("--\(boundary)--\r\n")
    return (body, boundary)
}

func authHeaders(_ req: inout URLRequest) {
    if let token = ProcessInfo.processInfo.environment["DONNA_API_TOKEN"], !token.isEmpty {
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    }
}

func transcribeSync(audioURL: URL) -> String? {
    guard let (body, boundary) = multipartAudio(fileURL: audioURL, language: "hi") else { return nil }
    let sem = DispatchSemaphore(value: 0)
    var out: String?
    var req = URLRequest(url: URL(string: "\(backendBase)/api/v1/perception/stt")!, timeoutInterval: 60)
    req.httpMethod = "POST"
    req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
    authHeaders(&req)
    req.httpBody = body
    URLSession.shared.dataTask(with: req) { data, _, _ in
        if let data,
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let text = obj["text"] as? String, !text.trimmingCharacters(in: .whitespaces).isEmpty {
            out = text
        }
        sem.signal()
    }.resume()
    _ = sem.wait(timeout: .now() + 65)
    return out
}

func chatSync(text: String, sessionID: String) -> String? {
    let sem = DispatchSemaphore(value: 0)
    var out: String?
    var req = URLRequest(url: URL(string: "\(backendBase)/api/v1/chat")!, timeoutInterval: 120)
    req.httpMethod = "POST"
    req.setValue("application/json", forHTTPHeaderField: "Content-Type")
    authHeaders(&req)
    let payload: [String: Any] = [
        "message": text, "session_id": sessionID, "user_id": devUserID,
        "persona": "donna", "language": "hinglish",
    ]
    req.httpBody = try? JSONSerialization.data(withJSONObject: payload)
    URLSession.shared.dataTask(with: req) { data, _, _ in
        if let data,
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let resp = obj["response"] as? String {
            out = resp
        }
        sem.signal()
    }.resume()
    _ = sem.wait(timeout: .now() + 125)
    return out
}

func speakSync(text: String) {
    let sem = DispatchSemaphore(value: 0)
    var req = URLRequest(url: URL(string: "\(backendBase)/api/v1/perception/tts/sync")!, timeoutInterval: 90)
    req.httpMethod = "POST"
    req.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
    authHeaders(&req)
    func esc(_ s: String) -> String {
        s.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? s
    }
    req.httpBody = "text=\(esc(text))&persona=donna&language=hinglish".data(using: .utf8)
    URLSession.shared.dataTask(with: req) { data, _, _ in
        if let data,
           let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let dataURI = obj["audio"] as? String,
           let comma = dataURI.firstIndex(of: ","),
           let wav = Data(base64Encoded: String(dataURI[dataURI.index(after: comma)...])) {
            let player = try? AVAudioPlayer(data: wav)
            player?.prepareToPlay()
            player?.play()
            while player?.isPlaying == true { Thread.sleep(forTimeInterval: 0.1) }
        }
        sem.signal()
    }.resume()
    _ = sem.wait(timeout: .now() + 175)
}

// MARK: - Paste at cursor (clipboard + simulated ⌘V, previous content restored)

func pasteAtCursor(_ text: String) {
    let pb = NSPasteboard.general
    let previous = pb.string(forType: .string)
    pb.clearContents()
    pb.setString(text, forType: .string)
    func postKey(keyCode: CGKeyCode, flags: CGEventFlags, down: Bool) {
        let ev = CGEvent(keyboardEventSource: nil, virtualKey: keyCode, keyDown: down)
        ev?.flags = flags
        ev?.post(tap: .cgSessionEventTap)
    }
    // Cmd+V (virtual key 9 = 'v')
    postKey(keyCode: 9, flags: .maskCommand, down: true)
    postKey(keyCode: 9, flags: .maskCommand, down: false)
    if let previous {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.8) {
            // restore only if nobody else replaced our pasted text meanwhile
            if pb.string(forType: .string) == text {
                pb.clearContents()
                pb.setString(previous, forType: .string)
            }
        }
    }
}

// MARK: - Companion controller (Option-key state machine)

final class Companion {
    let pill = PillController()
    let recorder = Recorder()
    var sessionID = UUID().uuidString
    private var optionDown = false
    private var downAt: Date?
    private var lastTapUpAt: Date?
    private var pendingPasteTimer: Timer?
    private var recordingMode: String? // "dictation" | "talk"
    private var talkActive = false
    private var talkStyle: String? // "push" (release sends) | "toggle" (next press sends)
    // Cached owner verdict so a ⌥ press decides instantly (no network wait
    // on the keydown path). Refreshed async every 15s + after each use.
    private var ownerCache: Bool?
    private var ownerCacheAt = Date.distantPast
    // Default gesture: press ⌥, speak, release -> command goes to DONNA bot.
    // "dictation" mode pastes at cursor instead (menu toggle).
    var mode: String {
        get { UserDefaults.standard.string(forKey: "donna_companion_mode") ?? "talk" }
        set { UserDefaults.standard.set(newValue, forKey: "donna_companion_mode") }
    }

    func refreshOwnerCacheAsync() {
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let ok = ownerAllowedSync()
            DispatchQueue.main.async {
                self?.ownerCache = ok
                self?.ownerCacheAt = Date()
            }
        }
    }

    func ownerAllowedCached() -> Bool {
        if Date().timeIntervalSince(ownerCacheAt) > 20 {
            refreshOwnerCacheAsync()
        }
        if let cached = ownerCache { return cached }
        // First-ever press before any poll landed: one sync fetch (rare).
        let ok = ownerAllowedSync()
        ownerCache = ok
        ownerCacheAt = Date()
        return ok
    }

    func handleOption(down: Bool) {
        if down {
            guard !optionDown else { return }
            optionDown = true
            downAt = Date()
            pendingPasteTimer?.invalidate()
            pendingPasteTimer = nil
            // A fresh press during talk mode stops talk (toggle off).
            if talkActive {
                finishTalkToggle()
                return
            }
            guard ownerAllowedCached() else {
                DispatchQueue.main.async { self.pill.flashDenied() }
                return
            }
            if mode == "talk" {
                // Push-to-talk: ⌥ down opens the mic NOW, release sends to DONNA.
                sessionID = UUID().uuidString
                if recorder.start() {
                    pill.attachRecorder(recorder.meteringRecorder)
                    recordingMode = "talk"
                    talkStyle = "push"
                    talkActive = true
                    DispatchQueue.main.async {
                        self.pill.show(tint: NSColor(calibratedRed: 0.62, green: 0.85, blue: 1, alpha: 1))
                    }
                }
            } else if recorder.start() {
                recordingMode = "dictation"
                pill.attachRecorder(recorder.meteringRecorder)
                DispatchQueue.main.async { self.pill.show() }
            }
        } else {
            guard optionDown else { return }
            optionDown = false
            let held = downAt.map { Date().timeIntervalSince($0) } ?? 0
            downAt = nil
            if recordingMode == "talk" && talkStyle == "push" {
                finishTalkToggle()
                return
            }
            guard recordingMode == "dictation" else { return }
            let now = Date()
            let doubleTap = held < 0.32 && (lastTapUpAt.map { now.timeIntervalSince($0) } ?? 9) < 0.42
            lastTapUpAt = now
            if doubleTap {
                // Convert this would-be dictation into talk mode.
                stopRecordingDiscard()
                recordingMode = nil
                startTalk()
                return
            }
            if held < 0.42 {
                // Quick single tap: brief debounce so a second tap (double-tap
                // → talk) can still convert; long holds paste immediately.
                pendingPasteTimer = Timer.scheduledTimer(withTimeInterval: 0.42, repeats: false) { _ in
                    self.finishDictation()
                }
            } else {
                finishDictation()
            }
        }
    }

    private func stopRecordingDiscard() {
        _ = recorder.stop()
        DispatchQueue.main.async { self.pill.hide() }
    }

    private func finishDictation() {
        guard recordingMode == "dictation" else { return }
        recordingMode = nil
        refreshOwnerCacheAsync()
        guard let url = recorder.stop() else { return }
        DispatchQueue.main.async { self.pill.hide() }
        let pill = self.pill
        DispatchQueue.global(qos: .userInitiated).async {
            guard let text = transcribeSync(audioURL: url) else { return }
            try? FileManager.default.removeItem(at: url)
            DispatchQueue.main.async {
                pill.hide()
                pasteAtCursor(text)
            }
        }
    }

    private func startTalk() {
        talkActive = true
        talkStyle = "toggle"
        sessionID = UUID().uuidString
        guard ownerAllowedCached() else {
            talkActive = false
            talkStyle = nil
            DispatchQueue.main.async { self.pill.flashDenied() }
            return
        }
        if recorder.start() {
            pill.attachRecorder(recorder.meteringRecorder)
            recordingMode = "talk"
            DispatchQueue.main.async {
                self.pill.show(tint: NSColor(calibratedRed: 0.62, green: 0.85, blue: 1, alpha: 1))
            }
        }
    }

    private func finishTalkToggle() {
        guard recordingMode == "talk" else { talkActive = false; talkStyle = nil; return }
        recordingMode = nil
        talkActive = false
        talkStyle = nil
        refreshOwnerCacheAsync()
        guard let url = recorder.stop() else { return }
        DispatchQueue.main.async { self.pill.hide() }
        let sid = sessionID
        DispatchQueue.global(qos: .userInitiated).async {
            guard let text = transcribeSync(audioURL: url) else { return }
            try? FileManager.default.removeItem(at: url)
            guard let reply = chatSync(text: text, sessionID: sid) else { return }
            speakSync(text: reply)
        }
    }

    func cancel() {
        pendingPasteTimer?.invalidate()
        pendingPasteTimer = nil
        stopRecordingDiscard()
        recordingMode = nil
        talkActive = false
        talkStyle = nil
    }
}

// MARK: - Event tap setup

var eventTap: CFMachPort?
var runLoopSource: CFRunLoopSource?

let companion = Companion()

let eventCallback: CGEventTapCallBack = { _, type, event, userInfo in
    guard type == .flagsChanged else { return Unmanaged.passUnretained(event) }
    let keyCode = event.getIntegerValueField(.keyboardEventKeycode)
    guard keyCode == 58 || keyCode == 61 else { return Unmanaged.passUnretained(event) } // ⌥L / ⌥R
    let isDown = event.flags.contains(.maskAlternate)
    DispatchQueue.main.async { companion.handleOption(down: isDown) }
    return Unmanaged.passUnretained(event)
}

func installEventTap() -> Bool {
    let mask = CGEventMask(1 << CGEventType.flagsChanged.rawValue)
    guard let tap = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap,
                                      options: .listenOnly, eventsOfInterest: mask,
                                      callback: eventCallback, userInfo: nil) else {
        return false
    }
    eventTap = tap
    let source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
    runLoopSource = source
    CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
    CGEvent.tapEnable(tap: tap, enable: true)
    return true
}

// MARK: - Main

func printCheckAndExit() -> Never {
    let trusted = AXIsProcessTrusted()
    if let st = fetchOwnerStatusSync() {
        print("{\"accessibility_trusted\":\(trusted),\"enrolled\":\(st.enrolled),\"owner_recently_seen\":\(st.owner_recently_seen ?? false),\"backend\":\"reachable\"}")
    } else {
        print("{\"accessibility_trusted\":\(trusted),\"enrolled\":false,\"backend\":\"unreachable\"}")
    }
    exit(0)
}

if CommandLineArgumentsHasCheck() {
    printCheckAndExit()
}

func CommandLineArgumentsHasCheck() -> Bool {
    return CommandLine.arguments.contains("--check")
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)

// status-bar item + menu
let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
statusItem.button?.title = "DONNA ⌥"
let menu = NSMenu()
menu.addItem(NSMenuItem(title: "DONNA kholo (localhost:3000/chat)", action: #selector(NSApp.terminate), keyEquivalent: ""))
menu.items.last?.action = NSSelectorFromString("openChat")
menu.items.last?.target = AppDelegateHolder.shared
let modeTalkItem = NSMenuItem(title: "⌥ Mode: DONNA se baat karo (release = bhej do)", action: NSSelectorFromString("setModeTalk"), keyEquivalent: "")
modeTalkItem.target = AppDelegateHolder.shared
menu.addItem(modeTalkItem)
let modeDictateItem = NSMenuItem(title: "⌥ Mode: Dictate — text cursor par paste", action: NSSelectorFromString("setModeDictate"), keyEquivalent: "")
modeDictateItem.target = AppDelegateHolder.shared
menu.addItem(modeDictateItem)
menu.addItem(NSMenuItem.separator())
let quitItem = NSMenuItem(title: "DONNA Companion band karo", action: #selector(NSApp.terminate), keyEquivalent: "q")
menu.addItem(quitItem)
statusItem.menu = menu

final class AppDelegateHolder: NSObject {
    static let shared = AppDelegateHolder()
    @objc func setModeTalk() { setMode("talk") }
    @objc func setModeDictate() { setMode("dictation") }
    func setMode(_ m: String) {
        companion.mode = m
        refreshModeChecks()
    }
    func refreshModeChecks() {
        guard let menu = statusItem.menu else { return }
        for item in menu.items {
            if item.title.contains("DONNA se baat") {
                item.state = companion.mode == "talk" ? .on : .off
            } else if item.title.contains("Dictate") {
                item.state = companion.mode == "dictation" ? .on : .off
            }
        }
    }
    @objc func openChat() {
        if let url = URL(string: "http://localhost:3000/chat") {
            NSWorkspace.shared.open(url)
        }
    }
}

let trusted = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeRetainedValue(): true] as CFDictionary)
if !trusted || !installEventTap() {
    let alert = NSAlert()
    alert.messageText = "DONNA Companion ko Accessibility permission chahiye"
    alert.informativeText = "System Settings → Privacy & Security → Accessibility mein DONNA Companion ko allow karo. Tabhi global ⌥ key aur paste-at-cursor kaam karega. Browser version bina iske bhi chalta hai."
    alert.addButton(withTitle: "OK")
    alert.runModal()
    if !installEventTap() {
        fputs("event tap unavailable — companion idle. Grant Accessibility and restart.\n", stderr)
    }
} else {
    fputs("DONNA Companion ready: hold ⌥ = dictate, double-tap ⌥ = baat karo.\n", stderr)
}

companion.refreshOwnerCacheAsync()
AppDelegateHolder.shared.refreshModeChecks()
Timer.scheduledTimer(withTimeInterval: 15, repeats: true) { _ in companion.refreshOwnerCacheAsync() }

app.run()
