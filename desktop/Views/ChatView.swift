import SwiftUI
import AppKit
import UniformTypeIdentifiers

struct ChatView: View {
    @EnvironmentObject private var model: SparrowModel
    @Environment(\.colorScheme) private var colorScheme

    @State private var showingSettings = false
    @State private var showingContext = false
    @State private var isDropTargeted = false
    @State private var searchText = ""
    @FocusState private var composerFocused: Bool

    private var filteredConversations: [Conversation] {
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let sorted = model.conversations.sorted { $0.updatedAt > $1.updatedAt }
        if q.isEmpty { return sorted }
        return sorted.filter {
            $0.title.lowercased().contains(q) || $0.messages.contains(where: { $0.content.lowercased().contains(q) })
        }
    }

    var body: some View {
        HStack(spacing: 0) {
            if !model.sidebarCollapsed {
                chatSidebar
                    .transition(.move(edge: .leading))
            }

            ZStack(alignment: .topLeading) {
                VStack(spacing: 0) {
                    if model.activeMessages.isEmpty {
                        heroView
                    } else {
                        transcriptView
                    }
                    composerSection
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Strata.bg)

                if model.sidebarCollapsed {
                    collapsedSidebarControls
                        .padding(14)
                }

                if isDropTargeted {
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(Strata.accent, style: StrokeStyle(lineWidth: 2, dash: [7, 5]))
                        .background(Strata.accentSoft.opacity(0.35), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                        .overlay {
                            VStack(spacing: 8) {
                                Image(systemName: "arrow.down.doc.fill")
                                    .font(.system(size: 30))
                                    .foregroundStyle(Strata.accent)
                                Text(model.L("Drop images, PDFs, or text files to attach", "松开鼠标以添加图片、PDF 或代码文本附件"))
                                    .font(.system(size: 14, weight: .semibold))
                                    .foregroundStyle(Strata.text)
                            }
                        }
                        .padding(12)
                        .allowsHitTesting(false)
                }
            }
            .onDrop(of: [.fileURL], isTargeted: $isDropTargeted) { providers in
                handleDrop(providers)
            }
        }
        .animation(.easeOut(duration: 0.16), value: model.sidebarCollapsed)
        .onChange(of: model.composeRequest) { _, _ in
            composerFocused = true
        }
    }

    // MARK: - Collapsible Left History Sidebar (Strata)

    private var chatSidebar: some View {
        VStack(spacing: 0) {
            HStack(spacing: 6) {
                Button {
                    model.newChat()
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "plus")
                            .font(.system(size: 12.5, weight: .semibold))
                        Text(model.L("New chat", "新建对话"))
                            .font(.system(size: 13, weight: .semibold))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 8)
                    .foregroundStyle(Strata.text)
                    .background(Strata.bg, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 11, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
                }
                .buttonStyle(.plain)

                Button {
                    model.sidebarCollapsed = true
                } label: {
                    Image(systemName: "sidebar.left")
                        .font(.system(size: 14))
                        .foregroundStyle(Strata.muted)
                        .frame(width: 34, height: 34)
                        .background(Color.clear, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                }
                .buttonStyle(.plain)
                .help(model.L("Collapse history sidebar", "收起历史对话侧边栏"))
            }
            .padding(.horizontal, 12)
            .padding(.top, 14)
            .padding(.bottom, 10)
            .overlay(alignment: .bottom) {
                Rectangle().fill(Strata.line2).frame(height: 1)
            }

            if model.conversations.count > 5 {
                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 11.5))
                        .foregroundStyle(Strata.faint)
                    TextField(model.L("Search chats…", "搜索对话…"), text: $searchText)
                        .textFieldStyle(.plain)
                        .font(.system(size: 12.5))
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(Strata.bg, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
                .padding(.horizontal, 10)
                .padding(.top, 8)
            }

            ScrollView {
                LazyVStack(spacing: 3) {
                    if filteredConversations.isEmpty {
                        Text(model.L("No conversation history", "暂无历史对话"))
                            .font(.system(size: 12.5))
                            .foregroundStyle(Strata.faint)
                            .frame(maxWidth: .infinity)
                            .padding(.top, 28)
                    } else {
                        ForEach(filteredConversations) { conv in
                            ConversationRow(
                                conv: conv,
                                active: conv.id == model.activeConversationID,
                                lang: model.lang,
                                onSelect: { model.selectConversation(conv.id) },
                                onDelete: { model.deleteConversation(conv.id) }
                            )
                        }
                    }
                }
                .padding(8)
            }
        }
        .frame(width: 252)
        .background(Strata.card)
        .overlay(alignment: .trailing) {
            Rectangle().fill(Strata.line).frame(width: 1)
        }
    }

    private var collapsedSidebarControls: some View {
        HStack(spacing: 4) {
            Button {
                model.sidebarCollapsed = false
            } label: {
                Image(systemName: "sidebar.left")
                    .font(.system(size: 13.5))
                    .foregroundStyle(Strata.muted)
                    .frame(width: 30, height: 30)
            }
            .buttonStyle(.plain)
            .help(model.L("Show history sidebar", "展开历史对话"))

            Button {
                model.newChat()
            } label: {
                Image(systemName: "square.and.pencil")
                    .font(.system(size: 13.5))
                    .foregroundStyle(Strata.muted)
                    .frame(width: 30, height: 30)
            }
            .buttonStyle(.plain)
            .help(model.L("New chat", "新建对话"))
        }
        .padding(3)
        .background(Strata.card, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 11, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
        .shadow(color: colorScheme == .light ? .black.opacity(0.05) : .clear, radius: 4, y: 1)
    }

    // MARK: - Hero (Empty Chat State)

    private var heroView: some View {
        VStack(spacing: 14) {
            Spacer()
            Text(model.L("Ask anything", "有问题，尽管问"))
                .font(.system(size: 30, weight: .heavy))
                .tracking(-0.5)
                .foregroundStyle(Strata.text)

            // Agent Harness notice (explicitly requested by user)
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "info.circle")
                    .font(.system(size: 14))
                    .foregroundStyle(Strata.accent)
                    .padding(.top, 2)
                VStack(alignment: .leading, spacing: 5) {
                    Text(model.L(
                        "Built-in chat is for quick local testing only — it has no Agent Harness (no file editing, shell, or tool loop).",
                        "内置对话仅用于简单测试，不包含 Agent Harness（无代码读写、终端执行或工具循环）。"
                    ))
                    .font(.system(size: 12.5))
                    .foregroundStyle(Strata.muted)
                    HStack(spacing: 6) {
                        Text(model.L(
                            "For full agent capabilities, connect DeepSeek Harness, Claude Code, Codex, or OpenCode.",
                            "如需完整智能体体验，请接入 DeepSeek Harness、Claude Code、Codex 或 OpenCode。"
                        ))
                        .font(.system(size: 12.5))
                        .foregroundStyle(Strata.muted)
                        Spacer(minLength: 4)
                        Button(model.L("Set up →", "前往接入 →")) {
                            model.tab = .settings
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 12.5, weight: .semibold))
                        .foregroundStyle(Strata.accent)
                    }
                }
            }
            .padding(.horizontal, 15)
            .padding(.vertical, 11)
            .frame(maxWidth: 620, alignment: .leading)
            .background(Strata.card, in: RoundedRectangle(cornerRadius: 13, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 13, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))

            if !model.isUsable {
                if model.phase == .error, let err = model.state?.engine?.error {
                    Text(err)
                        .font(.system(size: 13))
                        .foregroundStyle(Strata.bad)
                        .frame(maxWidth: 560)
                        .multilineTextAlignment(.center)
                } else {
                    Text(model.L(
                        "Model is not loaded yet — click Load in the top right.",
                        "模型还没加载，点击右上角「加载」。"
                    ))
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Strata.warn)
                }
            }
            Spacer()
        }
        .padding(.horizontal, 24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    // MARK: - Conversation Transcript

    private var transcriptView: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: 18) {
                    ForEach(model.activeMessages) { message in
                        MessageBubble(
                            message: message,
                            showThinking: model.chatSettings.showThinking,
                            isStreaming: model.isSending && message.id == model.streamingMessageID,
                            prefill: (model.isSending && message.id == model.streamingMessageID) ? model.prefillProgress : nil,
                            lang: model.lang,
                            onCopy: { model.copyToPasteboard(message.content, label: model.L("Copied message", "已复制回复")) }
                        )
                        .id(message.id)
                    }
                    Color.clear.frame(height: 10).id("chat-bottom")
                }
                .frame(maxWidth: 780)
                .padding(.horizontal, 24)
                .padding(.top, 22)
                .frame(maxWidth: .infinity)
            }
            .onChange(of: model.activeMessages.count) { _, _ in
                proxy.scrollTo("chat-bottom", anchor: .bottom)
            }
        }
    }

    // MARK: - Strata 2-Row Rounded Composer

    private var composerSection: some View {
        let ctx = model.contextInfo(draft: model.draftText)
        let canSend = !model.isSending && model.isUsable && (!model.draftText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !model.pendingAttachments.isEmpty)

        return VStack(spacing: 0) {
            VStack(alignment: .leading, spacing: 8) {
                if !model.pendingAttachments.isEmpty {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 6) {
                            ForEach(model.pendingAttachments) { att in
                                HStack(spacing: 6) {
                                    Image(systemName: att.kind == "image" ? "photo" : att.kind == "pdf" ? "doc.richtext" : "doc.text")
                                        .font(.system(size: 11.5))
                                        .foregroundStyle(Strata.accent)
                                    Text(att.name)
                                        .font(.system(size: 12))
                                        .foregroundStyle(Strata.text)
                                        .lineLimit(1)
                                    Button {
                                        model.removeAttachment(att.id)
                                    } label: {
                                        Image(systemName: "xmark")
                                            .font(.system(size: 9.5, weight: .bold))
                                            .foregroundStyle(Strata.muted)
                                    }
                                    .buttonStyle(.plain)
                                }
                                .padding(.horizontal, 9)
                                .padding(.vertical, 5)
                                .background(Strata.bg, in: Capsule())
                                .overlay(Capsule().strokeBorder(Strata.line, lineWidth: 1))
                            }
                        }
                    }
                }

                // Prompt input
                TextField(
                    model.L("Ask anything…", "有问题，尽管问……"),
                    text: $model.draftText,
                    axis: .vertical
                )
                .textFieldStyle(.plain)
                .font(.system(size: 14.5))
                .foregroundStyle(Strata.text)
                .lineLimit(1...8)
                .focused($composerFocused)
                .onKeyPress(keys: [.return]) { press in
                    if press.modifiers.contains(.shift) {
                        return .ignored
                    }
                    if canSend {
                        sendCurrent()
                    }
                    return .handled
                }
                .padding(.top, 2)

                // Bottom composer toolbar
                HStack(spacing: 8) {
                    // Attach file / image
                    Button {
                        pickAttachments()
                    } label: {
                        Image(systemName: "plus.circle")
                            .font(.system(size: 16))
                            .foregroundStyle(Strata.muted)
                            .frame(width: 28, height: 28)
                    }
                    .buttonStyle(.plain)
                    .help(model.L("Attach files or images (or drag onto chat)", "添加文件或图片（也可直接拖入对话区）"))

                    // Export Markdown
                    Button {
                        exportChat()
                    } label: {
                        Image(systemName: "arrow.down.to.line")
                            .font(.system(size: 14.5))
                            .foregroundStyle(model.activeMessages.isEmpty ? Strata.faint : Strata.muted)
                            .frame(width: 28, height: 28)
                    }
                    .buttonStyle(.plain)
                    .disabled(model.activeMessages.isEmpty)
                    .help(model.L("Export conversation as Markdown", "导出对话为 Markdown"))

                    // Chat settings chip
                    Button {
                        showingSettings.toggle()
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: "sparkles")
                                .font(.system(size: 12))
                                .foregroundStyle(model.chatSettings.effort == "none" ? Strata.muted : Strata.accent)
                            Text(chatSettingsChipLabel)
                                .font(.system(size: 12.5, weight: .medium))
                                .foregroundStyle(Strata.text)
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Strata.bg, in: Capsule())
                        .overlay(Capsule().strokeBorder(Strata.line, lineWidth: 1))
                    }
                    .buttonStyle(.plain)
                    .popover(isPresented: $showingSettings, arrowEdge: .top) {
                        ChatSettingsPopover()
                            .environmentObject(model)
                    }

                    Spacer()

                    // Codex-style context ring
                    Button {
                        showingContext.toggle()
                    } label: {
                        HStack(spacing: 5) {
                            ContextRing(fraction: ctx.fraction, size: 18, lineWidth: 2.4)
                            Text("\(Int((ctx.fraction * 100).rounded()))%")
                                .font(.system(size: 12, weight: .medium).monospacedDigit())
                                .foregroundStyle(Strata.muted)
                        }
                        .padding(.horizontal, 7)
                        .padding(.vertical, 4)
                        .background(Strata.bg, in: Capsule())
                        .overlay(Capsule().strokeBorder(Strata.line, lineWidth: 1))
                    }
                    .buttonStyle(.plain)
                    .popover(isPresented: $showingContext, arrowEdge: .top) {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(model.L("Context Window", "上下文用量"))
                                .font(.system(size: 13, weight: .bold))
                                .foregroundStyle(Strata.text)
                            Text("\(Fmt.tokens(ctx.used)) / \(Fmt.tokens(ctx.limit)) tokens (\(Int((ctx.fraction * 100).rounded()))%)")
                                .font(.system(size: 12.5).monospacedDigit())
                                .foregroundStyle(Strata.muted)
                            if ctx.cached > 0 {
                                Text(model.L(
                                    "Prefix cache reused: \(Fmt.number(Double(ctx.cached))) tokens",
                                    "前缀缓存命中：\(Fmt.number(Double(ctx.cached))) tokens"
                                ))
                                .font(.system(size: 12))
                                .foregroundStyle(Strata.accent)
                            }
                            if !ctx.exact {
                                Text(model.L("Estimated until the first reply completes.", "首轮回复完成后显示精确 token 计数。"))
                                    .font(.system(size: 11.5))
                                    .foregroundStyle(Strata.faint)
                            }
                        }
                        .padding(14)
                        .frame(width: 260, alignment: .leading)
                    }

                    Text(model.L("Shift+Enter newline", "Shift+Enter 换行"))
                        .font(.system(size: 11.5))
                        .foregroundStyle(Strata.faint)

                    if model.isSending {
                        Button {
                            model.stopGeneration()
                        } label: {
                            Image(systemName: "stop.fill")
                                .font(.system(size: 12))
                                .foregroundStyle(.white)
                                .frame(width: 32, height: 32)
                                .background(Strata.bad, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        }
                        .buttonStyle(.plain)
                    } else {
                        Button {
                            sendCurrent()
                        } label: {
                            Image(systemName: "paperplane.fill")
                                .font(.system(size: 13))
                                .foregroundStyle(.white)
                                .frame(width: 32, height: 32)
                                .background(
                                    Strata.accent.opacity(canSend ? 1.0 : 0.35),
                                    in: RoundedRectangle(cornerRadius: 10, style: .continuous)
                                )
                        }
                        .buttonStyle(.plain)
                        .disabled(!canSend)
                    }
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 13)
            .padding(.bottom, 11)
            .background(Strata.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 18, style: .continuous)
                    .strokeBorder(composerFocused ? Strata.accent.opacity(0.75) : Strata.line, lineWidth: composerFocused ? 1.5 : 1)
            )
            .shadow(color: colorScheme == .light ? .black.opacity(0.05) : .clear, radius: 10, y: 2)
            .frame(maxWidth: 780)
            .padding(.horizontal, 24)
            .padding(.top, 8)
            .padding(.bottom, 18)
        }
    }

    private var chatSettingsChipLabel: String {
        let effort = model.chatSettings.effort
        if effort == "none" {
            return model.L("Chat settings", "对话设置")
        }
        return model.L("Thinking: \(effort)", "思考：\(effort)")
    }

    private func sendCurrent() {
        let text = model.draftText
        model.draftText = ""
        model.sendMessage(text)
    }

    private func pickAttachments() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        if panel.runModal() == .OK {
            model.addAttachments(urls: panel.urls)
        }
    }

    private func handleDrop(_ providers: [NSItemProvider]) -> Bool {
        var matched = false
        for provider in providers where provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
            matched = true
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
                guard let data = item as? Data, let url = URL(dataRepresentation: data, relativeTo: nil) else { return }
                Task { @MainActor in
                    model.addAttachments(urls: [url])
                }
            }
        }
        return matched
    }

    private func exportChat() {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = model.suggestedChatFilename()
        panel.allowedContentTypes = [.plainText]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            try model.saveChatMarkdown(to: url)
            model.showToast(model.L("Exported chat Markdown", "已导出 Markdown 对话"))
        } catch {
            model.showToast(error.localizedDescription)
        }
    }
}

// MARK: - Sidebar Row

private struct ConversationRow: View {
    let conv: Conversation
    let active: Bool
    let lang: AppLang
    let onSelect: () -> Void
    let onDelete: () -> Void
    @State private var hovered = false

    var body: some View {
        HStack(spacing: 8) {
            VStack(alignment: .leading, spacing: 2) {
                Text(conv.displayTitle(lang: lang))
                    .font(.system(size: 13, weight: active ? .semibold : .regular))
                    .foregroundStyle(Strata.text)
                    .lineLimit(1)
                Text(TimeLabel.format(conv.updatedAt / 1000.0))
                    .font(.system(size: 11))
                    .foregroundStyle(Strata.faint)
            }
            Spacer(minLength: 4)
            if hovered || active {
                Button(action: onDelete) {
                    Image(systemName: "trash")
                        .font(.system(size: 11.5))
                        .foregroundStyle(Strata.muted)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .fill(active ? Strata.bg : (hovered ? Strata.bg.opacity(0.6) : .clear))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .strokeBorder(active ? Strata.line : .clear, lineWidth: 1)
        )
        .contentShape(Rectangle())
        .onTapGesture(perform: onSelect)
        .onHover { hovered = $0 }
    }
}

// MARK: - Message Bubble

private struct MessageBubble: View {
    let message: ChatMessage
    let showThinking: Bool
    let isStreaming: Bool
    let prefill: PrefillProgress?
    let lang: AppLang
    let onCopy: () -> Void
    @State private var thinkingExpanded = false

    var body: some View {
        if message.role == "user" {
            HStack {
                Spacer(minLength: 80)
                VStack(alignment: .trailing, spacing: 6) {
                    if let atts = message.attachments, !atts.isEmpty {
                        HStack(spacing: 6) {
                            ForEach(atts) { att in
                                Label(att.name, systemImage: att.kind == "image" ? "photo" : "doc.text")
                                    .font(.system(size: 11.5))
                                    .foregroundStyle(Strata.muted)
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 4)
                                    .background(Strata.card, in: Capsule())
                                    .overlay(Capsule().strokeBorder(Strata.line, lineWidth: 1))
                            }
                        }
                    }
                    if !message.content.isEmpty {
                        Text(message.content)
                            .font(.system(size: 14))
                            .foregroundStyle(Strata.text)
                            .textSelection(.enabled)
                            .padding(.horizontal, 14)
                            .padding(.vertical, 10)
                            .background(Strata.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
                    }
                }
            }
        } else {
            VStack(alignment: .leading, spacing: 8) {
                if showThinking, let reasoning = message.reasoning, !reasoning.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        Button {
                            thinkingExpanded.toggle()
                        } label: {
                            HStack(spacing: 6) {
                                Image(systemName: thinkingExpanded ? "chevron.down" : "chevron.right")
                                    .font(.system(size: 10.5, weight: .semibold))
                                Image(systemName: "sparkles")
                                    .font(.system(size: 11.5))
                                    .foregroundStyle(Strata.accent)
                                Text(thinkingHeader)
                                    .font(.system(size: 12.5, weight: .semibold))
                                Spacer()
                            }
                            .foregroundStyle(Strata.muted)
                        }
                        .buttonStyle(.plain)

                        if thinkingExpanded || (isStreaming && message.content.isEmpty) {
                            Text(reasoning)
                                .font(.system(size: 12.5))
                                .foregroundStyle(Strata.muted)
                                .lineSpacing(3)
                                .textSelection(.enabled)
                                .padding(.top, 2)
                        }
                    }
                    .padding(.horizontal, 13)
                    .padding(.vertical, 9)
                    .background(Strata.card, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
                }

                if let error = message.error, !error.isEmpty {
                    Label(error, systemImage: "exclamationmark.triangle.fill")
                        .font(.system(size: 13))
                        .foregroundStyle(Strata.bad)
                        .padding(12)
                        .background(Strata.badSoft, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                } else if !message.content.isEmpty {
                    MarkdownText(source: message.content)
                } else if isStreaming {
                    if let pp = prefill, (message.reasoning ?? "").isEmpty {
                        VStack(alignment: .leading, spacing: 6) {
                            HStack(spacing: 8) {
                                ProgressView().controlSize(.small)
                                let pctInt = Int(pp.pct.rounded())
                                let label: String = {
                                    if pp.processed > 0 {
                                        let speed = pp.tps.map { String(format: " · %.0f tok/s", $0) } ?? ""
                                        let eta = (pp.etaS ?? 0) >= 1
                                            ? (lang == .zh ? " · 剩余 ~\(Int(pp.etaS!.rounded()))s" : " · ~\(Int(pp.etaS!.rounded()))s left")
                                            : ""
                                        return lang == .zh
                                            ? "正在读取提示词 \(Fmt.number(Double(pp.processed))) / \(Fmt.number(Double(pp.total))) tok (\(pctInt)%)\(speed)\(eta)"
                                            : "Prefilling prompt \(Fmt.number(Double(pp.processed))) / \(Fmt.number(Double(pp.total))) tok (\(pctInt)%)\(speed)\(eta)"
                                    }
                                    return lang == .zh
                                        ? "正在读取提示词（\(Fmt.number(Double(pp.total))) tokens）…"
                                        : "Prefilling prompt (\(Fmt.number(Double(pp.total))) tokens)…"
                                }()
                                Text(label)
                                    .font(.system(size: 12.5).monospacedDigit())
                                    .foregroundStyle(Strata.muted)
                            }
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
                            .frame(width: 280, height: 5)
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 9)
                        .background(Strata.card, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Strata.line, lineWidth: 1))
                    } else {
                        HStack(spacing: 8) {
                            ProgressView().controlSize(.small)
                            Text(lang == .zh ? "思考中…" : "Thinking…")
                                .font(.system(size: 13))
                                .foregroundStyle(Strata.muted)
                        }
                    }
                }

                if let meta = message.meta, !meta.isEmpty {
                    HStack(spacing: 10) {
                        Text(meta)
                            .font(.system(size: 11.5).monospacedDigit())
                            .foregroundStyle(Strata.faint)
                        if !message.content.isEmpty {
                            Button(action: onCopy) {
                                Image(systemName: "doc.on.doc")
                                    .font(.system(size: 11))
                                    .foregroundStyle(Strata.muted)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var thinkingHeader: String {
        if let s = message.reasoningS {
            return lang == .zh ? String(format: "思考过程（%.1f 秒）", s) : String(format: "Thought for %.1fs", s)
        }
        return lang == .zh ? "思考过程" : "Reasoning"
    }
}

// MARK: - Chat Settings Popover

private struct ChatSettingsPopover: View {
    @EnvironmentObject private var model: SparrowModel

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(model.L("Chat Settings", "对话参数设置"))
                    .font(.system(size: 14, weight: .bold))
                    .foregroundStyle(Strata.text)
                Spacer()
                Button(model.L("Reset", "恢复默认")) {
                    model.resetChatSettings()
                }
                .buttonStyle(.plain)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(Strata.accent)
            }

            VStack(alignment: .leading, spacing: 5) {
                Text(model.L("Reasoning Effort", "思考深度"))
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Strata.muted)
                Picker("", selection: $model.chatSettings.effort) {
                    Text(model.L("Off", "关闭")).tag("none")
                    Text("Low").tag("low")
                    Text("Medium").tag("medium")
                    Text("High").tag("high")
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            }

            Toggle(model.L("Show thinking process", "展开显示思考过程"), isOn: $model.chatSettings.showThinking)
                .font(.system(size: 12.5))
            Toggle(model.L("Preserve thinking in multi-turn history", "多轮对话保留历史思考"), isOn: $model.chatSettings.preserveThinking)
                .font(.system(size: 12.5))
                .disabled(model.chatSettings.effort == "none")

            Divider()

            HStack {
                Text("Temperature").font(.system(size: 12.5)).foregroundStyle(Strata.muted)
                Spacer()
                Text(String(format: "%.2f", model.chatSettings.temperature))
                    .font(.system(size: 12).monospacedDigit())
            }
            Slider(value: $model.chatSettings.temperature, in: 0...2, step: 0.05)

            HStack {
                Text("Top-P").font(.system(size: 12.5)).foregroundStyle(Strata.muted)
                Spacer()
                Text(String(format: "%.2f", model.chatSettings.topP))
                    .font(.system(size: 12).monospacedDigit())
            }
            Slider(value: $model.chatSettings.topP, in: 0.05...1, step: 0.05)

            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Max Tokens").font(.system(size: 11.5)).foregroundStyle(Strata.muted)
                    StrataInputField(placeholder: model.L("Auto", "自动"), text: $model.chatSettings.maxTokens, monospaced: true)
                }
                VStack(alignment: .leading, spacing: 3) {
                    Text("Seed").font(.system(size: 11.5)).foregroundStyle(Strata.muted)
                    StrataInputField(placeholder: model.L("Random", "随机"), text: $model.chatSettings.seed, monospaced: true)
                }
            }
        }
        .padding(16)
        .frame(width: 300)
        .onChange(of: model.chatSettings) { _, _ in
            model.saveChatSettings()
        }
    }
}
