import QtQuick
import Mudos

// A "View All" tile placed first on every Available and Library shelf,
// matching GameCard's exact 240×360 geometry and focus feel.
Item {
    id: card
    property string title: "View All"
    property string subtitle: ""
    property int count: 0
    property bool selected: false
    signal activated()

    width: 240
    height: 360
    scale: selected ? 1.06 : 1.0
    z: selected ? 2 : 1
    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

    LiquidGlass {
        visible: Theme.surfaceStyle.material === "liquid"
        anchors { fill: parent; margins: -8 }
        radius: Theme.radius + 8
        bevel: 18
        refraction: card.selected ? 64 : 36
        aberration: card.selected ? 1.1 : 0.6
        frost: 2
        shine: card.selected ? 1.3 : 0.8
        tint: card.selected ? Theme.fade(Theme.accent, 0.16) : Qt.rgba(1, 1, 1, 0.05)
    }

    Rounded {
        anchors.fill: parent
        Glass {   // Liquid: the lens around the card is its glass (one in here would be in a layer, refracting the wrong place)
            anchors.fill: parent
            visible: Theme.surfaceStyle.material !== "liquid"
            radius: Theme.radius
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Theme.fade(Theme.accent, card.selected ? 0.24 : 0.10) }
                GradientStop { position: 1.0; color: "transparent" }
            }
        }
        Column {
            anchors.centerIn: parent
            width: parent.width - 36
            spacing: 18
            // Minimal 2x2 grid emblem
            Grid {
                anchors.horizontalCenter: parent.horizontalCenter
                columns: 2
                spacing: 8
                Repeater {
                    model: 4
                    Rectangle {
                        width: 22; height: 22; radius: 5
                        color: card.selected ? Theme.accent : Theme.textDim
                        opacity: card.selected ? 1.0 : 0.75
                    }
                }
            }
            Text {
                width: parent.width
                text: card.title
                color: Theme.text
                font.family: Theme.displayFont
                font.pixelSize: Theme.textLarge
                font.weight: Font.Bold
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                maximumLineCount: 2
            }
            Text {
                width: parent.width
                visible: card.subtitle !== "" || card.count > 0
                text: card.subtitle || (card.count + (card.count === 1 ? " game" : " games"))
                color: card.selected ? Theme.accent : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.DemiBold
                horizontalAlignment: Text.AlignHCenter
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
            }
        }
    }
    FocusRing {
        anchors.fill: parent
        visible: card.selected
    }
    TapHandler {
        onTapped: {
            Ui.touchMode = true
            card.activated()
        }
    }
}
