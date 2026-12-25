import QtQuick
import Mudos

// Something went wrong and the player has something to do about it (a file to
// replace, a key to add): said in full, and left up until A or B. Notices that
// arrive while one is showing wait their turn.
FocusScope {
    id: dialog
    property var shell
    property Item returnFocus: null
    property var queue: []
    property string title: ""
    property string body: ""
    visible: false
    z: 140

    function show(title, body) {
        if (visible) {
            // The same news again (a sync failing each time) is said once: the latest.
            if (title === dialog.title) { dialog.body = body; return }
            queue = queue.filter(n => n.title !== title).concat([{ title: title, body: body }])
            return
        }
        Gamepad.closeKeyboards()       // the notice needs the controller (P2-29)
        returnFocus = dialog.Window.activeFocusItem
        dialog.title = title
        dialog.body = body
        visible = true
        if (isTop()) menu.forceActiveFocus()
    }
    function takeFocus() { menu.forceActiveFocus() }
    function isTop() { return !shell || !shell.isTopModal || shell.isTopModal(dialog) }
    Component.onCompleted: if (shell && shell.registerModal) shell.registerModal(dialog)
    // News that is no longer true (an install that failed, then succeeded on
    // the retry: B15) goes, whether showing or waiting its turn.
    function withdraw(title) {
        queue = queue.filter(n => n.title !== title)
        if (visible && dialog.title === title) close()
    }
    function close() {
        if (queue.length) {
            const next = queue[0]
            queue = queue.slice(1)
            title = next.title
            body = next.body
            return
        }
        visible = false
        if (shell && shell.focusTopModal && shell.focusTopModal(dialog)) return
        if (returnFocus && returnFocus.visible) returnFocus.forceActiveFocus()
        else shell.focusContent()
    }
    // The page's button hints step back while it is open.
    Connections { target: dialog; function onVisibleChanged() { Ui.modalShown(dialog, dialog.visible) } }
    Component.onDestruction: Ui.modalShown(dialog, false)
    onActiveFocusChanged: if (visible && !activeFocus) Qt.callLater(() => { if (visible && isTop()) menu.forceActiveFocus() })
    // Modal: B closes it, and no other key reaches what is behind it.
    Keys.onPressed: (event) => { if (Buttons.is(event, Buttons.b)) close(); event.accepted = true }

    Pour { id: pour; shown: dialog.visible; card: pourCard }
    Rectangle { anchors.fill: parent; color: Theme.scrim; opacity: pour.dim }
    Rectangle {
        id: pourCard
        anchors.centerIn: parent
        transform: pour.scale
        opacity: pour.fade
        width: 860
        height: col.implicitHeight + 96
        color: "transparent"
        PanelSurface { anchors.fill: parent; solid: true }
        Column {
            id: col
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 48 }
            spacing: 20
            Text {
                width: parent.width
                text: dialog.title
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
            }
            Text {
                width: parent.width
                text: dialog.body
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                lineHeight: 1.2
                wrapMode: Text.WordWrap
            }
            Item { width: 1; height: 8 }
            MenuList {
                id: menu
                width: parent.width
                items: [{ text: dialog.queue.length ? "Next" : "OK", action: () => dialog.close() }]
            }
        }
    }
}
