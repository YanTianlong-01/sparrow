import SwiftUI
import AppKit

struct UpdateView: View {
    @EnvironmentObject private var model: SparrowModel
    @Environment(\.colorScheme) private var colorScheme

    private var detail: UpdateDetail? { model.updateDetail }
    private var compact: SoftwareUpdate? { model.state?.update }

    private var stateStr: String {
        detail?.state ?? compact?.state ?? "idle"
    }
    private var currentVer: String {
        detail?.currentVersion ?? compact?.currentVersion ?? model.state?.version ?? "1.1.2"
    }
    private var latestVer: String {
        detail?.latestVersion ?? compact?.latestVersion ?? ""
    }
    private var hasUpdate: Bool {
        detail?.hasUpdate ?? compact?.hasUpdate ?? false
    }
    private var downloaded: Bool {
        detail?.downloaded ?? compact?.downloaded ?? false
    }
    private var canAutoInstall: Bool {
        detail?.canAutoInstall ?? compact?.canAutoInstall ?? false
    }
    private var verifiedSha256: Bool {
        detail?.verifiedSha256 ?? false
    }
    private var downloadPct: Double {
        detail?.download?.percent ?? compact?.downloadPercent ?? 0
    }
    private var errorText: String? {
        if let e = model.updateError, !e.isEmpty { return e }
        if let e = detail?.error, !e.isEmpty { return e }
        if let e = compact?.error, !e.isEmpty { return e }
        return nil
    }
    private var releaseURL: URL {
        URL(string: detail?.releaseUrl ?? "https://github.com/YanTianlong-01/sparrow/releases/latest")!
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            // Header
            HStack(alignment: .center) {
                HStack(spacing: 10) {
                    Text(model.L("Software Update", "软件更新"))
                        .font(.system(size: 19, weight: .heavy))
                        .foregroundStyle(Strata.text)
                    if hasUpdate && !latestVer.isEmpty {
                        StrataBadge(text: "v\(currentVer) → v\(latestVer)")
                    } else {
                        StrataBadge(text: "v\(currentVer)", fg: Strata.muted, bg: Strata.bg)
                    }
                }
                Spacer()
                Button {
                    model.showingUpdate = false
                } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Strata.muted)
                        .frame(width: 28, height: 28)
                        .background(Strata.bg, in: Circle())
                }
                .buttonStyle(.plain)
                .disabled(stateStr == "installing")
            }

            // Body by state
            if stateStr == "checking" || stateStr == "verifying" || stateStr == "installing" {
                HStack(spacing: 10) {
                    ProgressView().controlSize(.small)
                    Text(statusActivityLabel)
                        .font(.system(size: 13.5))
                        .foregroundStyle(Strata.text)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(14)
                .background(Strata.bg, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
            } else if let err = errorText {
                VStack(alignment: .leading, spacing: 8) {
                    Label(model.L("Update check failed", "检查或下载更新失败"), systemImage: "exclamationmark.triangle.fill")
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(Strata.bad)
                    Text(err)
                        .font(.system(size: 12.5))
                        .foregroundStyle(Strata.muted)
                        .textSelection(.enabled)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(14)
                .background(Strata.badSoft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Strata.bad.opacity(0.4), lineWidth: 1))
            } else if stateStr == "downloading" {
                downloadingCard
            } else if downloaded && hasUpdate {
                readyToInstallCard
            } else if hasUpdate {
                availableCard
            } else {
                HStack(spacing: 10) {
                    Image(systemName: "checkmark.circle.fill")
                        .font(.system(size: 18))
                        .foregroundStyle(Strata.accent)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(model.L("You’re up to date", "当前已是最新版本"))
                            .font(.system(size: 14, weight: .bold))
                            .foregroundStyle(Strata.text)
                        Text(model.L("Sparrow v\(currentVer) is the latest release.", "Sparrow v\(currentVer) 已是最新正式版。"))
                            .font(.system(size: 12.5))
                            .foregroundStyle(Strata.muted)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(14)
                .background(Strata.accentSoft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            }

            // Release notes (when available / downloaded)
            if hasUpdate, let notes = detail?.releaseNotes, !notes.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    Text(model.L("Release Notes", "更新内容"))
                        .font(.system(size: 12.5, weight: .semibold))
                        .foregroundStyle(Strata.muted)
                    ScrollView {
                        MarkdownText(source: notes)
                            .padding(12)
                    }
                    .frame(maxHeight: 200)
                    .background(Strata.bg, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
                }
            }

            Rectangle().fill(Strata.line2).frame(height: 1)

            // Footer buttons
            HStack(spacing: 8) {
                if hasUpdate && stateStr != "downloading" && stateStr != "installing" {
                    Button(model.L("Skip this version", "跳过此版本")) {
                        model.updateAction("skip", payload: ["version": latestVer])
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(Strata.muted)
                }

                Spacer()

                if stateStr == "downloading" {
                    Button(model.L("Cancel Download", "取消下载")) {
                        model.updateAction("cancel")
                    }
                    .buttonStyle(StrataDangerButtonStyle(compact: false))
                } else if downloaded && hasUpdate && canAutoInstall {
                    Button(model.L("Later", "稍后安装")) {
                        model.showingUpdate = false
                    }
                    .buttonStyle(StrataSecondaryButtonStyle())
                    Button(model.L("Install & Relaunch", "立即安装并重启")) {
                        model.updateAction("install")
                    }
                    .buttonStyle(StrataPrimaryButtonStyle())
                    .disabled(model.isSending || model.updating)
                } else if hasUpdate {
                    Link(model.L("Release Page", "查看发布页"), destination: releaseURL)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Strata.accent)
                        .padding(.horizontal, 8)
                    Button(model.L("Later", "稍后提醒")) {
                        model.showingUpdate = false
                    }
                    .buttonStyle(StrataSecondaryButtonStyle())
                    if canAutoInstall {
                        Button(model.L("Download & Install", "下载更新")) {
                            model.updateAction("download")
                        }
                        .buttonStyle(StrataPrimaryButtonStyle())
                        .disabled(model.updating)
                    }
                } else {
                    Button(model.L("Check Again", "重新检查")) {
                        model.updateAction("check")
                    }
                    .buttonStyle(StrataSecondaryButtonStyle())
                    .disabled(model.updating)
                    Button(model.L("Done", "完成")) {
                        model.showingUpdate = false
                    }
                    .buttonStyle(StrataPrimaryButtonStyle())
                }
            }
        }
        .padding(.horizontal, 26)
        .padding(.top, 24)
        .padding(.bottom, 20)
        .frame(width: 540)
        .background(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .fill(Strata.card)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .strokeBorder(Strata.line, lineWidth: 1)
        )
        .shadow(color: .black.opacity(colorScheme == .dark ? 0.45 : 0.18), radius: 28, y: 12)
        .onAppear {
            Task { await model.refreshUpdateDetail() }
        }
    }

    private var statusActivityLabel: String {
        switch stateStr {
        case "checking": return model.L("Checking GitHub Releases for updates…", "正在向 GitHub Releases 检查最新版本…")
        case "verifying": return model.L("Verifying SHA-256 checksum…", "正在校验安装包 SHA-256 哈希…")
        case "installing": return model.L("Installing update and relaunching Sparrow…", "正在替换应用并自动重启 Sparrow…")
        default: return model.L("Working…", "处理中…")
        }
    }

    private var availableCard: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(model.L("Sparrow v\(latestVer) is available", "发现新版本 Sparrow v\(latestVer)"))
                .font(.system(size: 14.5, weight: .bold))
                .foregroundStyle(Strata.text)
            HStack(spacing: 8) {
                if let name = detail?.dmgName, !name.isEmpty {
                    Text(name).font(.system(size: 12, design: .monospaced))
                }
                if let sz = detail?.dmgSize, sz > 0 {
                    Text("· \(Fmt.mb(sz))")
                }
            }
            .font(.system(size: 12))
            .foregroundStyle(Strata.muted)
            if !canAutoInstall {
                Text(model.L(
                    "Running outside /Applications (or from a read-only volume) — please download the DMG manually from the Release Page.",
                    "当前未从可写应用程序目录运行，无法自动原地替换，请点击「查看发布页」手动下载 DMG 安装。"
                ))
                .font(.system(size: 12))
                .foregroundStyle(Strata.warn)
                .padding(.top, 2)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(Strata.bg, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
    }

    private var downloadingCard: some View {
        let dl = detail?.download
        let done = dl?.doneBytes ?? 0
        let total = dl?.totalBytes ?? detail?.dmgSize ?? 0
        let speed = dl?.speedBps ?? 0
        let eta = dl?.etaS
        let pct = max(0, min(100, downloadPct))

        return VStack(alignment: .leading, spacing: 9) {
            HStack {
                Text(model.L("Downloading Sparrow v\(latestVer)…", "正在下载 Sparrow v\(latestVer)…"))
                    .font(.system(size: 13.5, weight: .bold))
                    .foregroundStyle(Strata.text)
                Spacer()
                Text(String(format: "%.1f%%", pct))
                    .font(.system(size: 12.5, weight: .semibold).monospacedDigit())
                    .foregroundStyle(Strata.accent)
            }

            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule().fill(Strata.card).overlay(Capsule().strokeBorder(Strata.line, lineWidth: 1))
                    Capsule().fill(Strata.accent).frame(width: max(6, geo.size.width * CGFloat(pct / 100.0)))
                }
            }
            .frame(height: 8)

            HStack(spacing: 8) {
                if total > 0 {
                    Text("\(Fmt.mb(done)) / \(Fmt.mb(total))")
                }
                if speed > 0 {
                    Text(String(format: "· %.1f MB/s", speed / 1_048_576))
                }
                if let eta, eta > 0 {
                    Text("· \(model.L("ETA", "剩余")) \(Fmt.duration(eta))")
                }
                Spacer()
                Text(model.L("Cancel cleans partial files", "取消将自动删除残留"))
            }
            .font(.system(size: 12).monospacedDigit())
            .foregroundStyle(Strata.muted)
        }
        .padding(14)
        .background(Strata.bg, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
    }

    private var readyToInstallCard: some View {
        HStack(alignment: .top, spacing: 11) {
            Image(systemName: "checkmark.shield.fill")
                .font(.system(size: 20))
                .foregroundStyle(Strata.accent)
                .padding(.top, 1)
            VStack(alignment: .leading, spacing: 4) {
                Text(verifiedSha256
                     ? model.L("Update verified (SHA-256) and ready to install", "更新包已通过 SHA-256 校验，准备就绪")
                     : model.L("Update downloaded and ready to install", "更新包已下载完成，准备就绪"))
                    .font(.system(size: 13.5, weight: .bold))
                    .foregroundStyle(Strata.text)
                Text(model.L(
                    "Sparrow will safely unload the model, clear macOS quarantine attributes, swap the app, and relaunch while keeping all settings & chats.",
                    "点击安装后将自动卸载模型、清除 macOS 隔离属性（免手动 xattr）、替换应用并重启，你的配置与对话记录会完整保留。"
                ))
                .font(.system(size: 12))
                .foregroundStyle(Strata.muted)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(Strata.accentSoft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Strata.accent.opacity(0.35), lineWidth: 1))
    }
}
