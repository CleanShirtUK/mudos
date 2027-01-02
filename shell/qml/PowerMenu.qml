import QtQuick
import Mudos

// Hold Guide anywhere (or System > Power): sleep, restart, power off.
FocusScope {
    id: root
    property var shell
    property Item returnFocus: null
    property bool inOverlay: false
    signal closedOverlay()
    visible: false

    function open() {
        if (!inOverlay) {
            if (shell) shell.homeKeyboardOpen = false
            Gamepad.closeKeyboards()   // or it keeps every button (P2-29)
        }
        returnFocus = root.Window.activeFocusItem
        visible = true
        menu.currentIndex = 0
        if (isTop()) menu.forceActiveFocus()
    }
    function takeFocus() { menu.forceActiveFocus() }
    function isTop() { return !shell || !shell.isTopModal || shell.isTopModal(root) }
    Component.onCompleted: if (shell && shell.registerModal) shell.registerModal(root)
    function close() {
        visible = false
        if (inOverlay) { closedOverlay(); return }
        if (shell && shell.focusTopModal && shell.focusTopModal(root)) return
        if (returnFocus && returnFocus.visible) returnFocus.forceActiveFocus()
        else shell.focusContent()      // what had focus has gone (e.g. a page closed)
    }
    // Modal: while open, nothing behind it may take the controller (a page
    // finishing its close transition would otherwise grab focus back).
    // The page's button hints step back while it is open.
    onVisibleChanged: Ui.modalShown(root, visible)
    Component.onDestruction: Ui.modalShown(root, false)
    onActiveFocusChanged: if (visible && !activeFocus) Qt.callLater(() => { if (visible && isTop()) menu.forceActiveFocus() })
    function power(method) {
        close()
        shell.power(method)
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) close()
        event.accepted = true   // modal: nothing reaches the page behind
    }

    Pour { id: pour; shown: root.visible }
    Rectangle { anchors.fill: parent; color: Theme.scrim; opacity: pour.fade }
    Rectangle {
        id: pourCard
        anchors.centerIn: parent
        opacity: pour.fade
        width: 720
        height: 40 + column.implicitHeight + 24 + keys.height + 40
        color: "transparent"
        Glass { anchors.fill: parent; solid: true }
        Column {
            id: column
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 40 }
            spacing: 24
            Text {
                text: qsTr("Power")
                color: Theme.text
                font.family: Theme.panes ? Theme.headingFont : Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.panes ? Theme.textLarge : Theme.textTitle
                font.weight: Theme.panes ? Theme.headingWeight : Theme.displayWeight
            }
            MenuList {
                id: menu
                x: -24                       // its words in line with the title
                width: parent.width + 48
                items: Ui.desktopMode ? [
                    { text: qsTr("Exit Big Picture"), action: () => Qt.quit() },
                    { text: qsTr("Cancel"), action: () => root.close() },
                ] : [
                    root.shell && root.shell.canSuspend ? { text: qsTr("Sleep"), action: () => root.power("system.sleep") } : null,
                    { text: qsTr("Restart"), action: () => root.power("system.restart") },
                    { text: qsTr("Turn off"), action: () => root.power("system.powerOff") },
                    { text: qsTr("Cancel"), action: () => root.close() },
                ].filter(x => x)
            }
        }
        HintBar {
            id: keys
            seated: true
            anchors { right: parent.right; bottom: parent.bottom; margins: 40 }
            hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]
        }
    }
}
