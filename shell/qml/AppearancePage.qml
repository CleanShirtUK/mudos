import QtQuick
import Mudos

// Theme and colour. A theme is a folder in "Themes" (manage files from your
// phone); new ones appear here as soon as they arrive. Moving across the
// colours previews each one everywhere at once.
SubPage {
    id: page
    title: "Appearance"
    hints: [{ button: "a", text: "Use" }, { button: "b", text: "Done" }]

    Column {
        width: parent.width
        spacing: 28

        Text {
            text: "Theme"
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        MenuList {
            id: themes
            focus: true
            width: Theme.listWidth
            // Three rows, and half of a fourth when there are more: a cut row
            // says the list goes on (six themes, and the player's own).
            height: Math.min(contentHeight, 3.5 * (rowHeight + spacing))
            clip: true
            interactive: true
            items: Themes.available.map(t => ({
                text: t.name,
                subtitle: [t.author ? "by " + t.author : "", t.description].filter(x => x).join("  ·  "),
                detail: t.id === Themes.current ? "✓" : "",
                action: () => Themes.current = t.id
            }))
            KeyNavigation.down: swatches.visible ? swatches : null
        }
        Text {
            visible: Themes.problems.length > 0
            width: 1500
            wrapMode: Text.WordWrap
            text: "Some of this theme could not be used, so the default stands in: " + Themes.problems.join("; ")
            color: Theme.warn
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }

        Text {
            visible: swatches.visible
            text: "Colour"
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        ListView {
            id: swatches
            visible: Theme.flavours.length > 1
            width: 1728
            height: 250
            orientation: ListView.Horizontal
            spacing: 36
            interactive: false
            keyNavigationEnabled: true
            model: Theme.flavours
            currentIndex: Math.max(0, Theme.flavours.indexOf(Theme.currentFlavour))
            onCurrentIndexChanged: if (activeFocus) Theme.flavour = Theme.flavours[currentIndex].id
            KeyNavigation.up: themes
            delegate: Item {
                required property var modelData
                required property int index
                readonly property bool current: ListView.isCurrentItem && swatches.activeFocus
                width: 252
                height: 250
                Gel {
                    id: drop
                    anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 12 }
                    width: 160; height: 160
                    tint: modelData.color
                    material: "gel"      // a colour swatch, whatever the theme's material
                    chamfer: false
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
