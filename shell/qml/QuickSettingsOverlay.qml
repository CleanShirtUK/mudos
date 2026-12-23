import QtQuick
import Mudos

// Quick settings, from the Guide (in a game) or Guide at Home: a grid of
// tiles two across — volume, brightness and power limit as sliders, then
// Wi-Fi, Bluetooth, Downloads, Streaming, the performance overlay, fan,
// refresh rate, gamepad mode, frame generation, sound output and battery.
FocusScope {
    id: root
    property var shell
    // Opened with Guide at Home (no game): the same settings, over Home, and
    // modal (no key reaches the page under it).
    property bool atHome: false
    signal closed()

    // "main" | "wifi" | "bluetooth" | "downloads"
    property string view: "main"
    property var audio: ({ available: false, volume: 100, muted: false, sinks: [], defaultSink: "" })
    // `available` unknown until the first answer: "Checking…", not "Unavailable".
    property var wifi: ({ enabled: false, connected: "", signal: 0, ip: "", networks: [] })
    property var bt: ({ powered: false, discovering: false, devices: [] })
    property var streaming: ({ installed: false, enabled: false })
    property var frameGen: null
    property var handheld: ({ supported: false, battery: { present: false }, brightness: { available: false, percent: 100 }, tdp: { available: false, watts: 15, minW: 3, maxW: 15 }, display: { refreshHz: 60, optionsHz: [40, 45, 50, 60] } })
    property var bc250: null
    // Downloads waiting or under way (jobs.list), the running ones first.
    property var jobs: []
    property bool busy: false
    property string statusNote: ""
    // Inline Wi-Fi password entry
    property string pendingSsid: ""
    property string wifiPassword: ""
    readonly property bool blade: Theme.layout === "blades"
    // Liquid: on the side sheet (SideSheet) the Guide uses too; its tiles are
    // glass under a lens that flows between them, its sliders liquid strips.
    readonly property bool liquid: Theme.layout === "liquid"
    function fadeIn() { if (liquid && Motion.full && visible) { opacity = 0; arriving.restart() } }
    NumberAnimation { id: arriving; target: root; property: "opacity"; to: 1; duration: Motion.ms(220); easing.type: Easing.OutCubic }
    onVisibleChanged: fadeIn()
    Component.onCompleted: fadeIn()
    readonly property var activeTile: blade ? bladeList.selected && bladeList.selected.tile : mainList.tile
    readonly property string heading: view === "wifi" ? "Wi-Fi" : view === "bluetooth" ? "Bluetooth"
                                      : view === "downloads" ? "Downloads" : "Quick settings"

    function focusMain() { (blade ? bladeList : mainList).forceActiveFocus() }

    function reset() {
        view = "main"
        pendingSsid = ""
        wifiPassword = ""
        statusNote = ""
        refreshAll()
        Qt.callLater(root.focusMain)
    }
    function refreshAll() {
        Backend.call("system.audioStatus", {}, (r, e) => { if (!e && r) root.audio = r })
        Backend.call("system.wifiStatus", {}, (r, e) => { if (!e && r) root.wifi = r })
        Backend.call("system.bluetoothStatus", {}, (r, e) => { if (!e && r) root.bt = r })
        Backend.call("streaming.status", {}, (r, e) => { if (!e && r) root.streaming = r })
        Backend.call("framegen.status", {}, (r, e) => { root.frameGen = !e && r && r.running && r.running.active ? r : null })
        Backend.call("handheld.status", {}, (r, e) => {
            if (!e && r) { root.handheld = r; Ui.handheldStatus = r }
        })
        if (Ui.hardwareProfile === "bc250")
            Backend.call("bc250.status", {}, (r, e) => { if (!e && r) root.bc250 = r })
        if (root.shell && root.shell.loadPerfOverlay) root.shell.loadPerfOverlay()
        refreshJobs()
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
        const rate = j.rate > 0 ? qsTr("%1 MB/s").arg(Format.number(j.rate / 1e6, 1)) : ""
        return [j.stage || "Downloading", pct, rate].filter(x => x).join(" · ")
    }
    // Progress as it happens, while the panel is open.
    Connections {
        target: Backend
        enabled: root.visible
        function onNotification(method, params) { if (method === "job.changed") root.refreshJobs() }
    }
    function stepBrightness(delta) {
        if (!handheld.brightness || !handheld.brightness.available) return
        const next = Math.max(5, Math.min(100, (handheld.brightness.percent || 100) + delta))
        Backend.call("handheld.setBrightness", { percent: next }, (r, e) => {
            if (e) root.shell.toast(e, "bad")
            else if (r) { root.handheld = r; Ui.handheldStatus = r }
        })
    }
    function stepTdp(delta) {
        const t = handheld.tdp || {}
        const next = Math.max(t.minW || 3, Math.min(t.maxW || 15, (t.watts || 15) + delta))
        Backend.call("handheld.setTdp", { watts: next }, (r, e) => {
            if (e) root.shell.toast(e, "bad")
            else if (r) { root.handheld = r; Ui.handheldStatus = r }
        })
    }
    function cycleRefresh() {
        const opts = (handheld.display && handheld.display.optionsHz) || [40, 45, 50, 60]
        const cur = (handheld.display && handheld.display.refreshHz) || 60
        const nxt = opts[(opts.indexOf(cur) + 1) % opts.length]
        Backend.call("handheld.setRefreshRate", { hz: nxt }, (r, e) => {
            if (e) root.shell.toast(e, "bad")
            else if (r) { root.handheld = r; Ui.handheldStatus = r; root.shell.toast("Refresh target: " + nxt + " Hz", "info") }
        })
    }
    function cycleBc250Fan() {
        const order = ["quiet", "balanced", "performance"]
        const cur = (bc250 && bc250.fan && bc250.fan.preset) || "balanced"
        const nxt = order[(order.indexOf(cur) + 1) % order.length]
        Backend.call("bc250.setFanPreset", { preset: nxt }, (r, e) => {
            if (e) root.shell.toast(e, "bad")
            else if (r) { root.bc250 = r; root.shell.toast("Fan: " + nxt.charAt(0).toUpperCase() + nxt.slice(1), "good") }
        })
    }
    function stepVolume(delta) {
        if (!audio.available) return
        const next = Math.max(0, Math.min(100, (audio.volume || 0) + delta))
        Backend.call("system.setVolume", { volume: next }, (r, e) => { if (!e && r) root.audio = r })
    }
    function cycleSink() {
        const sinks = audio.sinks || []
        if (sinks.length < 2) return
        const idx = sinks.findIndex(s => s.active)
        const next = sinks[(idx + 1) % sinks.length]
        Backend.call("system.setAudioSink", { sinkId: next.id }, (r, e) => {
            if (e) root.shell.toast(e, "bad")
            else if (r) root.audio = r
        })
    }
    function connectWifi(ssid, password) {
        busy = true
        statusNote = "Connecting to " + ssid + "…"
        Backend.call("system.wifiConnect", { ssid: ssid, password: password || "" }, (r, e) => {
            root.busy = false
            root.statusNote = ""
            if (e) root.shell.toast(e, "bad")
            else if (r) { root.wifi = r; root.shell.toast("Connected to " + ssid, "good") }
        })
    }

    Keys.onPressed: (event) => {
        if (event.accepted) return
        if (kb.visible) return
        if (Buttons.is(event, Buttons.b)) {
            if (view !== "main") {
                view = "main"
                statusNote = ""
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
    readonly property var tiles: [
        { label: "Volume", kind: "slider", span: 2, icon: "volume",
          value: !audio.available ? "Unavailable" : audio.muted ? "Muted" : audio.volume + "%",
          percent: audio.muted ? 0 : Math.min(100, audio.volume || 0), enabled: audio.available,
          step: (d) => root.stepVolume(d * 5), hint: audio.muted ? "Unmute" : "Mute",
          action: () => Backend.call("system.setMuted", { muted: !audio.muted }, (r, e) => { if (!e && r) root.audio = r }) },
        (handheld.supported && handheld.brightness && handheld.brightness.available)
            ? { label: "Brightness", kind: "slider", span: 2, icon: "sun",
                value: handheld.brightness.percent + "%", percent: handheld.brightness.percent,
                step: (d) => root.stepBrightness(d * 10), hint: "Brighter",
                action: () => root.stepBrightness(handheld.brightness.percent >= 95 ? -75 : 15) } : null,
        handheld.supported
            ? { label: "Power limit", kind: "slider", span: 2, icon: "bolt",
                value: ((handheld.tdp && handheld.tdp.watts) || 15) + " W",
                percent: (() => { const t = handheld.tdp || {}, lo = t.minW || 3, hi = t.maxW || 15
                                  return Math.round(100 * (((t.watts || 15) - lo) / Math.max(1, hi - lo))) })(),
                step: (d) => root.stepTdp(d), hint: "More power",
                action: () => root.stepTdp(1) } : null,
        { label: "Wi-Fi", kind: "tile", span: 1, icon: "wifi",
          on: wifi.available && wifi.enabled && !!wifi.connected,
          value: wifi.available === undefined ? "Checking…" : !wifi.available ? "Unavailable" : !wifi.enabled ? "Off" : wifi.connected || "Not connected",
          hint: "Networks",
          toggle: wifi.available ? () => Backend.call("system.wifiSetEnabled", { enabled: !wifi.enabled }, (r, e) => { if (!e && r) root.wifi = r }) : null,
          toggleHint: wifi.enabled ? "Turn off" : "Turn on",
          action: () => {
              root.view = "wifi"
              Backend.call("system.wifiStatus", {}, (r, e) => { if (!e && r) root.wifi = r })
              Qt.callLater(() => subList.forceActiveFocus())
          } },
        { label: "Bluetooth", kind: "tile", span: 1, icon: "bluetooth",
          on: bt.available && bt.powered,
          value: bt.available === undefined ? "Checking…" : !bt.available ? "Unavailable" : !bt.powered ? "Off"
                 : (bt.devices || []).filter(d => d.connected).length + " connected",
          hint: "Devices",
          toggle: bt.available ? () => Backend.call("system.bluetoothSetPowered", { powered: !bt.powered }, (r, e) => { if (!e && r) root.bt = r }) : null,
          toggleHint: bt.powered ? "Turn off" : "Turn on",
          action: () => {
              root.view = "bluetooth"
              Backend.call("system.bluetoothStatus", {}, (r, e) => { if (!e && r) root.bt = r })
              Qt.callLater(() => subList.forceActiveFocus())
          } },
        { label: "Downloads", kind: "tile", span: 1, icon: "download",
          on: root.jobs.some(j => j.state === "running"),
          // The figures first: a long title is cut short, never the percentage.
          value: !root.jobs.length ? "None"
                 : root.jobs[0].state !== "running" ? root.jobs.length + " waiting"
                 : (root.jobs[0].progress >= 0 ? Math.round(root.jobs[0].progress * 100) + "% · " : "")
                   + (root.jobs.length > 1 ? root.jobs.length + " downloads" : root.jobs[0].title),
          hint: "Show",
          action: () => {
              root.view = "downloads"
              root.refreshJobs()
              Qt.callLater(() => subList.forceActiveFocus())
          } },
        streaming.installed
            ? { label: "Streaming", kind: "tile", span: 1, icon: "stream", on: !!streaming.enabled,
                value: streaming.enabled ? "On" : "Off", hint: streaming.enabled ? "Turn off" : "Turn on",
                action: () => Backend.call("streaming.setEnabled", { enabled: !streaming.enabled }, (r, e) => {
                    if (e) root.shell.toast(e, "bad"); else if (r) root.streaming = r
                }) } : null,
        { label: "Performance overlay", kind: "tile", span: 1, icon: "sparkle",
          on: !!(root.shell && root.shell.perfLiveLevel > 0),
          value: root.shell ? root.shell.perfLevelName() : "Off", hint: "Change",
          step: (d) => {
              const cur = root.shell ? root.shell.perfLiveLevel : 0
              Backend.call("perfoverlay.set", { level: (cur + d + 5) % 5, liveOnly: !!(root.shell && root.shell.runningId) }, (r, e) => {
                  if (!e && r && root.shell) root.shell.perfOverlay = r
              })
          },
          action: () => { if (root.shell) root.shell.cyclePerfOverlay() } },
        bc250
            ? { label: "Fan", kind: "tile", span: 1, icon: "fan", on: true,
                value: ((p) => p.charAt(0).toUpperCase() + p.slice(1))((bc250.fan && bc250.fan.preset) || "balanced")
                       + (bc250.sensors && bc250.sensors.cpuTempC != null ? " · " + Format.temperature(bc250.sensors.cpuTempC) : ""),
                hint: "Change", action: () => root.cycleBc250Fan() } : null,
        handheld.supported
            ? { label: "Refresh rate", kind: "tile", span: 1, icon: "display", on: true,
                value: ((handheld.display && handheld.display.refreshHz) || 60) + " Hz",
                hint: "Change", action: () => root.cycleRefresh() } : null,
        { label: "Gamepad mode", kind: "tile", span: 1, icon: "gamepad", on: true,
          value: root.shell ? root.shell.gamepadModeName() : "Gamepad",
          hint: "Change", action: () => { if (root.shell) root.shell.cycleGamepadMode() } },
        root.frameGen
            ? { label: "Frame generation", kind: "tile", span: 1, icon: "sparkle", on: true,
                value: root.frameGen.running.settings.multiplier + "×", hint: "Change",
                action: () => {
                    const l = root.frameGen.multipliers, now = root.frameGen.running.settings.multiplier
                    Backend.call("framegen.set", { multiplier: l[(l.indexOf(now) + 1) % l.length] }, (r, e) => {
                        if (e) root.shell.toast(e, "bad"); else root.frameGen = r
                    })
                } } : null,
        (audio.sinks || []).length > 1
            ? { label: "Sound output", kind: "tile", span: 1, icon: "volume", on: true,
                value: audio.defaultSink || "Default", hint: "Change", action: () => root.cycleSink() } : null,
        (handheld.battery && handheld.battery.present)
            ? { label: "Battery", kind: "tile", span: 1, icon: "battery", on: handheld.battery.percent > 20,
                value: handheld.battery.percent + "%"
                       + (handheld.battery.minutesRemaining > 0
                          // charging, the estimate is the time until full
                          ? " · " + Math.floor(handheld.battery.minutesRemaining / 60) + "h " + (handheld.battery.minutesRemaining % 60) + "m"
                            + (handheld.battery.charging ? " to full" : " left")
                          : handheld.battery.status ? " · " + handheld.battery.status : ""),
                enabled: false } : null,
    ].filter(x => x)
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
          action: () => Backend.call("system.wifiSetEnabled", { enabled: !wifi.enabled }, (r, e) => { if (!e && r) root.wifi = r }) },
        wifi.enabled ? { text: busy ? "Scanning…" : "Scan for networks", enabled: !busy,
          action: () => {
              root.busy = true; root.statusNote = "Scanning Wi-Fi…"
              Backend.call("system.wifiScan", {}, (r, e) => { root.busy = false; root.statusNote = ""; if (!e && r) root.wifi = r })
          } } : null,
        wifi.connected ? { text: "Disconnect from " + wifi.connected, danger: true,
          action: () => Backend.call("system.wifiDisconnect", {}, (r, e) => { if (!e && r) root.wifi = r }) } : null,
    ].filter(x => x).concat(wifi.enabled ? (wifi.networks || []).map(n => ({
        text: n.ssid,
        subtitle: (n.active ? "Connected" : n.saved ? "Saved" : n.secured ? "Secured" : "Open") + " · " + n.signal + "%",
        action: () => {
            if (n.active) return
            if (n.saved || !n.secured) {
                root.connectWifi(n.ssid, "")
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
          action: () => Backend.call("system.bluetoothSetPowered", { powered: !bt.powered }, (r, e) => { if (!e && r) root.bt = r }) },
        bt.powered ? { text: busy ? "Scanning…" : "Scan for devices", enabled: !busy,
          action: () => {
              root.busy = true; root.statusNote = "Scanning for Bluetooth devices (6s)…"
              Backend.call("system.bluetoothScan", { seconds: 6 }, (r, e) => { root.busy = false; root.statusNote = ""; if (!e && r) root.bt = r })
          } } : null,
    ].filter(x => x).concat(bt.powered ? (bt.devices || []).map(d => ({
        text: d.name || d.address,
        subtitle: (d.connected ? "Connected · A disconnects" : d.paired ? "Paired · A connects" : "Discovered · A pairs")
                  + (d.isController ? " · Controller" : ""),
        action: () => {
            root.busy = true
            root.statusNote = (d.connected ? "Disconnecting " : "Connecting ") + (d.name || d.address) + "…"
            const rpc = d.connected ? "system.bluetoothDisconnect" : "system.bluetoothConnect"
            Backend.call(rpc, { address: d.address }, (r, e) => {
                root.busy = false; root.statusNote = ""
                if (e) root.shell.toast(e, "bad")
                else if (r) { root.bt = r; root.shell.toast((d.connected ? "Disconnected " : "Connected ") + (d.name || d.address), "good") }
            })
        }
    })) : [])

    // At Home the full Downloads page is a press away; over a game only this
    // list (a game never shows the full Home).
    readonly property var downloadItems: (root.atHome && root.shell ? [{
        text: "Open Downloads", subtitle: "Cancel, retry and finished downloads",
        action: () => { root.closed(); root.shell.push(Qt.resolvedUrl("DownloadsPage.qml"), { shell: root.shell }) } }] : [])
        .concat(root.jobs.length ? root.jobs.map(j => ({ text: j.title, subtitle: root.jobLine(j) }))
                                 : [{ text: "Nothing downloading", enabled: false }])

    Rectangle { anchors.fill: parent; color: Theme.scrim; visible: !root.liquid }
    // At Home it draws the sheet; in a game the Guide's sheet is under it.
    SideSheet { visible: root.liquid && root.atHome }

    PanelSurface {
        id: panel
        drawn: !root.liquid
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: root.blade ? 0 : 24 }
        width: root.blade ? Math.round(parent.width * 0.415) : 780
        bladeForm: "guide"
        bladeLabel: root.heading
        readonly property int inset: root.blade ? 72 : 44

        Column {
            id: header
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: panel.inset; topMargin: 42
                      rightMargin: root.blade ? panel.bladeRightInset : panel.inset }
            spacing: 6
            Text {
                text: root.heading
                color: root.blade ? "white" : Theme.text
                font.family: Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.textTitle
                font.weight: Font.DemiBold
            }
            Text {
                visible: root.statusNote !== ""
                text: root.statusNote
                color: root.blade ? "white" : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
        }

        Flickable {
            id: mainList
            visible: root.view === "main" && !root.blade
            focus: visible && !kb.visible
            anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: qHints.top; margins: 44; topMargin: 24; bottomMargin: 20 }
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
                if (event.key === Qt.Key_Up) event.accepted = move(-1, 0) || root.atHome
                else if (event.key === Qt.Key_Down) event.accepted = move(1, 0) || root.atHome
                else if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
                    const d = event.key === Qt.Key_Left ? -1 : 1
                    if (t.kind === "slider" && t.step && t.enabled !== false) t.step(d)
                    else if (!move(0, d) && t.step) t.step(d)
                    event.accepted = true
                } else if (Buttons.is(event, Buttons.a)) {
                    if (t.action && t.enabled !== false) t.action()
                    event.accepted = true
                } else if (event.key === Buttons.x && t.toggle) {
                    t.toggle(); event.accepted = true
                }
            }
            Item {
                id: grid
                property Item chosen: null
                width: mainList.width
                height: root.cells.length ? (root.cells[root.cells.length - 1].row + 1) * (mainList.cellH + mainList.gap) - mainList.gap : 0
                // Liquid: the chosen tile is under a lens that flows between them.
                FlowLens {
                    visible: root.liquid
                    // The tiles are made anew whenever the settings answer (a
                    // new model): the chosen one says so itself.
                    target: grid.chosen
                    live: root.liquid && mainList.activeFocus && !!target
                    handoff: false
                    radius: Theme.radius
                    refraction: 46
                    aberration: 0.8
                    tint: Theme.fade(Theme.accent, 0.38)
                }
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
                        opacity: (modelData.enabled === false && !current ? 0.7 : 1)
                                 * (Ui.fits(y, height, mainList.contentY, mainList.height) ? 1 : 0)
                        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                        radius: Theme.radius
                        color: modelData.on && !slider ? Theme.fade(Theme.accent, root.liquid ? 0.16 : 0.22)
                             : root.liquid ? Qt.rgba(1, 1, 1, 0.05) : Theme.fade(Theme.surfaceHigh, 0.55)
                        border.width: current && !root.liquid ? Theme.focusWidth : 1
                        border.color: current && !root.liquid ? Theme.accent : Qt.rgba(1, 1, 1, root.liquid ? 0.12 : 0.10)
                        Text {
                            id: tLabel
                            anchors { left: parent.left; top: parent.top; leftMargin: 24; topMargin: 18; right: tValue.left; rightMargin: 12 }
                            text: tileItem.modelData.label
                            color: Theme.textDim
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                            fontSizeMode: Text.HorizontalFit
                            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                            elide: Text.ElideRight
                        }
                        Text {
                            id: tValue
                            // sliders: the value top-right; tiles: under the label
                            anchors { right: parent.right; rightMargin: 24; top: parent.top; topMargin: 18 }
                            visible: tileItem.slider
                            text: tileItem.slider ? tileItem.modelData.value : ""
                            color: Theme.text
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                            font.weight: Font.DemiBold
                        }
                        Text {
                            visible: !tileItem.slider
                            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 24; bottomMargin: 18 }
                            text: tileItem.modelData.value
                            color: Theme.text
                            font.family: Theme.font
                            font.pixelSize: Theme.textBody
                            font.weight: Font.DemiBold
                            fontSizeMode: Text.HorizontalFit
                            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                            elide: Text.ElideRight
                        }
                        ProgressStrip {   // Liquid: the slider fills like liquid
                            visible: tileItem.slider && root.liquid
                            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 24; bottomMargin: 30 }
                            height: 10
                            value: Math.max(0, Math.min(100, tileItem.modelData.percent || 0)) / 100
                        }
                        Rectangle {   // the slider's track and fill
                            visible: tileItem.slider && !root.liquid
                            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 24; bottomMargin: 30 }
                            height: 10
                            radius: 5
                            color: Qt.rgba(1, 1, 1, 0.14)
                            Rectangle {
                                width: parent.width * Math.max(0, Math.min(100, tileItem.modelData.percent || 0)) / 100
                                height: parent.height
                                radius: 5
                                color: Theme.accent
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

        MenuList {
            id: bladeList
            visible: root.blade && root.view === "main"
            focus: visible && !kb.visible
            onBlade: true
            curveRef: root.blade ? panel : null
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom
                      leftMargin: panel.inset; rightMargin: panel.spineGap + panel.spineStrip
                      topMargin: 158; bottomMargin: 118 }
            rowHeight: 70
            items: root.tiles.map(t => ({
                tile: t, text: t.label, detail: t.value, enabled: t.enabled,
                action: t.action, adjust: t.kind === "slider" ? t.step : null, alternate: t.toggle
            }))
        }

        MenuList {
            id: subList
            visible: root.view !== "main"
            focus: root.view !== "main" && !kb.visible
            onBlade: root.blade
            curveRef: root.blade ? panel : null
            anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: qHints.top
                      margins: panel.inset; topMargin: root.blade ? 60 : 24; bottomMargin: 20
                      rightMargin: root.blade ? panel.spineGap + panel.spineStrip : panel.inset }
            rowHeight: 84
            items: root.view === "wifi" ? root.wifiItems : root.view === "downloads" ? root.downloadItems : root.btItems
        }

        HintBar {
            id: qHints
            pill: !root.blade
            anchors { left: parent.left; bottom: parent.bottom; leftMargin: panel.inset
                      bottomMargin: root.blade ? Math.round((panel.bladeFooter - height) / 2) : 44 }
            hints: root.view === "main"
                ? (root.activeTile && root.activeTile.kind === "slider" && root.activeTile.enabled !== false
                   ? [{ button: "lr", text: "Adjust" }] : [])
                  .concat(root.activeTile && root.activeTile.action && root.activeTile.enabled !== false ? [{ button: "a", text: root.activeTile.hint || "Select" }] : [])
                  .concat(root.activeTile && root.activeTile.toggle ? [{ button: "x", text: root.activeTile.toggleHint }] : [])
                  .concat([{ button: "b", text: root.atHome ? "Close" : "Back to Guide" }])
                : [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
        }
    }

    // Inline password entry for Wi-Fi networks
    Rectangle {
        visible: kb.visible
        anchors { horizontalCenter: parent.horizontalCenter; bottom: kb.top; bottomMargin: 20 }
        width: kb.width; height: 84
        radius: Theme.pill(height)
        color: "transparent"
        PanelSurface { anchors.fill: parent; radius: parent.radius; z: -1 }
        border.color: Theme.accent; border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: "Password for " + root.pendingSsid + ": " + "•".repeat(root.wifiPassword.length) + "▏"
            color: Theme.text
            font.family: Theme.font; font.pixelSize: Theme.textBody
            elide: Text.ElideLeft
        }
    }
    OnScreenKeyboard {
        id: kb
        visible: false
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
            root.connectWifi(ssid, pw)
        }
        onClosed: {
            kb.visible = false
            root.pendingSsid = ""
            root.wifiPassword = ""
            subList.forceActiveFocus()
        }
    }
}
