import QtQuick
import Mudos

// The console's colour: one of six fruit flavours. Moving the selection
// previews it everywhere at once; B keeps the one you are on.
SubPage {
    id: page
    title: "Appearance"
    hints: [{ button: "b", text: "Done" }]

    Column {
        spacing: 40
        Text {
            text: "Colour"
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        ListView {
            id: swatches
            focus: true
            width: 1728
            height: 260
            orientation: ListView.Horizontal
            spacing: 36
            interactive: false
            keyNavigationEnabled: true
            model: Theme.flavours
            currentIndex: Math.max(0, Theme.flavours.findIndex(f => f.id === Theme.flavour))
            onCurrentIndexChanged: if (activeFocus) Theme.flavour = Theme.flavours[currentIndex].id
            delegate: Item {
                required property var modelData
                required property int index
                readonly property bool current: ListView.isCurrentItem && swatches.activeFocus
                width: 252
                height: 260
                Gel {
                    id: drop
                    anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 12 }
                    width: 168; height: 168
                    tint: modelData.color
                    FocusRing { anchors.fill: parent; radius: drop.radius; tint: modelData.color; visible: parent.parent.current }
                }
                Text {
                    anchors { horizontalCenter: parent.horizontalCenter; top: drop.bottom; topMargin: 24 }
                    text: modelData.name
                    color: parent.current ? Theme.text : Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    font.weight: parent.current ? Font.DemiBold : Font.Normal
                }
            }
        }
    }
}
