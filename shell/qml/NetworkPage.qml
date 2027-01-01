import QtQuick
import Mudos

// Full-screen controller + touch Wi-Fi & Network manager under System › Network
// (also reachable directly from Onboarding when offline).
SubPage {
    id: page
    title: qsTr("Network and Wi-Fi")
    category: "network"
    ConsoleControls { id: controls; shell: page.shell; Component.onCompleted: refresh() }
    // The keyboard shows its own.
    hints: kb.visible ? []
        : [{ button: "a", text: qsTr("Select") }].concat(net.wifiEnabled ? [{ button: "x", text: qsTr("Search again") }] : [])
          .concat([{ button: "b", text: qsTr("Back") }])
    function strength(signal) {
        return signal >= 70 ? qsTr("Strong signal") : signal >= 40 ? qsTr("Fair signal") : qsTr("Weak signal")
    }

    property var net: ({ available: false, online: false, wifiEnabled: false, hasWifi: false, connection: "", kind: "", address: "", signal: 0 })
    property var networks: []
    property string scanError: ""
    property string pendingSsid: ""
    property string password: ""

    Component.onCompleted: refresh(true)

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh(true)
    // (Array.isArray() is false for a reply's list: it comes from C++.)
    function refresh(rescan) {
        Backend.call("network.status", {}, (r, err) => {
            if (!page) return        // left before the answer
            if (page && page.answered && page.answered(err || (r ? "" : qsTr("no answer")))) page.net = r
        })
        const show = (r) => { if (r) page.networks = r }
        if (rescan) {
            scanError = ""
            Busy.run("wifi-scan", qsTr("Searching…"), "network.scan", { rescan: true }, show,
                     { failed: err => page.scanError = qsTr("Could not search for networks: %1").arg(err) })
        } else Backend.call("network.scan", { rescan: false }, (r, err) => {
            if (err) page.scanError = qsTr("Could not search for networks: %1").arg(err)
            else { page.scanError = ""; show(r) }
        })
    }
    // Changed elsewhere (Quick Settings, a cable): the page follows.
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method !== "network.changed" || !params || Busy.on("wifi") || Busy.on("wifi-join")) return
            const was = page.net.connection
            page.net = params
            if (was !== params.connection) page.refresh(false)
        }
    }
    function readNet(then) { Backend.call("network.status", {}, (r, err) => { if (!err && r) page.net = r; then(!err && r) }) }
    function toggleWifi() {
        const on = !net.wifiEnabled
        Busy.run("wifi", on ? qsTr("Turning Wi-Fi on…") : qsTr("Turning Wi-Fi off…"), "network.setWifiEnabled", { enabled: on }, r => {
            if (r) page.net = r
            if (r && r.wifiEnabled) page.refresh(true)
            else page.networks = []
        }, { recheck: finish => page.readNet(r => finish(!!r && r.wifiEnabled === on)) })
    }
    // Joining takes NetworkManager up to a minute (a saved password first,
    // then the network afresh).
    function connectTo(ssid, pwd) {
        Busy.run("wifi-join", qsTr("Connecting to %1…").arg(ssid), "network.connect", { ssid: ssid, password: pwd || "" }, r => {
            if (r) page.net = r
            page.shell.toast(qsTr("Connected to %1").arg(ssid), "good")
            page.refresh(false)
        }, { about: ssid, limit: 70000, recheck: finish => page.readNet(r => finish(!!r && r.connection === ssid)) })
    }

    onBack: () => {
        if (kb.visible) {
            kb.visible = false
            page.pendingSsid = ""
            page.password = ""
            menu.forceActiveFocus()
            return true
        }
        return false
    }

    Keys.onPressed: (event) => {
        if (kb.visible || event.accepted) return
        if (Buttons.is(event, Buttons.x) && page.net.wifiEnabled) {
            refresh(true)
            event.accepted = true
        }
    }

    // What a network is to this console, when it is not obvious from its row.
    function standing(n) { return n.active ? qsTr("Connected") : n.saved ? qsTr("Saved") : n.secured ? qsTr("Needs a password") : qsTr("No password") }
    aside: kb.visible ? null : menu.selected && menu.selected.panel ? menu.selected.panel : ({
        title: !page.net.available ? qsTr("Unavailable") : page.net.online ? qsTr("Connected") : qsTr("Not connected"),
        about: page.scanError || (!page.net.available ? "" : !page.net.online ? qsTr("Join a Wi-Fi network, or plug in a network cable.") : ""),
        facts: page.net.online ? [
            { label: qsTr("Network"), value: page.net.connection || "—" },
            { label: qsTr("Address"), value: page.net.address || "—" },
        ] : [],
    })

    function join(n) {
        if (n.active) return
        if (n.saved || !n.secured) { page.connectTo(n.ssid, ""); return }
        page.pendingSsid = n.ssid
        page.password = ""
        kb.visible = true
        kb.forceActiveFocus()
    }
    readonly property var flatRows: {
        const net = page.net, rows = []
        if (!net.available) rows.push({ key: "wifi", text: qsTr("Mudos can't read the network settings"), about: qsTr("Press A to try again"), action: () => page.refresh(false) })
        else if (net.hasWifi) rows.push({ key: "wifi", text: qsTr("Wi-Fi"), hint: qsTr("Open"), rows: page.wifiRows,
            value: !net.wifiEnabled ? qsTr("Off") : (page.networks.find(n => n.active) || {}).ssid || (net.kind === "wifi" && net.connection) || qsTr("Not connected") })
        if (net.available && net.online && (!net.hasWifi || net.kind === "ethernet")) rows.push({ key: "cable", text: qsTr("Connected by cable"), value: net.address || "" })
        else if (net.available && !net.hasWifi) rows.push({ key: "cable", text: qsTr("Network cable"), value: qsTr("Not connected"), about: qsTr("This console has no Wi-Fi. Plug in a network cable.") })
        rows.push(controls.bluetoothRow)
        return rows
    }
    // Wi-Fi's own: its switch, the network in use, then the others. One line each.
    readonly property var wifiRows: {
        const net = page.net
        const rows = [{ key: "wifi-power", text: qsTr("Wi-Fi"), busy: Busy.text("wifi"), enabled: !Busy.on("wifi-join"),
                        panel: Ui.onOff(net.wifiEnabled, () => page.toggleWifi()) }]
        if (!net.wifiEnabled) return rows
        if (page.scanError) rows.push({ key: "trouble", text: page.scanError, enabled: false, value: "" })
        for (const n of page.networks.slice().sort((a, b) => (b.active ? 1 : 0) - (a.active ? 1 : 0))) rows.push({
            key: n.ssid, text: n.ssid, value: n.active ? qsTr("Connected") : page.strength(n.signal), hint: n.active ? null : qsTr("Connect"),
            busy: Busy.about("wifi-join") === n.ssid ? Busy.text("wifi-join") : "", enabled: !Busy.on("wifi-join") && !Busy.on("wifi"),
            action: () => page.join(n) })
        rows.push({ key: "scan", text: page.networks.length ? qsTr("Search again") : qsTr("No networks found. Search again"),
                    busy: Busy.text("wifi-scan"), enabled: !Busy.on("wifi"), action: () => page.refresh(true) })
        return rows
    }

    MenuList {
        id: menu
        visible: Theme.panes || !kb.visible
        width: page.listWidth
        height: parent.height
        focus: !kb.visible
        items: {
            if (Theme.panes) return page.flatRows
            const rows = []
            if (!page.net.available) {
                rows.push({ text: qsTr("Mudos can't read the network settings"), subtitle: qsTr("Press A to try again"),
                            action: () => page.refresh(false) })
            } else if (page.net.hasWifi) {
                rows.push({
                    text: qsTr("Wi-Fi"),
                    busy: Busy.text("wifi"),
                    enabled: !Busy.on("wifi-join"),
                    panel: Object.assign({ title: qsTr("Wi-Fi"), about: qsTr("Connects the console to your network without a cable."), note: page.scanError },
                                         Ui.onOff(page.net.wifiEnabled, () => page.toggleWifi())),
                })
                if (page.net.wifiEnabled) {
                    rows.push({
                        text: page.networks.length || page.scanError ? qsTr("Search again") : qsTr("No networks found. Search again"),
                        busy: Busy.text("wifi-scan"),
                        enabled: !Busy.on("wifi"),
                        action: () => page.refresh(true),
                    })
                    for (const n of page.networks) {
                        rows.push({
                            key: n.ssid,
                            text: n.ssid,
                            detail: page.strength(n.signal),
                            inUse: !!n.active,
                            panel: { title: n.ssid, facts: [{ label: qsTr("Status"), value: page.standing(n) }]
                                .concat(n.active ? [{ label: qsTr("Address"), value: page.net.address || "—" }] : []) },
                            busy: Busy.about("wifi-join") === n.ssid ? Busy.text("wifi-join") : "",
                            enabled: !Busy.on("wifi-join") && !Busy.on("wifi"),
                            action: () => page.join(n),
                        })
                    }
                }
            } else {
                rows.push({
                    text: page.net.online ? qsTr("Connected by cable") : qsTr("This console has no Wi-Fi. Plug in a network cable."),
                    subtitle: "",
                    enabled: false,
                })
            }
            return rows
        }
    }

    Whole {
        dims: Theme.panes && kb.visible
        // Masked Wi-Fi password preview above OnScreenKeyboard
        Rectangle {
            visible: kb.visible
            z: 20
            anchors { horizontalCenter: parent.horizontalCenter; bottom: kb.top; bottomMargin: 20 }
            width: kb.width
            height: 84
            radius: Theme.pill(height)
            color: Theme.surface
            border.color: Theme.hard ? Theme.text : Theme.accent
            border.width: 2
            Text {
                anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
                verticalAlignment: Text.AlignVCenter
                text: qsTr("Password for %1: %2").arg(page.pendingSsid)
                      // The last character shows, to catch a slip.
                      .arg("•".repeat(Math.max(0, page.password.length - 1)) + page.password.slice(-1)) + "▏"
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                elide: Text.ElideLeft
            }
        }
        OnScreenKeyboard {
            id: kb
            visible: false
            z: 20
            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 24 }
            onTyped: (t) => page.password += t
            onBackspace: page.password = page.password.slice(0, -1)
            onEnter: {
                const ssid = page.pendingSsid
                const pw = page.password
                kb.visible = false
                page.pendingSsid = ""
                page.password = ""
                menu.forceActiveFocus()
                page.connectTo(ssid, pw)
            }
            onClosed: {
                kb.visible = false
                page.pendingSsid = ""
                page.password = ""
                menu.forceActiveFocus()
            }
        }
    }
}
