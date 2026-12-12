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
    property bool busy: false
    property string statusNote: ""
    property string pendingSsid: ""
    property string password: ""

    Component.onCompleted: refresh(true)

    function refresh(rescan) {
        Backend.call("network.status", {}, (r, err) => {
            if (!err && r) page.net = r
        })
        if (rescan) {
            busy = true
            statusNote = "Scanning for Wi-Fi networks…"
            Backend.call("network.scan", { rescan: true }, (r, err) => {
                page.busy = false
                page.statusNote = ""
                if (!err && Array.isArray(r)) page.networks = r
            })
        } else {
            Backend.call("network.scan", { rescan: false }, (r, err) => {
                if (!err && Array.isArray(r)) page.networks = r
            })
        }
    }

    function connectTo(ssid, pwd) {
        busy = true
        statusNote = "Connecting to " + ssid + "…"
        Backend.call("network.connect", { ssid: ssid, password: pwd || "" }, (r, err) => {
            page.busy = false
            page.statusNote = ""
            if (err) {
                page.shell.toast(err, "bad")
            } else {
                if (r) page.net = r
                page.shell.toast("Connected to " + ssid, "good")
                page.refresh(false)
            }
        })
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
        if (Buttons.is(event, Buttons.x) && !busy) {
            refresh(true)
            event.accepted = true
        }
    }

    aside: ({
        title: page.net.online ? (page.net.connection || "Connected") : "Offline",
        about: page.statusNote
            || (page.net.online
                ? "Your console is online. Games, artwork, cloud saves, and remote streaming are ready."
                : "Select a Wi-Fi network on the left to get online, or plug in an Ethernet cable."),
        facts: [
            { label: "Status", value: page.net.online ? "Online" : "Not connected", tone: page.net.online ? "good" : "warn" },
            { label: "Connection", value: page.net.connection || "—" },
            { label: "IP address", value: page.net.address || "—" },
            { label: "Wi-Fi radio", value: page.net.wifiEnabled ? "On" : "Off" },
        ],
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
                    detail: page.net.wifiEnabled ? "On" : "Off",
                    action: () => Backend.call("network.setWifiEnabled", { enabled: !page.net.wifiEnabled }, (r, err) => {
                        if (err) page.shell.toast(err, "bad")
                        else {
                            if (r) page.net = r
                            if (r && r.wifiEnabled) page.refresh(true)
                            else page.networks = []
                        }
                    }),
                })
                if (page.net.wifiEnabled) {
                    rows.push({
                        text: page.busy ? "Scanning…" : "Scan for Wi-Fi networks",
                        enabled: !page.busy,
                        action: () => page.refresh(true),
                    })
                    for (const n of page.networks) {
                        rows.push({
                            text: n.ssid,
                            subtitle: (n.active ? "Connected" : n.saved ? "Saved" : n.secured ? n.security : "Open")
                                      + " · " + n.signal + "%",
                            detail: n.active ? "Connected" : n.saved ? "Connect" : n.secured ? "Password" : "Connect",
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
                    subtitle: page.net.address || "Plug in an Ethernet cable",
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
