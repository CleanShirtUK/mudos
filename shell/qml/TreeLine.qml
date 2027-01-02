import QtQuick
import Mudos

// One line of a hard-edged menu (TreeRow): its name on the left, how it
// stands at the right end and, while it is highlighted, what it does on a
// line of its own under the name. Grey: in use. The accent: chosen.
Item {
    id: line
    property var item: ({})
    property var owner: null            // the MenuList: what it says of an item
    property bool lit: false
    property bool open: false           // its choices are showing under it
    property bool choice: false         // one of another row's choices
    property int tall: 71
    property bool ruled: true           // off where a groove draws the line under it
    signal tapped()
    readonly property bool heading: !!item.heading
    readonly property bool setting: lit && !!owner && !!owner.setting     // its level, being set
    readonly property bool dull: item.enabled === false
    readonly property bool used: !!item.inUse && !heading
    readonly property string said: heading || !owner || !owner.standing ? "" : owner.standing(item)
    // (On a blade it is said beside the list, where there is room: MenuList.)
    readonly property string about: heading || !owner || !owner.aboutOf || !(lit || open) ? "" : owner.aboutOf(item)
    readonly property color ink: lit ? Theme.selectedText : Theme.text
    readonly property color faint: lit ? Theme.selectedText : used ? Theme.text : Theme.textDim
    height: heading ? 60 : about !== "" ? 16 + 39 + 4 + words.height + 16 : tall

    Rectangle { anchors { fill: parent; rightMargin: Theme.chosenLift } visible: line.open && !line.lit; radius: Theme.radius; color: Theme.surface }
    // Glass: the list's own slab slides under it (MenuList).
    ChosenBlock { anchors { fill: parent; rightMargin: Theme.chosenLift } visible: !line.heading && !(Theme.bladed && line.lit); chosen: line.lit && !Theme.glassy; inUse: line.used && !line.lit }
    BladeLight { visible: Theme.bladed && line.lit; anchors.fill: parent }
    BladeRule { visible: Theme.bladed && line.ruled; width: parent.width; anchors { bottom: parent.bottom; bottomMargin: -3 } }
    Text {
        visible: line.heading
        x: 24; y: 20
        width: parent.width - 48 - Theme.chosenLift
        text: line.item.heading || ""
        textFormat: Text.PlainText
        color: Theme.textDim
        font.family: Theme.headingFont
        font.pixelSize: Theme.textSmall
        font.weight: Theme.labelWeight
        elide: Text.ElideRight
    }
    Item {
        id: top
        visible: !line.heading
        opacity: line.dull && !line.lit ? 0.55 : 1
        x: 24
        y: line.about !== "" ? 16 : (line.height - height) / 2
        width: parent.width - 48 - Theme.chosenLift
        height: 39
        Icon {
            id: glyph
            visible: !!line.item.icon && !!line.item.drawn
            anchors.verticalCenter: parent.verticalCenter
            name: visible ? line.item.icon : ""
            size: 32
            color: line.ink
        }
        Rectangle {
            id: swatch
            visible: !!line.item.swatch
            anchors.verticalCenter: parent.verticalCenter
            width: 32; height: 32
            color: line.item.swatch || "transparent"
            border.width: Theme.edge
            border.color: line.ink
        }
        Text {
            x: glyph.visible || swatch.visible ? 52 : 0
            width: value.x - x - 24
            anchors.verticalCenter: parent.verticalCenter
            text: line.item.busy || line.item.text || ""
            textFormat: Text.PlainText
            color: line.ink
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
            font.weight: Theme.labelWeight
            elide: Text.ElideRight
        }
        Text {
            id: value
            anchors { right: parent.right; rightMargin: line.setting ? 48 : 0; verticalCenter: parent.verticalCenter }
            visible: !line.item.busy && !line.item.pending
            width: line.item.busy || line.item.pending ? 72 : Math.min(measure.advanceWidth(text) + 2, top.width * 0.55)
            horizontalAlignment: line.setting ? Text.AlignHCenter : Text.AlignRight
            text: line.said
            textFormat: Text.PlainText
            color: line.setting ? line.ink : line.faint
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            elide: Text.ElideRight
        }
        Repeater {   // (to press, too)
            model: line.setting ? [-1, 1] : []
            Item {     // drawn, not a letter: level with the value, and as light
                required property int modelData
                x: modelData < 0 ? value.x - width - 8 : parent.width - width
                anchors.verticalCenter: parent.verticalCenter
                width: 40; height: 64
                Icon { anchors.centerIn: parent; name: "back"; size: 30; color: line.ink; rotation: parent.modelData < 0 ? 0 : 180 }
                TapHandler { onTapped: { Ui.touchMode = true; line.item.adjust(modelData) } }
            }
        }
        Placeholder {
            visible: !!line.item.pending && !line.item.busy
            shape: "line"
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            width: 72; height: 12
        }
        BusyDots {
            visible: !!line.item.busy
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            transformOrigin: Item.Right
            scale: 0.6
        }
    }
    FontMetrics { id: measure; font: value.font }
    Text {
        id: words
        visible: line.about !== ""
        x: 24; y: 59
        width: parent.width - 48 - Theme.chosenLift
        text: line.about
        textFormat: Text.PlainText
        color: line.lit ? Theme.selectedTextDim : line.faint
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        wrapMode: Text.WordWrap
    }
    TapHandler { enabled: !line.heading; onTapped: { Ui.touchMode = true; line.tapped() } }
}
