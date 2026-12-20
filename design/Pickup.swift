import AppKit
import WebKit

@main
final class Pickup: NSObject, NSApplicationDelegate, WKScriptMessageHandler {
    private var window: NSWindow!
    private var page: WKWebView!

    static func main() {
        LocalHistory.configurePath()
        if CommandLine.arguments.dropFirst().first == "--mcp" { LocalHistory.serveMCP() }
        let delegate = Pickup()
        NSApplication.shared.delegate = delegate
        withExtendedLifetime(delegate) { NSApp.run() }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        let app = NSMenu(title: "Pickup")
        app.addItem(withTitle: "About Pickup", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "Hide Pickup", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Quit Pickup", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let file = NSMenu(title: "File")
        file.addItem(withTitle: "Refresh Sessions", action: #selector(refresh), keyEquivalent: "r").target = self
        file.addItem(withTitle: "Close Window", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        let edit = NSMenu(title: "Edit")
        for (title, key) in [("Cut", "x"), ("Copy", "c"), ("Paste", "v"), ("Select All", "a")] {
            edit.addItem(withTitle: title, action: Selector(title == "Select All" ? "selectAll:" : title.lowercased() + ":"), keyEquivalent: key)
        }
        edit.addItem(.separator())
        edit.addItem(withTitle: "Find Sessions", action: #selector(find), keyEquivalent: "f").target = self
        edit.addItem(withTitle: "Switch Session…", action: #selector(switchSession), keyEquivalent: "k").target = self
        let windows = NSMenu(title: "Window")
        windows.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        let help = NSMenu(title: "Help")
        help.addItem(withTitle: "Pickup Help", action: #selector(showHelp), keyEquivalent: "?").target = self
        for submenu in [app, file, edit, windows, help] {
            let item = NSMenuItem()
            menu.addItem(item)
            item.submenu = submenu
        }
        NSApp.mainMenu = menu
        NSApp.windowsMenu = windows
        NSApp.helpMenu = help

        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1440, height: 900)
        let size = NSSize(width: min(1440, screen.width - 40), height: min(900, screen.height - 68))
        window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Pickup"
        window.backgroundColor = NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
                ? NSColor(srgbRed: 11/255, green: 14/255, blue: 18/255, alpha: 1)
                : NSColor(srgbRed: 227/255, green: 232/255, blue: 239/255, alpha: 1)
        }
        window.titlebarAppearsTransparent = true
        window.contentMinSize = NSSize(width: 900, height: 560)
        window.center()
        window.setFrameAutosaveName("Pickup Sessions")
        refresh()
        window.makeKeyAndOrderFront(nil)
    }

    @objc private func refresh() {
        guard window.attachedSheet == nil else { return }
        page?.configuration.userContentController.removeAllScriptMessageHandlers()
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let history = LocalHistory()
        for name in ["recent", "summary", "copy", "trash", "restore"] {
            config.userContentController.addScriptMessageHandler(history, contentWorld: .page, name: name)
        }
        config.userContentController.add(self, name: "refresh")
        page = WKWebView(frame: window.contentLayoutRect, configuration: config)
        // Match the first paint even before WebKit has parsed the page's color scheme.
        page.underPageBackgroundColor = NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
                ? NSColor(srgbRed: 16/255, green: 19/255, blue: 23/255, alpha: 1)
                : NSColor(srgbRed: 238/255, green: 240/255, blue: 243/255, alpha: 1)
        }
        window.contentView = page
        window.makeFirstResponder(page)
        let file = Bundle.main.url(forResource: "Pickup", withExtension: "html")!
        page.loadFileURL(file, allowingReadAccessTo: file)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        if message.frameInfo.isMainFrame && message.webView === page && message.name == "refresh" { refresh() }
    }

    @objc private func find() { page.evaluateJavaScript("window.findSessions()") }
    @objc private func switchSession() { page.evaluateJavaScript("window.switchSession()") }
    @objc private func showHelp() {
        page.callAsyncJavaScript("window.pickupHelp(executable)",
                                 arguments: ["executable": Bundle.main.executableURL!.path],
                                 in: nil, in: .page, completionHandler: nil)
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
