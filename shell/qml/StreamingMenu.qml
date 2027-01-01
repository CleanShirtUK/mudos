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
    readonly property alias rows: menu.items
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
    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top }
        width: parent.width
        height: Math.min(implicitHeight, parent.height)   // scrolls when given less room
        focus: true
        items: {
            const rows = [{ key: "streaming",
                text: Theme.panes ? "Sunshine" : qsTr("Streaming"), quiet: !!root.status.installed,
                enabled: !!root.status.installed,
                panel: Object.assign({ title: qsTr("Streaming"), note: root.status.installed ? "" : qsTr("Not installed on this console"),
                           about: qsTr("Play this console's games on a phone, tablet, TV or computer at home, with the free Moonlight app.") },
                           Ui.onOff(root.on, on => Busy.run("streaming", on ? qsTr("Turning streaming on…") : qsTr("Turning streaming off…"),
                                                            "streaming.setEnabled", { enabled: on }, r => root.status = r))),
                busy: Busy.text("streaming"),
            }, {
                key: "pair", value: root.on ? "" : root.status.installed ? qsTr("Turn on Sunshine first") : undefined, quiet: true,
                text: qsTr("Pair a device"),
                enabled: root.on,
                panel: { title: qsTr("Pair a device"),
                         about: qsTr("Connects a device that has the Moonlight app, using a PIN."),
                         note: root.on || !root.status.installed ? "" : qsTr("Turn streaming on first"),
                         facts: [{ label: qsTr("Look for"), value: root.status.name || "—" },
                                 { label: qsTr("Address"), value: root.status.address || "—" }] },
                action: () => root.shell.openPairing(),
            }]
            for (const d of root.devices) rows.push({
                text: d.name,
                busy: Busy.text("streaming-device:" + d.id),
                panel: { title: d.name, about: qsTr("Can play from this console whenever streaming is on.") },
                action: () => confirm.ask(qsTr("Remove %1?").arg(d.name), qsTr("It has to pair again before it can connect."), qsTr("Remove"),
                    () => Busy.run("streaming-device:" + d.id, qsTr("Removing %1…").arg(d.name), "streaming.removeDevice", { deviceId: d.id }, r => root.status = r)),
            })
            return rows
        }
    }
    ConfirmDialog { id: confirm; parent: root.dialogParent; anchors.fill: parent; returnFocus: menu }
}
