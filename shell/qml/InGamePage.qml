import QtQuick
import Mudos

// The categories of the hard-edged in-game menu that are its own (Panes.inGame):
// the game and the console, Quick settings, Post-processing and Controls, for
// the game that is running. `guide` is the menu (TabsGuide).
SubPage {
    id: page
    property string part: "game"
    property var guide
    property var localFrameGen: null
    readonly property var frameGen: (guide && guide.frameGen) || localFrameGen
    property var presets: []
    property string activePreset: ""
    property bool browsingPresets: false
    title: ({ game: qsTr("This game"), quick: qsTr("Quick settings"), performance: qsTr("Post-processing"), controls: qsTr("Controls"), power: qsTr("Power") })[part]
    zone: "installed"
    hints: [{ button: "a", text: qsTr("Select") }].concat(menu.lit && menu.lit.key === "volume" ? controls.muteHint : [], [{ button: "b", text: qsTr("Back to game") }])
    onBack: () => {
        if (!page.browsingPresets) return false
        page.browsingPresets = false
        page.loadPresets()
        Qt.callLater(() => menu.forceActiveFocus())
        return true
    }

    ConsoleControls { id: controls; shell: page.shell; Component.onCompleted: if (page.part === "quick" || page.part === "performance") refresh() }
    PowerRows { id: power; shell: page.shell }
    readonly property var job: (Backend.jobs || []).find(j => j.progress >= 0 && !j.done) || null

    readonly property var flows: [{ value: 1.0, text: qsTr("Best") }, { value: 0.8, text: qsTr("Balanced") },
                                  { value: 0.6, text: qsTr("Fast") }, { value: 0.4, text: qsTr("Fastest") }]
    readonly property var sharpSteps: [0.0, 0.25, 0.5, 0.8, 1.0]

    function loadPresets() {
        const gid = shell && shell.runningId ? shell.runningId : ""
        if (!gid) return
        Backend.call("framegen.gamePresets", { gameId: gid }, (r, err) => {
            if (!err && r) {
                page.presets = r.presets || []
                page.activePreset = r.active || ""
            }
        })
    }
    function setFg(params, aboutKey, promptRestart) {
        const key = aboutKey || Object.keys(params)[0]
        Busy.run("framegen", qsTr("Changing…"), "framegen.set", params, r => {
            if (!r) return
            if (page.guide) page.guide.frameGen = r
            else page.localFrameGen = r
            if (promptRestart && !shell.frameGenActive(r) && !r.reason && page.guide && page.guide.askRestart) {
                page.guide.askRestart(() => shell.restartWithFrameGen(r))
            }
        }, { about: key })
    }
    function toggleShader(id) {
        const fg = page.frameGen
        const s = (fg && fg.running && fg.running.active && fg.running.settings) || (fg && fg.settings) || ({})
        const cur = Array.isArray(s.shaderEffects) ? s.shaderEffects.slice() : []
        const idx = cur.indexOf(id)
        if (idx >= 0) cur.splice(idx, 1)
        else cur.push(id)
        const payload = { shaderEffects: cur }
        if (idx < 0 && !s.shaders) payload.shaders = true
        page.setFg(payload, "fx:" + id, false)
    }
    function togglePreset(presetId) {
        const gid = shell && shell.runningId ? shell.runningId : ""
        if (!gid) return
        const next = page.activePreset === presetId ? "" : presetId
        Busy.run("reshade-active", qsTr("Updating…"), "framegen.setGamePreset", { gameId: gid, presetId: next }, r => {
            if (!r) return
            page.presets = r.presets || []
            page.activePreset = r.active || ""
        }, { about: "preset:" + presetId })
    }
    function openReShadePresets() {
        const gid = shell && shell.runningId ? shell.runningId : ""
        if (!gid) return
        page.browsingPresets = true
    }

    Component.onCompleted: {
        if (page.part === "performance") {
            if (!page.frameGen) {
                Backend.call("framegen.status", {}, (r, err) => {
                    if (!err && r) {
                        if (page.guide) page.guide.frameGen = r
                        else page.localFrameGen = r
                    }
                })
            }
            page.loadPresets()
        }
    }

    // Quitting, restarting and turning off lose what the game has not saved:
    // asked first (GuideMenu).
    readonly property var gameRows: [
        { key: "resume", text: qsTr("Resume"), action: () => shell.resumeGame() },
        Object.assign({ key: "settings", text: qsTr("Game settings") }, guide && guide.settings && guide.settings.items.length && shell.emulatorRows && shell.emulatorRows.length
            ? { rows: guide.settings.items, value: "" } : { enabled: false, about: qsTr("Not supported for this game") }),
        { key: "quit", text: qsTr("Quit game"), action: () => guide.askQuit() },
    ]
    readonly property var powerRows: power.rows.map(r => r.key === "sleep" ? r : Object.assign({}, r, { action: () => guide.askPower(r.text, r.action) }))

    readonly property var quickRows: [controls.volumeRow, controls.sinkRow].concat(controls.dims ? [controls.brightnessRow] : [], [
        { key: "wifi", text: qsTr("Wi-Fi"), busy: Busy.text("wifi") || Busy.text("wifi-join"), pending: !controls.wifi, enabled: controls.wifi.available !== false,
          value: controls.wifi.available === false ? undefined : !controls.wifi.enabled ? qsTr("Off") : controls.wifi.connected || qsTr("On"),
          rows: [{ key: "wifi-power", text: qsTr("Wi-Fi"), busy: Busy.text("wifi"), panel: Ui.onOff(controls.wifi.enabled, () => controls.toggleWifi()) }]
                .concat(!controls.wifi.enabled ? [] : Array.prototype.slice.call(controls.wifi.networks || []).filter(n => n.saved || n.ssid === controls.wifi.connected).map(n => ({
                    key: "net:" + n.ssid, text: n.ssid, inUse: n.ssid === controls.wifi.connected, hint: qsTr("Connect"), closes: true,
                    action: () => { if (n.ssid !== controls.wifi.connected) controls.connectWifi(n.ssid) } }))) },
        controls.bluetoothRow,
        { key: "downloads", text: qsTr("Downloads"), value: job ? qsTr("%1%").arg(Format.number(Math.round(job.progress * 100))) : qsTr("None"),
          rows: (Backend.jobs || []).map(j => ({ key: "job:" + j.id, text: j.title || shell.gameTitle(j.gameId), tells: true,
                                                 value: j.progress >= 0 ? qsTr("%1%").arg(Format.number(Math.round(j.progress * 100))) : "" })) },
        { key: "streaming", text: qsTr("Streaming"), busy: Busy.text("streaming"), enabled: !!controls.streaming.installed,
          panel: Ui.onOff(controls.streaming.enabled, () => controls.toggleStreaming()) },
    ])

    readonly property var rates: shell && shell.display && shell.display.rates || []
    readonly property var performanceRows: {
        const fg = page.frameGen
        const rows = []
        const active = !!(shell && shell.frameGenActive && shell.frameGenActive(fg))
        const s = (fg && fg.running && fg.running.active && fg.running.settings) || (fg && fg.settings) || null

        if (!fg || (fg.reason && !s)) {
            rows.push({ key: "postproc", text: qsTr("Post-processing"), enabled: false,
                        about: fg && fg.reason ? fg.reason : qsTr("Unavailable") })
        } else if (fg.reason) {
            rows.push({ key: "postproc", text: qsTr("Post-processing"), enabled: false, about: fg.reason })
        } else if (!active) {
            rows.push({ key: "postproc", text: qsTr("Post-processing for this game"), value: qsTr("Off"),
                        about: qsTr("Requires game restart to activate post-processing live."),
                        hint: qsTr("Turn on"), busy: Busy.text("framegen-game"),
                        action: () => { if (page.guide && page.guide.askRestart) page.guide.askRestart(() => shell.restartWithFrameGen(fg)) } })
        } else {
            rows.push({ key: "postproc", text: qsTr("Post-processing for this game"), value: qsTr("Active"),
                        about: qsTr("Changes below apply live while you play."),
                        busy: Busy.text("framegen-game"),
                        panel: Object.assign({ title: qsTr("Post-processing for this game"),
                                               about: qsTr("Turn off to disable post-processing next time this game launches.") },
                                             Ui.onOff(true, v => {
                                                 if (!v && shell && shell.runningId) {
                                                     Busy.run("framegen-game", qsTr("Changing…"), "framegen.setGame", { gameId: shell.runningId, mode: "off" },
                                                              () => shell.toast(qsTr("Post-processing will be off next launch"), "info"))
                                                 }
                                             })) })
        }

        if (fg && s) {
            const be = fg.backend || s.backend || "mako"
            const isMako = be === "mako"
            const fgOn = s.frameGenEnabled !== false
            const ready = !fg.reason
            const row = (key, text, about, choices, current, enabled = ready, restartWhen = null) => rows.push({
                key: key, text: text, enabled: enabled, busy: Busy.about("framegen") === key ? Busy.text("framegen") : "",
                panel: { title: text, about: about, options: choices, current: current,
                         pick: v => page.setFg({ [key]: v }, key, !active && (restartWhen ? restartWhen(v) : false)) } })
            const toggleRow = (key, text, about, value, enabled = true, promptOnEnable = false) => {
                const t = Ui.onOff(!!value)
                row(key, text, about, t.options, t.current, enabled, v => promptOnEnable && !!v)
                rows[rows.length - 1].panel.toggle = true
            }

            if (fg.makoInstalled || fg.lsfgInstalled) {
                const engines = []
                if (fg.makoInstalled) engines.push({ value: "mako", text: qsTr("MAKO") })
                if (fg.lsfgInstalled) engines.push({ value: "lsfg", text: qsTr("lsfg-vk") })
                row("backend", qsTr("Engine"),
                    qsTr("MAKO includes frame generation, scaling, Anti-Lag and ReShade shaders. lsfg-vk is kept as a second choice and needs Lossless Scaling."),
                    engines, be, true)
            }

            toggleRow("frameGenEnabled", qsTr("Frame generation"),
                      qsTr("Generate extra frames between rendered frames. Turn off to use scaling, Anti-Lag, or shaders without generated frames."),
                      fgOn, true, true)

            if (fgOn) {
                row("multiplier", s.fgMode === "adaptive" ? qsTr("Maximum multiplier") : qsTr("Multiplier"),
                    qsTr("2× makes 30 FPS look like 60. Higher looks smoother, but adds a little input latency."),
                    (fg.multipliers || [2, 3, 4]).map(m => ({ value: m, text: qsTr("%1×").arg(Format.number(m)) })), s.multiplier)
                if (isMako) {
                    row("fgMode", qsTr("Mode"),
                        qsTr("Fixed multiplies every frame. Adaptive fills in frames up to your target rate."),
                        [{ value: "fixed", text: qsTr("Fixed") }, { value: "adaptive", text: qsTr("Adaptive") }],
                        s.fgMode || "fixed", true)
                    if (s.fgMode === "adaptive") {
                        const fpsOpts = (fg.targetFpsChoices || [0, 60, 90, 120]).map(f => ({
                            value: f, text: f === 0 ? qsTr("Match display") : qsTr("%1 FPS").arg(Format.number(f))
                        }))
                        row("targetFps", qsTr("Target frame rate"),
                            qsTr("Adaptive mode generates frames to reach this rate."),
                            fpsOpts, s.targetFps || 0)
                    }
                    const models = [{ value: "mako-fg", text: qsTr("MAKO (built-in)") }]
                    if (fg.losslessInstalled || s.model === "lossless-scaling")
                        models.push({ value: "lossless-scaling", text: qsTr("Lossless Scaling") })
                    row("model", qsTr("Model"),
                        qsTr("MAKO works on its own. Lossless Scaling uses your Steam copy of Lossless Scaling."),
                        models, s.model || "mako-fg", true)
                    if (s.model === "lossless-scaling") {
                        row("lsfgModel", qsTr("Lossless model"),
                            qsTr("LSFG 4.0 needs Lossless Scaling 3.3 or newer."),
                            [{ value: "lsfg-3.1", text: qsTr("LSFG 3.1") }, { value: "lsfg-4.0", text: qsTr("LSFG 4.0") }],
                            s.lsfgModel || "lsfg-3.1", true)
                    }
                }
                const near = page.flows.find(f => Math.abs(f.value - s.flowScale) < 0.01)
                row("flowScale", qsTr("Flow quality"), qsTr("How carefully the extra frames are made. Lower uses less power."),
                    page.flows, near ? near.value : s.flowScale)
                toggleRow("performance", qsTr("Performance mode"),
                          qsTr("Makes the extra frames with less graphics power."), s.performance, ready)
                if (isMako) {
                    toggleRow("ultraPerformance", qsTr("Ultra performance"),
                              qsTr("Lighter preset for frame generation and scaling. Applies on restart."), s.ultraPerformance, true)
                    const headrooms = (fg.gpuHeadrooms || [0, 5, 10, 15, 20]).map(h => ({
                        value: h, text: h === 0 ? qsTr("Off") : qsTr("%1%").arg(Format.number(h))
                    }))
                    row("gpuHeadroom", qsTr("GPU headroom"),
                        qsTr("Keeps spare graphics capacity for smoother frame pacing."),
                        headrooms, s.gpuHeadroom || 0, true)
                }
            }

            if (isMako) {
                toggleRow("antiLag", qsTr("Anti-Lag"),
                          qsTr("Experimental frame queue reduction for DXVK and VKD3D games. Applies on restart."), s.antiLag, true, true)
                row("hdrQuality", qsTr("HDR quality"),
                    qsTr("Precision of HDR buffers used by scaling and shaders."),
                    [{ value: "performance", text: qsTr("Performance") },
                     { value: "balanced", text: qsTr("Balanced") },
                     { value: "quality", text: qsTr("Quality") }],
                    s.hdrQuality || "performance", true)
                toggleRow("scaling", qsTr("Scaling"),
                          qsTr("Scales a lower in-game resolution up to fit your screen."), s.scaling, true, true)
                if (s.scaling) {
                    const methods = [{ value: "mako", text: qsTr("MAKO Scaler") }, { value: "native", text: qsTr("Native") }]
                    if (fg.losslessInstalled || s.scalingMethod === "ls1")
                        methods.splice(1, 0, { value: "ls1", text: qsTr("LS1") })
                    row("scalingMethod", qsTr("Scaling method"),
                        qsTr("MAKO Scaler needs no extra download. LS1 uses Lossless Scaling."),
                        methods, s.scalingMethod || "mako")
                    const factors = (fg.scalingFactors || [1.25, 1.5, 1.75, 2.0]).map(f => ({ value: f, text: qsTr("%1×").arg(Format.number(f)) }))
                    row("scalingFactor", qsTr("Scaling factor"),
                        qsTr("How much larger the output image is compared with the game's render resolution."),
                        factors, s.scalingFactor || 1.5)
                    const sharpOpts = page.sharpSteps.map(v => ({ value: v, text: qsTr("%1%").arg(Format.number(Math.round(v * 100))) }))
                    const nearSharp = page.sharpSteps.find(v => Math.abs(v - (s.scalingSharpness ?? 0.8)) < 0.01)
                    row("scalingSharpness", qsTr("Sharpness"),
                        qsTr("How strongly edges are sharpened after scaling."),
                        sharpOpts, nearSharp !== undefined ? nearSharp : (s.scalingSharpness ?? 0.8))
                    toggleRow("scalingAntiAliasing", qsTr("Scaling anti-aliasing"),
                              qsTr("Smooths edges with SMAA before MAKO Scaler upscales the image."), s.scalingAntiAliasing, true)
                }

                // Nested Shaders & filters with multi-select checkmarks + ReShade presets.
                const selected = Array.isArray(s.shaderEffects) ? s.shaderEffects : []
                const catalog = fg.shaderCatalog || []
                const sharpVal = s.shaderSharpening || "none"
                const aaVal = s.shaderAntiAliasing || "none"
                const totalActive = selected.length + (page.activePreset ? 1 : 0)
                const shaderActive = !!s.shaders || totalActive > 0 || sharpVal !== "none" || aaVal !== "none"
                const shaderSummary = totalActive > 0
                    ? (totalActive === 1 ? qsTr("1 active") : qsTr("%1 active").arg(Format.number(totalActive)))
                    : shaderActive ? qsTr("On") : qsTr("Off")
                const sharpLabel = sharpVal === "cas" ? qsTr("CAS") : sharpVal === "dls" ? qsTr("DLS") : qsTr("Off")
                const aaLabel = aaVal === "fxaa" ? qsTr("FXAA") : aaVal === "smaa" ? qsTr("SMAA") : qsTr("Off")

                const shaderSubRows = [
                    { key: "shaders-on", text: qsTr("Enable shaders"),
                      busy: Busy.about("framegen") === "shaders" ? Busy.text("framegen") : "",
                      panel: Object.assign({ title: qsTr("Enable shaders"),
                                             about: qsTr("Enables MAKO's built-in vkBasalt and ReShade filters. Performance overlay is paused while shaders are on.") },
                                           Ui.onOff(!!s.shaders, v => page.setFg({ shaders: v }, "shaders", !active && !!v))) },
                    { key: "shaderSharpening", text: qsTr("Shader sharpening"),
                      busy: Busy.about("framegen") === "shaderSharpening" ? Busy.text("framegen") : "",
                      panel: { title: qsTr("Shader sharpening"),
                               about: qsTr("Contrast-adaptive or deep learning sharpening after filters."),
                               options: [{ value: "none", text: qsTr("Off") }, { value: "cas", text: qsTr("CAS") }, { value: "dls", text: qsTr("DLS") }],
                               current: sharpVal, pick: v => page.setFg({ shaderSharpening: v }, "shaderSharpening", false) } },
                    { key: "shaderAntiAliasing", text: qsTr("Shader anti-aliasing"),
                      busy: Busy.about("framegen") === "shaderAntiAliasing" ? Busy.text("framegen") : "",
                      panel: { title: qsTr("Shader anti-aliasing"),
                               about: qsTr("Post-process edge smoothing inside vkBasalt."),
                               options: [{ value: "none", text: qsTr("Off") }, { value: "fxaa", text: qsTr("FXAA") }, { value: "smaa", text: qsTr("SMAA") }],
                               current: aaVal, pick: v => page.setFg({ shaderAntiAliasing: v }, "shaderAntiAliasing", false) } },
                ]
                for (let i = 0; i < catalog.length; i++) {
                    const fx = catalog[i]
                    const on = selected.indexOf(fx.id) >= 0
                    shaderSubRows.push({
                        key: "fx:" + fx.id,
                        text: fx.label,
                        inUse: on,
                        value: on ? qsTr("✓ On") : "",
                        detail: on ? qsTr("On") : "",
                        enabled: true,
                        busy: Busy.about("framegen") === ("fx:" + fx.id) ? Busy.text("framegen") : "",
                        hint: on ? qsTr("Turn off") : qsTr("Turn on"),
                        action: () => page.toggleShader(fx.id),
                    })
                }
                for (let pIdx = 0; pIdx < page.presets.length; pIdx++) {
                    const pr = page.presets[pIdx]
                    const isOn = pr.id === page.activePreset
                    shaderSubRows.push({
                        key: "preset:" + pr.id,
                        text: pr.name || pr.id,
                        inUse: isOn,
                        value: isOn ? qsTr("✓ On") : "",
                        detail: isOn ? qsTr("On") : "",
                        enabled: true,
                        busy: Busy.about("reshade-active") === ("preset:" + pr.id) ? Busy.text("reshade-active") : "",
                        hint: isOn ? qsTr("Turn off") : qsTr("Turn on"),
                        action: () => page.togglePreset(pr.id),
                    })
                }
                if (shell && shell.runningId) {
                    shaderSubRows.push({
                        key: "browse-reshade",
                        text: qsTr("Browse ReShade presets…"),
                        opens: true,
                        action: () => page.openReShadePresets(),
                    })
                }

                const shaderPanelOpts = [
                    { text: qsTr("Enable shaders"), detail: s.shaders ? qsTr("On") : qsTr("Off"),
                      busy: Busy.about("framegen") === "shaders" ? Busy.text("framegen") : "",
                      action: () => page.setFg({ shaders: !s.shaders }, "shaders", !active && !s.shaders) },
                    { text: qsTr("Shader sharpening"), detail: sharpLabel,
                      busy: Busy.about("framegen") === "shaderSharpening" ? Busy.text("framegen") : "",
                      action: () => {
                          const order = ["none", "cas", "dls"]
                          page.setFg({ shaderSharpening: order[(order.indexOf(sharpVal) + 1) % order.length] }, "shaderSharpening", false)
                      } },
                    { text: qsTr("Shader anti-aliasing"), detail: aaLabel,
                      busy: Busy.about("framegen") === "shaderAntiAliasing" ? Busy.text("framegen") : "",
                      action: () => {
                          const order = ["none", "fxaa", "smaa"]
                          page.setFg({ shaderAntiAliasing: order[(order.indexOf(aaVal) + 1) % order.length] }, "shaderAntiAliasing", false)
                      } },
                ].concat(catalog.map(fx => {
                    const on = selected.indexOf(fx.id) >= 0
                    return {
                        text: fx.label,
                        detail: on ? qsTr("✓ On") : "",
                        busy: Busy.about("framegen") === ("fx:" + fx.id) ? Busy.text("framegen") : "",
                        action: () => page.toggleShader(fx.id),
                    }
                }), page.presets.map(pr => {
                    const isOn = pr.id === page.activePreset
                    return {
                        text: pr.name || pr.id,
                        detail: isOn ? qsTr("✓ On") : "",
                        busy: Busy.about("reshade-active") === ("preset:" + pr.id) ? Busy.text("reshade-active") : "",
                        action: () => page.togglePreset(pr.id),
                    }
                }), shell && shell.runningId ? [{
                    text: qsTr("Browse ReShade presets…"),
                    action: () => page.openReShadePresets(),
                }] : [])

                rows.push(Object.assign({
                    key: "shaders-menu",
                    text: qsTr("Shaders & filters"),
                    value: shaderSummary,
                    detail: shaderSummary,
                    enabled: true,
                    about: qsTr("Apply built-in MAKO shaders and ReShade filters concurrently. Performance overlay is paused while shaders are on."),
                }, Theme.panes ? { rows: shaderSubRows } : {
                    panel: { title: qsTr("Shaders & filters"),
                             about: qsTr("Apply built-in MAKO shaders and ReShade filters concurrently. Performance overlay is paused while shaders are on."),
                             options: shaderPanelOpts }
                }))
            }
        }

        rows.push({
            key: "overlay", text: qsTr("Performance overlay"), busy: Busy.text("overlay"),
            enabled: !!(shell && shell.perfOverlay && shell.perfOverlay.installed),
            panel: shell && shell.perfChoice ? shell.perfChoice(shell.perfOverlay.game, l => Busy.run("overlay", qsTr("Changing…"), "perfoverlay.setGame", { gameId: shell.runningId, level: l })) : undefined
        })
        if (controls.handheld.supported) rows.push(controls.powerLimitRow)
        if (rates.length > 1) {
            rows.push({
                key: "refresh", text: qsTr("Refresh rate"), busy: Busy.text("refresh-rate"),
                panel: { options: rates.map(r => ({ value: r, text: shell.refreshLabel(r) })), current: shell.display.refreshHz || 0, pick: hz => shell.setRefreshRate(hz) }
            })
        }
        return rows
    }

    MenuList {
        id: menu
        visible: !page.browsingPresets
        focus: !page.browsingPresets
        Component.onCompleted: if (page.part === "controls" && page.guide && page.guide.controls) page.guide.controls.list = menu
        Component.onDestruction: if (page.guide && page.guide.controls && page.guide.controls.list === menu) page.guide.controls.list = null
        width: page.listWidth
        height: parent.height
        items: page.part === "game" ? page.gameRows : page.part === "quick" ? page.quickRows
             : page.part === "performance" ? page.performanceRows : page.part === "power" ? page.powerRows : page.guide && page.guide.controls && page.guide.controls.items || []
    }
    Loader {
        id: presetsLoader
        anchors.fill: parent
        active: page.browsingPresets
        visible: active
        focus: active
        source: Qt.resolvedUrl("ReShadePresetsPage.qml")
        onLoaded: {
            item.shell = page.shell
            item.bare = true
            item.gameId = page.shell ? page.shell.runningId : ""
            item.gameTitle = page.shell && page.shell.runningGame ? (page.shell.runningGame.title || "") : ""
            item.onBack = () => {
                page.browsingPresets = false
                page.loadPresets()
                Qt.callLater(() => menu.forceActiveFocus())
                return true
            }
            item.changed.connect(() => page.loadPresets())
            Qt.callLater(() => item.forceActiveFocus())
        }
    }
}
