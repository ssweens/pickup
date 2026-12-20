import AppKit
import WebKit

// Only discovery supplies file locations. The web view can name a row, never a file.
private struct Transcript {
    let original: URL
    let version: String
    let check: Data
    let identity: String

    init?(_ target: [String: Any], row: [String: Any]) {
        guard let file = target["file"] as? [String: String], let path = file["path"], let version = file["version"],
              let id = target["id"] as? String, id == row["id"] as? String,
              let tool = row["tool"] as? String, let title = row["title"] as? String,
              let data = try? JSONSerialization.data(withJSONObject: target) else { return nil }
        original = URL(fileURLWithPath: path)
        self.version = version
        check = data
        identity = "\(tool) · \(title.prefix(90))\n\(id)"
    }

    func matches(_ url: URL) -> Bool {
        var info = stat()
        // Compare against discovery's POSIX canonical directory. Foundation
        // shortens some paths (e.g. /private/tmp) when resolving symlinks.
        let directory = original.deletingLastPathComponent().path
        guard let resolved = realpath(directory, nil) else { return false }
        defer { free(resolved) }
        guard String(cString: resolved) == directory, lstat(url.path, &info) == 0,
              (info.st_mode & S_IFMT) == S_IFREG else { return false }
        let ns = info.st_mtimespec.tv_sec * 1_000_000_000 + info.st_mtimespec.tv_nsec
        return "\(info.st_dev):\(info.st_ino):\(info.st_size):\(ns)" == version
    }
}

// One snapshot per window. Only its serial queue accesses the reader or row maps.
final class LocalHistory: NSObject, WKScriptMessageHandlerWithReply {
    private let queue = DispatchQueue(label: "pickup.history")
    private let summaries: OperationQueue = {
        let queue = OperationQueue()
        queue.maxConcurrentOperationCount = 3
        return queue
    }()
    private var jobs = [Int: Data]()
    private var commands = [Int: String]()
    private var transcripts = [Int: Transcript]()
    private var trashed = [Int: URL]()
    private var reader: Process?
    private var input, output: FileHandle?

    deinit { try? input?.close() }

    static func configurePath() {
        // Finder and local MCP clients may not inherit the user's shell PATH.
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let path = ["\(home)/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
                    ProcessInfo.processInfo.environment["PATH"] ?? "/usr/bin"].joined(separator: ":")
        setenv("PATH", path, 1)
    }

    private static func python(_ script: String) -> [String] {
        let resources = Bundle.main.resourceURL!
        return [resources.appendingPathComponent("Python/bin/python3").path, "-E", "-B", "-S", "-X", "utf8",
                resources.appendingPathComponent(script).path]
    }

    static func serveMCP() -> Never {
        // Replace the launcher so stdio, EOF and client cancellation reach the server directly.
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as! String
        let command = python("pickup_mcp.py") + [version]
        let argv = command.map { strdup($0) } + [nil]
        execv(command[0], argv)
        perror("Pickup MCP")
        exit(EXIT_FAILURE)
    }

    private static func process(_ arguments: [String] = []) -> Process {
        let command = python("recent.py")
        let task = Process()
        task.executableURL = URL(fileURLWithPath: command[0])
        task.arguments = Array(command.dropFirst()) + arguments
        task.standardInput = Pipe()
        task.standardOutput = Pipe()
        return task
    }

    private func nextPage() throws -> [String: Any] {
        if reader == nil {
            let task = Self.process()
            try task.run()
            reader = task
            input = (task.standardInput as! Pipe).fileHandleForWriting
            output = (task.standardOutput as! Pipe).fileHandleForReading
        }
        try input?.write(contentsOf: Data([10]))
        var line = Data()
        while line.last != 10 {
            guard let chunk = output?.availableData, !chunk.isEmpty else { throw CocoaError(.fileReadUnknown) }
            line.append(chunk)
        }

        guard var page = try JSONSerialization.jsonObject(with: line) as? [String: Any],
              let rows = page["rows"] as? [[String: Any]] else { throw CocoaError(.fileReadCorruptFile) }
        let pending = page.removeValue(forKey: "jobs") as? [String: Any] ?? [:]
        let targets = page.removeValue(forKey: "targets") as? [String: [String: Any]] ?? [:]
        for row in rows {
            guard let n = row["n"] as? Int, let command = row["command"] as? String else {
                throw CocoaError(.fileReadCorruptFile)
            }
            commands[n] = command
            if let target = targets[String(n)] { transcripts[n] = Transcript(target, row: row) }
            if let job = pending[String(n)] { jobs[n] = try JSONSerialization.data(withJSONObject: job) }
        }
        return page
    }

    private static func request(_ action: String, _ job: Data) throws -> [String: Any] {
        let task = process([action])
        let send = (task.standardInput as! Pipe).fileHandleForWriting
        let receive = (task.standardOutput as! Pipe).fileHandleForReading
        try task.run()
        try send.write(contentsOf: job)
        try send.close()
        let result = receive.readDataToEndOfFile()
        task.waitUntilExit()
        guard task.terminationStatus == 0 else { throw CocoaError(.executableLoad) }
        guard let response = try JSONSerialization.jsonObject(with: result) as? [String: Any] else {
            throw CocoaError(.fileReadCorruptFile)
        }
        return response
    }

    private func moveToTrash(_ n: Int, _ file: Transcript) -> String? {
        do {
            let check = try Self.request("--check-trash", file.check)
            if let error = check["error"] as? String { return error }
            guard check.isEmpty, trashed[n] == nil, file.matches(file.original) else {
                return "This transcript changed. Refresh and review it before deleting."
            }
            var destination: NSURL?
            try FileManager.default.trashItem(at: file.original, resultingItemURL: &destination)
            guard let url = destination as URL? else { return "Moved to Trash. Refresh Pickup to update the list." }
            trashed[n] = url
            return nil
        } catch { return "Couldn’t move the transcript to Trash. \(error.localizedDescription)" }
    }

    private func restore(_ n: Int) -> String? {
        guard let file = transcripts[n], let url = trashed[n], file.matches(url) else {
            return "Can’t restore this transcript. Check Trash and the original session folder."
        }
        // Never replace a transcript that the tool recreated after deletion.
        guard renamex_np(url.path, file.original.path, UInt32(RENAME_EXCL)) == 0 else {
            return errno == EEXIST ? "A file already exists at the original location. Nothing was overwritten."
                : "Can’t restore the transcript. Check Trash and the original session folder."
        }
        trashed[n] = nil
        return nil
    }

    private func confirm(_ n: Int, _ file: Transcript, in view: WKWebView?, reply: @escaping (Any?, String?) -> Void) {
        guard let window = view?.window, window.attachedSheet == nil else { reply(false, nil); return }
        let alert = NSAlert()
        alert.messageText = "Move this session to Trash?"
        alert.informativeText = "\(file.identity)\n\nClose the session in its original app first. Pickup can’t always detect open sessions.\n\nOnly the local transcript moves. Project files, indexes and cached summaries stay in place. You can undo in Pickup until you refresh or close the window."
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\r"
        alert.addButton(withTitle: "Move to Trash").hasDestructiveAction = true
        alert.beginSheetModal(for: window) { response in
            guard response == .alertSecondButtonReturn, view?.window === window else { reply(false, nil); return }
            self.queue.async {
                let error = self.moveToTrash(n, file)
                DispatchQueue.main.async { reply(error == nil, error) }
            }
        }
    }
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame else { replyHandler(nil, "Invalid request."); return }
        let action = message.name
        let number = message.body as? Int
        let next = action == "recent" && message.body as? String == "next"
        let view = message.webView
        queue.async {
            if next {
                do {
                    let page = try self.nextPage()
                    DispatchQueue.main.async { replyHandler(page, nil) }
                } catch {
                    DispatchQueue.main.async { replyHandler(nil, error.localizedDescription) }
                }
            } else if action == "restore", let number {
                let error = self.restore(number)
                DispatchQueue.main.async { replyHandler(error == nil, error) }
            } else if let number, self.trashed[number] != nil {
                DispatchQueue.main.async { replyHandler(nil, "This session is in Trash.") }
            } else if action == "trash", let number, let file = self.transcripts[number] {
                DispatchQueue.main.async { self.confirm(number, file, in: view, reply: replyHandler) }
            } else if action == "copy", let number, let command = self.commands[number] {
                DispatchQueue.main.async {
                    NSPasteboard.general.clearContents()
                    let copied = NSPasteboard.general.setString(command, forType: .string)
                    replyHandler(copied, nil)
                }
            } else if action == "summary", let number, let job = self.jobs[number] {
                self.summaries.addOperation {
                    do {
                        let result = try Self.request("--summary", job)
                        DispatchQueue.main.async { replyHandler(result, nil) }
                    } catch {
                        DispatchQueue.main.async { replyHandler(nil, error.localizedDescription) }
                    }
                }
            } else {
                DispatchQueue.main.async { replyHandler(nil, "Unknown session.") }
            }
        }
    }
}
