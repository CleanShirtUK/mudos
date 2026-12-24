import QtQuick
import Mudos

// Streaming on or off, pairing, and the paired devices, with the selected
// row's state for a DetailPanel beside it. Used by System › Streaming and by
// first-run setup.
FocusScope {
    id: root
    property var shell
    property Item dialogParent: parent
    property var status: ({})
    readonly property var currentPanel: (menu.items[menu.currentIndex] || {}).panel || null
    readonly property real listHeight: menu.contentHeight
    implicitHeight: menu.implicitHeight

    // P8: the page around this menu waits for the first answer (StreamingPage).
    property bool loaded: false
    property string loadError: ""
    function refresh() {
        Backend.call("streaming.status", {}, (r, e) => {
            if (e) { if (!root.loaded) root.loadError = String(e); return }
            root.status = r; root.loaded = true; root.loadError = ""
        })
    }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "streaming.changed") root.refresh()
        }
    }

    readonly property bool on: !!status.enabled
    readonly property var devices: status.devices || []
    readonly property var basePanel: ({
        title: "Streaming",
        about: "Play the console on another screen: a phone, tablet, TV or computer on your home network, "
             + "with the free Moonlight app. It shows whatever the console shows, and your controller "
             + "there plays as one here.",
        facts: [
            { label: "Status", value: !status.installed ? "Not installed" : on ? (status.running ? "On" : "Starting…") : "Off",
              tone: on && status.running ? "good" : "" },
            { label: "Console name", value: status.name || "" },
            { label: "Address", value: status.address || "Not connected", tone: status.address ? "" : "warn" },
            { label: "Paired devices", value: String(devices.length) },
        ],
        note: "Only devices you pair here can connect." })

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top }
        width: parent.width
        height: Math.min(implicitHeight, parent.height)   // scrolls when given less room
        rowHeight: 96
        focus: true
        items: {
            const rows = [{
                text: "Streaming",
                subtitle: root.on ? "Moonlight can find this console" : "Off: nothing can connect",
                detail: root.on ? "On" : "Off",
                enabled: !!root.status.installed,
                panel: root.basePanel,
                busy: Busy.text("streaming"),
                action: () => Busy.run("streaming", root.on ? qsTr("Turning streaming off…") : qsTr("Turning streaming on…"),
                                       "streaming.setEnabled", { enabled: !root.on }, r => root.status = r),
            }, {
                text: "Pair a device",
                subtitle: "Moonlight shows a PIN; enter it here",
                enabled: root.on,
                panel: { title: "Pair a device",
                         about: "Install Moonlight on the other device, open it and pick this console. "
                              + "It shows a four-digit PIN to enter here. Each device pairs once.",
                         facts: [{ label: "Look for", value: (root.status.name || "") + (root.status.address ? " · " + root.status.address : "") }],
                         note: "When a device asks to pair, the console asks for its PIN by itself." },
                action: () => root.shell.openPairing(),
            }]
            for (const d of root.devices) rows.push({
                text: d.name,
                subtitle: "Paired",
                detail: "Remove", busy: Busy.text("streaming-device:" + d.id),
                panel: { title: d.name, about: "Paired: it can stream from this console whenever streaming is on.",
                         note: "Removing it means it has to pair again." },
                action: () => confirm.ask("Remove " + d.name + "?", "It will have to pair again to stream.", "Remove",
                    () => Busy.run("streaming-device:" + d.id, qsTr("Removing %1…").arg(d.name), "streaming.removeDevice", { deviceId: d.id }, r => root.status = r)),
            })
            return rows
        }
    }
    ConfirmDialog { id: confirm; parent: root.dialogParent; anchors.fill: parent; returnFocus: menu }
}
