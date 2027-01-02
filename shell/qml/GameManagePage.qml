import QtQuick
import Mudos

// Three of a game's own screens, hard-edged (Panes.game): Manage game,
// Post-processing and Controls. `owner` is the GameDetailPage they are for,
// which knows the game and makes the changes.
SubPage {
    id: page
    property string part: "manage"
    property var owner
    property string gameId: ""
    property string gameTitle: ""
    readonly property var game: owner && owner.game || ({})
    property var fgStatus: ({})
    property var presets: []
    property string activePreset: ""
    zone: "installed"
    title: part === "manage" ? qsTr("Manage game") : part === "performance" ? qsTr("Post-processing") : qsTr("Controls")
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
    // The row that is changing says so itself.
    function change(key, text, method, params, done) {
        Busy.run("more:" + gameId, text, method, Object.assign({ gameId: gameId }, params), done, { about: key })
    }
    readonly property var changing: Busy.about("more:" + gameId)
    function marked(rows) {
        return rows.map(r => changing && r.key === changing ? Object.assign({}, r, { busy: Busy.text("more:" + gameId) }) : r)
    }

    readonly property var flows: [{ value: 1.0, text: qsTr("Best") }, { value: 0.8, text: qsTr("Balanced") },
                                  { value: 0.6, text: qsTr("Fast") }, { value: 0.4, text: qsTr("Fastest") }]
    readonly property var sharpSteps: [0.0, 0.25, 0.5, 0.8, 1.0]

    function loadPostProcessing() {
        if (page.part !== "performance") return
        Backend.call("framegen.status", {}, (r, err) => { if (!err && r) page.fgStatus = r })
        const gid = page.gameId || (owner && owner.gameId) || ""
        if (gid) {
            Backend.call("framegen.gamePresets", { gameId: gid }, (r, err) => {
                if (!err && r) {
                    page.presets = r.presets || []
                    page.activePreset = r.active || ""
                }
            })
        }
    }
    function setFg(params, aboutKey) {
        Busy.run("framegen", qsTr("Changing…"), "framegen.set", params, r => {
            if (r) page.fgStatus = r
        }, { about: aboutKey || Object.keys(params)[0] })
    }
    function toggleShader(id) {
        const s = (page.fgStatus && page.fgStatus.settings) || ({})
        const cur = Array.isArray(s.shaderEffects) ? s.shaderEffects.slice() : []
        const idx = cur.indexOf(id)
        if (idx >= 0) cur.splice(idx, 1)
        else cur.push(id)
        const payload = { shaderEffects: cur }
        if (idx < 0 && !s.shaders) payload.shaders = true
        page.setFg(payload, "fx:" + id)
        if (idx < 0 && page.owner && page.owner.frameGen && !page.owner.frameGen.enabled && !page.owner.frameGen.reason) {
            page.change("framegen", qsTr("Changing…"), "framegen.setGame", { mode: "on" }, r => { if (page.owner) page.owner.frameGen = r })
        }
    }
    function togglePreset(presetId) {
        const gid = page.gameId || (owner && owner.gameId) || ""
        if (!gid) return
        const next = page.activePreset === presetId ? "" : presetId
        Busy.run("reshade-active", qsTr("Updating…"), "framegen.setGamePreset", { gameId: gid, presetId: next }, r => {
            if (!r) return
            page.presets = r.presets || []
            page.activePreset = r.active || ""
            if (owner && owner.loadFrameGen) owner.loadFrameGen()
        }, { about: "preset:" + presetId })
    }
    function openReShadePresets() {
        const gid = page.gameId || (owner && owner.gameId) || ""
        const title = page.gameTitle || (owner && owner.game && owner.game.title) || ""
        shell.push(Qt.resolvedUrl("ReShadePresetsPage.qml"), { shell: shell, gameId: gid, gameTitle: title })
    }
    Component.onCompleted: page.loadPostProcessing()
    onGameIdChanged: page.loadPostProcessing()
    onActiveFocusChanged: if (activeFocus) page.loadPostProcessing()

    readonly property var manageRows: {
        const g = game, o = owner
        if (!g.id) return []
        const drives = o.otherDrives
        return [
            { key: "favourite", text: g.favourite ? qsTr("Remove from favourites") : qsTr("Add to favourites"),
              action: () => page.change("favourite", g.favourite ? qsTr("Removing from favourites…") : qsTr("Adding to favourites…"),
                                        "library.setFavourite", { favourite: !g.favourite }) },
        ].concat(!drives.length ? [] : [
            { key: "move", text: qsTr("Move to another drive"), value: qsTr("On %1").arg(g.storageName || qsTr("Internal storage")), busy: Busy.text("move:" + g.id),
              panel: { options: drives.map(d => {
                  const fits = !d.free || d.free >= o.moveNeeds
                  return { text: d.name, value: d.id, enabled: fits, detail: qsTr("%1 free").arg(Format.bytes(d.free || 0)) }
              }), current: "", pick: id => o.moveGame(id, confirm) } }], [
            { key: "refresh", text: qsTr("Refresh artwork and details"),
              action: () => page.change("refresh", qsTr("Asking for its info…"), "metadata.refresh", {}, () => shell.toast(qsTr("Looking up %1…").arg(g.title), "info")) },
            { key: "hide", text: g.hidden ? qsTr("Stop hiding this game") : qsTr("Hide this game"),
              action: () => page.change("hide", g.hidden ? qsTr("Showing it again…") : qsTr("Hiding it…"), "library.setHidden", { hidden: !g.hidden }) },
        ], o.hasMore ? [{ key: "about", text: qsTr("About this game"), opens: true, action: () => o.openAbout() }] : [],
        !o.canUninstall ? [] : [
            { key: "uninstall", text: qsTr("Uninstall"), value: Format.bytes(g.installSize), busy: Busy.text("uninstall:" + g.id), action: () => o.askUninstall(uninstalls) }])
    }

    readonly property var performanceRows: {
        const o = owner, fg = o && o.frameGen, pg = o && o.perfGame
        const st = page.fgStatus || ({}), s = st.settings || null
        const overlayEffective = pg && typeof pg === "object" && pg.effective !== undefined ? pg.effective : (shell && shell.perfLiveLevel || 0)
        const rows = [
            Object.assign({ key: "framegen", text: qsTr("Post-processing"), pending: !fg }, fg && fg.reason
                ? { value: qsTr("Not set up"), opens: true,
                    action: () => shell.openSettings("framegen") }
                : { panel: Object.assign({ title: qsTr("Post-processing"),
                                           about: fg && fg.emulated ? qsTr("Emulated games run slower with frame generation") : qsTr("Enable MAKO post-processing for this game.") },
                                         Ui.onOff(!!fg && fg.enabled, v => page.change("framegen", qsTr("Changing…"), "framegen.setGame", { mode: v ? "on" : "off" }, r => { if (o) o.frameGen = r }))) }),
            {
                key: "overlay", text: qsTr("Performance overlay"), pending: !pg,
                value: shell && shell.perfLevelName ? shell.perfLevelName(overlayEffective) : "",
                panel: shell && shell.perfChoice ? shell.perfChoice(pg, l => page.change("overlay", qsTr("Changing…"), "perfoverlay.setGame", { level: l }, r => { if (o) o.perfGame = r })) : undefined
            },
        ]

        if (s) {
            const be = st.backend || s.backend || "mako"
            const isMako = be === "mako"
            const fgOn = s.frameGenEnabled !== false
            const ready = !st.reason
            const row = (key, text, about, choices, current, enabled = ready) => rows.push({
                key: key, text: text, enabled: enabled, busy: Busy.about("framegen") === key ? Busy.text("framegen") : "",
                panel: { title: text, about: about, options: choices, current: current,
                         pick: v => page.setFg({ [key]: v }, key) } })
            const toggleRow = (key, text, about, value, enabled = true) => {
                const t = Ui.onOff(!!value)
                row(key, text, about, t.options, t.current, enabled)
                rows[rows.length - 1].panel.toggle = true
            }

            if (isMako) {
                // Single-level Built-in filters list (checkmark items only, stays open).
                const selected = Array.isArray(s.shaderEffects) ? s.shaderEffects : []
                const catalog = st.shaderCatalog || []
                const filterSummary = selected.length > 0
                    ? (selected.length === 1 ? qsTr("1 active") : qsTr("%1 active").arg(Format.number(selected.length)))
                    : qsTr("Off")
                const filterSubRows = catalog.map(fx => {
                    const on = selected.indexOf(fx.id) >= 0
                    return {
                        key: "fx:" + fx.id,
                        text: fx.label,
                        option: true,
                        stays: true,
                        inUse: on,
                        value: on ? qsTr("✓ On") : "",
                        detail: on ? qsTr("On") : "",
                        enabled: true,
                        busy: Busy.about("framegen") === ("fx:" + fx.id) ? Busy.text("framegen") : "",
                        hint: on ? qsTr("Turn off") : qsTr("Turn on"),
                        action: () => page.toggleShader(fx.id),
                    }
                })
                const filterPanelOpts = catalog.map(fx => {
                    const on = selected.indexOf(fx.id) >= 0
                    return {
                        text: fx.label,
                        detail: on ? qsTr("✓ On") : "",
                        busy: Busy.about("framegen") === ("fx:" + fx.id) ? Busy.text("framegen") : "",
                        action: () => page.toggleShader(fx.id),
                    }
                })
                rows.push(Object.assign({
                    key: "shaders-menu",
                    text: qsTr("Built-in filters"),
                    value: filterSummary,
                    detail: filterSummary,
                    enabled: true,
                    about: qsTr("Apply built-in MAKO post-processing filters. Performance overlay is paused while shaders are on."),
                }, Theme.panes ? { rows: filterSubRows } : {
                    panel: { title: qsTr("Built-in filters"),
                             about: qsTr("Apply built-in MAKO post-processing filters. Performance overlay is paused while shaders are on."),
                             options: filterPanelOpts }
                }))

                const activePresetObj = page.presets.find(p => p.id === page.activePreset)
                const presetLabel = activePresetObj ? (activePresetObj.name || activePresetObj.id)
                    : (fg && fg.preset ? fg.preset.name : qsTr("Browse"))
                rows.push({
                    key: "reshade-presets",
                    text: qsTr("ReShade presets"),
                    value: presetLabel,
                    detail: presetLabel,
                    opens: true,
                    about: qsTr("Browse, install, or switch ReShade presets for this game."),
                    action: () => page.openReShadePresets(),
                })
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
                toggleRow("antiLag", qsTr("Anti-Lag"),
                          qsTr("Experimental frame queue reduction for DXVK and VKD3D games. Applies on restart."), s.antiLag, true)
                row("hdrQuality", qsTr("HDR quality"),
                    qsTr("Precision of HDR buffers used by scaling and shaders."),
                    [{ value: "performance", text: qsTr("Performance") },
                     { value: "balanced", text: qsTr("Balanced") },
                     { value: "quality", text: qsTr("Quality") }],
                    s.hdrQuality || "performance", true)
                row("shaderSharpening", qsTr("Shader sharpening"),
                    qsTr("Contrast-adaptive or deep learning sharpening after filters."),
                    [{ value: "none", text: qsTr("Off") }, { value: "cas", text: qsTr("CAS") }, { value: "dls", text: qsTr("DLS") }],
                    s.shaderSharpening || "none", true)
                row("shaderAntiAliasing", qsTr("Shader anti-aliasing"),
                    qsTr("Post-process edge smoothing inside vkBasalt."),
                    [{ value: "none", text: qsTr("Off") }, { value: "fxaa", text: qsTr("FXAA") }, { value: "smaa", text: qsTr("SMAA") }],
                    s.shaderAntiAliasing || "none", true)
            }

            if (st.makoInstalled || st.lsfgInstalled) {
                const engines = []
                if (st.makoInstalled) engines.push({ value: "mako", text: qsTr("MAKO") })
                if (st.lsfgInstalled) engines.push({ value: "lsfg", text: qsTr("lsfg-vk") })
                row("backend", qsTr("Engine"),
                    qsTr("MAKO includes frame generation, scaling, Anti-Lag and ReShade shaders. lsfg-vk is kept as a second choice and needs Lossless Scaling."),
                    engines, be, true)
            }
        } else {
            rows.push({
                key: "reshade-presets", text: qsTr("ReShade presets"), pending: !fg, opens: true,
                value: fg && fg.preset ? fg.preset.name : (fg && fg.presetsCount > 0 ? qsTr("%1 saved").arg(Format.number(fg.presetsCount)) : qsTr("Browse")),
                action: () => page.openReShadePresets(),
            })
        }

        return rows
    }

    readonly property var pads: owner && owner.gamepadGame || null
    readonly property var typeRow: {
        const gg = pads, custom = gg && gg.mode === "custom"
        return { key: "type", text: qsTr("Controller type"), pending: !gg,
                 panel: { about: qsTr("What the game sees: a gamepad, or a keyboard and mouse."), current: gg ? gg.mode : "default",
                          options: [{ value: "default", text: qsTr("Recommended") }]
                              .concat(custom ? [{ value: "custom", text: gg.profile.mode === "kbm" ? qsTr("Custom keyboard and mouse") : controls.item && controls.item.layoutName || qsTr("Custom gamepad") }] : [],
                                      ((gg && gg.profiles) || []).map(p => ({ value: p.id, text: p.name }))),
                          pick: v => page.change("type", qsTr("Changing…"), "gamepad.setGame", { mode: v }, r => owner.gamepadGame = r) } }
    }
    // Where rows don't open in place, each editor is a page of its own.
    readonly property var editorRows: {
        if (!pads) return []
        const own = pads.customProfile || null, mode = own ? own.mode : ""
        const open = (file, props) => shell.push(Qt.resolvedUrl(file), Object.assign({ shell: shell, gameId: gameId, gameTitle: gameTitle, onSaved: r => { owner.gamepadGame = r } }, props))
        return (!gameId.startsWith("steam:") ? [] : [{ key: "steam", text: qsTr("Steam Input layouts"), action: () => open("GameLayoutsPage.qml", {}) }]).concat([
            { key: "keys", text: qsTr("Remap keyboard and mouse"), action: () => open("GamepadProfileEditor.qml", { initialProfile: mode === "kbm" ? own : null }) },
            { key: "remap", text: qsTr("Remap gamepad"), action: () => open("GameLayoutEditor.qml", { section: "all", initialProfile: mode === "gamepad" ? own : null }) }])
    }
    aside: Theme.panes ? null : (menu.selected || {}).panel || null
    Loader {
        id: controls
        active: Theme.panes && page.part === "controls" && !!page.pads
        sourceComponent: ControlRows {
            shell: page.shell
            gameId: page.gameId
            gameTitle: page.gameTitle
            profile: page.pads.profile
            list: menu
            onSaved: result => page.owner.gamepadGame = result
        }
    }

    MenuList {
        id: menu
        focus: true
        width: page.listWidth
        height: parent.height
        items: page.marked(page.part === "manage" ? page.manageRows : page.part === "performance" ? page.performanceRows
             : [page.typeRow].concat(!Theme.panes ? page.editorRows : controls.item ? [controls.item.steamRow, controls.item.extrasRow, controls.item.keysRow, controls.item.remapRow] : []))
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
    UninstallSheet { id: uninstalls; parent: page; anchors.fill: parent; returnFocus: menu; question: confirm; shell: page.shell }
}
