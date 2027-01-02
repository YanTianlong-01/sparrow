import SwiftUI
import Charts

struct MonitorView: View {
    @EnvironmentObject private var model: SparrowModel
    @State private var logsExpanded = false
    @State private var errorsOnly = false

    private var history: [HistoryPoint] { model.state?.history ?? [] }
    private var st: EngineStatus? { model.state?.status }
    private var host: HostInfo? { model.state?.host }
    private var sys: SystemInfo? { model.state?.sys }
    private var cfg: EngineSettings? { model.state?.engine?.config ?? model.state?.settings }

    private let gridCols = [
        GridItem(.flexible(minimum: 190), spacing: 12),
        GridItem(.flexible(minimum: 190), spacing: 12),
        GridItem(.flexible(minimum: 190), spacing: 12),
    ]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                statusBannerCard
                metricsGrid
                contextAndMemoryRow
                requestsCard
                logsCard
            }
            .frame(maxWidth: 1120)
            .padding(.horizontal, 24)
            .padding(.vertical, 20)
            .frame(maxWidth: .infinity)
        }
        .background(Strata.bg)
        .onAppear {
            Task { await model.refreshLogs() }
        }
    }

    // MARK: - Engine Status Card + 7 Phase Chips

    private var statusBannerCard: some View {
        StrataCard(padding: 18, radius: 16) {
            HStack(alignment: .center, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(model.L("Engine Status", "引擎运行状态"))
                        .font(.system(size: 16, weight: .bold))
                        .foregroundStyle(Strata.text)
                    Text(model.statusSummary)
                        .font(.system(size: 13))
                        .foregroundStyle(model.phase == .error ? Strata.bad : Strata.muted)
                }
                Spacer()
                Button {
                    Task {
                        await model.refreshStateOnce()
                        await model.refreshLogs()
                    }
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "arrow.clockwise")
                            .font(.system(size: 12))
                        Text(model.L("Refresh", "刷新"))
                    }
                }
                .buttonStyle(StrataSecondaryButtonStyle(compact: true))
            }

            // Real-time Prefill Progress Bar
            if let pp = model.prefillProgress {
                VStack(alignment: .leading, spacing: 5) {
                    GeometryReader { geo in
                        ZStack(alignment: .leading) {
                            Capsule()
                                .fill(Strata.bg)
                                .overlay(Capsule().strokeBorder(Strata.line, lineWidth: 0.7))
                            Capsule()
                                .fill(Strata.blue)
                                .frame(width: max(6, geo.size.width * CGFloat(pp.pct / 100.0)))
                                .animation(.easeOut(duration: 0.25), value: pp.pct)
                        }
                    }
                    .frame(height: 6)
                }
                .padding(.top, 2)
            }

            // 7 Phase Chips
            HStack(spacing: 8) {
                phaseChip(.idle, model.L("Ready", "就绪"))
                phaseChip(.unloaded, model.L("Unloaded", "未加载"))
                phaseChip(.loading, model.L("Loading", "加载中"))
                phaseChip(.reading, model.L("Prefill", "读取中"))
                phaseChip(.generating, model.L("Decoding", "生成中"))
                phaseChip(.queued, model.L("Queued", "排队"))
                phaseChip(.error, model.L("Error", "异常"))
                Spacer()
            }
            .padding(.top, 2)
        }
    }

    private func phaseChip(_ p: RunPhase, _ label: String) -> some View {
        let on = model.phase == p
        return HStack(spacing: 5) {
            Circle()
                .fill(on ? (p == .idle ? Strata.accent : p.color) : Strata.faint.opacity(0.45))
                .frame(width: 6.5, height: 6.5)
            Text(label)
                .font(.system(size: 12, weight: on ? .semibold : .regular))
                .foregroundStyle(on ? Strata.text : Strata.muted)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 4.5)
        .background(
            Capsule().fill(on ? p.pillBackground : Strata.bg)
        )
        .overlay(
            Capsule().strokeBorder(on ? (p == .idle ? Strata.accent.opacity(0.45) : p.color.opacity(0.45)) : Strata.line, lineWidth: 1)
        )
    }

    // MARK: - Metrics Grid (Strata MetricCards + Swift Charts)

    private var metricsGrid: some View {
        let lastReq = (model.state?.requests ?? []).first
        let decodeVal = lastReq?.decodeTps.map { String(format: "%.1f", $0) } ?? "—"
        let prefillStr = lastReq?.prefillTps.map { String(format: "%.0f tok/s", $0) } ?? "—"
        let ttftStr = lastReq?.ttftS.map { String(format: "TTFT %.2fs", $0) } ?? "—"
        let waiting = model.L("Waiting for samples", "等待采样数据")

        let currentGB = st?.currentMib.map { String(format: "%.2f", $0 / 1024) } ?? "—"
        let limitGB = st?.limitMib.map { String(format: "%.1f GB", $0 / 1024) } ?? (model.state?.engine?.budget ?? "—")
        let peakGB = st?.peakMib.map { String(format: "%.2f GB", $0 / 1024) } ?? "—"

        let hitVal = st?.decodeHit.map { String(format: "%.1f", $0 * 100) } ?? "—"
        let prefillHitStr = st?.prefillHit.map { String(format: "%.0f%%", $0 * 100) } ?? "—"
        let slotsStr = (st?.slots != nil && st?.experts != nil)
            ? "\(Fmt.number(st!.slots!))/\(Fmt.number(st!.experts!))"
            : "—"

        let delta = cfg?.cacheDelta ?? 0.3
        let kvFmt = (cfg?.kvFormat ?? "int8").uppercased()
        let readGB = st?.readBytes.map { String(format: "%.2f", $0 / 1_000_000_000) } ?? "—"
        let decRead = st?.decodeReadBytes.map { Fmt.gb($0) } ?? "—"
        let preRead = st?.prefillReadBytes.map { Fmt.gb($0) } ?? "—"

        return LazyVGrid(columns: gridCols, spacing: 12) {
            MetricCard(
                title: model.L("Model & Routing", "模型与路由"),
                systemImage: "shippingbox",
                value: model.shortModelName,
                subtitle: "ctx \(cfg?.context ?? "96K") · δ=\(String(format: "%g", delta)) · KV \(kvFmt)",
                waitingLabel: st?.draftAcceptance.map { String(format: "DFlash2 %.1f%%", $0 * 100) } ?? "DFlash2"
            )

            MetricCard(
                title: model.L("Inference Speed", "推理速度"),
                systemImage: "bolt.fill",
                value: decodeVal,
                unit: decodeVal == "—" ? "" : "tok/s",
                subtitle: "\(model.L("Prefill", "提示词")) \(prefillStr) · \(ttftStr)",
                spark: Array((model.state?.requests ?? []).prefix(20).reversed()).map { $0.decodeTps },
                color: Strata.accent,
                fill: true,
                waitingLabel: waiting
            )

            MetricCard(
                title: model.L("GPU Utilization", "GPU 利用率"),
                systemImage: "cpu",
                value: sys?.gpuUtil.map { String(format: "%.0f", $0) } ?? "—",
                unit: "%",
                subtitle: "\(sys?.chip ?? "Apple Silicon") · \(sys?.gpuCores.map(String.init) ?? "—") GPU",
                spark: history.suffix(45).map { $0.gpu },
                color: Strata.accent,
                fill: true,
                minValue: 0,
                maxValue: 100,
                waitingLabel: waiting
            )

            MetricCard(
                title: model.L("Engine Memory", "引擎内存占用"),
                systemImage: "memorychip",
                value: currentGB,
                unit: currentGB == "—" ? "" : "GB",
                subtitle: "\(model.L("Budget", "预算")) \(limitGB) · \(model.L("Peak", "峰值")) \(peakGB)",
                spark: history.suffix(45).map { $0.current.map { $0 / 1024.0 } },
                color: Strata.blue,
                fill: true,
                minValue: 0,
                waitingLabel: waiting
            )

            MetricCard(
                title: model.L("Expert Hit Rate", "专家缓存命中率"),
                systemImage: "target",
                value: hitVal,
                unit: hitVal == "—" ? "" : "%",
                subtitle: "\(model.L("Prefill", "读取")) \(prefillHitStr) · \(model.L("Slots", "常驻槽")) \(slotsStr)",
                spark: history.suffix(45).map { $0.decodeHit.map { $0 * 100.0 } },
                color: Strata.accent,
                fill: true,
                minValue: 0,
                maxValue: 100,
                waitingLabel: waiting
            )

            MetricCard(
                title: model.L("Memory Pressure", "系统内存压力"),
                systemImage: "gauge.medium",
                value: Fmt.pressure(host?.pressure, lang: model.lang),
                subtitle: "\(model.L("Reclaimable", "可回收")) \(Fmt.gbFromMib(host?.reclaimableMib ?? 0)) · Swap \(Fmt.gbFromMib(host?.swapUsedMib ?? 0))",
                spark: history.suffix(45).map { $0.reclaimable.map { $0 / 1024.0 } },
                color: host?.pressure == "critical" ? Strata.bad : (host?.pressure == "warning" ? Strata.warn : Strata.accent),
                fill: true,
                minValue: 0,
                waitingLabel: waiting
            )

            MetricCard(
                title: model.L("System SSD I/O", "系统 SSD 吞吐"),
                systemImage: "internaldrive",
                value: sys?.diskReadMbs.map { String(format: "%.0f", $0) } ?? "—",
                unit: "MB/s",
                subtitle: "\(model.L("Write", "写入")) \(sys?.diskWriteMbs.map { String(format: "%.0f MB/s", $0) } ?? "—")",
                spark: history.suffix(45).map { $0.diskRead },
                color: Strata.blue,
                fill: true,
                minValue: 0,
                waitingLabel: waiting
            )

            MetricCard(
                title: model.L("Expert SSD Read", "专家 SSD 读取量"),
                systemImage: "arrow.down.doc",
                value: readGB,
                unit: readGB == "—" ? "" : "GB",
                subtitle: "\(model.L("Decode", "生成")) \(decRead) · \(model.L("Prefill", "读取")) \(preRead)",
                spark: history.suffix(45).map { $0.readBytes.map { $0 / 1_000_000_000.0 } },
                color: Strata.warn,
                fill: false,
                minValue: 0,
                waitingLabel: waiting
            )

            MetricCard(
                title: model.L("Thermal & CPU", "温控与 CPU"),
                systemImage: "thermometer.medium",
                value: Fmt.thermal(st?.thermal, lang: model.lang),
                subtitle: "CPU \(sys?.cpuUtil.map { String(format: "%.0f%%", $0) } ?? "—") · \(sys?.cpuCores.map(String.init) ?? "—") \(model.L("cores", "核心"))",
                spark: history.suffix(45).map { $0.cpu },
                color: Strata.muted,
                fill: true,
                minValue: 0,
                maxValue: 100,
                waitingLabel: waiting
            )
        }
    }

    // MARK: - Context Donut & Host Memory Bars

    private var contextAndMemoryRow: some View {
        HStack(alignment: .top, spacing: 12) {
            contextDonutCard
            memoryBreakdownCard
        }
    }

    private var contextDonutCard: some View {
        let blockTok = st?.kvBlockTokens ?? 32
        let limit = st?.contextTokens ?? Fmt.contextTokens(cfg?.context)
        let activeTok = (st?.kvPagesActive ?? 0) * blockTok
        let cachedTok = (st?.kvPagesCache ?? 0) * blockTok
        let freeTok = max(0, limit - activeTok - cachedTok)
        let slices: [(String, Double, Color)] = [
            (model.L("Active", "活跃"), activeTok, Strata.accent),
            (model.L("Cached", "缓存"), cachedTok, Strata.blue),
            (model.L("Free", "空闲"), max(freeTok, (activeTok + cachedTok) == 0 ? 1 : 0), Strata.line),
        ]

        return InfoCard(title: model.L("Context & Prefix Cache", "上下文与前缀缓存"), systemImage: "circle.dashed") {
            HStack(spacing: 18) {
                ZStack {
                    Chart(slices, id: \.0) { item in
                        SectorMark(
                            angle: .value("Tokens", item.1),
                            innerRadius: .ratio(0.68),
                            angularInset: 1.2
                        )
                        .foregroundStyle(item.2)
                    }
                    .frame(width: 96, height: 96)
                    VStack(spacing: 1) {
                        Text(Fmt.tokens(activeTok + cachedTok))
                            .font(.system(size: 14, weight: .bold).monospacedDigit())
                            .foregroundStyle(Strata.text)
                        Text("/ \(Fmt.tokens(limit))")
                            .font(.system(size: 10.5).monospacedDigit())
                            .foregroundStyle(Strata.muted)
                    }
                }

                VStack(alignment: .leading, spacing: 5) {
                    legendDot(Strata.accent, model.L("Active KV", "活跃 KV"), "\(Fmt.tokens(activeTok)) tok")
                    legendDot(Strata.blue, model.L("Prefix Cache", "前缀缓存"), "\(Fmt.tokens(cachedTok)) tok")
                    Divider().padding(.vertical, 2)
                    StatRow(
                        label: model.L("Reused tokens", "复用提示词"),
                        value: st?.cacheReusedTokens.map { Fmt.number($0) } ?? "0"
                    )
                    StatRow(
                        label: model.L("Persistent disk state", "持久化冷会话"),
                        value: st?.stateDiskBytes.map { Fmt.mb($0) } ?? "0 MB"
                    )
                }
            }
        }
    }

    private func legendDot(_ color: Color, _ label: String, _ value: String) -> some View {
        HStack(spacing: 6) {
            Circle().fill(color).frame(width: 7.5, height: 7.5)
            Text(label).font(.system(size: 12.5)).foregroundStyle(Strata.muted)
            Spacer()
            Text(value).font(.system(size: 12.5, weight: .semibold).monospacedDigit()).foregroundStyle(Strata.text)
        }
    }

    private var memoryBreakdownCard: some View {
        let total = max(1, host?.totalMib ?? 16384)
        let engineMib = st?.currentMib ?? 0
        let wiredMib = host?.wiredMib ?? 0
        let compMib = host?.compressedMib ?? 0
        let reclaimMib = host?.reclaimableMib ?? 0
        let swapMib = host?.swapUsedMib ?? 0

        return InfoCard(title: model.L("Unified Memory Breakdown", "统一内存分布"), systemImage: "chart.bar.xaxis", trailing: Fmt.gbFromMib(total)) {
            VStack(spacing: 9) {
                memBar(model.L("Sparrow Engine", "Sparrow 引擎"), engineMib, total, Strata.accent)
                memBar(model.L("Reclaimable (Available)", "可回收可用内存"), reclaimMib, total, Strata.blue)
                memBar(model.L("Wired (macOS)", "联动内存 (Wired)"), wiredMib, total, Strata.warn)
                memBar(model.L("Compressed", "压缩内存"), compMib, total, Strata.muted)
                memBar("Swap", swapMib, max(1024, host?.swapTotalMib ?? 4096), swapMib > 2048 ? Strata.bad : Strata.faint)
            }
        }
    }

    private func memBar(_ label: String, _ mib: Double, _ total: Double, _ color: Color) -> some View {
        let frac = max(0, min(1, mib / max(1, total)))
        return VStack(spacing: 4) {
            HStack {
                Text(label).font(.system(size: 12)).foregroundStyle(Strata.muted)
                Spacer()
                Text(Fmt.gbFromMib(mib))
                    .font(.system(size: 12, weight: .semibold).monospacedDigit())
                    .foregroundStyle(Strata.text)
            }
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule().fill(Strata.bg).overlay(Capsule().strokeBorder(Strata.line, lineWidth: 0.7))
                    Capsule().fill(color).frame(width: max(4, geo.size.width * CGFloat(frac)))
                }
            }
            .frame(height: 6)
        }
    }

    // MARK: - Recent Requests Table

    private var requestsCard: some View {
        let reqs = Array((model.state?.requests ?? []).prefix(15))
        return InfoCard(title: model.L("Recent Requests", "最近推理请求"), systemImage: "list.bullet.rectangle", trailing: "\(reqs.count)") {
            if reqs.isEmpty {
                Text(model.L("No completed requests yet.", "尚无已完成的推理请求。"))
                    .font(.system(size: 13))
                    .foregroundStyle(Strata.faint)
                    .padding(.vertical, 8)
            } else {
                VStack(spacing: 0) {
                    // Header
                    HStack {
                        Text(model.L("Time", "时间")).frame(width: 72, alignment: .leading)
                        Text(model.L("Status", "状态")).frame(width: 68, alignment: .leading)
                        Text(model.L("Input", "输入")).frame(width: 96, alignment: .trailing)
                        Text(model.L("Output", "输出")).frame(width: 66, alignment: .trailing)
                        Text("TTFT").frame(width: 68, alignment: .trailing)
                        Text(model.L("Prefill", "Prefill")).frame(width: 88, alignment: .trailing)
                        Text(model.L("Decode", "Decode")).frame(width: 88, alignment: .trailing)
                        Text(model.L("Hit", "命中率")).frame(width: 64, alignment: .trailing)
                        Spacer()
                        Text(model.L("Duration", "耗时")).frame(width: 66, alignment: .trailing)
                    }
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(Strata.muted)
                    .padding(.vertical, 6)
                    .padding(.horizontal, 8)
                    .background(Strata.bg, in: RoundedRectangle(cornerRadius: 8, style: .continuous))

                    ForEach(Array(reqs.enumerated()), id: \.offset) { _, r in
                        HStack {
                            Text(r.time ?? "—").frame(width: 72, alignment: .leading)
                            Text(r.status ?? "done")
                                .foregroundStyle(requestStatusColor(r.status))
                                .frame(width: 68, alignment: .leading)
                            Text(inputCell(r)).frame(width: 96, alignment: .trailing)
                            Text(r.output.map { Fmt.number($0) } ?? "—").frame(width: 66, alignment: .trailing)
                            Text(r.ttftS.map { String(format: "%.2fs", $0) } ?? "—").frame(width: 68, alignment: .trailing)
                            Text(r.prefillTps.map { String(format: "%.0f t/s", $0) } ?? "—").frame(width: 88, alignment: .trailing)
                            Text(r.decodeTps.map { String(format: "%.1f t/s", $0) } ?? "—")
                                .fontWeight(.semibold)
                                .foregroundStyle(Strata.accent)
                                .frame(width: 88, alignment: .trailing)
                            Text(r.hit.map { String(format: "%.0f%%", $0 * 100) } ?? "—").frame(width: 64, alignment: .trailing)
                            Spacer()
                            Text(r.durationS.map { String(format: "%.1fs", $0) } ?? "—").frame(width: 66, alignment: .trailing)
                        }
                        .font(.system(size: 12).monospacedDigit())
                        .foregroundStyle(Strata.text)
                        .padding(.vertical, 6)
                        .padding(.horizontal, 8)
                        Rectangle().fill(Strata.line2).frame(height: 1)
                    }
                }
            }
        }
    }

    private func requestStatusColor(_ status: String?) -> Color {
        switch (status ?? "done").lowercased() {
        case "done", "ok": return Strata.accent
        case "length", "cancelled": return Strata.warn
        default: return Strata.bad
        }
    }

    private func inputCell(_ r: RequestRecord) -> String {
        let inp = r.input.map { Fmt.tokens($0) } ?? "—"
        if let c = r.cached, c > 0 {
            return "\(inp) (\(Fmt.tokens(c)))"
        }
        return inp
    }

    // MARK: - Collapsible Engine Logs

    private var logsCard: some View {
        let lines = errorsOnly
            ? model.logs.filter { let l = $0.lowercased(); return l.contains("error") || l.contains("refus") || l.contains("fail") || l.contains("warn") }
            : model.logs

        return StrataCard(padding: 16, radius: 16) {
            HStack {
                Button {
                    logsExpanded.toggle()
                    if logsExpanded { Task { await model.refreshLogs() } }
                } label: {
                    HStack(spacing: 8) {
                        Image(systemName: logsExpanded ? "chevron.down" : "chevron.right")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(Strata.muted)
                        Text(model.L("Engine Logs", "引擎运行日志"))
                            .font(.system(size: 15, weight: .bold))
                            .foregroundStyle(Strata.text)
                        StrataBadge(text: "\(model.logs.count)", fg: Strata.muted, bg: Strata.bg)
                    }
                }
                .buttonStyle(.plain)

                Spacer()

                if logsExpanded {
                    Toggle(model.L("Errors only", "仅看错误/警告"), isOn: $errorsOnly)
                        .font(.system(size: 12))
                        .toggleStyle(.checkbox)
                    Button(model.L("Refresh", "刷新")) {
                        Task { await model.refreshLogs() }
                    }
                    .buttonStyle(StrataSecondaryButtonStyle(compact: true))
                    Button(model.L("Copy", "复制")) {
                        model.copyToPasteboard(lines.joined(separator: "\n"), label: model.L("Copied logs", "已复制日志"))
                    }
                    .buttonStyle(StrataSecondaryButtonStyle(compact: true))
                }
            }

            if logsExpanded {
                ScrollView {
                    Text(lines.isEmpty ? model.L("(No log entries)", "（暂无日志记录）") : lines.joined(separator: "\n"))
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(Strata.text)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(12)
                }
                .frame(height: 220)
                .background(Strata.bg, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
            }
        }
    }
}
