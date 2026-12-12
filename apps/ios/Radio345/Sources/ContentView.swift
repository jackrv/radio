import SwiftUI

extension Color {
    static let radioBg = Color(red: 0.043, green: 0.067, blue: 0.102)
    static let radioSurface = Color(red: 0.071, green: 0.110, blue: 0.161)
    static let radioSurface2 = Color(red: 0.098, green: 0.153, blue: 0.216)
    static let radioBorder = Color(red: 0.153, green: 0.208, blue: 0.267)
    static let radioLime = Color(red: 0.722, green: 0.937, blue: 0.525)
    static let radioMuted = Color(red: 0.569, green: 0.627, blue: 0.694)
    static let radioOk = Color(red: 0.498, green: 0.847, blue: 0.643)
    static let radioWarn = Color(red: 0.941, green: 0.769, blue: 0.424)
    static let radioBad = Color(red: 1.0, green: 0.561, blue: 0.561)
    static let radioText = Color(red: 0.957, green: 0.969, blue: 0.984)
}

struct ContentView: View {
    @Environment(RadioModel.self) private var model
    @Environment(\.displayScale) private var displayScale
    @State private var showSettings = false
    @State private var page = 1
    @State private var glowCenters: [GlowCenters.Source: CGPoint] = [:]

    var body: some View {
        ZStack {
            Color.radioBg.ignoresSafeArea()
            glowBackground
            if model.settings.isGuest {
                RadioPage(showSettings: $showSettings, glowCenters: $glowCenters)
            } else if model.settings.isConfigured {
                TabView(selection: $page) {
                    SelectionPage().tag(0)
                    RadioPage(showSettings: $showSettings, glowCenters: $glowCenters).tag(1)
                    HistoryPage().tag(2)
                }
                .tabViewStyle(.page(indexDisplayMode: .always))
                .indexViewStyle(.page(backgroundDisplayMode: .never))
            } else {
                NavigationStack { SettingsView() }
            }
        }
        .sheet(isPresented: $showSettings) { NavigationStack { SettingsView(isSheet: true) } }
        .tint(.radioLime)
    }

    private var glowBackground: some View {
        let onRadioPage = model.settings.isGuest || (model.settings.isConfigured && page == 1)
        let tx = model.transmitter
        let receive = onRadioPage && !tx.isTransmitting ? model.glow : 0
        let transmit = onRadioPage && tx.micOpen ? 0.15 + 0.85 * tx.level : 0
        return GeometryReader { proxy in
            ZStack {
                AirGlow(color: .radioLime, target: 0.24 * receive, rise: 0.25, fall: 0.7,
                        center: glowCenter(.player, in: proxy))
                AirGlow(color: .radioBad, target: 0.30 * transmit, rise: 0.09, fall: 0.3,
                        center: glowCenter(.ptt, in: proxy))
                // Легкий шум прибирає смуги в темних градієнтах.
                Rectangle().fill(ImagePaint(image: Image("GlowDither"), scale: 1 / displayScale))
            }
        }
        .ignoresSafeArea(.container)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    private func glowCenter(_ source: GlowCenters.Source, in proxy: GeometryProxy) -> UnitPoint {
        let frame = proxy.frame(in: .global)
        guard let point = glowCenters[source], frame.width > 0, frame.height > 0 else { return .center }
        return UnitPoint(x: (point.x - frame.minX) / frame.width, y: (point.y - frame.minY) / frame.height)
    }
}

// MARK: Сторінка рації

private struct RadioPage: View {
    @Environment(RadioModel.self) private var model
    @Binding var showSettings: Bool
    @Binding var glowCenters: [GlowCenters.Source: CGPoint]

    var body: some View {
        VStack(spacing: 0) {
            TopBar(showSettings: $showSettings)
                .padding(.top, 8)
            Spacer(minLength: 24)
            ListenVisualizer()
            Spacer(minLength: 24)
            if !model.settings.isGuest || model.transmitter.serverEnabled {
                PTTButton()
                    .padding(.bottom, 44)  // над крапками сторінок
            }
        }
        .padding(.horizontal, 20)
        .backgroundPreferenceValue(GlowCenters.self) { centers in
            GeometryReader { proxy in
                let frame = proxy.frame(in: .global)
                let positions = centers.mapValues { anchor in
                    let point = proxy[anchor]
                    return CGPoint(x: frame.minX + point.x, y: frame.minY + point.y)
                }
                Color.clear.onChange(of: positions, initial: true) { _, positions in
                    glowCenters = positions
                }
            }
            .allowsHitTesting(false)
        }
    }
}

private struct GlowCenters: PreferenceKey {
    enum Source { case player, ptt }

    static let defaultValue: [Source: Anchor<CGPoint>] = [:]
    static func reduce(value: inout [Source: Anchor<CGPoint>], nextValue: () -> [Source: Anchor<CGPoint>]) {
        value.merge(nextValue(), uniquingKeysWith: { _, new in new })
    }
}

private struct AirGlow: View {
    let color: Color
    let target: Double
    let rise: Double
    let fall: Double
    let center: UnitPoint
    @State private var opacity = 0.0

    var body: some View {
        RadialGradient(colors: [color.opacity(opacity), .clear], center: center, startRadius: 0, endRadius: 600)
            .onChange(of: target, initial: true) { old, new in
                withAnimation(.easeOut(duration: new >= old ? rise : fall)) { opacity = new }
            }
    }
}

struct TopBar: View {
    @Environment(RadioModel.self) private var model
    @Binding var showSettings: Bool

    var body: some View {
        HStack(spacing: 10) {
            if model.settings.isGuest {
                Label("Наживо", systemImage: "dot.radiowaves.left.and.right")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Color.radioLime)
            } else {
                channelMenu
            }
            Spacer()
            RoundIcon(systemName: model.atHome ? "house.fill" : "house",
                      active: model.atHome, label: model.atHome ? "Вдома, звук вимкнено" : "Вдома") {
                withAnimation(.snappy) { model.atHome.toggle() }
            }
            RoundIcon(systemName: "gearshape", active: false, label: "Налаштування") { showSettings = true }
        }
    }

    private var channelMenu: some View {
        Menu {
            Picker("Канал", selection: Binding(get: { model.settings.channel }, set: model.switchChannel)) {
                ForEach(StreamChannel.allCases) { channel in
                    Label(channel.title, systemImage: channel == .live ? "dot.radiowaves.left.and.right" : "text.badge.checkmark")
                        .tag(channel)
                }
            }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: model.settings.channel == .live ? "dot.radiowaves.left.and.right" : "text.badge.checkmark")
                Text(model.settings.channel.title).fontWeight(.semibold)
                Image(systemName: "chevron.down").font(.caption2.weight(.bold)).foregroundStyle(Color.radioMuted)
            }
            .font(.subheadline)
            .foregroundStyle(Color.radioLime)
            .padding(.horizontal, 14)
            .frame(height: 40)
            .background(Color.radioSurface, in: Capsule())
        }
    }
}

struct RoundIcon: View {
    let systemName: String
    let active: Bool
    let label: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: systemName)
                .font(.system(size: 17, weight: .semibold))
                .foregroundStyle(active ? Color.black : Color.radioMuted)
                .frame(width: 40, height: 40)
                .background(active ? Color.radioWarn : Color.radioSurface, in: Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// Центр сторінки: смуги рівня того, що реально грає. Торкання — слухати / стоп.
struct ListenVisualizer: View {
    @Environment(RadioModel.self) private var model

    var body: some View {
        let transmitting = model.transmitter.isTransmitting
        listenPanel
            .opacity(transmitting ? 0 : 1)
            .allowsHitTesting(!transmitting)
            .accessibilityHidden(transmitting)
            .overlay(alignment: .top) {
                if let startedAt = model.transmitter.startedAt {
                    TransmitPanel(startedAt: startedAt)
                        .transition(.opacity)
                }
            }
            .animation(.easeInOut(duration: 0.18), value: transmitting)
    }

    private var listenPanel: some View {
        VStack(spacing: 18) {
            Button(action: model.toggle) {
                ZStack {
                    if model.isListening {
                        LevelBars(levels: model.levels, color: model.atHome ? .radioWarn : .radioLime)
                            .transition(.opacity)
                    } else {
                        VStack(spacing: 10) {
                            Image(systemName: "play.fill").font(.system(size: 34, weight: .bold))
                            Text("Слухати").font(.headline)
                        }
                        .foregroundStyle(Color.radioLime)
                        .transition(.opacity)
                    }
                }
                .frame(maxWidth: .infinity)
                .frame(height: 120)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .anchorPreference(key: GlowCenters.self, value: .center) { [.player: $0] }
            .accessibilityLabel(model.isListening ? "Зупинити прослуховування" : "Слухати ефір")

            VStack(spacing: 6) {
                HStack(spacing: 6) {
                    Circle().fill(statusColor).frame(width: 8, height: 8)
                    Text(statusText).font(.subheadline.weight(.medium))
                }
                .foregroundStyle(model.isSoundActive && model.isListening ? Color.radioText : Color.radioMuted)
                if let clip = model.clips.first {
                    Text(clip.text)
                        .font(.footnote)
                        .foregroundStyle(Color.radioMuted)
                        .lineLimit(2)
                        .multilineTextAlignment(.center)
                    Text(clip.date.formatted(date: .omitted, time: .shortened))
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(Color.radioMuted.opacity(0.7))
                }
            }
            .animation(.easeInOut(duration: 0.2), value: model.isSoundActive)
        }
        .animation(.easeInOut(duration: 0.25), value: model.isListening)
    }

    private var statusText: String {
        if !model.isListening {
            return model.airState == .unknown ? "Не слухаю" : model.airState.text(model.settings.receiver.title)
        }
        if case .retrying = model.state, !model.lastError.isEmpty {
            return "\(model.state.text) · \(model.lastError)"
        }
        guard model.state == .playing else { return model.state.text }
        if model.atHome { return model.isSoundActive ? "Передача · вдома без звуку" : "Вдома (\(model.homeReason ?? "вручну")) · звук вимкнено" }
        return model.isSoundActive ? "Передача" : "Тиша в ефірі"
    }

    private var statusColor: Color {
        switch model.state {
        case .playing:
            if model.atHome { return .radioWarn }
            return model.isSoundActive ? .radioLime : .radioOk
        case .connecting, .buffering: return .radioWarn
        case .retrying, .failed: return .radioBad
        case .waiting: return .radioOk
        case .idle: return model.airState == .offline ? .radioBad : .radioMuted
        }
    }
}

private struct TransmitPanel: View {
    @Environment(RadioModel.self) private var model
    let startedAt: Date

    var body: some View {
        let tx = model.transmitter
        let color: Color = tx.micOpen ? .radioBad : .radioWarn
        VStack(spacing: 18) {
            TransmitLevelBars(color: color)
                .frame(height: 120)
            TimelineView(.periodic(from: startedAt, by: 0.1)) { context in
                let elapsed = max(0, Int(context.date.timeIntervalSince(startedAt)))
                let heard = tx.lastVoiceAt.map { context.date.timeIntervalSince($0) < 0.65 } ?? false
                VStack(spacing: 6) {
                    HStack(spacing: 6) {
                        Circle().fill(color).frame(width: 8, height: 8)
                        Text(tx.micOpen
                             ? "Передача · \(elapsed / 60):\(elapsed % 60, format: .number.precision(.integerLength(2)))"
                             : "Підготовка…")
                            .font(.subheadline.weight(.medium).monospacedDigit())
                            .foregroundStyle(Color.radioText)
                    }
                    Text(!tx.micOpen ? "Мікрофон ще закритий" : (heard ? "Мікрофон чує голос" : "Говоріть"))
                        .font(.footnote)
                        .foregroundStyle(Color.radioMuted)
                }
            }
        }
    }
}

struct LevelBars: View {
    let levels: [Double]
    let color: Color

    var body: some View {
        HStack(alignment: .center, spacing: 4) {
            ForEach(levels.indices, id: \.self) { i in
                let level = levels[i]
                Capsule()
                    .fill(color.opacity(0.35 + 0.65 * level))
                    .frame(width: 5, height: max(4, 110 * level))
            }
        }
        .animation(.linear(duration: 0.07), value: levels)
    }
}

private struct TransmitLevelBars: View {
    @Environment(RadioModel.self) private var model
    let color: Color
    @State private var waveform: ScrollingWaveform?

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 60)) { _ in
            let bars = waveform?.bars(at: DispatchTime.now().uptimeNanoseconds) ?? []
            let columns = CGFloat(model.levels.count)
            Canvas { context, size in
                guard columns > 0 else { return }
                let spacing = min(9, size.width / columns)
                let width = spacing * (5.0 / 9)
                let left = (size.width - spacing * columns) / 2
                for bar in bars {
                    let column = CGFloat(bar.column)
                    let fade = min(1, column, columns - column)
                    guard fade > 0 else { continue }
                    let height = max(4, 110 * bar.level)
                    let rect = CGRect(x: left + column * spacing - width / 2, y: (size.height - height) / 2,
                                      width: width, height: height)
                    context.fill(Path(roundedRect: rect, cornerRadius: min(width, height) / 2),
                                 with: .color(color.opacity((0.35 + 0.65 * bar.level) * fade)))
                }
            }
        }
        .task {
            var history = ScrollingWaveform(columns: model.levels.count)
            let interval = ScrollingWaveform.sampleInterval
            while !Task.isCancelled {
                let now = DispatchTime.now().uptimeNanoseconds
                history.advance(to: now, level: model.transmitter.level)
                waveform = history
                let untilNext = interval - now % interval
                try? await Task.sleep(for: .nanoseconds(Int64(untilNext)))
            }
        }
    }
}

// MARK: PTT

/// Велика кругла кнопка передачі. У спокої «дихає»; під час передачі від неї розходяться хвилі,
/// а кругові смуги й ядро рухаються в такт голосу.
struct PTTButton: View {
    @Environment(RadioModel.self) private var model
    @State private var pressed = false
    @State private var beginTask: Task<Void, Never>?
    @State private var receive = 0.0

    private var available: Bool { model.transmitter.isAvailable }
    private var transmitting: Bool { pressed && model.transmitter.isTransmitting }
    private var warming: Bool { transmitting && !model.transmitter.micOpen }
    private var live: Bool { transmitting && model.transmitter.micOpen }

    var body: some View {
        VStack(spacing: 10) {
            TimelineView(.animation(minimumInterval: 1 / 60, paused: !available)) { context in
                let t = context.date.timeIntervalSinceReferenceDate
                let level = model.transmitter.level
                let warmup = warming ? model.transmitter.micWarmupProgress : 0
                let accent: Color = live ? .radioBad : (warming ? .radioWarn : .radioLime)
                ZStack {
                    if live {
                        ForEach(0..<4, id: \.self) { i in
                            let phase = (t * 0.9 + Double(i) / 4).truncatingRemainder(dividingBy: 1)
                            Circle()
                                .stroke(Color.radioBad.opacity((1 - phase) * (0.35 + 0.6 * level)),
                                        lineWidth: 2 + 8 * (1 - phase))
                                .frame(width: 176, height: 176)
                                .scaleEffect(1 + phase * (0.55 + 0.5 * level))
                        }
                        RadialBars(levels: model.transmitter.levels, rotation: t * 0.35)
                            .frame(width: 250, height: 250)
                    } else if warming {
                        Circle()
                            .stroke(Color.radioWarn.opacity(0.2), lineWidth: 3)
                            .frame(width: 196, height: 196)
                        Circle()
                            .trim(from: 0, to: warmup < 1 ? 0.9 * warmup : 0.9)
                            .stroke(Color.radioWarn, style: StrokeStyle(lineWidth: 3, lineCap: .round))
                            .rotationEffect(.degrees(-90 + max(0, warmup - 1) * 150))
                            .frame(width: 196, height: 196)
                    } else if available {
                        let breath = (sin(t * 1.7) + 1) / 2
                        Circle()
                            .stroke(Color.radioLime.opacity(0.08 + 0.14 * breath + 0.35 * receive), lineWidth: 10)
                            .frame(width: 200 + 10 * breath + 12 * receive, height: 200 + 10 * breath + 12 * receive)
                        Circle()
                            .stroke(Color.radioLime.opacity(0.05 + 0.06 * (1 - breath)), lineWidth: 1)
                            .frame(width: 232 + 14 * breath, height: 232 + 14 * breath)
                    }

                    Circle()
                        .fill(RadialGradient(colors: live ? [Color(red: 1, green: 0.45, blue: 0.42), Color(red: 0.75, green: 0.18, blue: 0.2)]
                                                          : [Color.radioSurface2, Color.radioSurface],
                                             center: .topLeading, startRadius: 10, endRadius: 220))
                        .overlay {
                            if !live {
                                Circle().fill(RadialGradient(colors: [accent.opacity(warming ? 0.38 * min(1, warmup) : 0.45 * receive),
                                                                      accent.opacity(warming ? 0.2 * min(1, warmup) : 0.25 * receive)],
                                                             center: .topLeading, startRadius: 10, endRadius: 220))
                            }
                        }
                        .overlay(Circle().stroke(live ? Color.white.opacity(0.35)
                                                      : (available ? accent.opacity(0.6 + 0.4 * receive) : Color.radioBorder),
                                                 lineWidth: 1.5))
                        .shadow(color: accent.opacity(live ? 0.55 * (0.4 + level) : 0.12),
                                radius: live ? 38 : 20)
                        .frame(width: 176, height: 176)
                        .anchorPreference(key: GlowCenters.self, value: .center) { [.ptt: $0] }
                        .scaleEffect(live ? 0.95 + 0.1 * level : (pressed ? 0.94 : 1))

                    VStack(spacing: 6) {
                        Image(systemName: live ? "waveform" : "mic.fill")
                            .font(.system(size: 40, weight: .semibold))
                            .symbolEffect(.variableColor.iterative, isActive: live)
                        Text(live ? "Передаю" : (warming ? "Зачекайте" : "PTT"))
                            .font(.system(size: 20, weight: .bold, design: .rounded))
                    }
                    .foregroundStyle(live ? Color.white : (available ? accent : Color.radioMuted.opacity(0.5)))
                }
                .frame(width: 290, height: 290)
            }
            .overlay {
                // Дотик через UIKit: миттєво (без затримки сторінок) і без свайпу, поки кнопку тримають.
                PressArea {
                    guard available, !pressed else { return }
                    pressed = true
                    beginTask = Task { await model.beginTransmit() }
                } onRelease: {
                    guard pressed else { return }
                    pressed = false
                    beginTask?.cancel()
                    beginTask = nil
                    model.endTransmit(playRelease: true)
                }
                .frame(width: 196, height: 196)
            }
            .accessibilityLabel(warming ? "Зачекайте, мікрофон ще закритий" : "Передача")
            .accessibilityHint(available ? "Утримуйте, щоб говорити" : model.transmitter.unavailableReason)
            .accessibilityAddTraits(.isButton)

            Text(model.transmitter.lastError ?? (available ? "Утримуйте, щоб говорити" : model.transmitter.unavailableReason))
                .font(.caption)
                .foregroundStyle(Color.radioMuted.opacity(0.8))
                .opacity(transmitting ? 0 : 1)
                .accessibilityHidden(transmitting)
        }
        .frame(maxWidth: .infinity)
        .onChange(of: transmitting ? 0 : model.glow, initial: true) { old, new in
            withAnimation(.easeOut(duration: new >= old ? 0.15 : 0.45)) { receive = new }
        }
    }
}

/// Кругла зона натискання: торкання доходить одразу (у контейнера сторінок вимикається
/// delaysContentTouches), а свайп сторінок заблоковано, доки палець на кнопці.
struct PressArea: UIViewRepresentable {
    var onPress: () -> Void
    var onRelease: () -> Void

    func makeUIView(context: Context) -> PressView {
        let view = PressView()
        view.backgroundColor = .clear
        view.isMultipleTouchEnabled = false
        return view
    }

    func updateUIView(_ view: PressView, context: Context) {
        view.onPress = onPress
        view.onRelease = onRelease
    }
}

final class PressView: UIView {
    var onPress: (() -> Void)?
    var onRelease: (() -> Void)?
    private weak var pager: UIScrollView?
    private var pressing = false

    override func didMoveToWindow() {
        super.didMoveToWindow()
        guard window != nil else { finish(); return }
        var view = superview
        while let current = view {
            if let scroll = current as? UIScrollView {
                scroll.delaysContentTouches = false
                pager = scroll
                break
            }
            view = current.superview
        }
    }

    override func point(inside point: CGPoint, with event: UIEvent?) -> Bool {
        let radius = min(bounds.width, bounds.height) / 2
        return hypot(point.x - bounds.midX, point.y - bounds.midY) <= radius
    }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard !pressing else { return }
        pressing = true
        pager?.isScrollEnabled = false
        onPress?()
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) { finish() }
    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) { finish() }

    private func finish() {
        guard pressing else { return }
        pressing = false
        pager?.isScrollEnabled = true
        onRelease?()
    }
}

/// Смуги по колу, довжина — рівень голосу; повільно обертаються.
struct RadialBars: View {
    let levels: [Double]
    let rotation: Double

    var body: some View {
        Canvas { context, size in
            let center = CGPoint(x: size.width / 2, y: size.height / 2)
            let inner = 100.0
            let count = 64
            for i in 0..<count {
                // Дзеркально: найсвіжіші рівні — вгорі й унизу одночасно.
                let mirrored = i < count / 2 ? i : count - 1 - i
                let index = levels.count - 1 - mirrored * levels.count / (count / 2) % levels.count
                let level = levels[max(0, min(levels.count - 1, index))]
                let angle = Double(i) / Double(count) * 2 * .pi + rotation
                let length = 3 + 30 * level
                var path = Path()
                path.move(to: CGPoint(x: center.x + cos(angle) * inner, y: center.y + sin(angle) * inner))
                path.addLine(to: CGPoint(x: center.x + cos(angle) * (inner + length),
                                         y: center.y + sin(angle) * (inner + length)))
                context.stroke(path, with: .color(Color.white.opacity(0.35 + 0.65 * level)),
                               style: StrokeStyle(lineWidth: 3, lineCap: .round))
            }
        }
    }
}

// MARK: Сторінка історії

struct HistoryPage: View {
    @Environment(RadioModel.self) private var model

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Історія").font(.system(size: 28, weight: .bold, design: .rounded))
                .padding(.horizontal, 20).padding(.top, 14).padding(.bottom, 10)
            if model.textState != .ok, model.textState != .unknown {
                Text(model.textState.text("Тексти, \(model.settings.textReceiver.title)") + (model.clips.isEmpty ? "" : " · показано збережене"))
                    .font(.footnote).foregroundStyle(Color.radioWarn)
                    .padding(.horizontal, 20).padding(.bottom, 8)
            }
            if model.clips.isEmpty {
                Spacer()
                Text("Фраз ще немає").foregroundStyle(Color.radioMuted).frame(maxWidth: .infinity)
                Spacer()
            } else {
                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(model.clips) { clip in
                            HistoryRow(clip: clip)
                            Divider().overlay(Color.radioBorder).padding(.leading, 20)
                        }
                    }
                    .padding(.bottom, 60)
                }
                .scrollIndicators(.hidden)
                .refreshable { await model.refreshNow() }
            }
        }
    }
}

struct HistoryRow: View {
    let clip: Clip

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            VStack(alignment: .leading, spacing: 0) {
                Text(clip.date.formatted(.dateTime.hour(.twoDigits(amPM: .omitted)).minute(.twoDigits)))
                    .font(.system(size: 26, weight: .bold, design: .rounded).monospacedDigit())
                    .foregroundStyle(Color.radioLime)
                Text(clip.date.formatted(.dateTime.second(.twoDigits)) + " с · " + String(format: "%.1f", clip.duration_s) + " с")
                    .font(.caption2.monospacedDigit())
                    .foregroundStyle(Color.radioMuted)
            }
            .frame(width: 78, alignment: .leading)
            VStack(alignment: .leading, spacing: 3) {
                Text(clip.text).font(.subheadline).frame(maxWidth: .infinity, alignment: .leading)
                if !clip.header.isEmpty, clip.header != clip.text {
                    Text(clip.header.replacingOccurrences(of: "\n", with: " · "))
                        .font(.caption2).foregroundStyle(Color.radioMuted).lineLimit(1)
                }
            }
            .padding(.top, 4)
            ReplayButton(clip: clip, compact: true).padding(.top, 2)
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 12)
    }
}

struct ReplayButton: View {
    @Environment(RadioModel.self) private var model
    let clip: Clip
    var compact = false

    var body: some View {
        Button { model.replay(clip) } label: {
            Image(systemName: model.replayingId == clip.id ? "speaker.wave.2.fill" : "play.fill")
                .font(compact ? .caption : .subheadline)
                .foregroundStyle(Color.radioLime)
                .frame(width: compact ? 30 : 38, height: compact ? 30 : 38)
                .background(Color.radioSurface2, in: Circle())
        }
        .buttonStyle(.plain)
        .disabled(!model.canReplay(clip))
        .opacity(model.canReplay(clip) ? 1 : 0.35)
        .accessibilityLabel("Повторити фразу")
    }
}

// MARK: Налаштування

struct SettingsView: View {
    @Environment(RadioModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    var isSheet = false

    var body: some View {
        @Bindable var bindable = model
        let settings = model.settings
        Group {
            if isSheet {
                Form {
                    Section("Звук") {
                        if !settings.isGuest {
                            NavigationLink { HomeSettingsView() } label: {
                                LabeledContent("Вдома", value: homeSummary)
                            }
                        }
                        Toggle(isOn: Binding(get: { settings.waitForAir }, set: model.setWaitForAir)) {
                            SettingLabel("Чекати ефір", hint: "У «Наживо» звук вмикається на мовлення, поки застосунок відкрито")
                        }
                    }
                    Section("Сповіщення") {
                        if !settings.isGuest {
                            Toggle(isOn: $bindable.notifyInBackground) {
                                SettingLabel("Текст фраз", hint: "Коли слухаєте у фоні")
                            }
                        }
                        Toggle(isOn: $bindable.notifyRadioMessages) {
                            SettingLabel("Повідомлення на рації", hint: "Вдома — без звуку")
                        }
                    }
                    Section("Інше") {
                        if !settings.isGuest {
                            NavigationLink { PhrasesSettingsView() } label: {
                                LabeledContent("Фрази для вибірки", value: phrasesSummary)
                            }
                        }
                        NavigationLink { ConnectionSettingsView() } label: {
                            LabeledContent("Підключення", value: connectionSummary)
                        }
                    }
                }
                .scrollContentBackground(.hidden)
                .background(Color.radioBg.ignoresSafeArea())
            } else {
                ConnectionSettingsView()
            }
        }
        .navigationTitle(isSheet ? "Налаштування" : "Підключення")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            Button(isSheet ? "Готово" : "Зберегти") {
                if isSheet { dismiss() }
            }
        }
    }

    private var phrasesSummary: String {
        let count = model.settings.selectionTerms.split(whereSeparator: { $0 == "," || $0 == "\n" })
            .filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }.count
        return count == 0 ? "не задано" : "\(count)"
    }

    private var connectionSummary: String {
        let settings = model.settings
        if settings.isGuest { return "гість" }
        if !settings.useEmbeddedTailscale { return "застосунок Tailscale" }
        return model.tailnet.signInURL != nil ? "потрібен вхід" : "вбудований Tailscale"
    }

    private var homeSummary: String {
        let settings = model.settings
        let ways = [settings.homeByBeacon ? "маячок" : nil, settings.homeByNetwork ? "мережа" : nil].compactMap { $0 }
        guard !ways.isEmpty else { return "вручну" }
        var text = ways.joined(separator: " + ")
        if settings.homeByBeacon, let problem = HomeSettingsView.problem(model) { text += " · \(problem)" }
        return text
    }
}


/// Назва перемикача з коротким поясненням під нею.
private struct SettingLabel: View {
    let title: String
    let hint: String
    init(_ title: String, hint: String) { self.title = title; self.hint = hint }
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title)
            Text(hint).font(.caption).foregroundStyle(Color.radioMuted)
        }
    }
}

private struct PhrasesSettingsView: View {
    @Environment(RadioModel.self) private var model

    var body: some View {
        @Bindable var settings = model.settings
        Form {
            Section {
                TextEditor(text: $settings.selectionTerms)
                    .frame(minHeight: 120)
                    .autocorrectionDisabled()
            } footer: {
                Text("Кожна фраза — з нового рядка або через кому. На сторінці вибірки (свайп праворуч від рації) видно лише фрази з ними.")
            }
        }
        .scrollContentBackground(.hidden)
        .background(Color.radioBg.ignoresSafeArea())
        .navigationTitle("Фрази для вибірки")
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// Tailscale і гостьова адреса.
private struct ConnectionSettingsView: View {
    @Environment(RadioModel.self) private var model
    var body: some View {
        let settings = model.settings
        Form {
            Section {
                Toggle("Вбудований Tailscale", isOn: Binding(
                    get: { settings.useEmbeddedTailscale }, set: { model.setEmbeddedTailscale($0) }
                ))
                if settings.useEmbeddedTailscale {
                    Text(model.tailnet.status)
                        .foregroundStyle(Color.radioMuted)
                    if let url = model.tailnet.signInURL {
                        Link("Увійти в Tailscale", destination: url)
                    }
                }
            } footer: {
                Text("Вимкніть, якщо на iPhone уже працює застосунок Tailscale.")
            }
            // Поле гостьової адреси прибрано 12.12: лишається лише скидання збереженої раніше.
            if settings.isGuest {
                Section {
                    LabeledContent("Вузол", value: settings.guestHost)
                    Button("Повернутися до свого вузла", role: .destructive) { _ = model.setGuestHost("") }
                } header: {
                    Text("Гість")
                }
            }
        }
        .scrollContentBackground(.hidden)
        .background(Color.radioBg.ignoresSafeArea())
        .navigationTitle("Підключення")
        .navigationBarTitleDisplayMode(.inline)
    }
}

private struct HomeSettingsView: View {
    @Environment(RadioModel.self) private var model
    @State private var threshold = -75.0

    static func problem(_ model: RadioModel) -> String? {
        if model.settings.homeBeaconID.isEmpty { return "чекаємо Pi" }
        switch model.homeBeaconStatus {
        case .needsPermission: return "немає дозволу"
        case .needsAlways: return "лише на екрані"
        case .unavailable: return "недоступно"
        default: return nil
        }
    }

    private var statusText: String {
        if model.settings.homeBeaconID.isEmpty { return "Очікуємо налаштування маячка від Pi." }
        switch model.homeBeaconStatus {
        case .needsPermission: return "Немає дозволу на геопозицію."
        case .needsAlways: return "У фоні не працює: дозвольте геопозицію «Завжди»."
        case .unavailable: return "Цей iPhone не стежить за маячками."
        case .visible: return "Маячок поруч."
        case .searching: return "Маячок не видно. Перевірте Bluetooth."
        case .off: return "Маячок вимкнено."
        }
    }

    var body: some View {
        let settings = model.settings
        let signal = model.homeBeaconRSSI
        let beaconReady = settings.homeByBeacon && !settings.homeBeaconID.isEmpty
        Form {
            Section {
                Toggle("Біля маячка Pi", isOn: Binding(get: { settings.homeByBeacon }, set: { model.setHomeByBeacon($0) }))
                Toggle("У домашній мережі", isOn: Binding(get: { settings.homeByNetwork }, set: { model.setHomeByNetwork($0) }))
            } header: {
                Text("Вмикати самостійно")
            } footer: {
                Text("Вдома звук вимкнено, щоб рація не чула телефон. Кнопкою з будиночком можна перемкнути вручну.")
            }
            if settings.homeByBeacon {
                Section {
                    Text(statusText).foregroundStyle(Color.radioMuted)
                    if beaconReady {
                        if let signal {
                            HStack {
                                Text("\(signal) дБм").monospacedDigit()
                                ProgressView(value: min(1, max(0, (Double(signal) + 100) / 65)))
                                    .tint(model.atHome ? Color.radioWarn : Color.radioLime)
                                    .accessibilityLabel("Рівень сигналу")
                            }
                        }
                        Toggle("Лише ближче до маячка", isOn: Binding(
                            get: { settings.homeBeaconThreshold != nil },
                            set: { model.setHomeBeaconThreshold($0 ? Int(threshold) : nil) }
                        ))
                        if settings.homeBeaconThreshold != nil {
                            HStack {
                                Text("Поріг \(Int(threshold)) дБм").foregroundStyle(Color.radioMuted)
                                Spacer()
                                Button("Узяти поточний") {
                                    guard let signal else { return }
                                    threshold = Double(min(-35, max(-100, signal)))
                                    model.setHomeBeaconThreshold(Int(threshold))
                                }
                                .buttonStyle(.borderless)
                                .disabled(signal == nil)
                            }
                            Slider(value: $threshold, in: -100 ... -35, step: 1) {
                                Text("Поріг входу")
                            } onEditingChanged: { editing in
                                if !editing { model.setHomeBeaconThreshold(Int(threshold)) }
                            }
                        }
                        if model.homeBeaconStatus == .needsPermission || model.homeBeaconStatus == .needsAlways {
                            Button("Дозволи застосунку") {
                                if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                            }
                        }
                    }
                } header: {
                    Text("Маячок")
                } footer: {
                    Text("Щоб зменшити зону, станьте на її межі й натисніть «Узяти поточний».")
                }
            }
        }
        .scrollContentBackground(.hidden)
        .background(Color.radioBg.ignoresSafeArea())
        .navigationTitle("Вдома")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            threshold = Double(model.settings.homeBeaconThreshold ?? -75)
            model.setHomeBeaconCalibration(true)
        }
        .onDisappear { model.setHomeBeaconCalibration(false) }
    }
}

struct SelectionPage: View {
    @Environment(RadioModel.self) private var model
    @State private var since = Calendar.current.startOfDay(for: Date())
    @State private var until = Date()
    @State private var items: [SelectionItem] = []
    @State private var total = 0
    @State private var busy = false
    @State private var searched = false
    @State private var error: String?
    @State private var applied: (String, Date, Date)?
    @State private var generation = UUID()
    @State private var task: Task<Void, Never>?

    private var terms: [String] {
        model.settings.selectionTerms.components(separatedBy: CharacterSet(charactersIn: ",;\n"))
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
    }
    private var changed: Bool {
        guard let applied else { return false }
        return applied.0 != model.settings.selectionTerms || applied.1 != since || applied.2 != until
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 10) {
                Text("Вибірка").font(.title3.bold())
                if searched { Text("\(total)").font(.caption).foregroundStyle(Color.radioMuted) }
                Spacer(minLength: 0)
                Menu("Період") {
                    Button("Сьогодні") { until = Date(); since = Calendar.current.startOfDay(for: until) }
                    Button("24 години") { until = Date(); since = until.addingTimeInterval(-86400) }
                    Button("7 днів") { until = Date(); since = until.addingTimeInterval(-7 * 86400) }
                }.font(.caption)
                Button(busy ? "Пошук…" : "Знайти") { search() }
                    .font(.caption).buttonStyle(.borderedProminent).controlSize(.small)
                    .disabled(busy || terms.isEmpty || since >= until)
            }
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 5) {
                    ForEach(Array(terms.enumerated()), id: \.offset) { _, term in
                        Text(term).font(.caption2).lineLimit(1).fixedSize(horizontal: true, vertical: false)
                            .padding(.horizontal, 8).padding(.vertical, 3)
                            .background(Color.radioLime.opacity(0.12), in: Capsule())
                    }
                }
            }
            if terms.isEmpty { Text("Додайте фрази в налаштуваннях рації").font(.caption).foregroundStyle(Color.radioMuted) }
            HStack(spacing: 8) {
                SelectionDateButton(label: "Від", value: $since)
                SelectionDateButton(label: "До", value: $until)
            }
            if since >= until { Text("Початок має бути раніше завершення").font(.caption).foregroundStyle(Color.radioBad) }
            if let error { Text(error).font(.caption).foregroundStyle(Color.radioBad) }
            if changed { Text("Фільтри змінено — натисніть «Знайти»").font(.caption).foregroundStyle(Color.radioMuted) }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    if searched && items.isEmpty && !busy && error == nil { Text("За цей період збігів немає").padding(.vertical) }
                    ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
                        let date = Date(timeIntervalSince1970: item.created)
                        if index == 0 || !Calendar.current.isDate(date, inSameDayAs: Date(timeIntervalSince1970: items[index - 1].created)) {
                            Text(date, format: .dateTime.day().month().year())
                                .font(.caption2).foregroundStyle(Color.radioMuted).padding(.top, 10).padding(.bottom, 2)
                        }
                        HStack(alignment: .firstTextBaseline, spacing: 12) {
                            Text(date, format: .dateTime.hour().minute())
                                .font(.title2.monospacedDigit().bold()).foregroundStyle(Color.radioLime)
                                .fixedSize(horizontal: true, vertical: false)
                            Text(item.text).font(.body).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                        }.padding(.vertical, 7)
                        Divider()
                    }
                    if items.count < total {
                        Button("Ще записи (\(items.count)/\(total))") { search(more: true) }
                            .disabled(busy || changed).padding(.vertical)
                    }
                }
            }
        }
        .padding(.horizontal, 16).padding(.top, 8).padding(.bottom, 32)
        .foregroundStyle(Color.white)
    }

    private func search(more: Bool = false) {
        task?.cancel()
        let token = UUID(); generation = token
        let query = more ? applied! : (model.settings.selectionTerms, since, until)
        let offset = more ? items.count : 0
        if !more { items = []; total = 0; searched = false }
        busy = true; error = nil
        task = Task {
            do {
                let result = try await model.fetchSelection(terms: query.0, since: query.1, until: query.2, offset: offset)
                guard !Task.isCancelled, generation == token else { return }
                items += result.items.filter { row in !items.contains { $0.id == row.id } }
                total = result.total; applied = query; searched = true
            } catch {
                guard !Task.isCancelled, generation == token else { return }
                let failure = error as NSError
                self.error = failure.domain == "selection" ? error.localizedDescription :
                    (error is DecodingError ? "Не вдалося прочитати відповідь Pi" : "Pi недоступний. Перевірте Tailscale та спробуйте ще раз")
            }
            if generation == token { busy = false }
        }
    }
}


private struct SelectionDateButton: View {
    let label: String
    @Binding var value: Date
    @State private var open = false

    var body: some View {
        Button { open = true } label: {
            HStack(spacing: 4) {
                Text(label).foregroundStyle(Color.radioMuted)
                Text(value, format: .dateTime.day().month(.twoDigits).hour().minute())
                    .monospacedDigit().lineLimit(1)
            }.font(.caption).frame(maxWidth: .infinity)
        }
        .buttonStyle(.bordered).controlSize(.small)
        .accessibilityLabel("\(label): \(value.formatted(date: .complete, time: .shortened))")
        .popover(isPresented: $open) {
            VStack(alignment: .leading, spacing: 12) {
                Text(label).font(.headline)
                DatePicker(label, selection: $value, displayedComponents: [.date, .hourAndMinute])
                    .labelsHidden().datePickerStyle(.compact)
                Button("Готово") { open = false }.frame(maxWidth: .infinity, alignment: .trailing)
            }
            .padding().presentationCompactAdaptation(.popover)
        }
    }
}
