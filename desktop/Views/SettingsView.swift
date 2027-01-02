import SwiftUI
import AppKit
import UniformTypeIdentifiers

struct SettingsView: View {
    @EnvironmentObject private var model: SparrowModel
    @Environment(\.colorScheme) private var colorScheme

    @State private var showKey = false
    @State private var showRecommended = false
    @State private var isSaving = false
    @State private var statusMessage: String?
    @State private var statusOK = true
    @State private var modelInspectNote: String?
    @State private var modelInspectWarn = false
    @State private var draftInspectNote: String?
    @State private var draftInspectWarn = false

    private var draft: Binding<SettingsDraft> {
        Binding(
            get: { model.settingsDraft },
            set: { newVal in
                if newVal != model.settingsDraft {
                    model.settingsDraft = newVal
                    model.settingsDirty = true
                }
            }
        )
    }

    private var cfg: EngineSettings? {
        model.state?.engine?.config ?? model.state?.settings
    }

    var embedInScrollView: Bool = true
    var showOnlyEngineSection: Bool = false

    var body: some View {
        Group {
            if embedInScrollView {
                ScrollView { contentStack }
            } else {
                contentStack
            }
        }
        .background(Strata.bg)
    }

    private var contentStack: some View {
        VStack(alignment: .leading, spacing: 14) {
            if !showOnlyEngineSection {
                softwareUpdateCard
                modelAndMacRow
                ConnectView()
                preferencesCard
            }
            engineLaunchSettingsCard
            if let attempts = model.state?.engine?.attempts, !attempts.isEmpty {
                attemptsCard(attempts)
            }
            creditsFooter
        }
        .frame(maxWidth: 1020)
        .padding(.horizontal, 24)
        .padding(.vertical, 20)
        .frame(maxWidth: .infinity)
    }

    // MARK: - 1. Software Update Card (exact match to approved Section C)

    private var softwareUpdateCard: some View {
        let u = model.state?.update
        let curVer = u?.currentVersion ?? model.state?.version ?? "1.1.3"
        let hasUpd = u?.hasUpdate == true && u?.isSkipped == false
        let stateStr = u?.state ?? "idle"

        return StrataCard(padding: 18, radius: 16) {
            HStack(alignment: .center, spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 8) {
                        Text(model.L("Software Update", "软件更新"))
                            .font(.system(size: 16, weight: .bold))
                            .foregroundStyle(Strata.text)
                        StrataBadge(text: "v\(curVer)", fg: Strata.muted, bg: Strata.bg)
                        if hasUpd, let latest = u?.latestVersion, !latest.isEmpty {
                            StrataBadge(text: model.L("New: v\(latest)", "发现新版本 v\(latest)"))
                        } else if stateStr == "up_to_date" {
                            StrataBadge(text: model.L("Up to date", "已是最新"))
                        }
                    }
                    Text("\(model.L("Last checked:", "上次检查：")) \(Fmt.relativeChecked(u?.lastCheckedTs, lang: model.lang))")
                        .font(.system(size: 12.5))
                        .foregroundStyle(Strata.muted)
                }

                Spacer()

                if hasUpd || stateStr == "downloading" || u?.downloaded == true {
                    Button(model.L("View Update", "查看更新详情")) {
                        model.openUpdateModal(checkIfIdle: false)
                    }
                    .buttonStyle(StrataPrimaryButtonStyle(compact: true))
                }

                Button {
                    model.updateAction("check")
                } label: {
                    if stateStr == "checking" || model.updating {
                        HStack(spacing: 6) {
                            ProgressView().controlSize(.small)
                            Text(model.L("Checking…", "检查中…"))
                        }
                    } else {
                        Text(model.L("Check for Updates", "检查更新"))
                    }
                }
                .buttonStyle(StrataSecondaryButtonStyle(compact: true))
                .disabled(stateStr == "checking" || model.updating)
            }

            if hasUpd, let latest = u?.latestVersion, !latest.isEmpty {
                HStack(spacing: 10) {
                    Image(systemName: u?.downloaded == true ? "checkmark.shield.fill" : "arrow.down.circle.fill")
                        .foregroundStyle(Strata.accent)
                    Text(u?.downloaded == true
                         ? model.L("Sparrow v\(latest) is verified and ready to install.", "Sparrow v\(latest) 已下载并校验通过，随时可安装并重启。")
                         : (stateStr == "downloading"
                            ? model.L("Downloading Sparrow v\(latest) (\(String(format: "%.0f%%", u?.downloadPercent ?? 0)))…", "正在下载 Sparrow v\(latest)（\(String(format: "%.0f%%", u?.downloadPercent ?? 0))）…")
                            : model.L("Sparrow v\(latest) is available to download.", "发现新版本 Sparrow v\(latest)，支持应用内一键下载与无痛升级。")))
                        .font(.system(size: 12.5, weight: .medium))
                        .foregroundStyle(Strata.text)
                    Spacer()
                    Button(u?.downloaded == true ? model.L("Install…", "立即安装…") : model.L("Details…", "详情…")) {
                        model.openUpdateModal(checkIfIdle: false)
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundStyle(Strata.accent)
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 9)
                .background(Strata.accentSoft, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
            }

            Rectangle().fill(Strata.line2).frame(height: 1)

            HStack(spacing: 24) {
                Toggle(
                    model.L("Automatically check for updates on launch", "启动时自动检查更新"),
                    isOn: Binding(
                        get: { u?.autoCheck ?? true },
                        set: { model.updateAction("prefs", payload: ["auto_check_updates": $0]) }
                    )
                )
                .toggleStyle(.switch)
                .controlSize(.small)
                .font(.system(size: 13))

                Toggle(
                    model.L("Download updates automatically in background", "发现新版本时后台自动下载"),
                    isOn: Binding(
                        get: { u?.autoDownload ?? false },
                        set: { model.updateAction("prefs", payload: ["auto_download_updates": $0]) }
                    )
                )
                .toggleStyle(.switch)
                .controlSize(.small)
                .font(.system(size: 13))
                .disabled(!(u?.autoCheck ?? true))

                Spacer()
            }
        }
    }

    // MARK: - 2. Model & Engine + This Mac

    private var modelAndMacRow: some View {
        let e = model.state?.engine
        let st = model.state?.status
        let sys = model.state?.sys
        let host = model.state?.host
        let delta = cfg?.cacheDelta ?? 0.3
        let swap = cfg?.prefillSwap ?? true
        let routing = delta > 0
            ? "Cache-aware (δ = \(String(format: "%g", delta)), B3 \(swap ? "ON" : "OFF"))"
            : "Exact (δ = 0, B3 \(swap ? "ON" : "OFF"))"

        return HStack(alignment: .top, spacing: 12) {
            InfoCard(title: model.L("Model & Engine", "模型与引擎"), systemImage: "shippingbox") {
                VStack(spacing: 2) {
                    StatRow(label: model.L("Model", "模型"), value: cfg?.model ?? model.state?.model ?? "—")
                    StatRow(label: model.L("Engine", "引擎版本"), value: "Sparrow v\(model.state?.version ?? "1.1.3")")
                    StatRow(label: model.L("Routing", "路由策略"), value: routing)
                    StatRow(label: model.L("Context", "上下文上限"), value: st?.contextTokens.map { "\(Fmt.number($0)) tokens" } ?? (cfg?.context ?? "96K"))
                    StatRow(label: model.L("KV Cache", "KV 缓存格式"), value: "\((cfg?.kvFormat ?? "int8").uppercased()) · ThinKV \(cfg?.thinKv ?? true ? "ON" : "OFF")")
                    StatRow(label: model.L("Budget", "内存预算"), value: e?.budget.map { "\($0) (\(cfg?.memory == "manual" ? model.L("Manual", "手动") : model.L("Auto", "自动")))" } ?? "—")
                }
            }

            InfoCard(title: model.L("This Mac", "本机硬件"), systemImage: "laptopcomputer") {
                VStack(spacing: 2) {
                    StatRow(
                        label: model.L("Chip", "芯片"),
                        value: "\(sys?.chip ?? "Apple Silicon") · \(sys?.cpuCores.map(String.init) ?? "—") CPU / \(sys?.gpuCores.map(String.init) ?? "—") GPU"
                    )
                    StatRow(
                        label: model.L("Memory", "统一内存"),
                        value: String(format: "%.0f GB", (host?.totalMib ?? 16384) / 1024)
                    )
                    StatRow(
                        label: model.L("Reclaimable", "当前可回收"),
                        value: String(format: "%.0f MiB (macOS %@ MiB)", host?.reclaimableMib ?? 0, Fmt.number(host?.reserveMib ?? 0))
                    )
                    StatRow(
                        label: "Swap",
                        value: String(format: "%.1f / %.1f GB", (host?.swapUsedMib ?? 0) / 1024, (host?.swapTotalMib ?? 0) / 1024)
                    )
                    StatRow(
                        label: model.L("Auto Budget", "自动推荐预算"),
                        value: model.state?.autoBudget?.mib.map { String(format: "%.0f MiB", $0) } ?? "—"
                    )
                }
            }
        }
    }

    // MARK: - 3. Preferences

    private var preferencesCard: some View {
        InfoCard(title: model.L("Preferences", "界面偏好"), systemImage: "paintbrush") {
            HStack(spacing: 24) {
                HStack(spacing: 10) {
                    Text(model.L("Theme", "外观主题"))
                        .font(.system(size: 13))
                        .foregroundStyle(Strata.muted)
                    Picker("", selection: $model.theme) {
                        Text(model.L("System", "跟随系统")).tag(AppTheme.auto)
                        Text(model.L("Light", "浅色")).tag(AppTheme.light)
                        Text(model.L("Dark", "深色")).tag(AppTheme.dark)
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .frame(width: 220)
                }

                HStack(spacing: 10) {
                    Text(model.L("Language", "界面语言"))
                        .font(.system(size: 13))
                        .foregroundStyle(Strata.muted)
                    Picker("", selection: $model.lang) {
                        Text("English").tag(AppLang.en)
                        Text("简体中文").tag(AppLang.zh)
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .frame(width: 170)
                }

                Spacer()
            }
        }
    }

    // MARK: - 4. Engine Launch Settings (including Issue #3 inspect-path + Issue #4 --host)

    private var engineLaunchSettingsCard: some View {
        let isLocalOnly = model.settingsDraft.host.isEmpty || model.settingsDraft.host == "127.0.0.1"
        let isLanNoKey = !isLocalOnly && model.settingsDraft.apiKey.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty

        return InfoCard(
            title: model.L("Engine Launch Settings", "引擎加载设置"),
            systemImage: "slider.horizontal.3",
            trailing: "settings.json"
        ) {
            Text(model.L(
                "Saved locally and applied on next Load. Leave optional paths blank to auto-download from Hugging Face.",
                "保存在本地 settings.json，下次加载生效；可选项留空即使用默认值或自动下载。"
            ))
            .font(.system(size: 12.5))
            .foregroundStyle(Strata.muted)

            VStack(spacing: 12) {
                // Model ID
                settingRow(
                    title: model.L("Model ID (HF repo:variant or display name)", "模型名（Hugging Face repo:variant 或展示名）"),
                    flag: "--model"
                ) {
                    VStack(alignment: .trailing, spacing: 6) {
                        StrataInputField(placeholder: "unsloth/Qwen4-35B-A3B-GGUF:UD-IQ2_XS", text: draft.model, monospaced: true)
                        Button {
                            showRecommended.toggle()
                        } label: {
                            HStack(spacing: 4) {
                                Image(systemName: showRecommended ? "chevron.up" : "chevron.down")
                                Text(model.L("Recommended HF models & directory layout", "查看推荐 HF 模型与本地目录结构"))
                            }
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(Strata.accent)
                        }
                        .buttonStyle(.plain)
                    }
                }

                if showRecommended {
                    recommendedModelsBox
                }

                // Served Model Name
                settingRow(
                    title: model.L("API Served Model Name (optional)", "API 对外展示模型名（可选）"),
                    flag: "--served-model-name"
                ) {
                    StrataInputField(placeholder: model.L("e.g. qwen4-35b, gpt-4o", "留空用默认名，支持逗号分隔别名"), text: draft.servedModelName, monospaced: true)
                }

                // Local GGUF dir/file + NSOpenPanel + inspect-path
                settingRow(
                    title: model.L("Local GGUF Folder or File (optional)", "本地 GGUF 文件或模型目录（可选）"),
                    flag: "--model-dir"
                ) {
                    VStack(alignment: .leading, spacing: 5) {
                        HStack(spacing: 8) {
                            StrataInputField(placeholder: model.L("Blank = download / reuse HF cache", "留空 = 自动下载 / 复用 HF 缓存"), text: draft.modelDir, monospaced: true)
                            Button(model.L("Browse…", "选择…")) { pickPath(kind: "model_dir") }
                                .buttonStyle(StrataSecondaryButtonStyle(compact: true))
                        }
                        if let note = modelInspectNote {
                            Text(note)
                                .font(.system(size: 11.5))
                                .foregroundStyle(modelInspectWarn ? Strata.warn : Strata.accent)
                        }
                    }
                }

                // DFlash2 Draft Folder
                settingRow(
                    title: model.L("Local DFlash2 Draft Model (optional)", "本地 DFlash2 草稿模型（可选）"),
                    flag: "--draft-model"
                ) {
                    VStack(alignment: .leading, spacing: 5) {
                        HStack(spacing: 8) {
                            StrataInputField(placeholder: model.L("Blank = auto-detect sibling / HF draft", "留空 = 自动识别同级目录或自动下载"), text: draft.draftModel, monospaced: true)
                            Button(model.L("Browse…", "选择…")) { pickPath(kind: "draft_model") }
                                .buttonStyle(StrataSecondaryButtonStyle(compact: true))
                        }
                        if let note = draftInspectNote {
                            Text(note)
                                .font(.system(size: 11.5))
                                .foregroundStyle(draftInspectWarn ? Strata.warn : Strata.accent)
                        }
                    }
                }

                Rectangle().fill(Strata.line2).frame(height: 1)

                // Cache-aware routing bias delta
                settingRow(
                    title: model.L("Cache-aware Routing Bias δ (0 = exact, 0.3 recommended)", "缓存优先路由偏置 δ（0 = 原版精确，推荐 0.3）"),
                    flag: "SPLASH_CACHE_DELTA"
                ) {
                    HStack(spacing: 6) {
                        ForEach([0.0, 0.2, 0.3, 0.5], id: \.self) { val in
                            let active = abs(model.settingsDraft.cacheDelta - val) < 0.005
                            Button(val == 0.3 ? "0.3 ★" : String(format: "%g", val)) {
                                var next = model.settingsDraft
                                next.cacheDelta = val
                                model.settingsDraft = next
                                model.settingsDirty = true
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 12, weight: active ? .bold : .medium).monospacedDigit())
                            .foregroundStyle(active ? Strata.accent : Strata.muted)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 5.5)
                            .background(active ? Strata.accentSoft : Strata.bg, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(active ? Strata.accent : Strata.line, lineWidth: 1))
                        }
                        Spacer()
                    }
                }

                // Optimization switches row
                settingRow(
                    title: model.L("Sparrow Memory & KV Optimizations", "Sparrow 内存与 KV 缓存优化"),
                    flag: "--kv-format · H1/H2/B3"
                ) {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack(spacing: 16) {
                            Toggle(model.L("B3 Prefill Arena Swap", "B3 释放 Prefill 缓存"), isOn: draft.prefillSwap)
                            Toggle(model.L("H1 Thin KV", "H1 稀疏 KV"), isOn: draft.thinKv)
                            Toggle(model.L("H2 Persistent Cache", "H2 持久化冷会话"), isOn: draft.persistentCache)
                        }
                        .font(.system(size: 12.5))
                        .toggleStyle(.checkbox)

                        HStack(spacing: 10) {
                            Text(model.L("KV Cache Format:", "KV 缓存量化格式："))
                                .font(.system(size: 12.5))
                                .foregroundStyle(Strata.muted)
                            Picker("", selection: draft.kvFormat) {
                                Text("int8 (default)").tag("int8")
                                Text("nvfp4 (2× smaller)").tag("nvfp4")
                                Text("fp16").tag("fp16")
                            }
                            .pickerStyle(.segmented)
                            .labelsHidden()
                            .frame(width: 280)
                        }
                    }
                }

                // Memory & Context
                settingRow(
                    title: model.L("Memory Budget & Max Context", "内存预算与最大上下文"),
                    flag: "--max-memory · --max-context"
                ) {
                    HStack(spacing: 8) {
                        Picker("", selection: draft.memoryMode) {
                            Text(model.L("Auto", "自动")).tag("auto")
                            Text(model.L("Manual", "手动")).tag("manual")
                        }
                        .pickerStyle(.segmented)
                        .labelsHidden()
                        .frame(width: 130)

                        if model.settingsDraft.memoryMode == "manual" {
                            StrataInputField(placeholder: "7424M", text: draft.manualMemory, monospaced: true)
                                .frame(width: 100)
                        }

                        Picker("", selection: draft.context) {
                            ForEach(model.state?.contexts ?? ["16K", "32K", "64K", "96K", "128K", "192K", "256K"], id: \.self) { c in
                                Text(c).tag(c)
                            }
                        }
                        .labelsHidden()
                        .frame(width: 90)
                        Spacer()
                    }
                }

                // Concurrent Slots (--max-concurrent-requests)
                settingRow(
                    title: model.L("Concurrent Slots (default 1; 2–4 for parallel agents)", "并发槽位数（默认 1；多 Agent 并行可设 2–4）"),
                    flag: "--max-concurrent-requests"
                ) {
                    HStack(spacing: 6) {
                        ForEach([1, 2, 4, 8], id: \.self) { n in
                            let active = model.settingsDraft.maxConcurrent == n
                            Button(n == 1 ? model.L("1 (Default)", "1（默认）") : "\(n)") {
                                var next = model.settingsDraft
                                next.maxConcurrent = n
                                model.settingsDraft = next
                                model.settingsDirty = true
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 12, weight: active ? .bold : .medium).monospacedDigit())
                            .foregroundStyle(active ? Strata.accent : Strata.muted)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 5.5)
                            .background(active ? Strata.accentSoft : Strata.bg, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(active ? Strata.accent : Strata.line, lineWidth: 1))
                        }
                        Stepper(value: draft.maxConcurrent, in: 1...64) {
                            Text("\(model.settingsDraft.maxConcurrent)")
                                .font(.system(size: 12, design: .monospaced))
                                .foregroundStyle(Strata.muted)
                                .frame(minWidth: 22)
                        }
                        Spacer()
                    }
                }

                Rectangle().fill(Strata.line2).frame(height: 1)

                // Issue #4: API Listen Address (--host) + Port
                settingRow(
                    title: model.L("API Listen Address & Port", "API 监听地址与端口"),
                    flag: "--host · --port"
                ) {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 8) {
                            Picker("", selection: Binding(
                                get: { isLocalOnly ? "local" : "lan" },
                                set: { mode in
                                    var next = model.settingsDraft
                                    next.host = (mode == "lan") ? "0.0.0.0" : "127.0.0.1"
                                    model.settingsDraft = next
                                    model.settingsDirty = true
                                }
                            )) {
                                Text(model.L("Local only (127.0.0.1)", "仅本机 (127.0.0.1)")).tag("local")
                                Text(model.L("LAN (0.0.0.0)", "局域网 (0.0.0.0)")).tag("lan")
                            }
                            .pickerStyle(.segmented)
                            .labelsHidden()
                            .frame(width: 260)

                            StrataInputField(placeholder: "127.0.0.1", text: draft.host, monospaced: true)
                                .frame(width: 120)
                            StrataInputField(placeholder: "8000", text: draft.port, monospaced: true)
                                .frame(width: 76)
                        }
                        if isLanNoKey {
                            Label(
                                model.L(
                                    "LAN access is enabled without an API Key — set an API Key below to protect your Mac on shared networks.",
                                    "已开启局域网监听且未设置 API Key，建议在下方设置 API Key 以防局域网未授权访问。"
                                ),
                                systemImage: "exclamationmark.triangle.fill"
                            )
                            .font(.system(size: 11.5))
                            .foregroundStyle(Strata.warn)
                        }
                    }
                }

                // API Key
                settingRow(
                    title: model.L("Custom API Key (optional)", "自定义 API Key（可选，默认无鉴权）"),
                    flag: "--api-key"
                ) {
                    HStack(spacing: 6) {
                        Group {
                            if showKey {
                                StrataInputField(placeholder: model.L("Leave blank for no auth", "留空表示无需 API Key"), text: draft.apiKey, monospaced: true)
                            } else {
                                SecureField(model.L("Leave blank for no auth", "留空表示无需 API Key"), text: draft.apiKey)
                                    .textFieldStyle(.plain)
                                    .font(.system(size: 12.5, design: .monospaced))
                                    .padding(.horizontal, 11)
                                    .padding(.vertical, 7.5)
                                    .background(Strata.bg, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                    .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
                            }
                        }
                        Button(showKey ? model.L("Hide", "隐藏") : model.L("Show", "显示")) {
                            showKey.toggle()
                        }
                        .buttonStyle(StrataSecondaryButtonStyle(compact: true))
                        Button(model.L("Generate", "随机生成")) {
                            var next = model.settingsDraft
                            next.apiKey = "sk-sparrow-" + UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(24).lowercased()
                            model.settingsDraft = next
                            model.settingsDirty = true
                            showKey = true
                        }
                        .buttonStyle(StrataSecondaryButtonStyle(compact: true))
                    }
                }

                // Vision & Default Reasoning
                settingRow(
                    title: model.L("Vision (mmproj) & Default Effort", "视觉多模态与默认思考深度"),
                    flag: "--mmproj · --default-reasoning-effort"
                ) {
                    HStack(spacing: 10) {
                        Toggle(model.L("Enable Vision", "开启视觉"), isOn: draft.vision)
                            .toggleStyle(.checkbox)
                            .font(.system(size: 12.5))
                        if model.settingsDraft.vision {
                            StrataInputField(placeholder: model.L("mmproj .gguf path", "mmproj 文件路径"), text: draft.mmproj, monospaced: true)
                            Button(model.L("Browse…", "选择…")) { pickPath(kind: "mmproj") }
                                .buttonStyle(StrataSecondaryButtonStyle(compact: true))
                        }
                        Spacer()
                        Picker("", selection: draft.defaultEffort) {
                            Text(model.L("Effort: Auto", "默认思考：自动")).tag("")
                            Text("none").tag("none")
                            Text("low").tag("low")
                            Text("medium").tag("medium")
                            Text("high").tag("high")
                        }
                        .labelsHidden()
                        .frame(width: 140)
                    }
                }
            }
            .padding(.top, 4)

            Rectangle().fill(Strata.line2).frame(height: 1).padding(.vertical, 6)

            // Save / Save & Load bar
            HStack(spacing: 10) {
                Button(model.L("Save Settings", "保存设置")) {
                    save(andLoad: false)
                }
                .buttonStyle(StrataSecondaryButtonStyle())
                .disabled(isSaving || !model.panelReady)

                Button {
                    save(andLoad: true)
                } label: {
                    if isSaving {
                        ProgressView().controlSize(.small)
                    } else {
                        Text(model.canUnload
                             ? model.L("Save & Reload Engine", "保存并重启引擎")
                             : model.L("Save & Load Engine", "保存并加载模型"))
                    }
                }
                .buttonStyle(StrataPrimaryButtonStyle())
                .disabled(isSaving || !model.panelReady)

                if let statusMessage {
                    Label(statusMessage, systemImage: statusOK ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                        .font(.system(size: 12.5))
                        .foregroundStyle(statusOK ? Strata.accent : Strata.bad)
                        .lineLimit(2)
                }

                Spacer()
            }
        }
    }

    private func settingRow<Content: View>(title: String, flag: String, @ViewBuilder control: () -> Content) -> some View {
        HStack(alignment: .top, spacing: 16) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Strata.text)
                Text(flag)
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundStyle(Strata.faint)
            }
            .frame(width: 310, alignment: .leading)

            control()
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var recommendedModelsBox: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(model.L("Recommended Hugging Face Models (1-click fill):", "推荐 Hugging Face 模型（点击填入）："))
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Strata.text)
            HStack(spacing: 8) {
                recPill("UD-IQ2_XS (16GB)", "unsloth/Qwen4-35B-A3B-GGUF:UD-IQ2_XS")
                recPill("UD-Q4_K_M (24GB+)", "unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_M")
                recPill("Q4_K_M", "unsloth/Qwen4-35B-A3B-GGUF:Q4_K_M")
            }
            Text(model.L(
                "Local folder layout: put shard 1 (`*-00001-of-00002.gguf`) + shard 2 (`*-00002-of-00002.gguf`, or Q8_0 engram shard) together; place `dflash2-draft/` beside or inside the folder for automatic detection.",
                "本地目录结构：将主分片 `*-00001-of-00002.gguf` 与第二分片 `*-00002-of-00002.gguf`（支持 Q8_0 n-gram 换片）放在同一目录；把 `dflash2-draft/` 放在同级目录即可自动识别。"
            ))
            .font(.system(size: 11.5))
            .foregroundStyle(Strata.muted)
        }
        .padding(12)
        .background(Strata.bg, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 11, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
    }

    private func recPill(_ label: String, _ id: String) -> some View {
        Button(label) {
            var next = model.settingsDraft
            next.model = id
            model.settingsDraft = next
            model.settingsDirty = true
        }
        .buttonStyle(StrataSecondaryButtonStyle(compact: true))
    }

    private func attemptsCard(_ attempts: [StartupAttempt]) -> some View {
        InfoCard(title: model.L("Startup Budget Attempts", "启动内存预算尝试记录"), systemImage: "list.number") {
            VStack(spacing: 4) {
                ForEach(Array(attempts.enumerated()), id: \.offset) { idx, a in
                    HStack {
                        Text("#\(idx + 1)").font(.system(size: 12, design: .monospaced)).foregroundStyle(Strata.muted)
                        Text(a.budget ?? "—").font(.system(size: 12.5, weight: .semibold).monospacedDigit())
                        Text("· \(model.L("reclaimable", "可回收")) \(Fmt.mib(a.reclaimableBefore ?? 0)) MiB")
                            .font(.system(size: 12)).foregroundStyle(Strata.muted)
                        Spacer()
                        Text(a.result ?? "—")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(a.result == "ready" ? Strata.accent : Strata.warn)
                    }
                    .padding(.vertical, 3)
                }
            }
        }
    }

    private var creditsFooter: some View {
        HStack {
            Text("Sparrow · Local Qwen4-35B-A3B on 16GB Apple Silicon · Built on Splash & Sushi")
                .font(.system(size: 12))
                .foregroundStyle(Strata.faint)
            Spacer()
            Link("GitHub", destination: URL(string: "https://github.com/YanTianlong-01/sparrow")!)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(Strata.accent)
        }
        .padding(.top, 4)
        .padding(.bottom, 8)
    }

    // MARK: - Actions

    private func pickPath(kind: String) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = (kind != "mmproj")
        panel.canChooseFiles = (kind != "draft_model")
        panel.allowsMultipleSelection = false
        if kind == "model_dir" {
            var types: [UTType] = [.folder]
            if let gguf = UTType(filenameExtension: "gguf") { types.append(gguf) }
            panel.allowedContentTypes = types
        } else if kind == "mmproj" {
            if let gguf = UTType(filenameExtension: "gguf") { panel.allowedContentTypes = [gguf] }
        }
        panel.prompt = model.L("Choose", "选择")
        guard panel.runModal() == .OK, let url = panel.url else { return }
        let picked = url.path

        var next = model.settingsDraft
        if kind == "model_dir" { next.modelDir = picked }
        else if kind == "draft_model" { next.draftModel = picked }
        else if kind == "mmproj" { next.mmproj = picked }
        model.settingsDraft = next
        model.settingsDirty = true

        Task {
            let res = await model.inspectPath(kind: kind, path: picked)
            let summary = model.lang == .zh ? (res.summaryZh ?? res.summaryEn) : (res.summaryEn ?? res.summaryZh)
            var updated = model.settingsDraft
            if kind == "model_dir" {
                if let resolved = res.path, !resolved.isEmpty { updated.modelDir = resolved }
                if updated.draftModel.isEmpty, let autoDraft = res.draft, !autoDraft.isEmpty {
                    updated.draftModel = autoDraft
                    draftInspectNote = model.L("Auto-detected sibling DFlash2 draft", "已自动识别同级 DFlash2 草稿模型")
                    draftInspectWarn = false
                }
                if updated.mmproj.isEmpty, let autoMm = res.mmproj, !autoMm.isEmpty {
                    updated.mmproj = autoMm
                }
                modelInspectNote = summary
                modelInspectWarn = (res.warn == true) || (res.permissionDenied == true)
            } else if kind == "draft_model" {
                if let resolved = res.path, !resolved.isEmpty { updated.draftModel = resolved }
                draftInspectNote = summary
                draftInspectWarn = (res.warn == true) || (res.permissionDenied == true)
            }
            model.settingsDraft = updated
        }
    }

    private func save(andLoad: Bool) {
        isSaving = true
        statusMessage = nil
        let current = model.settingsDraft
        Task {
            let result = andLoad ? await model.loadWithDraft(current) : await model.saveSettings(current)
            statusOK = result.ok == true
            statusMessage = result.message ?? (statusOK
                ? model.L("Settings saved.", "设置已保存。")
                : model.L("Failed to save settings.", "保存失败。"))
            if statusOK {
                model.showToast(andLoad ? model.L("Loading engine…", "正在加载引擎…") : model.L("Settings saved", "设置已保存"))
            }
            isSaving = false
        }
    }
}
