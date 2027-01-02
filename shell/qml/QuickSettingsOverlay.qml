import QtQuick
import Mudos

// Quick settings, from the Guide (in a game) or Guide at Home: a grid of
// tiles two across — volume, brightness and power limit as sliders, then
// Wi-Fi, Bluetooth, Downloads, Streaming, the performance overlay, fan,
// refresh rate, controller type, frame generation, sound output and battery.
FocusScope {
    id: root
    property var shell
    // Opened with Guide at Home (no game): the same settings, over Home, and
    // modal (no key reaches the page under it).
    property bool atHome: false
    signal closed()

    // "main" | "wifi" | "bluetooth" | "downloads" | "postprocessing" | "shaders"
    property string view: "main"
    ConsoleControls { id: controls; shell: root.shell }
    property alias audio: controls.audio
    property alias wifi: controls.wifi
    property alias bt: controls.bt
    property alias streaming: controls.streaming
    property var frameGen: null
    property var presets: []
    property string activePreset: ""
    property alias handheld: controls.handheld
    property var bc250: null
    // Downloads waiting or under way (jobs.list), the running ones first.
    property var jobs: []
    // Inline Wi-Fi password entry
    property string pendingSsid: ""
    property string wifiPassword: ""
    readonly property var activeTile: mainList.tile
    readonly property string heading: view === "wifi" ? qsTr("Wi-Fi") : view === "bluetooth" ? qsTr("Bluetooth")
                                      : view === "downloads" ? qsTr("Downloads")
                                      : view === "postprocessing" ? qsTr("Post-processing")
                                      : view === "shaders" ? qsTr("Built-in filters")
                                      : qsTr("Quick settings")

    function focusMain() { mainList.forceActiveFocus() }

    function reset() {
        view = "main"
        pendingSsid = ""
        wifiPassword = ""
        refreshAll()
        Qt.callLater(root.focusMain)
    }
    function refreshAll() {
        controls.refresh()
        Backend.call("framegen.status", {}, (r, e) => { root.frameGen = !e && r && r.settings ? r : null })
        if (root.shell && root.shell.runningId) {
            Backend.call("framegen.gamePresets", { gameId: root.shell.runningId }, (r, e) => {
                if (!e && r) {
                    root.presets = r.presets || []
                    root.activePreset = r.active || ""
                }
            })
        } else {
            root.presets = []
            root.activePreset = ""
        }
        if (Ui.hardwareProfile === "bc250")
            Backend.call("bc250.status", {}, (r, e) => { if (!e && r) root.bc250 = r })
        if (root.shell && root.shell.loadPerfOverlay) root.shell.loadPerfOverlay()
        refreshJobs()
    }
    function setFg(params, aboutKey) {
        Busy.run("framegen", qsTr("Changing…"), "framegen.set", params, r => {
            if (r) root.frameGen = r
        }, { about: aboutKey || Object.keys(params)[0] })
    }
    function toggleShader(id) {
        const fg = root.frameGen
        const s = (fg && fg.running && fg.running.active && fg.running.settings) || (fg && fg.settings) || ({})
        const cur = Array.isArray(s.shaderEffects) ? s.shaderEffects.slice() : []
        const idx = cur.indexOf(id)
        if (idx >= 0) cur.splice(idx, 1)
        else cur.push(id)
        const payload = { shaderEffects: cur }
        if (idx < 0 && !s.shaders) payload.shaders = true
        root.setFg(payload, "fx:" + id)
    }
    function togglePreset(presetId) {
        const gid = root.shell && root.shell.runningId ? root.shell.runningId : ""
        if (!gid) return
        const next = root.activePreset === presetId ? "" : presetId
        Busy.run("reshade-active", qsTr("Updating…"), "framegen.setGamePreset", { gameId: gid, presetId: next }, r => {
            if (!r) return
            root.presets = r.presets || []
            root.activePreset = r.active || ""
        }, { about: "preset:" + presetId })
    }
    function refreshJobs() {
        Backend.call("jobs.list", {}, (r, e) => {
            if (e || !r) return
            const live = r.filter(j => j.state === "running" || j.state === "queued")
            root.jobs = live.filter(j => j.state === "running").concat(live.filter(j => j.state === "queued"))
        })
    }
    function jobLine(j) {
        if (j.state === "queued") return "Waiting"
        const pct = j.progress >= 0 ? qsTr("%1%").arg(Format.number(j.progress * 100)) : ""
        return pct || j.stage || qsTr("Downloading")   // the rest is on the Downloads page
    }
    // Progress as it happens, while the panel is open.
    Connections {
        target: Backend
        enabled: root.visible
        function onNotification(method, params) {
            if (method === "job.changed") root.refreshJobs()
            // Changed elsewhere (the Network page, a cable): the tile follows.
            else if (method === "network.changed" && !Busy.on("wifi") && !Busy.on("wifi-join")) controls.readWifi()
        }
    }
    // Auto, then each rate the screen has (the same setting as Display and sleep).
    function cycleRefresh() {
        const rates = [0].concat(Gamescope.refreshRates)
        root.shell.setRefreshRate(rates[(rates.indexOf(root.shell.display.refreshHz || 0) + 1) % rates.length])
    }
    function fanName(p) { return p === "quiet" ? qsTr("Quiet") : p === "performance" ? qsTr("Performance") : qsTr("Balanced") }
    function cycleBc250Fan() {
        const order = ["quiet", "balanced", "performance"]
        const cur = (bc250 && bc250.fan && bc250.fan.preset) || "balanced"
        const nxt = order[(order.indexOf(cur) + 1) % order.length]
        Busy.run("fan", qsTr("Changing to %1…").arg(fanName(nxt)), "bc250.setFanPreset", { preset: nxt }, r => { if (r) root.bc250 = r })
    }
    function cycleSink() {
        const sinks = audio.sinks || []
        if (sinks.length < 2) return
        const next = sinks[(sinks.findIndex(s => s.active) + 1) % sinks.length]
        Busy.run("sound-output", qsTr("Switching to %1…").arg(next.name), "system.setAudioSink", { sinkId: next.id }, r => { if (r) root.audio = r })
    }
    Keys.onPressed: (event) => {
        if (event.accepted) return
        if (kb.visible || quitConfirm.visible) return
        if (Buttons.is(event, Buttons.b)) {
            if (view === "shaders") {
                view = "postprocessing"
                Sounds.play("back")
                Qt.callLater(() => subList.forceActiveFocus())
            } else if (view !== "main") {
                view = "main"
                Sounds.play("back")
                Qt.callLater(root.focusMain)
            } else {
                closed()
            }
            event.accepted = true
        }
        if (atHome) event.accepted = true
    }

    // The main view: a grid of tiles, two across. Sliders (volume,
    // brightness, power limit) take a whole row: left/right moves them, A
    // mutes or steps. Other tiles take half: A changes or opens them; X turns
    // Wi-Fi, Bluetooth and Streaming on or off.
    // {label, value, kind: "slider"|"tile", span, percent?, on?, step?, action?, toggle?, enabled?}
    readonly property var tiles: {
        const inGame = !root.atHome && !!(root.shell && root.shell.runningId)
        const hasEmu = inGame && !!(root.shell.emulatorRows && root.shell.emulatorRows.length)
        const gameTiles = inGame ? [
            { label: qsTr("Resume"), kind: "tile", span: hasEmu ? 2 : 1, icon: "play", on: true,
              value: "", hint: qsTr("Resume"),
              action: () => { root.closed(); root.shell.resumeGame() } },
            hasEmu
                ? { label: qsTr("Game settings"), kind: "tile", span: 1, icon: "tools", on: false,
                    value: "", hint: qsTr("Open"),
                    action: () => { root.closed(); root.shell.openEmulatorSettings() } } : null,
            { label: qsTr("Quit game"), kind: "tile", span: 1, icon: "quit", on: false,
              value: "", hint: qsTr("Quit"),
              action: () => quitConfirm.ask(
                  qsTr("Quit %1?").arg((root.shell.runningGame && root.shell.runningGame.title) || qsTr("the game")),
                  qsTr("Anything you have not saved in the game is lost."),
                  qsTr("Quit game"), () => { root.closed(); root.shell.quitGame() }) },
        ].filter(x => x) : []
        return gameTiles.concat([
        { label: "Volume", kind: "slider", span: 2, icon: "volume",
          value: !audio.available ? "Unavailable" : audio.muted ? "Muted" : qsTr("%1%").arg(Format.number(controls.volumeNudge.value)),
          percent: audio.muted ? 0 : Math.min(100, controls.volumeNudge.value), enabled: audio.available, busy: Busy.text("mute"),
          step: (d) => controls.stepVolume(d * 5), hint: audio.muted ? "Unmute" : "Mute",
          action: () => Busy.run("mute", audio.muted ? qsTr("Unmuting…") : qsTr("Muting…"), "system.setMuted", { muted: !audio.muted },
                                 r => { if (r) root.audio = r }) },
        (handheld.supported && handheld.brightness && handheld.brightness.available)
            ? { label: "Brightness", kind: "slider", span: 2, icon: "sun",
                value: qsTr("%1%").arg(Format.number(controls.brightnessNudge.value)), percent: controls.brightnessNudge.value,
                step: (d) => controls.stepBrightness(d * 10), hint: "Brighter",
                action: () => controls.stepBrightness(controls.brightnessNudge.value >= 95 ? -75 : 15) } : null,
        handheld.supported
            ? { label: "Power limit", kind: "slider", span: 2, icon: "bolt",
                value: qsTr("%1 W").arg(Format.number(controls.tdpNudge.value)),
                percent: (() => { const t = handheld.tdp || {}, lo = t.minW || 3, hi = t.maxW || 15
                                  return Math.round(100 * ((controls.tdpNudge.value - lo) / Math.max(1, hi - lo))) })(),
                step: (d) => controls.stepTdp(d), hint: "More power",
                action: () => controls.stepTdp(1) } : null,
        { label: "Wi-Fi", kind: "tile", span: 1, icon: "wifi",
          on: wifi.available && wifi.enabled && !!wifi.connected,
          value: wifi.available === undefined ? "Checking…" : !wifi.available ? "Unavailable" : !wifi.enabled ? "Off" : wifi.connected || "Not connected",
          hint: "Networks",
          busy: Busy.text("wifi") || Busy.text("wifi-join"),
          toggle: wifi.available ? () => controls.toggleWifi() : null,
          toggleHint: wifi.enabled ? "Turn off" : "Turn on",
          action: () => {
              root.view = "wifi"
              if (!Busy.on("wifi")) controls.readWifi()
              Qt.callLater(() => subList.forceActiveFocus())
          } },
        { label: "Bluetooth", kind: "tile", span: 1, icon: "bluetooth",
          on: bt.available && bt.powered,
          value: bt.available === undefined ? "Checking…" : !bt.available ? "Unavailable" : !bt.powered ? "Off"
                 : (bt.devices || []).filter(d => d.connected).length + " connected",
          hint: "Devices",
          busy: Busy.text("bluetooth") || Busy.text("bluetooth-device"),
          toggle: bt.available ? () => controls.toggleBluetooth() : null,
          toggleHint: bt.powered ? "Turn off" : "Turn on",
          action: () => {
              root.view = "bluetooth"
              if (!Busy.on("bluetooth")) controls.readBluetooth()
              Qt.callLater(() => subList.forceActiveFocus())
          } },
        { label: "Downloads", kind: "tile", span: 1, icon: "download",
          on: root.jobs.some(j => j.state === "running"),
          // The figure beside the label: a long title is cut short, never that.
          extraFirst: true,   // the one said where there is room for one (Blades)
          extra: root.jobs.length && root.jobs[0].state === "running" && root.jobs[0].progress >= 0
                 ? qsTr("%1%").arg(Format.number(root.jobs[0].progress * 100)) : "",
          value: !root.jobs.length ? "None"
                 : root.jobs[0].state !== "running" ? root.jobs.length + " waiting"
                 : root.jobs.length > 1 ? root.jobs.length + " downloads" : root.jobs[0].title,
          hint: "Show",
          action: () => {
              root.view = "downloads"
              root.refreshJobs()
              Qt.callLater(() => subList.forceActiveFocus())
          } },
        streaming.installed
            ? { label: "Streaming", kind: "tile", span: 1, icon: "stream", on: !!streaming.enabled,
                value: streaming.enabled ? "On" : "Off", hint: streaming.enabled ? "Turn off" : "Turn on",
                busy: Busy.text("streaming"), action: () => controls.toggleStreaming() } : null,
        { label: qsTr("Performance overlay"), kind: "tile", span: 1, icon: "speed",
          on: !!(root.shell && root.shell.perfLiveLevel > 0),
          value: root.shell ? root.shell.perfLevelName() : "Off", hint: "Change",
          busy: Busy.text("overlay"),
          step: (d) => {
              const cur = root.shell ? root.shell.perfLiveLevel : 0, playing = root.shell ? root.shell.runningId : ""
              Busy.run("overlay", qsTr("Changing…"), playing ? "perfoverlay.setGame" : "perfoverlay.set",
                       Object.assign({ level: (cur + d + 5) % 5 }, playing ? { gameId: playing } : {}),
                       r => { if (r && root.shell && !playing) root.shell.perfOverlay = r })
          },
          action: () => { if (root.shell) root.shell.cyclePerfOverlay() } },
        bc250
            ? { label: "Fan", kind: "tile", span: 1, icon: "fan", on: true,
                busy: Busy.text("fan"),
                value: root.fanName((bc250.fan && bc250.fan.preset) || "balanced"),
                extra: bc250.sensors && bc250.sensors.cpuTempC != null ? Format.temperature(bc250.sensors.cpuTempC) : "",
                hint: "Change", action: () => root.cycleBc250Fan() } : null,
        root.shell && Gamescope.available && Gamescope.refreshRates.length > 0
            ? { label: qsTr("Refresh rate"), kind: "tile", span: 1, icon: "display", on: true,
                value: root.shell.refreshLabel(root.shell.display.refreshHz || 0),
                hint: qsTr("Change"), busy: Busy.about("display") === "refreshHz" ? Busy.text("display") : "", action: () => root.cycleRefresh() } : null,
        { label: qsTr("Input type"), kind: "tile", span: 1, icon: "gamepad", on: true,
          value: root.shell ? root.shell.gamepadModeName() : "Gamepad",
          hint: "Change", action: () => { if (root.shell) root.shell.cycleGamepadMode() } },
        root.frameGen
            ? (() => {
                const fg = root.frameGen
                const inGame = !!(fg.running)
                const active = !!(fg.running && fg.running.active)
                const s = (active && fg.running.settings) || fg.settings || ({})
                const fgOn = s.frameGenEnabled !== false
                const anyOn = fgOn || !!s.scaling || !!s.shaders || !!s.antiLag
                const val = fg.reason ? qsTr("Unavailable")
                    : (inGame && !active) ? qsTr("Off")
                    : fgOn ? qsTr("%1×").arg(Format.number(s.multiplier || 2))
                    : anyOn ? qsTr("On") : qsTr("Off")
                return {
                    label: qsTr("Post-processing"), kind: "tile", span: 1, icon: "split",
                    on: !fg.reason && (inGame ? active && anyOn : anyOn),
                    value: val,
                    extra: !fg.reason && (!inGame || active) && fgOn ? qsTr("Frame gen") : "",
                    hint: qsTr("Configure"), busy: Busy.text("framegen"),
                    toggle: !fg.reason ? () => root.setFg({ frameGenEnabled: !fgOn }, "frameGenEnabled") : null,
                    toggleHint: fgOn ? qsTr("Frame gen off") : qsTr("Frame gen on"),
                    action: () => {
                        root.view = "postprocessing"
                        Qt.callLater(() => subList.forceActiveFocus())
                    }
                }
            })() : null,
        (audio.sinks || []).length > 1
            ? { label: "Sound output", kind: "tile", span: 1, icon: "volume", on: true,
                value: audio.defaultSink || "Default", hint: "Change", busy: Busy.text("sound-output"), action: () => root.cycleSink() } : null,
        (handheld.battery && handheld.battery.present)
            ? { label: "Battery", kind: "tile", span: 1, icon: "battery", on: handheld.battery.percent > 20,
                value: qsTr("%1%").arg(Format.number(handheld.battery.percent)),
                extra: Format.batteryLine(handheld.battery),
                enabled: false } : null,
    ].filter(x => x))
    }
    // Where each tile sits: {row, col}, two columns; a slider fills its row.
    readonly property var cells: {
        const out = []
        let row = 0, col = 0
        for (const t of tiles) {
            if (t.span === 2) { if (col) { row++; col = 0 } out.push({ row: row, col: 0 }); row++; continue }
            out.push({ row: row, col: col })
            if (col) { row++; col = 0 } else col = 1
        }
        return out
    }

    readonly property var wifiItems: [
        { text: wifi.enabled ? "Turn Wi-Fi off" : "Turn Wi-Fi on",
          busy: Busy.text("wifi"), enabled: !Busy.on("wifi-join"), action: () => controls.toggleWifi() },
        wifi.enabled ? { text: "Scan for networks", busy: Busy.text("wifi-scan"), enabled: !Busy.on("wifi"),
          action: () => Busy.run("wifi-scan", qsTr("Scanning…"), "system.wifiScan", {}, r => { if (r) root.wifi = r }) } : null,
        wifi.connected ? { text: "Disconnect from " + wifi.connected, danger: true,
          busy: Busy.text("wifi-leave"), enabled: !Busy.on("wifi-join") && !Busy.on("wifi"),
          action: () => Busy.run("wifi-leave", qsTr("Disconnecting…"), "system.wifiDisconnect", {}, r => { if (r) root.wifi = r }) } : null,
    ].filter(x => x).concat(wifi.enabled ? (wifi.networks || []).map(n => ({
        text: n.ssid,
        subtitle: (n.active ? "Connected" : n.saved ? "Saved" : n.secured ? "Secured" : "Open") + ", " + n.signal + "%",
        busy: Busy.about("wifi-join") === n.ssid ? Busy.text("wifi-join") : "",
        enabled: !Busy.on("wifi-join") && !Busy.on("wifi"),
        action: () => {
            if (n.active) return
            if (n.saved || !n.secured) {
                controls.connectWifi(n.ssid, "")
            } else {
                root.pendingSsid = n.ssid
                root.wifiPassword = ""
                kb.visible = true
                kb.forceActiveFocus()
            }
        }
    })) : [])

    readonly property var btItems: [
        { text: bt.powered ? "Turn Bluetooth off" : "Turn Bluetooth on",
          busy: Busy.text("bluetooth"), enabled: !Busy.on("bluetooth-device"), action: () => controls.toggleBluetooth() },
        bt.powered ? { text: "Scan for devices", busy: Busy.text("bluetooth-scan"), enabled: !Busy.on("bluetooth"),
          action: () => Busy.run("bluetooth-scan", qsTr("Scanning…"), "system.bluetoothScan", { seconds: 6 }, r => { if (r) root.bt = r }) } : null,
    ].filter(x => x).concat(bt.powered ? (bt.devices || []).map(d => ({
        text: d.name || d.address,
        subtitle: (d.connected ? qsTr("Connected") : d.paired ? qsTr("Not connected") : qsTr("New device"))
                  + (d.isController ? ", controller" : ""),
        busy: Busy.about("bluetooth-device") === d.address ? Busy.text("bluetooth-device") : "",
        enabled: !Busy.on("bluetooth-device") && !Busy.on("bluetooth"),
        action: () => {
            const name = d.name || d.address, on = !d.connected     // pairing first takes up to 55 s
            Busy.run("bluetooth-device", (on ? qsTr("Connecting to %1…") : qsTr("Disconnecting %1…")).arg(name),
                     on ? "system.bluetoothConnect" : "system.bluetoothDisconnect", { address: d.address }, r => {
                if (r) root.bt = r
                root.shell.toast((on ? qsTr("Connected to %1") : qsTr("Disconnected %1")).arg(name), "good")
            }, { about: d.address, limit: 70000, recheck: finish => controls.readBluetooth(r => finish(!!r && (r.devices || []).some(x => x.address === d.address && !!x.connected === on))) })
        }
    })) : [])

    // At Home the full Downloads page is a press away; over a game only this
    // list (a game never shows the full Home).
    readonly property var downloadItems: (root.atHome && root.shell ? [{
        text: qsTr("Open Downloads"), subtitle: qsTr("Pause or cancel, and what has finished"),
        action: () => { root.closed(); root.shell.push(Qt.resolvedUrl("DownloadsPage.qml"), { shell: root.shell }) } }] : [])
        .concat(root.jobs.length ? root.jobs.map(j => ({ text: j.title, subtitle: root.jobLine(j) }))
                                 : [{ text: qsTr("Nothing downloading"), enabled: false }])

    readonly property var postprocessingItems: {
        const fg = root.frameGen
        if (!fg || !fg.settings) return [{ text: qsTr("Unavailable"), enabled: false }]
        const inGame = !!fg.running
        const active = !!(fg.running && fg.running.active)
        const shadersLoaded = !!(fg.running && fg.running.shadersLoaded)
        const s = (active && fg.running.settings) || fg.settings
        const be = fg.backend || s.backend || "mako"
        const isMako = be === "mako"
        const fgOn = s.frameGenEnabled !== false
        const selected = Array.isArray(s.shaderEffects) ? s.shaderEffects : []
        const sharpVal = s.shaderSharpening || "none"
        const aaVal = s.shaderAntiAliasing || "none"
        const shaderActive = !!s.shaders || selected.length > 0 || sharpVal !== "none" || aaVal !== "none" || !!root.activePreset
        const rows = []
        if (fg.reason) {
            rows.push({ text: qsTr("Status"), detail: qsTr("Unavailable"), subtitle: fg.reason, enabled: false })
        } else if (inGame && !active) {
            rows.push({
                text: qsTr("Turn on and restart game"),
                subtitle: qsTr("Post-processing activates when the game launches."),
                action: () => { root.closed(); if (root.shell && root.shell.restartWithFrameGen) root.shell.restartWithFrameGen(fg) }
            })
        } else if (inGame && active && shaderActive && !shadersLoaded) {
            rows.push({
                text: qsTr("Restart to load shaders"),
                subtitle: qsTr("Shaders were off when the game launched."),
                action: () => { root.closed(); if (root.shell && root.shell.restartWithFrameGen) root.shell.restartWithFrameGen(fg) }
            })
        }
        if (isMako) {
            rows.push({
                text: qsTr("Built-in filters"),
                detail: selected.length > 0
                    ? (selected.length === 1 ? qsTr("1 active") : qsTr("%1 active").arg(Format.number(selected.length)))
                    : qsTr("Off"),
                action: () => {
                    root.view = "shaders"
                    Qt.callLater(() => subList.forceActiveFocus())
                }
            })
            for (let pIdx = 0; pIdx < root.presets.length; pIdx++) {
                const pr = root.presets[pIdx]
                const isOn = pr.id === root.activePreset
                rows.push({
                    text: pr.name || pr.id,
                    inUse: isOn,
                    detail: isOn ? (Theme.hard ? qsTr("✓ On") : qsTr("On")) : qsTr("Preset"),
                    busy: Busy.about("reshade-active") === ("preset:" + pr.id) ? Busy.text("reshade-active") : "",
                    action: () => root.togglePreset(pr.id),
                })
            }
        }
        rows.push({
            text: qsTr("Frame generation"), detail: fgOn ? qsTr("On") : qsTr("Off"),
            busy: Busy.about("framegen") === "frameGenEnabled" ? Busy.text("framegen") : "",
            action: () => root.setFg({ frameGenEnabled: !fgOn }, "frameGenEnabled")
        })
        if (fgOn) {
            const mults = fg.multipliers || [2, 3, 4]
            rows.push({
                text: s.fgMode === "adaptive" ? qsTr("Maximum multiplier") : qsTr("Multiplier"),
                detail: qsTr("%1×").arg(Format.number(s.multiplier || 2)),
                busy: Busy.about("framegen") === "multiplier" ? Busy.text("framegen") : "",
                action: () => root.setFg({ multiplier: mults[(mults.indexOf(s.multiplier) + 1) % mults.length] }, "multiplier")
            })
            if (isMako) {
                const isAdapt = s.fgMode === "adaptive"
                rows.push({
                    text: qsTr("Mode"), detail: isAdapt ? qsTr("Adaptive") : qsTr("Fixed"),
                    busy: Busy.about("framegen") === "fgMode" ? Busy.text("framegen") : "",
                    action: () => root.setFg({ fgMode: isAdapt ? "fixed" : "adaptive" }, "fgMode")
                })
                if (isAdapt) {
                    const fpsChoices = fg.targetFpsChoices || [0, 60, 90, 120]
                    const curFps = s.targetFps || 0
                    rows.push({
                        text: qsTr("Target frame rate"),
                        detail: curFps === 0 ? qsTr("Match display") : qsTr("%1 FPS").arg(Format.number(curFps)),
                        busy: Busy.about("framegen") === "targetFps" ? Busy.text("framegen") : "",
                        action: () => root.setFg({ targetFps: fpsChoices[(fpsChoices.indexOf(curFps) + 1) % fpsChoices.length] }, "targetFps")
                    })
                }
                if (fg.losslessInstalled || s.model === "lossless-scaling") {
                    const isLs = s.model === "lossless-scaling"
                    rows.push({
                        text: qsTr("Model"), detail: isLs ? qsTr("Lossless Scaling") : qsTr("MAKO (built-in)"),
                        busy: Busy.about("framegen") === "model" ? Busy.text("framegen") : "",
                        action: () => root.setFg({ model: isLs ? "mako-fg" : "lossless-scaling" }, "model")
                    })
                    if (isLs) {
                        const is4 = s.lsfgModel === "lsfg-4.0"
                        rows.push({
                            text: qsTr("Lossless model"), detail: is4 ? qsTr("LSFG 4.0") : qsTr("LSFG 3.1"),
                            busy: Busy.about("framegen") === "lsfgModel" ? Busy.text("framegen") : "",
                            action: () => root.setFg({ lsfgModel: is4 ? "lsfg-3.1" : "lsfg-4.0" }, "lsfgModel")
                        })
                    }
                }
            }
            const flows = [{ value: 1.0, text: qsTr("Best") }, { value: 0.8, text: qsTr("Balanced") },
                           { value: 0.6, text: qsTr("Fast") }, { value: 0.4, text: qsTr("Fastest") }]
            const fi = Math.max(0, flows.findIndex(f => Math.abs(f.value - s.flowScale) < 0.01))
            rows.push({
                text: qsTr("Flow quality"), detail: flows[fi].text,
                busy: Busy.about("framegen") === "flowScale" ? Busy.text("framegen") : "",
                action: () => root.setFg({ flowScale: flows[(fi + 1) % flows.length].value }, "flowScale")
            })
            rows.push({
                text: qsTr("Performance mode"), detail: s.performance ? qsTr("On") : qsTr("Off"),
                busy: Busy.about("framegen") === "performance" ? Busy.text("framegen") : "",
                action: () => root.setFg({ performance: !s.performance }, "performance")
            })
            if (isMako) {
                rows.push({
                    text: qsTr("Ultra performance"), detail: s.ultraPerformance ? qsTr("On") : qsTr("Off"),
                    busy: Busy.about("framegen") === "ultraPerformance" ? Busy.text("framegen") : "",
                    action: () => root.setFg({ ultraPerformance: !s.ultraPerformance }, "ultraPerformance")
                })
                const hrs = fg.gpuHeadrooms || [0, 5, 10, 15, 20]
                const curHr = s.gpuHeadroom || 0
                rows.push({
                    text: qsTr("GPU headroom"), detail: curHr === 0 ? qsTr("Off") : qsTr("%1%").arg(Format.number(curHr)),
                    busy: Busy.about("framegen") === "gpuHeadroom" ? Busy.text("framegen") : "",
                    action: () => root.setFg({ gpuHeadroom: hrs[(hrs.indexOf(curHr) + 1) % hrs.length] }, "gpuHeadroom")
                })
            }
        }
        if (isMako) {
            rows.push({
                text: qsTr("Scaling"), detail: s.scaling ? qsTr("On") : qsTr("Off"),
                busy: Busy.about("framegen") === "scaling" ? Busy.text("framegen") : "",
                action: () => root.setFg({ scaling: !s.scaling }, "scaling")
            })
            if (s.scaling) {
                const methods = [{ value: "mako", text: qsTr("MAKO Scaler") }, { value: "native", text: qsTr("Native") }]
                if (fg.losslessInstalled || s.scalingMethod === "ls1")
                    methods.splice(1, 0, { value: "ls1", text: qsTr("LS1") })
                const mi = Math.max(0, methods.findIndex(m => m.value === (s.scalingMethod || "mako")))
                rows.push({
                    text: qsTr("Scaling method"), detail: methods[mi].text,
                    busy: Busy.about("framegen") === "scalingMethod" ? Busy.text("framegen") : "",
                    action: () => root.setFg({ scalingMethod: methods[(mi + 1) % methods.length].value }, "scalingMethod")
                })
                const factors = fg.scalingFactors || [1.25, 1.5, 1.75, 2.0]
                const fi2 = Math.max(0, factors.findIndex(f => Math.abs(f - (s.scalingFactor || 1.5)) < 0.01))
                rows.push({
                    text: qsTr("Scaling factor"), detail: qsTr("%1×").arg(Format.number(factors[fi2])),
                    busy: Busy.about("framegen") === "scalingFactor" ? Busy.text("framegen") : "",
                    action: () => root.setFg({ scalingFactor: factors[(fi2 + 1) % factors.length] }, "scalingFactor")
                })
                const sharpSteps = [0.0, 0.25, 0.5, 0.8, 1.0]
                const si = Math.max(0, sharpSteps.findIndex(v => Math.abs(v - (s.scalingSharpness ?? 0.8)) < 0.01))
                rows.push({
                    text: qsTr("Sharpness"), detail: qsTr("%1%").arg(Format.number(Math.round(sharpSteps[si] * 100))),
                    busy: Busy.about("framegen") === "scalingSharpness" ? Busy.text("framegen") : "",
                    action: () => root.setFg({ scalingSharpness: sharpSteps[(si + 1) % sharpSteps.length] }, "scalingSharpness")
                })
                rows.push({
                    text: qsTr("Scaling anti-aliasing"), detail: s.scalingAntiAliasing ? qsTr("On") : qsTr("Off"),
                    busy: Busy.about("framegen") === "scalingAntiAliasing" ? Busy.text("framegen") : "",
                    action: () => root.setFg({ scalingAntiAliasing: !s.scalingAntiAliasing }, "scalingAntiAliasing")
                })
            }
            rows.push({
                text: qsTr("Anti-Lag"), detail: s.antiLag ? qsTr("On") : qsTr("Off"),
                busy: Busy.about("framegen") === "antiLag" ? Busy.text("framegen") : "",
                action: () => root.setFg({ antiLag: !s.antiLag }, "antiLag")
            })
            const hdrs = [{ value: "performance", text: qsTr("Performance") },
                          { value: "balanced", text: qsTr("Balanced") },
                          { value: "quality", text: qsTr("Quality") }]
            const hi = Math.max(0, hdrs.findIndex(h => h.value === (s.hdrQuality || "performance")))
            rows.push({
                text: qsTr("HDR quality"), detail: hdrs[hi].text,
                busy: Busy.about("framegen") === "hdrQuality" ? Busy.text("framegen") : "",
                action: () => root.setFg({ hdrQuality: hdrs[(hi + 1) % hdrs.length].value }, "hdrQuality")
            })
            rows.push({
                text: qsTr("Shader sharpening"),
                detail: sharpVal === "cas" ? qsTr("CAS") : sharpVal === "dls" ? qsTr("DLS") : qsTr("Off"),
                busy: Busy.about("framegen") === "shaderSharpening" ? Busy.text("framegen") : "",
                action: () => {
                    const order = ["none", "cas", "dls"]
                    root.setFg({ shaderSharpening: order[(order.indexOf(sharpVal) + 1) % order.length] }, "shaderSharpening")
                }
            })
            rows.push({
                text: qsTr("Shader anti-aliasing"),
                detail: aaVal === "fxaa" ? qsTr("FXAA") : aaVal === "smaa" ? qsTr("SMAA") : qsTr("Off"),
                busy: Busy.about("framegen") === "shaderAntiAliasing" ? Busy.text("framegen") : "",
                action: () => {
                    const order = ["none", "fxaa", "smaa"]
                    root.setFg({ shaderAntiAliasing: order[(order.indexOf(aaVal) + 1) % order.length] }, "shaderAntiAliasing")
                }
            })
        }
        if (fg.makoInstalled && fg.lsfgInstalled) {
            rows.push({
                text: qsTr("Engine"), detail: isMako ? qsTr("MAKO") : qsTr("lsfg-vk"),
                busy: Busy.about("framegen") === "backend" ? Busy.text("framegen") : "",
                action: () => root.setFg({ backend: isMako ? "lsfg" : "mako" }, "backend")
            })
        }
        return rows
    }

    readonly property var shaderItems: {
        const fg = root.frameGen
        if (!fg || !fg.settings) return []
        const active = !!(fg.running && fg.running.active)
        const s = (active && fg.running.settings) || fg.settings
        const selected = Array.isArray(s.shaderEffects) ? s.shaderEffects : []
        const catalog = fg.shaderCatalog || []
        const rows = []
        for (let i = 0; i < catalog.length; i++) {
            const fx = catalog[i]
            const on = selected.indexOf(fx.id) >= 0
            rows.push({
                text: fx.label,
                inUse: on,
                detail: on ? (Theme.hard ? qsTr("✓ On") : qsTr("On")) : "",
                busy: Busy.about("framegen") === ("fx:" + fx.id) ? Busy.text("framegen") : "",
                action: () => root.toggleShader(fx.id),
            })
        }
        return rows
    }

    Rectangle { anchors.fill: parent; color: Theme.scrim }
    // At Home it draws the sheet; in a game the Guide's sheet is under it.


    PanelSurface {
        id: panel
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: Theme.panes ? 0 : 24 }
        width: 780
        side: "left"
        readonly property int inset: 40

        Column {
            id: header
            visible: !Theme.panes      // the bar says it
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: panel.inset; topMargin: 40
                      rightMargin: panel.inset }
            spacing: 8
            Text {
                text: root.heading
                color: Theme.text
                font.family: Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.textTitle
                font.weight: Theme.displayWeight
            }
        }

        Flickable {
            id: mainList
            visible: root.view === "main"
            focus: visible && !kb.visible
            anchors { left: parent.left; right: parent.right; top: Theme.panes ? parent.top : header.bottom; bottom: qHints.top
                      margins: 40; topMargin: Theme.panes ? 127 : 24; bottomMargin: Theme.panes ? 64 : 24 }
            interactive: false
            contentHeight: grid.height
            property int sel: 0
            readonly property var tile: root.tiles[Math.min(sel, root.tiles.length - 1)] || null
            readonly property real gap: 16
            readonly property real cellW: (width - gap) / 2
            readonly property real cellH: 112
            onSelChanged: follow()
            function follow() {
                const c = root.cells[sel]; if (!c) return
                const top = c.row * (cellH + gap), bottom = top + cellH
                if (top < contentY) contentY = top
                else if (bottom > contentY + height) contentY = bottom - height
            }
            // The tile above/below nearest this column; beside, in this row.
            function move(dRow, dCol) {
                const c = root.cells[sel]; if (!c) return false
                if (dCol) {
                    const i = root.cells.findIndex(o => o.row === c.row && o.col === c.col + dCol)
                    if (i < 0) return false
                    sel = i; return true
                }
                for (let r = c.row + dRow; r >= 0 && r <= root.cells[root.cells.length - 1].row; r += dRow) {
                    const inRow = root.cells.map((o, i) => ({ o: o, i: i })).filter(x => x.o.row === r)
                    if (!inRow.length) continue
                    sel = (inRow.find(x => x.o.col === c.col) || inRow[0]).i
                    return true
                }
                return false
            }
            Keys.onPressed: (event) => {
                const t = mainList.tile
                if (!t) return
                if (event.key === Qt.Key_Up) { const ok = move(-1, 0); Sounds.play(ok ? "move" : "edge"); event.accepted = ok || root.atHome }
                else if (event.key === Qt.Key_Down) { const ok = move(1, 0); Sounds.play(ok ? "move" : "edge"); event.accepted = ok || root.atHome }
                else if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
                    const d = event.key === Qt.Key_Left ? -1 : 1
                    if (t.kind === "slider" && t.step && t.enabled !== false) { t.step(d); Sounds.play("slider") }
                    else if (move(0, d)) Sounds.play("move")
                    else if (t.step) { t.step(d); Sounds.play("slider") }
                    event.accepted = true
                } else if (Buttons.is(event, Buttons.a)) {
                    if (t.action && t.enabled !== false) { Sounds.play("confirm"); t.action() }
                    event.accepted = true
                } else if (event.key === Buttons.x && t.toggle) {
                    Sounds.play(t.on ? "toggle-off" : "toggle-on"); t.toggle(); event.accepted = true
                }
            }
            Item {
                id: grid
                property Item chosen: null
                width: mainList.width
                height: root.cells.length ? (root.cells[root.cells.length - 1].row + 1) * (mainList.cellH + mainList.gap) - mainList.gap : 0
                Repeater {
                    id: tilesRep
                    model: root.tiles
                    delegate: Rectangle {
                        id: tileItem
                        required property var modelData
                        required property int index
                        readonly property var cell: root.cells[index] || ({ row: 0, col: 0 })
                        readonly property bool current: mainList.activeFocus && mainList.sel === index
                        readonly property bool chosen: mainList.sel === index
                        onChosenChanged: if (chosen) grid.chosen = tileItem
                        Component.onCompleted: if (chosen) grid.chosen = tileItem
                        readonly property bool slider: modelData.kind === "slider"
                        x: cell.col * (mainList.cellW + mainList.gap)
                        y: cell.row * (mainList.cellH + mainList.gap)
                        width: slider ? mainList.width : mainList.cellW
                        height: mainList.cellH
                        // Never clipped (docs/themes/README.md): shown while all of it is in view.
                        opacity: (modelData.busy && !slider ? 0.6 : modelData.enabled === false && !current ? 0.7 : 1)
                                 * (Ui.fits(y, height, mainList.contentY, mainList.height) ? 1 : 0)
                        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                        radius: Theme.radius
                        z: current ? 1 : 0
                        // Hard edges, chosen: the accent and its solid shadow, as every chosen thing.
                        readonly property bool filled: Theme.panes && current
                        readonly property color ink: filled ? Theme.selectedText : Theme.text
                        readonly property color inkDim: filled ? Theme.selectedTextDim : Theme.textDim
                        ChosenBlock { anchors.fill: parent; visible: tileItem.filled }
                        Icon {
                            x: 24
                            anchors.verticalCenter: parent.verticalCenter
                            name: tileItem.modelData.icon || ""
                            size: 36
                            color: tileItem.modelData.on || tileItem.slider || tileItem.filled ? tileItem.ink : Theme.textDim
                        }
                        // (Hard edges: on is a solid block with an outline, off is a hole.)
                        color: Theme.panes ? (modelData.on || slider ? Theme.surfaceHigh : "transparent")
                             : modelData.on && !slider ? Theme.fade(Theme.accent, 0.22)
                             : Theme.fade(Theme.surfaceHigh, 0.55)
                        border.width: current ? Theme.focusWidth : Theme.panes ? 2 : 1
                        border.color: current ? Theme.accent : Theme.panes ? (modelData.on || slider ? Theme.glassRim : Theme.line) : Qt.rgba(1, 1, 1, 0.10)
                        Text {
                            id: tLabel
                            anchors { left: parent.left; top: parent.top; leftMargin: 80; topMargin: 18; right: tValue.left; rightMargin: 12 }
                            text: tileItem.modelData.label
                            color: tileItem.inkDim
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                            fontSizeMode: Theme.panes ? Text.FixedSize : Text.HorizontalFit
                            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                            elide: Text.ElideRight
                        }
                        Text {
                            id: tValue
                            // Top right: a slider's value, or a tile's second fact
                            // (a tile's own value sits under the label).
                            anchors { right: parent.right; rightMargin: 24; top: parent.top; topMargin: 18 }
                            visible: text !== ""
                            text: tileItem.slider ? tileItem.modelData.busy || tileItem.modelData.value
                                : tileItem.modelData.busy || Theme.panes && tileItem.modelData.extraFirst ? "" : tileItem.modelData.extra || ""
                            color: tileItem.slider ? tileItem.ink : tileItem.inkDim
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                            font.weight: tileItem.slider && !Theme.panes ? Font.DemiBold : Font.Normal
                        }
                        Text {
                            visible: !tileItem.slider
                            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 24; leftMargin: 80; bottomMargin: 18 }
                            text: tileItem.modelData.busy || Theme.panes && tileItem.modelData.extraFirst && tileItem.modelData.extra || tileItem.modelData.value
                            color: tileItem.ink
                            font.family: Theme.headingFont
                            font.pixelSize: Theme.textBody
                            font.weight: Theme.panes ? Theme.labelWeight : Font.DemiBold
                            fontSizeMode: Theme.panes ? Text.FixedSize : Text.HorizontalFit
                            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                            elide: Text.ElideRight
                        }
                        BusyDots {
                            visible: !!tileItem.modelData.busy && !tileItem.slider
                            anchors { right: parent.right; rightMargin: 24; top: parent.top; topMargin: 22 }
                            transformOrigin: Item.TopRight
                            scale: 0.6
                        }
                        Rectangle {   // the slider's track and fill
                            visible: tileItem.slider
                            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 24; leftMargin: 80; bottomMargin: 30 }
                            height: 10
                            radius: Theme.corner(5)
                            color: Theme.fade(tileItem.ink, 0.2)
                            Rectangle {
                                width: parent.width * Math.max(0, Math.min(100, tileItem.modelData.percent || 0)) / 100
                                height: parent.height
                                radius: Theme.corner(5)
                                color: Theme.panes ? tileItem.ink : Theme.accent
                                Behavior on width { NumberAnimation { duration: Theme.fast } }
                            }
                        }
                        TapHandler {
                            onTapped: {
                                Ui.touchMode = true
                                mainList.sel = tileItem.index
                                mainList.forceActiveFocus()
                                if (tileItem.modelData.action && tileItem.modelData.enabled !== false) tileItem.modelData.action()
                            }
                        }
                    }
                }
            }
        }

        MoreBelow { view: mainList }
        MenuList {
            id: subList
            visible: root.view !== "main"
            focus: root.view !== "main" && !kb.visible
            anchors { left: parent.left; right: parent.right; top: Theme.panes ? parent.top : header.bottom; bottom: qHints.top
                      margins: Theme.panes ? 16 : panel.inset; topMargin: Theme.panes ? 140 : 24; bottomMargin: Theme.panes ? 52 : 24
                      rightMargin: Theme.panes ? 24 : panel.inset }
            rowHeight: Theme.row
            items: root.view === "wifi" ? root.wifiItems
                 : root.view === "downloads" ? root.downloadItems
                 : root.view === "postprocessing" ? root.postprocessingItems
                 : root.view === "shaders" ? root.shaderItems
                 : root.btItems
        }

        HintBar {
            id: qHints
            seated: true
            anchors { left: parent.left; bottom: parent.bottom; leftMargin: panel.inset
                      bottomMargin: 40 }
            hints: root.view === "main"
                ? (root.activeTile && root.activeTile.kind === "slider" && root.activeTile.enabled !== false
                   ? [{ button: "lr", text: "Adjust" }] : [])
                  .concat(root.activeTile && root.activeTile.action && root.activeTile.enabled !== false ? [{ button: "a", text: root.activeTile.hint || "Select" }] : [])
                  .concat(root.activeTile && root.activeTile.toggle ? [{ button: "x", text: root.activeTile.toggleHint }] : [])
                  .concat([{ button: "b", text: root.atHome ? qsTr("Close") : qsTr("Back to Guide") }])
                : [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
        }
    }

    // Inline password entry for Wi-Fi networks
    Rectangle {
        visible: kb.visible
        anchors { horizontalCenter: parent.horizontalCenter; bottom: kb.top; bottomMargin: 20 }
        width: kb.width; height: 84
        radius: Theme.pill(height)
        color: "transparent"
        PanelSurface { anchors.fill: parent; radius: parent.radius; z: -1; solid: true }
        border.color: Theme.accent; border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: qsTr("Password for %1").arg(root.pendingSsid) + ": " + (kb.revealed ? root.wifiPassword : "•".repeat(root.wifiPassword.length)) + "▏"
            color: Theme.text
            font.family: Theme.font; font.pixelSize: Theme.textBody
            elide: Text.ElideLeft
        }
    }
    OnScreenKeyboard {
        id: kb
        visible: false
        password: true
        z: 10
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 32 }
        onTyped: (t) => root.wifiPassword += t
        onBackspace: root.wifiPassword = root.wifiPassword.slice(0, -1)
        onEnter: {
            const ssid = root.pendingSsid, pw = root.wifiPassword
            kb.visible = false
            root.pendingSsid = ""
            root.wifiPassword = ""
            subList.forceActiveFocus()
            controls.connectWifi(ssid, pw)
        }
        onClosed: {
            kb.visible = false
            root.pendingSsid = ""
            root.wifiPassword = ""
            subList.forceActiveFocus()
        }
    }
    ConfirmDialog {
        id: quitConfirm
        anchors.fill: parent
        z: 20
        returnFocus: mainList
    }
}
