import AppKit
import SwiftUI

private let clients = ["codex", "claude", "antigravity", "opencode2", "opencode1", "hermes", "claude-chat"]
private let names = ["ChatGPT · Codex", "Claude Code", "Antigravity", "OpenCode 2", "OpenCode 1", "Hermes Agent", "Claude Chat"]
private let glyphs = ["message", "chevron.left.forwardslash.chevron.right", "paperplane",
                      "square.stack", "square", "bolt", "bubble.left.and.bubble.right"]
private let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
private let scratch = FileManager.default.temporaryDirectory
    .appendingPathComponent("orchledger-trial-" + UUID().uuidString)
private var isBusy = false

private struct Result: Decodable {
    var ok: Bool
    var zh: String
    var en: String
}

private class Delegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        isBusy ? .terminateCancel : .terminateNow
    }
    func applicationWillTerminate(_ notification: Notification) {
        try? FileManager.default.removeItem(at: scratch)
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }
}

private func execute(_ args: [String]) -> Result {
    let failure = Result(ok: false, zh: "安装组件未能启动。请重新下载适合这台 Mac 的安装包。",
                         en: "Setup could not start. Download the package for this Mac again.")
    guard let root = Bundle.main.resourceURL else { return failure }
    let worker = Process()
    let pipe = Pipe()
    worker.executableURL = root.appendingPathComponent("Worker/setup-worker")
    worker.arguments = args
    worker.standardOutput = pipe
    worker.standardError = FileHandle.nullDevice
    worker.standardInput = FileHandle.nullDevice
    do {
        if args.count == 3 {
            try FileManager.default.createDirectory(at: scratch, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
        }
        try worker.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        worker.waitUntilExit()
        guard worker.terminationStatus == 0 else { return failure }
        return try JSONDecoder().decode(Result.self, from: data)
    } catch { return failure }
}

private final class Settings: ObservableObject {
    @Published var zh = Locale.preferredLanguages.first?.hasPrefix("zh") ?? false
    @Published var choice = 0
    @Published var trial = false
    @Published var busy = false
    @Published var result: Result?
    @Published var action = ""
    @Published var prompt = false
}

private struct Setup: View {
    @StateObject private var m = Settings()
    private func t(_ ch: String, _ en: String) -> String { m.zh ? ch : en }

    private var dest: String {
        switch m.choice {
        case 2: return "~/.gemini/config/plugins/orchledger"
        case 3, 4: return "~/.config/opencode/opencode.json"
        case 5: return "~/.hermes/config.yaml"
        case 6: return "~/Library/Application Support/Claude/claude_desktop_config.json"
        default: return "~/.orchledger/desktop/" + clients[m.choice]
        }
    }

    private var help: String {
        switch m.choice {
        case 0: return t("用于本地 Codex 项目。添加 5 个技能、8 个工具和 4 个待审核的操作检查。",
                         "Local Codex projects. Adds five skills, eight tools and four hooks for review.")
        case 1: return t("用于 Claude 的 Code 模式。普通聊天请选择 Claude Chat。",
                         "For the Code tab. For regular chats, select Claude Chat.")
        case 2: return t("添加 5 个技能和 4 个操作检查。重启后在「已安装」中查看。",
                         "Adds five skills and four hooks. Restart and review Installed.")
        case 6: return t("请先完全退出 Claude。备份设置并为普通聊天添加 8 个本地工具。已有扩展时请勿重复安装。",
                         "Quit Claude first. Back up settings and add eight local tools for chat. Skip if the extension is installed.")
        default: return t("请确认客户端版本并先退出客户端。安装器会备份并更新默认配置，遇到冲突会停止。",
                           "Check the version and quit the client. Setup backs up the default profile and stops on conflicts.")
        }
    }

    private var message: String {
        guard let info = m.result else {
            return m.trial ? t("只使用临时资料。关闭窗口后清理。", "Only temporary profiles will be used and cleared on exit.")
                         : t("仅当前用户。不会修改项目账本或自动授予权限。", "Current user only. Project records and approval choices stay yours.")
        }
        guard info.ok else { return m.zh ? info.zh : info.en }
        if m.action == "remove" { return t("已卸载。项目记录已保留。", "Removed. Project records kept.") }
        let prefix = (m.action == "check" ? t("检查通过", "Check passed") : t("安装完成", "Installed")) + " · " + info.en + "  "
        if m.trial { return prefix + t("仅在临时资料中生效。", "Temporary profile only.") }
        if m.choice == 2 { return prefix + t("重启后检查「已安装」。", "Restart and review Installed.") }
        return prefix + t("请重启客户端，审核权限并让助手调用 orch_version。",
                          "Restart, review permissions and ask your assistant to call orch_version.")
    }

    private func perform(_ task: String) {
        guard !m.busy else { return }
        m.action = task
        m.result = nil
        m.busy = true
        isBusy = true
        let args = [clients[m.choice], task] + (m.trial ? [scratch.path] : [])
        DispatchQueue.global(qos: .userInitiated).async {
            let response = execute(args)
            DispatchQueue.main.async {
                m.result = response
                m.busy = false
                isBusy = false
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 47, height: 47)
                VStack(alignment: .leading, spacing: 3) {
                    Text("OrchLedger").font(.title.bold())
                    Text(t("本机安装 · 已包含运行环境", "Local setup · Runtime included")).foregroundStyle(.secondary)
                }
                Spacer()
                Text("v" + version).font(.callout.monospacedDigit()).foregroundStyle(.secondary)
                Button(m.zh ? "English" : "简体中文") { m.zh.toggle() }
            }
            Divider()
            Text(t("选择客户端", "Choose a client")).font(.headline)
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 3), spacing: 10) {
                ForEach([0, 1, 6, 2, 3, 4, 5], id: \.self) { i in
                    let selected = i == m.choice
                    Button {
                        m.choice = i
                        m.result = nil
                    } label: {
                        HStack(spacing: 7) {
                            Image(systemName: glyphs[i]).foregroundColor(selected ? .accentColor : .secondary)
                            Text(names[i]).fontWeight(.medium)
                            Spacer(minLength: 1)
                            if selected { Image(systemName: "checkmark.circle.fill").foregroundColor(.accentColor) }
                        }
                        .padding(.horizontal, 12).frame(maxWidth: .infinity, minHeight: 48)
                        .background(selected ? Color.accentColor.opacity(0.12) : Color(nsColor: .controlBackgroundColor),
                                    in: RoundedRectangle(cornerRadius: 10))
                        .overlay(RoundedRectangle(cornerRadius: 10).stroke(selected ? Color.accentColor : .secondary.opacity(0.2)))
                        .contentShape(Rectangle())
                    }.buttonStyle(.plain).accessibilityLabel(names[i])
                }
            }
            VStack(alignment: .leading, spacing: 7) {
                Text(help).fixedSize(horizontal: false, vertical: true)
                Text(m.trial ? t("隔离试装 · 不写入日常配置", "Isolated trial · No changes to your regular profile") : dest)
                    .font(.system(.callout, design: .monospaced)).foregroundStyle(.secondary).textSelection(.enabled)
            }.frame(maxWidth: .infinity, minHeight: 58, alignment: .leading)
            Divider()
            HStack {
                Toggle(t("隔离试装", "Isolated trial"), isOn: $m.trial).onChange(of: m.trial) { _ in m.result = nil }
                Spacer()
                Button(t("卸载", "Remove")) { m.action = "remove"; m.result = nil; m.prompt = true }
                Button(t("检查", "Check")) { perform("check") }
                Button(t("安装或更新", "Install or update")) { m.action = "install"; m.result = nil; m.prompt = true }
                    .buttonStyle(.borderedProminent)
            }.controlSize(.large)
            HStack(spacing: 8) {
                if m.busy {
                    ProgressView().controlSize(.small)
                    Text(t("正在处理，请保持窗口打开…", "Working. Keep this window open…"))
                } else {
                    if let info = m.result {
                        Image(systemName: info.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                            .foregroundColor(info.ok ? .green : .orange)
                    }
                    Text(message).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                }
            }.frame(maxWidth: .infinity, minHeight: 40, alignment: .leading)
        }.padding(26).frame(width: 670).disabled(m.busy).interactiveDismissDisabled(m.busy)
        .alert((m.trial ? t("隔离试装", "Isolated trial") : t("当前用户", "Current user")) + " · " + names[m.choice],
               isPresented: $m.prompt) {
            Button(t("取消", "Cancel"), role: .cancel) {}
            Button(m.action == "install" ? t("安装或更新", "Install or update") : t("卸载", "Remove")) { perform(m.action) }
        } message: {
            Text((m.trial ? t("仅操作临时目录，退出时清理。", "Only a temporary profile will change.") :
                  t("请先暂停任务。项目账本会保留。", "Pause active tasks first. Project records are preserved.") +
                  (m.choice < 2 ? t("将通过客户端更改本地插件市场。", " The client's local plugin marketplace will change.") : "")
                  + "\n" + dest))
        }
    }
}

@main
struct AppEntry: App {
    @NSApplicationDelegateAdaptor(Delegate.self) private var delegate
    var body: some Scene {
        Window("OrchLedger", id: "setup") { Setup() }
            .windowResizability(.contentSize)
    }
}
