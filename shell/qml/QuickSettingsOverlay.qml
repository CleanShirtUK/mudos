import QtQuick
import Mudos

// Quick access system settings directly inside the Guide STEAM_OVERLAY window:
// Volume, Audio Output, Performance Overlay, Gamepad Mode, Frame Gen, Wi-Fi,
// Bluetooth, and Streaming — never drops the player back to the main Home UI.
FocusScope {
    id: root
    property var shell
    signal closed()

    // "main" | "wifi" | "bluetooth"
    property string view: "main"
    property var audio: ({ available: false, volume: 100, muted: false, sinks: [], defaultSink: "" })
    property var wifi: ({ available: false, enabled: false, connected: "", signal: 0, ip: "", networks: [] })
    property var bt: ({ available: false, powered: false, discovering: false, devices: [] })
    property var streaming: ({ installed: false, enabled: false })
    property var frameGen: null
    property bool busy: false
    property string statusNote: ""
    // Inline Wi-Fi password entry
    property string pendingSsid: ""
    property string wifiPassword: ""

    function reset() {
        view = "main"
        pendingSsid = ""
        wifiPassword = ""
        statusNote = ""
        refreshAll()
        Qt.callLater(() => mainList.forceActiveFocus())
    }
    function refreshAll() {
        Backend.call("system.audioStatus", {}, (r, e) => { if (!e && r) root.audio = r })
        Backend.call("system.wifiStatus", {}, (r, e) => { if (!e && r) root.wifi = r })
        Backend.call("system.bluetoothStatus", {}, (r, e) => { if (!e && r) root.bt = r })
        Backend.call("streaming.status", {}, (r, e) => { if (!e && r) root.streaming = r })
        Backend.call("framegen.status", {}, (r, e) => { root.frameGen = !e && r && r.running && r.running.active ? r : null })
        if (root.shell && root.shell.loadPerfOverlay) root.shell.loadPerfOverlay()
    }
    function stepVolume(delta) {
        if (!audio.available) return
        const next = Math.max(0, Math.min(120, (audio.volume || 0) + delta))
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
                Qt.callLater(() => mainList.forceActiveFocus())
            } else {
                closed()
            }
            event.accepted = true
        } else if (view === "main") {
            const item = mainItems[mainList.currentIndex]
            if (item && item.step) {
                if (event.key === Qt.Key_Left) { item.step(-1); event.accepted = true }
                else if (event.key === Qt.Key_Right) { item.step(1); event.accepted = true }
            }
        }
    }

    readonly property var mainItems: [
        { text: "Volume: " + (audio.muted ? "Muted" : audio.volume + "%"),
          subtitle: audio.available ? "Left/Right adjusts · A mutes" : "Audio unavailable",
          step: (d) => root.stepVolume(d * 5),
          action: () => Backend.call("system.setMuted", { muted: !audio.muted }, (r, e) => { if (!e && r) root.audio = r }) },
        (audio.sinks || []).length > 1
            ? { text: "Audio output", subtitle: audio.defaultSink || "Default",
                action: () => root.cycleSink() } : null,
        { text: "Performance overlay: " + (root.shell ? root.shell.perfLevelName() : "Off"),
          subtitle: "Left/Right or A changes detail level live",
          step: (d) => {
              const cur = root.shell ? root.shell.perfLiveLevel : 0
              const nxt = (cur + d + 5) % 5
              Backend.call("perfoverlay.set", { level: nxt, liveOnly: !!(root.shell && root.shell.runningId) }, (r, e) => {
                  if (!e && r && root.shell) root.shell.perfOverlay = r
              })
          },
          action: () => { if (root.shell) root.shell.cyclePerfOverlay() } },
        { text: "Gamepad mode: " + (root.shell ? root.shell.gamepadModeName() : "Gamepad"),
          subtitle: "A cycles controller profiles",
          action: () => { if (root.shell) root.shell.cycleGamepadMode() } },
        root.frameGen
            ? { text: "Frame generation: " + root.frameGen.running.settings.multiplier + "×",
                subtitle: "A cycles multiplier live",
                action: () => {
                    const l = root.frameGen.multipliers, now = root.frameGen.running.settings.multiplier
                    Backend.call("framegen.set", { multiplier: l[(l.indexOf(now) + 1) % l.length] }, (r, e) => {
                        if (e) root.shell.toast(e, "bad"); else root.frameGen = r
                    })
                } } : null,
        { text: "Wi-Fi",
          subtitle: !wifi.available ? "Unavailable" : !wifi.enabled ? "Off"
                    : wifi.connected ? wifi.connected + " (" + wifi.signal + "%)" + (wifi.ip ? " · " + wifi.ip : "") : "Not connected",
          action: () => {
              root.view = "wifi"
              Backend.call("system.wifiStatus", {}, (r, e) => { if (!e && r) root.wifi = r })
              Qt.callLater(() => subList.forceActiveFocus())
          } },
        { text: "Bluetooth",
          subtitle: !bt.available ? "Unavailable" : !bt.powered ? "Off"
                    : (bt.devices || []).filter(d => d.connected).length + " connected · " + (bt.devices || []).filter(d => d.paired).length + " paired",
          action: () => {
              root.view = "bluetooth"
              Backend.call("system.bluetoothStatus", {}, (r, e) => { if (!e && r) root.bt = r })
              Qt.callLater(() => subList.forceActiveFocus())
          } },
        streaming.installed
            ? { text: "Streaming (Moonlight): " + (streaming.enabled ? "On" : "Off"),
                subtitle: "Toggle remote play",
                action: () => Backend.call("streaming.setEnabled", { enabled: !streaming.enabled }, (r, e) => {
                    if (e) root.shell.toast(e, "bad"); else if (r) root.streaming = r
                }) } : null,
    ].filter(x => x)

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

    Rectangle { anchors.fill: parent; color: Theme.scrim }

    Glass {
        id: panel
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 24 }
        width: 780

        Column {
            id: header
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 44; topMargin: 44 }
            spacing: 6
            Text {
                text: root.view === "wifi" ? "Wi-Fi" : root.view === "bluetooth" ? "Bluetooth" : "Quick settings"
                color: Theme.text
                font.family: Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.textTitle
                font.weight: Font.DemiBold
            }
            Text {
                visible: root.statusNote !== "" || root.view === "main"
                text: root.statusNote || "Adjust settings without leaving the game"
                color: root.statusNote ? Theme.accent : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
        }

        MenuList {
            id: mainList
            visible: root.view === "main"
            focus: root.view === "main" && !kb.visible
            anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: qHints.top; margins: 44; topMargin: 24; bottomMargin: 20 }
            rowHeight: 88
            items: root.mainItems
        }

        MenuList {
            id: subList
            visible: root.view !== "main"
            focus: root.view !== "main" && !kb.visible
            anchors { left: parent.left; right: parent.right; top: header.bottom; bottom: qHints.top; margins: 44; topMargin: 24; bottomMargin: 20 }
            rowHeight: 84
            items: root.view === "wifi" ? root.wifiItems : root.btItems
        }

        HintBar {
            id: qHints
            anchors { left: parent.left; bottom: parent.bottom; margins: 44 }
            hints: root.view === "main"
                ? [{ button: "a", text: "Select" }, { button: "b", text: "Back to Guide" }]
                : [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
        }
    }

    // Inline password entry for Wi-Fi networks
    Rectangle {
        visible: kb.visible
        anchors { horizontalCenter: parent.horizontalCenter; bottom: kb.top; bottomMargin: 20 }
        width: kb.width; height: 84
        radius: Theme.pill(height)
        color: Theme.glass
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
