import QtQuick
import Mudos

// Across the top: a gel ball (the console's mark), the open window's name in
// bold, and on the right controllers, the network and the time.
Rectangle {
    id: bar
    property string current: ""
    height: 48
    gradient: Gradient {
        GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.92) }
        GradientStop { position: 1.0; color: Qt.rgba(0.9, 0.9, 0.9, 0.88) }
    }
    Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Qt.rgba(0, 0, 0, 0.35) }
    Gel {
        x: 40; anchors.verticalCenter: parent.verticalCenter
        width: 28; height: 28; radius: 14
        tint: Theme.accent
        material: "gel"; chamfer: false
    }
    Row {
        x: 96; anchors.verticalCenter: parent.verticalCenter
        spacing: 40
        Text { text: "Mudos"; color: "#111"; font.family: Theme.font; font.pixelSize: Theme.textBody; font.weight: Font.Bold }
        Text { visible: bar.current !== ""; text: bar.current; color: "#111"; font.family: Theme.font; font.pixelSize: Theme.textBody }
    }
    Row {
        anchors { right: parent.right; rightMargin: 40; verticalCenter: parent.verticalCenter }
        spacing: 32
        Repeater {
            model: Gamepad.controllers
            Text {
                required property var modelData
                text: "Player " + (modelData.player + 1) + (modelData.battery >= 0 && !modelData.wired ? "  " + modelData.battery + "%" : "")
                color: "#111"; font.family: Theme.font; font.pixelSize: Theme.textSmall
            }
        }
        NetworkIcon { anchors.verticalCenter: parent.verticalCenter; ink: "#111"; alert: "#b45309" }
        Text {
            id: clock
            property date now: new Date()
            Timer { interval: (60 - new Date().getSeconds()) * 1000; running: true; repeat: true
                    onTriggered: { clock.now = new Date(); interval = 60000 } }
            text: Qt.formatDate(now, "ddd") + "  " + Qt.formatTime(now, Qt.locale().timeFormat(Locale.ShortFormat))
            color: "#111"; font.family: Theme.font; font.pixelSize: Theme.textBody
        }
    }
}
