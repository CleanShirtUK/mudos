import QtQuick
import Mudos

// The console's own controls, as they stand and how to change them: sound,
// Wi-Fi, Bluetooth, streaming, brightness and the power limit. Behind Quick
// settings and the pages of Settings that have one of them (never drawn).
Item {
    id: root
    visible: false
    property var shell
    property var audio: ({ available: false, volume: 100, muted: false, sinks: [], defaultSink: "" })
    // `available` unknown until the first answer: "Checking…", not "Unavailable".
    property var wifi: ({ enabled: false, connected: "", signal: 0, ip: "", networks: [] })
    property var bt: ({ powered: false, discovering: false, devices: [] })
    property var streaming: ({ installed: false, enabled: false })
    property var handheld: ({ supported: false, battery: { present: false }, brightness: { available: false, percent: 100 }, tdp: { available: false, watts: 15, minW: 3, maxW: 15 }, display: { refreshHz: 60, optionsHz: [40, 45, 50, 60] } })
    property alias volumeNudge: volumeNudge
    property alias brightnessNudge: brightnessNudge
    property alias tdpNudge: tdpNudge
    function refresh() {
        refreshLevels()
        readWifi()
        readBluetooth()
        Backend.call("streaming.status", {}, (r, e) => { if (!e && r) root.streaming = r })
    }
    function took(r) { root.handheld = r; Ui.handheldStatus = r }
    function sliderFailed(e) { root.shell.toast(e, "bad"); root.refreshLevels() }
    function refreshLevels() {
        Backend.call("system.audioStatus", {}, (r, e) => { if (!e && r) root.audio = r })
        Backend.call("handheld.status", {}, (r, e) => { if (root && root.took && !e && r) root.took(r) })
    }
    Nudge {
        id: volumeNudge
        method: "system.setVolume"; param: "volume"
        actual: root.audio.volume || 0
        onAnswered: (r) => root.audio = r
        onFailed: (e) => root.sliderFailed(e)
    }
    Nudge {
        id: brightnessNudge
        method: "handheld.setBrightness"; param: "percent"
        actual: (root.handheld.brightness && root.handheld.brightness.percent) || 100
        onAnswered: (r) => root.took(r)
        onFailed: (e) => root.sliderFailed(e)
    }
    Nudge {
        id: tdpNudge
        method: "handheld.setTdp"; param: "watts"
        actual: (root.handheld.tdp && root.handheld.tdp.watts) || 15
        onAnswered: (r) => root.took(r)
        onFailed: (e) => root.sliderFailed(e)
    }
    function stepBrightness(delta) {
        if (!handheld.brightness || !handheld.brightness.available) return
        brightnessNudge.set(Math.max(5, Math.min(100, brightnessNudge.value + delta)))
    }
    function stepTdp(delta) {
        const t = handheld.tdp || {}
        tdpNudge.set(Math.max(t.minW || 3, Math.min(t.maxW || 15, tdpNudge.value + delta)))
    }
    function stepVolume(delta) {
        if (!audio.available) return
        volumeNudge.set(Math.max(0, Math.min(100, volumeNudge.value + delta)))
    }
    // The radios. "wifi" and "bluetooth" are the same names on the Network
    // page, so both say what is happening whichever was pressed.
    function readWifi(then) { Backend.call("system.wifiStatus", {}, (r, e) => { if (!e && r) root.wifi = r; if (then) then(!e && r) }) }
    function readBluetooth(then) { Backend.call("system.bluetoothStatus", {}, (r, e) => { if (!e && r) root.bt = r; if (then) then(!e && r) }) }
    function toggleWifi() {
        if (Busy.on("wifi-join")) return
        const on = !wifi.enabled
        Busy.run("wifi", on ? qsTr("Turning Wi-Fi on…") : qsTr("Turning Wi-Fi off…"), "system.wifiSetEnabled", { enabled: on },
                 r => { if (r) root.wifi = r }, { recheck: finish => root.readWifi(r => finish(!!r && r.enabled === on)) })
    }
    function toggleBluetooth() {
        if (Busy.on("bluetooth-device")) return
        const on = !bt.powered
        Busy.run("bluetooth", on ? qsTr("Turning Bluetooth on…") : qsTr("Turning Bluetooth off…"), "system.bluetoothSetPowered", { powered: on },
                 r => { if (r) root.bt = r }, { recheck: finish => root.readBluetooth(r => finish(!!r && r.powered === on)) })
    }
    function toggleStreaming() {
        const on = !streaming.enabled
        Busy.run("streaming", on ? qsTr("Turning streaming on…") : qsTr("Turning streaming off…"), "streaming.setEnabled", { enabled: on },
                 r => { if (r) root.streaming = r })
    }
    // Joining takes NetworkManager up to a minute (a saved password first,
    // then the network afresh).
    function connectWifi(ssid, password) {
        Busy.run("wifi-join", qsTr("Connecting to %1…").arg(ssid), "system.wifiConnect", { ssid: ssid, password: password || "" }, r => {
            if (r) root.wifi = r
            root.shell.toast(qsTr("Connected to %1").arg(ssid), "good")
        }, { about: ssid, limit: 70000, recheck: finish => root.readWifi(r => finish(!!r && r.connected === ssid)) })
    }
    function toggleMute() {
        Busy.run("mute", audio.muted ? qsTr("Unmuting…") : qsTr("Muting…"), "system.setMuted", { muted: !audio.muted }, r => { if (r) root.audio = r })
    }
    function setSink(id) {
        const to = (audio.sinks || []).find(s => s.id === id)
        if (to) Busy.run("sound-output", qsTr("Switching to %1…").arg(to.name), "system.setAudioSink", { sinkId: id }, r => { if (r) root.audio = r })
    }

    // ---- as rows of a hard-edged menu (MenuList.tree) ----
    readonly property bool dims: !!(handheld.supported && handheld.brightness && handheld.brightness.available)
    // A level is set where it stands: A, Left and Right, then the button it
    // names. (Blades: with Left and Right as it is.)
    readonly property var volumeRow: Theme.bladed ? root.nudgedVolume : Object.assign({}, root.nudgedVolume, {
        edits: "a", quiet: true, action: undefined, alternate: () => root.toggleMute(),
        adjust: d => { if (root.audio.muted) root.toggleMute(); root.stepVolume(d * 5) } })
    readonly property var brightnessRow: Theme.bladed ? root.nudgedBrightness : Object.assign({}, root.nudgedBrightness, { edits: "b", quiet: true, action: undefined })
    // X on the volume, for a page's hints; none where A does it.
    readonly property var muteHint: Theme.bladed || !audio.available ? [] : [{ button: "x", text: audio.muted ? qsTr("Unmute") : qsTr("Mute") }]
    readonly property var nudgedVolume: ({
        key: "volume", text: qsTr("Volume"), enabled: audio.available, busy: Busy.text("mute"),
        value: !audio.available ? undefined : audio.muted ? qsTr("Muted") : qsTr("%1%").arg(Format.number(volumeNudge.value)),
        about: qsTr("Press left or right to change it."), hint: audio.muted ? qsTr("Unmute") : qsTr("Mute"),
        adjust: d => root.stepVolume(d * 5), action: () => root.toggleMute() })
    readonly property var sinkRow: ({
        key: "sink", text: qsTr("Sound output"), enabled: (audio.sinks || []).length > 0, busy: Busy.text("sound-output"),
        panel: { options: Array.prototype.slice.call(audio.sinks || []).map(s => ({ text: s.name, value: s.id })),
                 current: ((audio.sinks || []).find(s => s.active) || {}).id, pick: id => root.setSink(id) } })
    readonly property var nudgedBrightness: ({
        key: "brightness", text: qsTr("Brightness"), value: qsTr("%1%").arg(Format.number(brightnessNudge.value)),
        about: qsTr("Press left or right to change it."), hint: qsTr("Brighter"),
        adjust: d => root.stepBrightness(d * 10), action: () => root.stepBrightness(brightnessNudge.value >= 95 ? -75 : 15) })
    readonly property var powerLimitRow: ({
        key: "tdp", text: qsTr("Power limit"), value: qsTr("%1 W").arg(Format.number(tdpNudge.value)), enabled: !!(handheld.tdp && handheld.tdp.available),
        about: qsTr("Lower saves battery. Higher can run faster."), quiet: true, hint: qsTr("More power"),
        adjust: d => root.stepTdp(d), action: () => root.stepTdp(1) })
    function deviceRow(d) {
        const name = d.name || d.address, on = !d.connected     // pairing first takes up to 55 s
        return { key: "bt:" + d.address, text: name,
                 value: d.connected ? qsTr("Connected") : d.paired ? qsTr("Not connected") : qsTr("New device"),
                 busy: Busy.about("bluetooth-device") === d.address ? Busy.text("bluetooth-device") : "",
                 enabled: !Busy.on("bluetooth-device") && !Busy.on("bluetooth"), hint: d.connected ? qsTr("Disconnect") : qsTr("Connect"),
                 action: () => Busy.run("bluetooth-device", (on ? qsTr("Connecting to %1…") : qsTr("Disconnecting %1…")).arg(name),
                     on ? "system.bluetoothConnect" : "system.bluetoothDisconnect", { address: d.address }, r => {
                         if (r) root.bt = r
                         root.shell.toast((on ? qsTr("Connected to %1") : qsTr("Disconnected %1")).arg(name), "good")
                     }, { about: d.address, limit: 70000,
                          recheck: finish => root.readBluetooth(r => finish(!!r && (r.devices || []).some(x => x.address === d.address && !!x.connected === on))) }) }
    }
    readonly property var bluetoothRow: ({
        key: "bluetooth", text: qsTr("Bluetooth"), pending: bt.available === undefined, enabled: bt.available !== false,
        busy: Busy.text("bluetooth"), hint: qsTr("Open"),
        value: bt.available === false ? undefined : !bt.powered ? qsTr("Off")
             : qsTr("%1 connected").arg(Format.number(Array.prototype.slice.call(bt.devices || []).filter(d => d.connected).length)),
        rows: [Object.assign({ key: "bt-power", text: qsTr("Bluetooth"), busy: Busy.text("bluetooth"), enabled: !Busy.on("bluetooth-device") },
                             { panel: Ui.onOff(bt.powered, () => root.toggleBluetooth()) })]
              .concat(bt.powered ? [{ key: "bt-scan", text: qsTr("Search for devices"), busy: Busy.text("bluetooth-scan"), enabled: !Busy.on("bluetooth"),
                          action: () => Busy.run("bluetooth-scan", qsTr("Searching…"), "system.bluetoothScan", { seconds: 6 }, r => { if (r) root.bt = r }) }]
                          .concat(Array.prototype.slice.call(bt.devices || []).map(d => root.deviceRow(d))) : []) })
}
