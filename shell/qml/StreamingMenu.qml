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
        title: qsTr("Play on another screen"),
        about: qsTr("Play this console's games on a phone, tablet, TV or computer at home, with the free Moonlight app. Only devices you pair can connect."),
        facts: !on ? [] : [
            { label: qsTr("Console name"), value: status.name || "—" },
            { label: qsTr("Address"), value: status.address || qsTr("Not connected"), tone: status.address ? "" : "warn" },
        ] })

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top }
        width: parent.width
        height: Math.min(implicitHeight, parent.height)   // scrolls when given less room
        rowHeight: 96
        focus: true
        items: {
            const rows = [{
                text: qsTr("Streaming"),
                subtitle: !root.status.installed ? qsTr("Not installed on this console") : "",
                detail: !root.status.installed ? "" : !root.on ? qsTr("Off") : root.status.running ? qsTr("On") : qsTr("Starting…"),
                enabled: !!root.status.installed,
                panel: root.basePanel,
                busy: Busy.text("streaming"),
                action: () => Busy.run("streaming", root.on ? qsTr("Turning streaming off…") : qsTr("Turning streaming on…"),
                                       "streaming.setEnabled", { enabled: !root.on }, r => root.status = r),
            }, {
                text: qsTr("Pair a device"),
                subtitle: root.on || !root.status.installed ? "" : qsTr("Turn streaming on first"),
                enabled: root.on,
                panel: { title: qsTr("Pair a device"),
                         about: qsTr("Install Moonlight on the other device, open it and pick this console. It shows a four-digit PIN to enter here. Each device pairs once."),
                         facts: [{ label: qsTr("Look for"), value: root.status.name || "—" },
                                 { label: qsTr("Address"), value: root.status.address || "—" }] },
                action: () => root.shell.openPairing(),
            }]
            for (const d of root.devices) rows.push({
                text: d.name,
                detail: qsTr("Remove"), busy: Busy.text("streaming-device:" + d.id),
                panel: { title: d.name, about: qsTr("Can play from this console whenever streaming is on.") },
                action: () => confirm.ask(qsTr("Remove %1?").arg(d.name), qsTr("It has to pair again before it can connect."), qsTr("Remove"),
                    () => Busy.run("streaming-device:" + d.id, qsTr("Removing %1…").arg(d.name), "streaming.removeDevice", { deviceId: d.id }, r => root.status = r)),
            })
            return rows
        }
    }
    ConfirmDialog { id: confirm; parent: root.dialogParent; anchors.fill: parent; returnFocus: menu }
}
