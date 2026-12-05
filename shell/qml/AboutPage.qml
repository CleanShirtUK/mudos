import QtQuick
import Mudos

SubPage {
    title: "About this console"
    Column {
        spacing: 16
        Repeater {
            model: [
                ["Software", "Mudos " + Qt.application.version],
                ["Controllers", Gamepad.controllers.length + " connected"],
                ["Console service", Backend.connected ? "Running" : "Not running"],
            ]
            Row {
                required property var modelData
                spacing: 24
                Text { width: 320; text: modelData[0]; color: Theme.textDim; font.family: Theme.font; font.pixelSize: Theme.textBody }
                Text { text: modelData[1]; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.textBody }
            }
        }
    }
}
