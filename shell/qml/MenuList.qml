import QtQuick
import Mudos

// A vertical list of actions navigated with the d-pad; A runs the selected one.
// items: [{text, detail?, enabled?, danger?, action: function}]
ListView {
    id: list
    property var items: []
    property int rowHeight: 84
    model: items
    implicitHeight: contentHeight
    interactive: false
    spacing: 6
    currentIndex: 0
    keyNavigationEnabled: true
    highlightMoveDuration: Theme.fast
    clip: true

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.a)) {
            const item = items[currentIndex]
            if (item && item.enabled !== false && item.action) {
                item.action()
                event.accepted = true
            }
        }
    }

    delegate: Rectangle {
        id: row
        required property var modelData
        required property int index
        readonly property bool current: ListView.isCurrentItem && list.activeFocus
        width: list.width
        height: list.rowHeight
        radius: Theme.radius
        color: current ? Theme.surfaceHigh : "transparent"
        border.width: current ? 3 : 0
        border.color: Theme.accent
        opacity: modelData.enabled === false ? 0.45 : 1

        Column {
            anchors { left: parent.left; leftMargin: 28; right: detailText.left; rightMargin: 20
                      verticalCenter: parent.verticalCenter }
            Text {
                width: parent.width
                text: row.modelData.text
                color: row.modelData.danger ? Theme.bad : Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                font.weight: row.current ? Font.DemiBold : Font.Normal
                elide: Text.ElideRight
            }
            Text {
                width: parent.width
                visible: !!row.modelData.subtitle
                text: row.modelData.subtitle || ""
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                elide: Text.ElideRight
            }
        }
        Text {
            id: detailText
            anchors { right: parent.right; rightMargin: 28; verticalCenter: parent.verticalCenter }
            text: row.modelData.detail || ""
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
    }
}
