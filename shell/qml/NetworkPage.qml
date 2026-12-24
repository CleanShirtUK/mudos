import QtQuick
import Mudos

// Full-screen controller + touch Wi-Fi & Network manager under System › Network
// (also reachable directly from Onboarding when offline).
SubPage {
    id: page
    title: "Network & Wi-Fi"
    hints: kb.visible
        ? [{ button: "a", text: "Type" }, { button: "b", text: "Cancel" }]
        : [{ button: "a", text: "Select" }, { button: "x", text: "Rescan" }, { button: "b", text: "Back" }]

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
            if (page.answered(err || (r ? "" : qsTr("no answer")))) page.net = r
        })
        const show = (r) => { if (r) page.networks = r }
        if (rescan) {
            scanError = ""
            Busy.run("wifi-scan", qsTr("Scanning…"), "network.scan", { rescan: true }, show,
                     { failed: err => page.scanError = qsTr("Could not scan for networks: %1").arg(err) })
        } else Backend.call("network.scan", { rescan: false }, (r, err) => { if (!err) show(r) })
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

    aside: ({
        title: qsTr("Connection details"),
        about: page.scanError || (!page.net.online ? qsTr("Connect to a Wi-Fi network or plug in Ethernet.") : ""),
        facts: page.net.online ? [
            { label: qsTr("Network"), value: page.net.connection || "—" },
            { label: qsTr("IP address"), value: page.net.address || "—" },
        ] : [],
    })

    MenuList {
        id: menu
        width: page.listWidth
        height: parent.height
        focus: !kb.visible
        rowHeight: 88
        items: {
            const rows = []
            if (page.net.hasWifi) {
                rows.push({
                    text: page.net.wifiEnabled ? "Turn Wi-Fi off" : "Turn Wi-Fi on",
                    busy: Busy.text("wifi"),
                    enabled: !Busy.on("wifi-join"),
                    action: () => page.toggleWifi(),
                })
                if (page.net.wifiEnabled) {
                    rows.push({
                        text: "Scan for Wi-Fi networks",
                        busy: Busy.text("wifi-scan"),
                        enabled: !Busy.on("wifi"),
                        action: () => page.refresh(true),
                    })
                    for (const n of page.networks) {
                        rows.push({
                            text: n.ssid,
                            subtitle: [n.active ? "" : n.saved ? qsTr("Saved") : n.secured ? n.security : qsTr("Open"),
                                       qsTr("%1%").arg(Format.number(n.signal))].filter(x => x).join(" · "),
                            detail: n.active ? "Connected" : n.saved ? "Connect" : n.secured ? "Password" : "Connect",
                            busy: Busy.about("wifi-join") === n.ssid ? Busy.text("wifi-join") : "",
                            enabled: !Busy.on("wifi-join") && !Busy.on("wifi"),
                            action: () => {
                                if (n.active) return
                                if (n.saved || !n.secured) {
                                    page.connectTo(n.ssid, "")
                                } else {
                                    page.pendingSsid = n.ssid
                                    page.password = ""
                                    kb.visible = true
                                    kb.forceActiveFocus()
                                }
                            },
                        })
                    }
                }
            } else {
                rows.push({
                    text: page.net.online ? "Ethernet connected" : "No Wi-Fi adapter detected",
                    subtitle: "",
                    enabled: false,
                })
            }
            return rows
        }
    }

    // Masked Wi-Fi password preview above OnScreenKeyboard
    Rectangle {
        visible: kb.visible
        z: 20
        anchors { horizontalCenter: parent.horizontalCenter; bottom: kb.top; bottomMargin: 20 }
        width: kb.width
        height: 84
        radius: Theme.pill(height)
        color: Theme.glass
        border.color: Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: "Password for " + page.pendingSsid + ": " + "•".repeat(page.password.length) + "▏"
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
