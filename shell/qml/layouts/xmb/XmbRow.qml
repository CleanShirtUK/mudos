import QtQuick
import Mudos

// One entry of a page on the cross bar (MenuList.flow): a small mark, its
// words, and how it stands in a column of its own. The chosen one is always
// at the same height, with what there is to say of it under its name.
Item {
    id: row
    required property int index
    readonly property MenuList list: ListView.view
    readonly property var item: list ? list.items[index] || ({}) : ({})
    readonly property bool heading: !!item.heading
    readonly property real off: list ? index - list.flowAt : 0
    readonly property real lit: heading ? 0 : Math.max(0, 1 - Math.abs(off)) * (list && (list.activeFocus || list.choosing) ? 1 : 0.55)
    readonly property bool dull: item.enabled === false
    readonly property real valueX: 771
    readonly property string value: heading || !list ? "" : list.standing(item)
    readonly property real valueWidth: Math.max(0, width - valueX)
    width: list ? list.width : 0
    height: 80
    z: lit
    opacity: dull ? 0.5 : 1
    transform: Translate { y: row.list ? row.list.flowPlace(row.off) - row.off * 80 : 0 }

    XmbGlyph {
        visible: !row.heading
        name: row.item.icon || "badge"
        size: (row.item.icon ? 40 : 24) + (row.item.icon ? 24 : 20) * row.lit
        tone: 0.52 + 0.16 * row.lit
        x: 36 - width / 2
        // Level with all of its words, the name and what is said under it.
        y: 40 - height / 2 + (row.tells && told.height > 0 ? (told.height + 2) / 2 * row.lit : 0)
    }
    XmbWords {
        id: name
        lit: row.lit
        dim: row.heading ? 0.34 : 0.47
        x: 96
        y: 40 - height / 2
        width: (row.value !== "" || row.item.pending || row.item.busy || row.item.swatch ? row.valueX - 24 : row.width) - x
        text: row.item.heading || row.item.busy || row.item.text || ""
        font.pixelSize: row.heading ? Theme.textSmall : Theme.textBody
        color: row.item.danger && row.lit > 0.5 ? Theme.bad : Theme.text
    }
    Rectangle {
        visible: !!row.item.swatch && !row.heading
        x: row.valueX; y: 40 - height / 2
        width: 22; height: 22
        color: row.item.swatch || "transparent"
        border.width: 1
        border.color: Theme.fade(Theme.text, 0.5)
    }
    Text {
        id: stands
        x: row.valueX + (row.item.swatch ? 36 : 0)
        y: 42 - height / 2
        width: row.width - x
        visible: !row.item.busy && !row.item.pending
        opacity: 0.5 + 0.5 * row.lit
        text: row.value
        textFormat: Text.PlainText
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        elide: Text.ElideRight
    }
    XmbGlyph {   // in use
        visible: !!row.item.inUse && !row.heading
        name: "check"
        size: 30
        tone: 0.8
        x: row.value !== "" ? row.valueX - 44 : row.valueX
        y: 40 - height / 2
    }
    Rectangle {   // how far along it is, for what is set by degrees
        visible: row.item.level !== undefined && !row.heading
        x: row.valueX; y: 62
        width: 280; height: 4; radius: 2
        color: Theme.fade(Theme.text, 0.2)
        Rectangle { width: parent.width * Math.max(0, Math.min(1, row.item.level || 0)); height: 4; radius: 2; color: Theme.text; opacity: 0.5 + 0.5 * row.lit }
    }
    Placeholder { visible: !!row.item.pending && !row.item.busy; shape: "line"; x: row.valueX; y: 36; width: 72; height: 12 }
    BusyDots { visible: !!row.item.busy; x: row.valueX; y: 40 - height / 2; transformOrigin: Item.Left; scale: 0.6 }

    // ---- what there is to say of the chosen one: a fact a line ----
    // What the row itself says already is not said again under it.
    function repeats(words) { const w = String(words || "").trim().toLowerCase(); return w !== "" && (w === value.trim().toLowerCase() || w === String(item.text || "").trim().toLowerCase()) }
    readonly property bool tells: !!list && list.currentIndex === index && !heading
    readonly property var facts: !tells || !item.panel || !item.panel.facts ? [] : item.panel.facts.filter(f => !repeats(f.value) && !repeats(f.label))
    Column {
        id: told
        x: 96
        y: name.y + name.height + 2
        width: row.width - x
        opacity: Math.max(0, row.lit * 2 - 1)
        visible: row.tells && opacity > 0
        spacing: 4
        onHeightChanged: if (row.tells) row.list.flowTold = height
        Row {   // something to know first ({text, tone}), before what A does
            id: first
            readonly property var note: row.tells && row.item.notice || null
            visible: !!note && !!note.text
            spacing: 12
            Icon { id: mark; visible: !!(first.note && first.note.tone); name: visible ? "warning" : ""; size: 28; y: 2; color: words.color }
            Text {
                id: words
                width: Math.min(told.width, 900) - (mark.visible ? 40 : 0)
                text: first.note ? first.note.text || "" : ""
                textFormat: Text.PlainText
                color: !first.note || !first.note.tone ? Theme.text : first.note.tone === "bad" ? Theme.bad : Theme.warn
                opacity: mark.visible ? 1 : 0.85
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
                maximumLineCount: 3
                elide: Text.ElideRight
            }
        }
        Text {
            width: Math.min(parent.width, 900)
            visible: text !== ""
            text: row.tells && !row.repeats(row.list.aboutOf(row.item)) ? row.list.aboutOf(row.item) : ""
            textFormat: Text.PlainText
            color: Theme.text
            opacity: 0.85
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            wrapMode: Text.WordWrap
        }
        Repeater {
            model: row.facts
            Item {
                required property var modelData
                readonly property bool alone: !modelData.pending && !modelData.value
                width: told.width
                height: 29
                Text {
                    width: parent.alone ? parent.width : row.valueX - 24 - told.x
                    text: parent.modelData.label || ""
                    textFormat: Text.PlainText
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    elide: Text.ElideRight
                }
                Text {
                    visible: !parent.alone
                    x: row.valueX - told.x
                    width: parent.width - x
                    text: parent.modelData.value || ""
                    textFormat: Text.PlainText
                    color: parent.modelData.tone === "bad" ? Theme.bad : parent.modelData.tone === "warn" ? Theme.warn
                         : parent.modelData.tone === "good" ? Theme.good : Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    elide: Text.ElideRight
                }
            }
        }
    }
    onTellsChanged: if (tells) list.flowTold = told.height
    TapHandler {
        enabled: !row.heading
        onTapped: {
            Ui.touchMode = true
            if (row.list.currentIndex !== row.index) { row.list.currentIndex = row.index; row.list.forceActiveFocus(); return }
            row.list.forceActiveFocus()
            if (row.item.busy || row.dull) return
            if (row.item.action) row.item.action()
            else row.list.enterOptions()
        }
    }
}
