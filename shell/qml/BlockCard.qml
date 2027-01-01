import QtQuick
import Mudos

// A game's cover in a grid beside the categories: the picture alone. One strip along its
// foot says what there is to say (`tag` on the left, `price` on the right),
// and the chosen one names the game over that. Chosen, it is a little larger,
// on a solid shadow of the accent or under glass; nothing around it moves.
Item {
    id: card
    property var art: ({})
    property string title: ""
    property string tag: ""
    property bool deal: false        // the tag is a discount
    property string price: ""
    property real progress: -2       // install progress (0..1), -1 busy, -2 none
    property bool selected: false
    property string about: ""        // one line more, where the card is a row (Blades)
    property bool named: true        // off where every card is the same game
    signal activated()
    width: Theme.bladed && parent ? parent.width : 232
    height: Theme.bladed ? 74 : 348
    z: selected ? 2 : 1

    property int failures: 0
    readonly property string source: {
        failures
        const a = art || {}
        return [a.cover].find(u => u && !Ui.artMissing(u)) || ""
    }
    Loader { active: Theme.bladed; sourceComponent: BladeRow { of: card } }
    Rectangle {   // the solid shadow
        visible: card.selected && Theme.hard
        anchors.fill: face
        anchors { leftMargin: 12; topMargin: 12; rightMargin: -12; bottomMargin: -12 }
        color: Theme.accent
    }
    Item {
        id: face
        visible: !Theme.bladed
        x: card.selected ? -3 : 0
        y: card.selected ? -6 : 0
        width: card.width - 2 * x
        height: card.height - 2 * y
        // Cut to the theme's corner, where it has one.
        layer.enabled: Theme.radius > 0
        layer.effect: ShaderEffect {
            property size size: Qt.size(width, height)
            property real radius: Theme.radius
            property real cut: 0
            property real saturation: 0
            property real brightness: 0
            fragmentShader: "qrc:/shaders/roundmask.frag.qsb"
        }
        Rectangle {   // no cover: a plain one, with the game's name on it
            anchors.fill: parent
            color: Theme.placeholder.colors.ports
            visible: picture.status !== Image.Ready
            Image {
                anchors.fill: parent
                source: "qrc:/qt/qml/Mudos/assets/game-cover-placeholder.svg"
                sourceSize: Qt.size(300, 450)
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
            }
            Text {
                visible: card.source === "" && !(card.selected && card.named)
                x: 12; y: 12
                width: parent.width - 24
                text: card.title
                textFormat: Text.PlainText
                color: Theme.selectedText
                font.family: Theme.headingFont
                font.pixelSize: Theme.textSmall
                font.weight: Theme.labelWeight
                wrapMode: Text.WordWrap
                maximumLineCount: 5
                elide: Text.ElideRight
            }
        }
        Image {
            id: picture
            anchors.fill: parent
            source: !card.source ? "" : /^https?:/.test(card.source) ? "image://art/" + encodeURIComponent(card.source) : card.source
            sourceSize: Qt.size(300, 450)
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            opacity: status === Image.Ready ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.normal } }
            onStatusChanged: if (status === Image.Error) { Ui.markArtMissing(card.source); card.failures++ }
        }
        Column {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            Rectangle {
                visible: card.selected && card.named && card.title !== ""
                width: parent.width
                height: name.height + 27
                color: Theme.surface
                Rectangle { visible: Theme.hard; width: parent.width; height: Theme.edge; color: Theme.text }
                Text {
                    id: name
                    x: 12; y: 15
                    width: parent.width - 24
                    text: card.title
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.family: Theme.headingFont
                    font.pixelSize: Theme.textSmall
                    font.weight: Theme.labelWeight
                    wrapMode: Text.WordWrap
                    maximumLineCount: 3
                    elide: Text.ElideRight
                }
            }
            Rectangle {
                visible: card.tag !== "" || card.price !== ""
                width: parent.width
                height: 48
                color: Theme.surface
                Rectangle { visible: Theme.hard; width: parent.width; height: Theme.edge; color: Theme.text }
                component Word: Text {
                    y: Theme.edge
                    height: 45
                    verticalAlignment: Text.AlignVCenter
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.family: Theme.headingFont
                    font.pixelSize: Theme.textSmall
                    font.weight: Theme.labelWeight
                    elide: Text.ElideRight
                }
                Word { x: 12; width: Math.min(implicitWidth, parent.width - 24 - (cost.text ? cost.width + 8 : 0)); text: card.tag; color: card.deal ? Theme.good : Theme.text }
                Word { id: cost; anchors { right: parent.right; rightMargin: 12 } text: card.price }
            }
            ProgressStrip {
                visible: card.progress > -2
                width: parent.width
                height: 10
                value: card.progress
            }
        }
        Rectangle { visible: Theme.hard; anchors.fill: parent; color: "transparent"; border.width: Theme.edge; border.color: Theme.text }
    }
    CoverGlass { anchors.fill: face; picture: face; shown: card.selected }
    TapHandler { onTapped: { Ui.touchMode = true; card.activated() } }
}
