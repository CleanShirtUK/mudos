import QtQuick
import Mudos

// Pair a phone, tablet, TV or PC for streaming. Moonlight on that device shows
// a four-digit PIN; it is entered here with the d-pad: up and down change a
// digit, left and right move, A pairs. Opens by itself when a device asks to
// pair, or from System › Streaming, where it waits for one to ask.
FocusScope {
    id: root
    property var shell
    property Item returnFocus: null
    property var request: null          // {id, name, address}: the device waiting for its PIN
    property var digits: [0, 0, 0, 0]
    property int cursor: 0
    property bool busy: false
    property string error: ""
    property var status: ({})
    visible: false
    z: 150

    property var waiting: []         // every device asking now
    property int opening: 0          // an answer to an earlier opening is not this one's
    function open(request) {
        const mine = ++opening
        if (!visible) {
            Gamepad.closeKeyboards()   // the PIN needs the controller (P2-29)
            returnFocus = root.Window.activeFocusItem
        }
        root.request = request || null
        waiting = request ? [request] : []
        digits = [0, 0, 0, 0]
        cursor = 0
        error = ""
        busy = false
        visible = true
        if (isTop()) forceActiveFocus()
        Backend.call("streaming.status", {}, (r, e) => {
            if (e || !r || mine !== root.opening) return
            root.status = r
            root.waitingAre(r.pending || [])
        })
    }
    // The device asked about stopped waiting: on to the next one, or back to
    // waiting for one. Not while its PIN is being checked.
    function waitingAre(list) {
        waiting = Array.from(list)
        if (busy || request && waiting.some(p => p.id === request.id)) return
        request = waiting[0] || null
        digits = [0, 0, 0, 0]
        cursor = 0
        error = ""
    }
    function takeFocus() { forceActiveFocus() }
    function isTop() { return !shell || !shell.isTopModal || shell.isTopModal(root) }
    Component.onCompleted: if (shell && shell.registerModal) shell.registerModal(root)
    function close(cancel) {
        if (cancel && request) Backend.call("streaming.cancelPairing", { pairingId: request.id })
        opening++
        visible = false
        request = null
        if (shell && shell.focusTopModal && shell.focusTopModal(root)) return
        if (returnFocus && returnFocus.visible) returnFocus.forceActiveFocus()
        else shell.focusContent()
    }
    function setDigit(i, delta) {
        const d = digits.slice()
        d[i] = (d[i] + delta + 10) % 10
        digits = d
        Sounds.play("pin-digit")
        error = ""
    }
    function pair() {
        busy = true
        const asked = request, mine = opening
        Backend.call("streaming.pair", { pin: digits.join(""), pairingId: asked.id }, (r, e) => {
            // B may have been pressed since, and another device be asking.
            const open = mine === root.opening
            if (open) busy = false
            if (e) {
                if (!open) return
                error = e
                Sounds.play("pin-wrong")
                waitingAre(waiting)
                if (!error) shell.toast(e, "bad")      // that device is not asking any more
                return
            }
            shell.toast(qsTr("%1 is paired. Pick Console in Moonlight to play.").arg(asked.name || qsTr("Your device")), "good", "", "paired")
            if (open) close(false)
        })
    }
    onActiveFocusChanged: if (visible && !activeFocus) Qt.callLater(() => { if (visible && isTop()) forceActiveFocus() })

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (!root.visible) return
            if (method === "streaming.pairingRequested")
                root.waitingAre(root.waiting.filter(p => p.id !== params.id).concat([params]))
            else if (method === "streaming.changed" && params.pending) root.waitingAre(params.pending)
        }
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { close(true); event.accepted = true; return }
        if (!request || busy) return
        if (event.key === Qt.Key_Up) setDigit(cursor, 1)
        else if (event.key === Qt.Key_Down) setDigit(cursor, -1)
        else if (event.key === Qt.Key_Left) cursor = Math.max(0, cursor - 1)
        else if (event.key === Qt.Key_Right) cursor = Math.min(3, cursor + 1)
        else if (Buttons.is(event, Buttons.a)) { if (cursor < 3) cursor++; else pair() }
        else if (Buttons.is(event, Buttons.start)) pair()
        else return
        event.accepted = true
    }

    Pour { id: pour; shown: root.visible; card: pourCard }
    Rectangle { anchors.fill: parent; color: Theme.scrim; opacity: pour.dim }
    Rectangle {
        id: pourCard
        anchors.centerIn: parent
        transform: pour.scale
        opacity: pour.fade
        width: 820
        height: col.implicitHeight + 96
        color: "transparent"
        PanelSurface { anchors.fill: parent; solid: true }
        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 48 }
            spacing: 24
            Text {
                width: parent.width
                text: root.request ? qsTr("Pair %1?").arg(root.request.name || qsTr("this device")) : qsTr("Pair a device")
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
            }
            Text {
                width: parent.width
                wrapMode: Text.WordWrap
                lineHeight: 1.2
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                text: root.request
                    ? qsTr("Enter the PIN that Moonlight shows on that device.")
                    : root.status.address
                    ? qsTr("Open the Moonlight app on your phone, tablet, TV or computer and pick %1. If it is not listed, add %2 there. Moonlight then shows a PIN to enter here.")
                      .arg(root.status.name || qsTr("this console")).arg(root.status.address)
                    : qsTr("Open the Moonlight app on your phone, tablet, TV or computer and pick this console. Moonlight then shows a PIN to enter here.")
            }
            Row {
                visible: !!root.request
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 24
                Repeater {
                    model: 4
                    Item {
                        required property int index
                        readonly property bool current: index === root.cursor
                        width: 120; height: 168
                        Rectangle {
                            anchors.fill: parent
                            radius: Theme.radius
                            color: Theme.surface
                            border.width: current ? 3 : 0
                            border.color: Theme.accent
                        }
                        Text {
                            anchors.centerIn: parent
                            text: root.digits[index]
                            color: current ? Theme.text : Theme.textDim
                            font.family: Theme.font
                            font.pixelSize: 88
                            font.weight: Font.DemiBold
                        }
                        Text {   // up and down change it
                            visible: current
                            anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 6 }
                            text: "▲"; color: Theme.accent; font.pixelSize: 18
                        }
                        Text {
                            visible: current
                            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 6 }
                            text: "▼"; color: Theme.accent; font.pixelSize: 18
                        }
                    }
                }
            }
            BusyDots {
                visible: !root.request || root.busy
                anchors.horizontalCenter: parent.horizontalCenter
            }
            Text {
                width: parent.width
                visible: !!root.error
                text: root.error
                color: Theme.bad
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
            }
            HintBar {
                anchors.right: parent.right
                hints: root.request
                    ? [{ button: "a", text: root.cursor < 3 ? qsTr("Next") : qsTr("Pair") }, { button: "b", text: qsTr("Cancel") }]
                    : [{ button: "b", text: qsTr("Cancel") }]
            }
        }
    }
}
