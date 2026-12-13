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
        returnFocus = root.Window.activeFocusItem
        visible = true
        menu.currentIndex = 0
        menu.forceActiveFocus()
    }
    function close() {
        visible = false
        if (inOverlay) { closedOverlay(); return }
        if (returnFocus && returnFocus.visible) returnFocus.forceActiveFocus()
        else shell.focusContent()      // what had focus has gone (e.g. a page closed)
    }
    // Modal: while open, nothing behind it may take the controller (a page
    // finishing its close transition would otherwise grab focus back).
    onActiveFocusChanged: if (visible && !activeFocus) Qt.callLater(() => { if (visible) menu.forceActiveFocus() })
    function power(method) {
        close()
        Backend.call(method, {}, function (r, error) { if (error) shell.toast(error, "bad") })
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) close()
        event.accepted = true   // modal: nothing reaches the page behind
    }

    Rectangle { anchors.fill: parent; color: Theme.scrim }
    Rectangle {
        anchors.centerIn: parent
        width: 720
        height: column.implicitHeight + 96
        color: "transparent"
        Glass { anchors.fill: parent; solid: true }
        Column {
            id: column
            anchors { fill: parent; margins: 48 }
            spacing: 24
            Text {
                text: "Power"
                color: Theme.text
                font.family: Theme.displayFont
                font.capitalization: Theme.displayCaps
                font.letterSpacing: Theme.displaySpacing
                font.pixelSize: Theme.textTitle
                font.weight: Font.DemiBold
            }
            MenuList {
                id: menu
                width: parent.width
                items: [
                    root.shell && root.shell.canSuspend ? { text: "Sleep", action: () => root.power("system.sleep") } : null,
                    { text: "Restart", action: () => root.power("system.restart") },
                    { text: "Restart to recovery", action: () => Boot.restartToRecovery() },
                    { text: "Power off", action: () => root.power("system.powerOff") },
                    { text: "Cancel", action: () => root.close() },
                ].filter(x => x)
            }
        }
    }
}
