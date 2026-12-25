import QtQuick
import Mudos

// Full-screen controller + touch Wi-Fi & Network manager under System › Network
// (also reachable directly from Onboarding when offline).
SubPage {
    id: page
    title: qsTr("Network & Wi-Fi")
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
            if (page.answered(err || (r ? "" : qsTr("no answer")))) page.net = r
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

    aside: kb.visible ? null : ({
        title: !page.net.available ? qsTr("Unavailable") : page.net.online ? qsTr("Connected") : qsTr("Not connected"),
        about: page.scanError || (!page.net.available ? "" : !page.net.online ? qsTr("Join a Wi-Fi network, or plug in a network cable.") : ""),
        facts: page.net.online ? [
            { label: qsTr("Network"), value: page.net.connection || "—" },
            { label: qsTr("Address"), value: page.net.address || "—" },
        ] : [],
    })

    MenuList {
        id: menu
        visible: !kb.visible
        width: page.listWidth
        height: parent.height
        focus: !kb.visible
        rowHeight: 88
        items: {
            const rows = []
            if (!page.net.available) {
                rows.push({ text: qsTr("Mudos can't read the network settings"), subtitle: qsTr("Press A to try again"),
                            action: () => page.refresh(false) })
            } else if (page.net.hasWifi) {
                rows.push({
                    text: qsTr("Wi-Fi"), detail: page.net.wifiEnabled ? qsTr("On") : qsTr("Off"),
                    busy: Busy.text("wifi"),
                    enabled: !Busy.on("wifi-join"),
                    action: () => page.toggleWifi(),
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
                            subtitle: page.strength(n.signal),
                            detail: n.active ? qsTr("Connected") : n.saved ? qsTr("Saved") : n.secured ? qsTr("Needs a password") : qsTr("No password"),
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
                    text: page.net.online ? qsTr("Connected by cable") : qsTr("This console has no Wi-Fi. Plug in a network cable."),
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
        color: Theme.surface
        border.color: Theme.accent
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
