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
    readonly property bool isAdminPassword: !!(dialog.request && dialog.request.kind === "adminPassword")
    readonly property bool isAdminKey: !!(dialog.request && dialog.request.account === "admin" && !isAdminPassword)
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
        const method = approve ? (isAdminPassword ? "remote.approveAdminPassword" : "remote.approveKey")
                               : "remote.rejectKey"
        Backend.call(method, { requestId: request.id }, (r, e) => {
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

    Pour { id: pour; shown: dialog.visible }
    Rectangle { anchors.fill: parent; color: Theme.scrim; opacity: pour.fade }
    Item {
        id: pourCard
        anchors.centerIn: parent
        opacity: pour.fade
        width: 960
        height: 40 + col.implicitHeight + 24 + keys.height + 40
        PanelSurface { anchors.fill: parent; solid: true }
        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 40 }
            spacing: 16
            Text {
                width: parent.width
                text: dialog.isAdminPassword ? qsTr("Set admin password?")
                    : dialog.isAdminKey ? qsTr("Grant administrator SSH access?")
                    : qsTr("Let this computer in?")
                color: Theme.text
                font.family: Theme.headingFont
                font.pixelSize: Theme.textLarge
                font.weight: Theme.headingWeight
                wrapMode: Text.WordWrap
            }
            Text {
                width: parent.width
                text: dialog.isAdminPassword
                    ? qsTr("This sets or changes the password for the console's admin account (used for sudo). Approve only if you asked for this from %1.").arg(dialog.request ? dialog.request.deviceName : "")
                    : dialog.isAdminKey
                    ? qsTr("This lets the computer sign in as admin over SSH (with sudo access once the admin password is set). Approve only if you asked for this and the fingerprint below matches.")
                    : qsTr("It could then control this console over your home network. Approve only if you asked for this, and the fingerprint below matches the one on the computer.")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
                wrapMode: Text.WordWrap
            }
            Item { width: 1; height: 1 }
            Repeater {   // a fact a line
                model: [
                    { label: qsTr("Computer"), value: dialog.request ? dialog.request.deviceName : "" }
                ].concat(dialog.isAdminPassword ? [] : [
                    { label: qsTr("Account"), value: dialog.request && dialog.request.account ? dialog.request.account : "mudos" },
                    { label: qsTr("Key"), value: dialog.request ? qsTr("%1 (%2)").arg(dialog.request.name).arg(dialog.request.type) : "" },
                    { label: qsTr("Fingerprint"), value: dialog.request ? dialog.request.fingerprint : "" }
                ])
                Row {
                    id: fact
                    required property var modelData
                    spacing: 24
                    Text {
                        width: 256
                        text: fact.modelData.label
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        elide: Text.ElideRight
                    }
                    Text {   // whole, however long: it is what is checked
                        width: col.width - 280
                        text: fact.modelData.value
                        textFormat: Text.PlainText
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        wrapMode: Text.Wrap
                    }
                }
            }
            Item { width: 1; height: 1 }
            MenuList {
                id: actions
                x: -24
                width: parent.width + 48
                backed: false
                items: [
                    { text: qsTr("Reject"), busy: dialog.busy && !dialog.approving ? qsTr("Rejecting…") : "", enabled: !dialog.busy, action: () => dialog.review(false) },
                    { text: qsTr("Approve"), busy: dialog.busy && dialog.approving ? qsTr("Approving…") : "", enabled: !dialog.busy, action: () => dialog.review(true) }
                ]
            }
        }
        HintBar {
            id: keys
            seated: true
            anchors { right: parent.right; bottom: parent.bottom; margins: 40 }
            // B is an answer here, and says so.
            hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Reject") }]
        }
    }
}
