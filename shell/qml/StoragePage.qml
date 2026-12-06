import QtQuick
import Mudos

SubPage {
    id: page
    title: "Storage"
    property var usage: ({})
    Component.onCompleted: Backend.call("system.storage", {}, (r, e) => { if (!e) page.usage = r })

    Column {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        spacing: 20
        Text {
            text: page.usage.total ? Format.bytes(page.usage.free) + " free of " + Format.bytes(page.usage.total) : ""
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
        }
        Rectangle {
            width: parent.width * 0.6
            height: 16
            radius: 8
            color: Theme.surface
            ProgressStrip {
                anchors.fill: parent
                value: page.usage.total ? page.usage.used / page.usage.total : 0
            }
        }
    }
}
