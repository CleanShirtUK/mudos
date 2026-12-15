import QtQuick
import Mudos

// Short notices in the top-right corner. Never take focus.
Item {
    id: root
    function show(text, kind) {
        model.append({ text: text, kind: kind, born: Date.now() })
        if (model.count > 4) model.remove(0)
        expiry.restart()
    }
    ListModel { id: model }
    Timer {
        id: expiry
        interval: 500
        repeat: true
        onTriggered: {
            const now = Date.now()
            while (model.count && now - model.get(0).born > 5000) model.remove(0)
            if (!model.count) stop()
        }
    }
    Column {
        anchors { top: parent.top; right: parent.right; topMargin: 120; rightMargin: Theme.margin }
        spacing: 12
        Repeater {
            model: model
            Rectangle {
                required property string text
                required property string kind
                PanelSurface { anchors.fill: parent; radius: parent.radius; z: -1 }
                width: Math.min(720, label.implicitWidth + 64)
                height: label.implicitHeight + 36
                // A pill for one line; wrapped text needs corners it fits in.
                radius: label.lineCount > 1 ? Theme.radius : Theme.pill(height)
                color: "transparent"
                border.width: 2
                border.color: kind === "bad" ? Theme.bad : kind === "good" ? Theme.good
                            : kind === "warn" ? Theme.warn : Theme.glassRim
                Text {
                    id: label
                    anchors.centerIn: parent
                    width: Math.min(implicitWidth, 656)
                    text: parent.text
                    color: Theme.text
                    wrapMode: Text.WordWrap
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
            }
        }
    }
}
