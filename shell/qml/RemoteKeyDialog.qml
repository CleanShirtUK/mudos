import QtQuick
import Mudos

// Requests are held by the daemon, including their expiry. Keep approval
// separate from ordinary navigation, with Reject selected initially.
FocusScope {
    id: dialog
    property var shell
    property bool readyToShow: false
    property var pending: []
    property var request: null
    property bool busy: false
    property bool approving: false
    property Item returnFocus: null
    visible: false
    z: 151

    function open(req) {
        if (!readyToShow || busy || !req) return
        if (!visible) {
            Gamepad.closeKeyboards()       // the question needs the controller
            returnFocus = dialog.Window.activeFocusItem
        }
        request = req
        visible = true
        actions.currentIndex = 0
        actions.forceActiveFocus()
    }
    function close() {
        visible = false
        request = null
        if (readyToShow) {
            if (returnFocus && returnFocus.visible) returnFocus.forceActiveFocus()
            else shell.focusContent()
        }
    }
    function update() {
        if (busy) return
        if (!readyToShow) {
            if (visible) close()
            return
        }
        if (visible && request && !pending.some(r => r.id === request.id)) close()
        if (!visible && pending.length) open(pending[0])
    }
    function review(approve) {
        if (!request || busy) return
        busy = true
        approving = approve
        Backend.call(approve ? "remote.approveKey" : "remote.rejectKey",
                     { requestId: request.id }, (r, e) => {
            if (e) {
                busy = false
                shell.toast(e, "bad")
                Backend.call("remote.status", {}, (status, err) => {
                    if (!err) pending = status.pending || []
                    update()
                })
                return
            }
            pending = r.pending || []
            close()
            busy = false
            update()
        })
    }
    onPendingChanged: update()
    onReadyToShowChanged: update()
    onActiveFocusChanged: {
        if (visible && readyToShow && !activeFocus)
            Qt.callLater(() => { if (visible && readyToShow) actions.forceActiveFocus() })
    }
    Keys.onPressed: event => {
        if (Buttons.is(event, Buttons.b)) review(false)
        event.accepted = true
    }

    Pour { id: pour; shown: dialog.visible; card: pourCard }
    Rectangle { anchors.fill: parent; color: Theme.scrim; opacity: pour.dim }
    Item {
        id: pourCard
        anchors.centerIn: parent
        transform: pour.scale
        opacity: pour.fade
        width: 960
        height: col.implicitHeight + 96
        PanelSurface { anchors.fill: parent; solid: true }
        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 48 }
            spacing: 20
            Text {
                width: parent.width
                text: qsTr("Let this computer in?")
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
            }
            Text {
                width: parent.width
                text: qsTr("It could then control this console over your home network. Approve only if you asked for this, and the fingerprint below matches the one on the computer.")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.WordWrap
            }
            Text {
                width: parent.width
                text: qsTr("Computer: %1").arg(dialog.request ? dialog.request.deviceName : "")
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.Wrap
            }
            Text {
                width: parent.width
                text: qsTr("Key: %1 (%2)").arg(dialog.request ? dialog.request.name : "")
                      .arg(dialog.request ? dialog.request.type : "")
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.Wrap
            }
            Text {
                width: parent.width
                text: qsTr("Fingerprint: %1").arg(dialog.request ? dialog.request.fingerprint : "")
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                wrapMode: Text.Wrap
            }
            MenuList {
                id: actions
                width: parent.width
                items: [
                    { text: qsTr("Reject"), busy: dialog.busy && !dialog.approving ? qsTr("Rejecting…") : "", enabled: !dialog.busy, action: () => dialog.review(false) },
                    { text: qsTr("Approve"), busy: dialog.busy && dialog.approving ? qsTr("Approving…") : "", enabled: !dialog.busy, action: () => dialog.review(true) }
                ]
            }
        }
    }
}
