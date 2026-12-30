import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKUIDelegate, NSWindowDelegate, WKScriptMessageHandler {
    var window: NSWindow!
    var web: WKWebView!
    var server: Process?
    let port = 8147
    var pendingInput: String?

    func applicationDidFinishLaunching(_ n: Notification) {
        let input = CommandLine.arguments.dropFirst().joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
        startServer()
        setupMenu()
        let rect = NSRect(x: 0, y: 0, width: 1120, height: 760)
        window = NSWindow(contentRect: rect, styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "CEVTUO F4D"
        window.minSize = NSSize(width: 900, height: 600)
        window.backgroundColor = NSColor(calibratedWhite: 0.02, alpha: 1)
        window.center()
        window.delegate = self
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "pickDir")
        web = WKWebView(frame: rect, configuration: cfg)
        web.autoresizingMask = [.width, .height]
        web.uiDelegate = self
        window.contentView = web
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        waitForServer(input: pendingInput ?? input, tries: 0)
    }

    // f4d://add?input=... —— Tuna / 命令行把片名或链接送给已经打开的窗口
    func application(_ application: NSApplication, open urls: [URL]) {
        for u in urls where u.scheme == "f4d" {
            if let comps = URLComponents(url: u, resolvingAgainstBaseURL: false),
               let v = comps.queryItems?.first(where: { $0.name == "input" })?.value, !v.isEmpty {
                if web != nil && web.url != nil { loadUI(input: v) } else { pendingInput = v }
            }
        }
    }

    func startServer() {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let bundled = (Bundle.main.resourcePath ?? "") + "/gui/server.py"
        let dev = home + "/Documents/cevtuo-f4d/gui/server.py"
        let srv = FileManager.default.fileExists(atPath: bundled) ? bundled : dev
        guard FileManager.default.fileExists(atPath: srv) else { return }
        let logPath = "/tmp/f4d-gui.log"
        if !FileManager.default.fileExists(atPath: logPath) { FileManager.default.createFile(atPath: logPath, contents: nil) }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = [srv, "--port", String(port)]
        p.currentDirectoryURL = URL(fileURLWithPath: (srv as NSString).deletingLastPathComponent)
        if let fh = FileHandle(forWritingAtPath: logPath) { p.standardOutput = fh; p.standardError = fh }
        do { try p.run(); server = p } catch { NSLog("server launch failed: \(error)") }
    }

    func waitForServer(input: String, tries: Int) {
        let url = URL(string: "http://127.0.0.1:\(port)/api/health")!
        let task = URLSession.shared.dataTask(with: url) { data, _, _ in
            if let d = data, String(data: d, encoding: .utf8)?.contains("\"ok\"") == true {
                DispatchQueue.main.async { self.loadUI(input: input) }
            } else if tries < 40 {
                DispatchQueue.global().asyncAfter(deadline: .now() + 0.25) { self.waitForServer(input: input, tries: tries + 1) }
            } else {
                DispatchQueue.main.async { self.loadUI(input: input) }
            }
        }
        task.resume()
    }

    func loadUI(input: String) {
        var s = "http://127.0.0.1:\(port)/"
        if !input.isEmpty {
            let allowed = CharacterSet.urlQueryAllowed.subtracting(CharacterSet(charactersIn: "&+=#?"))
            s += "?add=" + (input.addingPercentEncoding(withAllowedCharacters: allowed) ?? "")
        }
        web.load(URLRequest(url: URL(string: s)!))
    }

    // Native folder chooser for the Settings sheet (replaces the AppleScript dialog)
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "pickDir" else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        panel.prompt = "Choose"
        panel.message = "Choose where CEVTUO F4D saves downloads"
        panel.directoryURL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Downloads")
        panel.begin { [weak self] resp in
            var js = "window.__pickDestResult && window.__pickDestResult(null);"
            if resp == .OK, let p = panel.url?.path,
               let data = try? JSONSerialization.data(withJSONObject: p, options: .fragmentsAllowed),
               let s = String(data: data, encoding: .utf8) {
                js = "window.__pickDestResult && window.__pickDestResult(\(s));"
            }
            DispatchQueue.main.async { self?.web.evaluateJavaScript(js, completionHandler: nil) }
        }
    }

    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { return true }
    func applicationWillTerminate(_ notification: Notification) {
        if let p = server, p.isRunning { p.terminate() }
    }
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let u = navigationAction.request.url { NSWorkspace.shared.open(u) }
        return nil
    }

    func setupMenu() {
        let m = NSMenu()
        let appItem = NSMenuItem(); m.addItem(appItem)
        let appMenu = NSMenu(); appItem.submenu = appMenu
        appMenu.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "退出 CEVTUO F4D", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let editItem = NSMenuItem(); m.addItem(editItem)
        let edit = NSMenu(title: "编辑"); editItem.submenu = edit
        edit.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = m
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
