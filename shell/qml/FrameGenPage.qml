import QtQuick
import Mudos

// Post-processing (MAKO Renderer by default, or lsfg-vk fallback):
// frame generation (Fixed or Adaptive), spatial scaling, Anti-Lag,
// GPU Headroom, HDR quality, MAKO Shaders (vkBasalt), and performance overlay.
SubPage {
    id: page
    title: page.part === "performance" ? qsTr("Overlay") : qsTr("Post-processing")
    // Hard-edged Settings categories: "framegen" holds full post-processing
    // including the performance overlay; "performance" keeps overlay/power limit
    // compatibility where referenced directly. Elsewhere: standalone page ("").
    property string part: ""
    readonly property bool all: part !== ""
    category: part || "framegen"
    property var overlay: ({ level: 0, levels: [] })
    ConsoleControls { id: controls; shell: page.shell; Component.onCompleted: if (page.all || Ui.hardwareProfile === "handheld") refresh() }
    readonly property var overlayRow: ({
        key: "overlay", quiet: true, text: qsTr("Performance overlay"), busy: Busy.text("overlay-default"),
        panel: { title: qsTr("Performance overlay"), about: qsTr("For all games, unless a game has its own choice."),
                 current: page.overlay.level,
                 options: [0, 1, 2, 3, 4].map(l => ({ value: l, text: page.shell ? page.shell.perfLevelName(l) : String(l) })),
                 pick: l => Busy.run("overlay-default", qsTr("Changing to %1…").arg(page.shell ? page.shell.perfLevelName(l) : String(l)), "perfoverlay.set", { level: l, liveOnly: false }, r => {
                     if (!r) return
                     page.overlay = r
                     if (page.shell) page.shell.perfOverlay = r
                 }) }
    })
    readonly property var flatRows: page.part === "framegen"
        ? menu.rows.map(r => Object.assign({ quiet: r.enabled !== false }, r, r.enabled === false ? { about: page.need } : {}))
        : [page.overlayRow].concat(controls.handheld.supported ? [controls.powerLimitRow] : [])
    readonly property string need: page.fetching ? qsTr("Downloading Lossless Scaling from Steam…")
        : page.job ? (page.job.progress >= 0 ? qsTr("Installing Lossless Scaling: %1%").arg(Format.number(Math.round(page.job.progress * 100)))
                                                  : qsTr("Installing Lossless Scaling…"))
        : !page.status.layer || page.status.losslessInstalled ? (page.status.reason || "")
        : page.status.losslessOwned ? qsTr("You have Lossless Scaling in your Steam library. Install it once to use this model.")
        : qsTr("This model needs Lossless Scaling, which is not in your Steam library. Buy it on Steam and sign in to Steam here.")
    property var status: ({})
    readonly property var s: status.settings || {}
    readonly property var job: shell && shell.jobFor ? shell.jobFor(status.losslessId || "") : null
    property bool fetching: false
    Timer {
        interval: 3000
        repeat: true
        running: page.fetching
        onTriggered: page.load()
    }
    onStatusChanged: if (fetching && status.losslessInstalled) {
        fetching = false
        shell.toast(qsTr("Post-processing is ready"), "good")
    }
    hints: [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Back") }]

    loading: !loaded && page.part !== "performance"
    onRetry: () => load()
    function load() { Backend.call("framegen.status", {}, (r, err) => { if (page.answered(err)) page.status = r }) }
    function set(params, aboutKey) {
        Busy.run("framegen", qsTr("Changing…"), "framegen.set", params, r => { if (r) page.status = r }, { about: aboutKey || Object.keys(params)[0] })
    }
    function toggleShader(id) {
        const cur = Array.isArray(page.s.shaderEffects) ? page.s.shaderEffects.slice() : []
        const idx = cur.indexOf(id)
        if (idx >= 0) cur.splice(idx, 1)
        else cur.push(id)
        const payload = { shaderEffects: cur }
        if (idx < 0 && !page.s.shaders) payload.shaders = true
        page.set(payload, "fx:" + id)
    }
    Component.onCompleted: {
        load()
        Backend.call("perfoverlay.status", {}, (r, err) => { if (!err && r) page.overlay = r })
    }
    Connections {
        target: Backend
        function onJobsChanged() { if (!page.job) page.load() }
    }

    readonly property var flows: [{ value: 1.0, text: qsTr("Best") }, { value: 0.8, text: qsTr("Balanced") },
                                  { value: 0.6, text: qsTr("Fast") }, { value: 0.4, text: qsTr("Fastest") }]
    readonly property var sharpSteps: [0.0, 0.25, 0.5, 0.8, 1.0]
    readonly property string everyGame: qsTr("Changes every game that uses post-processing. To turn it on, open a game, then More..., Post-processing.")
    aside: menu.selected && menu.selected.panel ? menu.selected.panel : ({ title: page.title, note: everyGame })

    Column {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        spacing: 32

        Rectangle {
            visible: !!page.status.reason && !page.all
            width: page.listWidth
            height: needText.implicitHeight + 40
            radius: Theme.radius
            color: Theme.fade(Theme.warn, 0.2)
            border.color: Theme.warn
            Text {
                id: needText
                anchors { fill: parent; margins: 20 }
                text: page.need
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }

        MenuList {
            id: menu
            focus: true
            width: page.listWidth
            height: page.all ? page.area.height : implicitHeight
            items: page.all ? page.flatRows : rows
            readonly property var rows: {
                const st = page.status, s = page.s
                if (!st.settings) return []
                const rows = []
                const be = st.backend || s.backend || "mako"
                const isMako = be === "mako"
                const fgOn = s.frameGenEnabled !== false
                if (st.reason && st.losslessOwned && !st.losslessInstalled && !page.job && !page.fetching
                    && (!isMako || (fgOn && s.model === "lossless-scaling") || (s.scaling && s.scalingMethod === "ls1")))
                    rows.push({ text: qsTr("Install Lossless Scaling"), about: page.need, busy: Busy.text("lossless"),
                                action: () => Busy.run("lossless", qsTr("Starting the download…"), "framegen.installLossless", {}, () => page.fetching = true) })
                const ready = !st.reason
                const row = (key, text, about, choices, current, enabled = ready) => rows.push({
                    key: key, text: text, enabled: enabled, busy: Busy.about("framegen") === key ? Busy.text("framegen") : "",
                    panel: { title: text, about: about, options: choices, current: current, note: page.everyGame,
                             pick: v => page.set({ [key]: v }, key) } })
                const toggleRow = (key, text, about, value, enabled = true) => {
                    const t = Ui.onOff(!!value)
                    row(key, text, about, t.options, t.current, enabled)
                    rows[rows.length - 1].panel.toggle = true
                }

                if (st.makoInstalled || st.lsfgInstalled) {
                    const engines = []
                    if (st.makoInstalled) engines.push({ value: "mako", text: qsTr("MAKO") })
                    if (st.lsfgInstalled) engines.push({ value: "lsfg", text: qsTr("lsfg-vk") })
                    row("backend", qsTr("Engine"),
                        qsTr("MAKO includes frame generation, scaling, Anti-Lag and ReShade shaders. lsfg-vk is kept as a second choice and needs Lossless Scaling."),
                        engines, be, true)
                }

                toggleRow("frameGenEnabled", qsTr("Frame generation"),
                          qsTr("Generate extra frames between rendered frames. Turn off to use scaling, Anti-Lag, or shaders without generated frames."), fgOn, true)

                if (fgOn) {
                    row("multiplier", s.fgMode === "adaptive" ? qsTr("Maximum multiplier") : qsTr("Multiplier"),
                        qsTr("2× makes 30 FPS look like 60. Higher looks smoother, but adds a little input latency."),
                        (st.multipliers || [2, 3, 4]).map(m => ({ value: m, text: qsTr("%1×").arg(Format.number(m)) })), s.multiplier)
                    if (isMako) {
                        row("fgMode", qsTr("Mode"),
                            qsTr("Fixed multiplies every frame. Adaptive fills in frames up to your target rate."),
                            [{ value: "fixed", text: qsTr("Fixed") }, { value: "adaptive", text: qsTr("Adaptive") }],
                            s.fgMode || "fixed", true)
                        if (s.fgMode === "adaptive") {
                            const fpsOpts = (st.targetFpsChoices || [0, 60, 90, 120]).map(f => ({
                                value: f, text: f === 0 ? qsTr("Match display") : qsTr("%1 FPS").arg(Format.number(f))
                            }))
                            row("targetFps", qsTr("Target frame rate"),
                                qsTr("Adaptive mode generates frames to reach this rate."),
                                fpsOpts, s.targetFps || 0)
                        }
                        const models = [{ value: "mako-fg", text: qsTr("MAKO (built-in)") }]
                        if (st.losslessInstalled || s.model === "lossless-scaling")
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
                        const headrooms = (st.gpuHeadrooms || [0, 5, 10, 15, 20]).map(h => ({
                            value: h, text: h === 0 ? qsTr("Off") : qsTr("%1%").arg(Format.number(h))
                        }))
                        row("gpuHeadroom", qsTr("GPU headroom"),
                            qsTr("Keeps spare graphics capacity for smoother frame pacing."),
                            headrooms, s.gpuHeadroom || 0, true)
                    }
                }

                if (isMako) {
                    toggleRow("antiLag", qsTr("Anti-Lag"),
                              qsTr("Experimental frame queue reduction for DXVK and VKD3D games. Applies on restart."), s.antiLag, true)
                    row("hdrQuality", qsTr("HDR quality"),
                        qsTr("Precision of HDR buffers used by scaling and shaders."),
                        [{ value: "performance", text: qsTr("Performance") },
                         { value: "balanced", text: qsTr("Balanced") },
                         { value: "quality", text: qsTr("Quality") }],
                        s.hdrQuality || "performance", true)
                    toggleRow("scaling", qsTr("Scaling"),
                              qsTr("Scales a lower in-game resolution up to fit your screen."), s.scaling, true)
                    if (s.scaling) {
                        const methods = [{ value: "mako", text: qsTr("MAKO Scaler") }, { value: "native", text: qsTr("Native") }]
                        if (st.losslessInstalled || s.scalingMethod === "ls1")
                            methods.splice(1, 0, { value: "ls1", text: qsTr("LS1") })
                        row("scalingMethod", qsTr("Scaling method"),
                            qsTr("MAKO Scaler needs no extra download. LS1 uses Lossless Scaling."),
                            methods, s.scalingMethod || "mako")
                        const factors = (st.scalingFactors || [1.25, 1.5, 1.75, 2.0]).map(f => ({ value: f, text: qsTr("%1×").arg(Format.number(f)) }))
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

                    // Nested Shaders & filters with multi-select checkmarks.
                    const selected = Array.isArray(s.shaderEffects) ? s.shaderEffects : []
                    const catalog = st.shaderCatalog || []
                    const sharpVal = s.shaderSharpening || "none"
                    const aaVal = s.shaderAntiAliasing || "none"
                    const shaderActive = !!s.shaders || selected.length > 0 || sharpVal !== "none" || aaVal !== "none"
                    const shaderSummary = selected.length > 0
                        ? (selected.length === 1 ? qsTr("1 filter") : qsTr("%1 filters").arg(Format.number(selected.length)))
                        : shaderActive ? qsTr("On") : qsTr("Off")
                    const sharpLabel = sharpVal === "cas" ? qsTr("CAS") : sharpVal === "dls" ? qsTr("DLS") : qsTr("Off")
                    const aaLabel = aaVal === "fxaa" ? qsTr("FXAA") : aaVal === "smaa" ? qsTr("SMAA") : qsTr("Off")
                    const shaderSubRows = [
                        { key: "shaders-on", text: qsTr("Enable shaders"),
                          busy: Busy.about("framegen") === "shaders" ? Busy.text("framegen") : "",
                          panel: Object.assign({ title: qsTr("Enable shaders"),
                                                 about: qsTr("Enables MAKO's built-in vkBasalt and ReShade filters. Performance overlay is paused while shaders are on.") },
                                               Ui.onOff(!!s.shaders, v => page.set({ shaders: v }, "shaders"))) },
                        { key: "shaderSharpening", text: qsTr("Shader sharpening"),
                          busy: Busy.about("framegen") === "shaderSharpening" ? Busy.text("framegen") : "",
                          panel: { title: qsTr("Shader sharpening"),
                                   about: qsTr("Contrast-adaptive or deep learning sharpening after filters."),
                                   options: [{ value: "none", text: qsTr("Off") }, { value: "cas", text: qsTr("CAS") }, { value: "dls", text: qsTr("DLS") }],
                                   current: sharpVal, pick: v => page.set({ shaderSharpening: v }, "shaderSharpening") } },
                        { key: "shaderAntiAliasing", text: qsTr("Shader anti-aliasing"),
                          busy: Busy.about("framegen") === "shaderAntiAliasing" ? Busy.text("framegen") : "",
                          panel: { title: qsTr("Shader anti-aliasing"),
                                   about: qsTr("Post-process edge smoothing inside vkBasalt."),
                                   options: [{ value: "none", text: qsTr("Off") }, { value: "fxaa", text: qsTr("FXAA") }, { value: "smaa", text: qsTr("SMAA") }],
                                   current: aaVal, pick: v => page.set({ shaderAntiAliasing: v }, "shaderAntiAliasing") } },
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
                    if (st.running && st.running.gameId) {
                        const runId = st.running.gameId
                        const runTitle = page.shell && page.shell.runningGame ? (page.shell.runningGame.title || "") : ""
                        shaderSubRows.push({
                            key: "browse-reshade",
                            text: qsTr("Browse ReShade presets…"),
                            opens: true,
                            action: () => page.shell.push(Qt.resolvedUrl("ReShadePresetsPage.qml"), { shell: page.shell, gameId: runId, gameTitle: runTitle }),
                        })
                    }
                    const shaderPanelOpts = [
                        { text: qsTr("Enable shaders"), detail: s.shaders ? qsTr("On") : qsTr("Off"),
                          busy: Busy.about("framegen") === "shaders" ? Busy.text("framegen") : "",
                          action: () => page.set({ shaders: !s.shaders }, "shaders") },
                        { text: qsTr("Shader sharpening"), detail: sharpLabel,
                          busy: Busy.about("framegen") === "shaderSharpening" ? Busy.text("framegen") : "",
                          action: () => {
                              const order = ["none", "cas", "dls"]
                              page.set({ shaderSharpening: order[(order.indexOf(sharpVal) + 1) % order.length] }, "shaderSharpening")
                          } },
                        { text: qsTr("Shader anti-aliasing"), detail: aaLabel,
                          busy: Busy.about("framegen") === "shaderAntiAliasing" ? Busy.text("framegen") : "",
                          action: () => {
                              const order = ["none", "fxaa", "smaa"]
                              page.set({ shaderAntiAliasing: order[(order.indexOf(aaVal) + 1) % order.length] }, "shaderAntiAliasing")
                          } },
                    ].concat(catalog.map(fx => {
                        const on = selected.indexOf(fx.id) >= 0
                        return {
                            text: fx.label,
                            detail: on ? qsTr("✓ On") : "",
                            busy: Busy.about("framegen") === ("fx:" + fx.id) ? Busy.text("framegen") : "",
                            action: () => page.toggleShader(fx.id),
                        }
                    }), st.running && st.running.gameId ? [{
                        text: qsTr("Browse ReShade presets…"),
                        action: () => page.shell.push(Qt.resolvedUrl("ReShadePresetsPage.qml"), {
                            shell: page.shell,
                            gameId: st.running.gameId,
                            gameTitle: page.shell && page.shell.runningGame ? (page.shell.runningGame.title || "") : ""
                        })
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
                                 note: qsTr("Per-game ReShade presets can also be browsed from any game's Post-processing menu."),
                                 options: shaderPanelOpts }
                    }))
                }

                rows.push(page.overlayRow)
                if (controls.handheld.supported) rows.push(controls.powerLimitRow)
                return rows
            }
        }
    }
}
