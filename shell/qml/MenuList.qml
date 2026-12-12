import QtQuick
import Mudos

// A vertical list of actions navigated with the d-pad; A runs the selected one.
// items: [{text, detail?, enabled?, danger?, action: function}]
ListView {
    id: list
    property var items: []
    property int rowHeight: 84
    // Rows are rebuilt whenever what they show changes (a count, a status):
    // keep the selection where it was rather than jumping back to the top.
    onItemsChanged: {
        const keep = currentIndex
        model = items
        currentIndex = Math.max(0, Math.min(keep, items.length - 1))
    }
    Component.onCompleted: model = items
    implicitHeight: contentHeight
    interactive: true
    boundsBehavior: Flickable.StopAtBounds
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
        color: "transparent"
        opacity: modelData.enabled === false ? 0.45 : 1
        Gel {
            anchors.fill: parent
            radius: Theme.radius
            visible: row.current
            tint: row.modelData.danger ? Theme.bad : Theme.accent
        }

        Column {
            anchors { left: parent.left; leftMargin: 28; right: detailText.left; rightMargin: 20
                      verticalCenter: parent.verticalCenter }
            Text {
                width: parent.width
                text: row.modelData.text
                color: row.current ? Theme.selectedText : row.modelData.danger ? Theme.bad : Theme.text
                style: row.current ? Text.Raised : Text.Normal
                styleColor: Theme.emboss
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                font.weight: row.current ? Font.DemiBold : Font.Normal
                elide: Text.ElideRight
            }
            Text {
                width: parent.width
                visible: !!row.modelData.subtitle
                text: row.modelData.subtitle || ""
                color: row.current ? Theme.selectedTextDim : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                elide: Text.ElideRight
            }
        }
        Text {
            id: detailText
            anchors { right: parent.right; rightMargin: 28; verticalCenter: parent.verticalCenter }
            text: row.modelData.detail || ""
            color: row.current ? Theme.selectedTextDim : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        TapHandler {
            onTapped: {
                Ui.touchMode = true
                list.currentIndex = row.index
                list.forceActiveFocus()
                if (row.modelData.enabled !== false && row.modelData.action) row.modelData.action()
            }
        }
    }
}
