import QtQuick
import Mudos

// Hold Guide anywhere (or System > Power): sleep, restart, power off.
FocusScope {
    id: root
    property var shell
    property Item returnFocus: null
    visible: false

    function open() {
        returnFocus = root.Window.activeFocusItem
        visible = true
        menu.currentIndex = 0
        menu.forceActiveFocus()
    }
    function close() {
        visible = false
        if (returnFocus) returnFocus.forceActiveFocus()
    }
    function power(method) {
        close()
        Backend.call(method, {}, function (r, error) { if (error) shell.toast(error, "bad") })
    }

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { close(); event.accepted = true }
    }

    Rectangle { anchors.fill: parent; color: Theme.scrim }
    Rectangle {
        anchors.centerIn: parent
        width: 720
        height: column.implicitHeight + 96
        radius: Theme.radius * 2
        color: Theme.backgroundRaised
        border.color: Theme.line
        Column {
            id: column
            anchors { fill: parent; margins: 48 }
            spacing: 24
            Text {
                text: "Power"
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textTitle
                font.weight: Font.DemiBold
            }
            MenuList {
                id: menu
                width: parent.width
                items: [
                    { text: "Sleep", action: () => root.power("system.sleep") },
                    { text: "Restart", action: () => root.power("system.restart") },
                    { text: "Power off", action: () => root.power("system.powerOff") },
                    { text: "Cancel", action: () => root.close() },
                ]
            }
        }
    }
}
