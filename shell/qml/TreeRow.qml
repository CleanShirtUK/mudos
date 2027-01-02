import QtQuick
import Mudos

// One row of a hard-edged menu (MenuList.tree) with what opens under it: its
// facts (or a code to scan), a picture beside its choices, the choices
// themselves, or something of its own (`item.body`).
Item {
    id: row
    required property int index
    readonly property MenuList list: ListView.view
    readonly property var item: list ? list.items[index] || ({}) : ({})
    readonly property bool mine: !!list && ListView.isCurrentItem && list.activeFocus
    // Something of its own under it has the controller.
    readonly property bool elsewhere: !!(own.item && own.item.activeFocus)
    readonly property bool open: !!list && list.openRow === index
    readonly property var panel: item.panel || ({})
    readonly property var kids: open ? list.kids : []
    // (A heading may have facts of its own, which always show.)
    readonly property var facts: item.heading ? item.facts || [] : open && panel.facts || []
    readonly property bool shows: open || facts.length > 0
    width: list ? list.width : 0
    height: head.height + (shows ? 4 + under.height : 0)
    z: mine ? 1 : 0

    function settle() { factList.forceLayout(); column.forceLayout() }
    // Where row `sub` of what is open sits (-1: the row itself), for the list
    // to keep it on screen.
    function spanOf(sub) {
        if (sub < 0 && item.cells) { const c = blocks.item ? blocks.item.spanOf(item.at) : null; if (c) return c }
        if (sub < 0 || !open) return { x: 0, w: width, y: 0, h: head.height }
        const it = choices.itemAt(sub)
        return it ? { x: it.x, w: it.width, y: under.y + column.y + it.y, h: it.height } : { x: 0, w: width, y: 0, h: head.height }
    }

    Loader {   // a few things side by side (`cells`), one of them chosen
        id: blocks
        active: !!row.item.cells
        width: parent.width
        sourceComponent: TreeCells { item: row.item; lit: head.lit; open: row.open; onTapped: i => { row.list.currentIndex = row.index; row.list.sub = -1; row.list.forceActiveFocus(); if (i === row.item.at) row.list.press(); else { row.list.shut(); row.item.move(i) } } }
    }
    TreeLine {
        id: head
        opacity: row.item.cells ? 0 : 1
        enabled: !row.item.cells
        tall: row.item.cells ? 120 : 71
        width: parent.width
        owner: row.list
        item: row.item
        open: row.open
        ruled: !row.list || !row.list.grooved || !row.list.activeFocus || row.index !== row.list.currentIndex && row.index !== row.list.currentIndex - 1
        lit: row.mine && row.list.sub < 0 && !elsewhere
        onTapped: { row.list.currentIndex = row.index; row.list.sub = -1; row.list.forceActiveFocus(); row.list.press() }
    }
    Item {
        id: under
        visible: row.shows
        y: head.height + 4
        width: parent.width
        height: Math.max(told.visible ? told.y + told.height + 16 : 0,
                         picture.visible ? picture.y + picture.height + 8 : 0, column.visible ? column.y + column.height + 8 : 0,
                         beside.active ? beside.y + beside.height + 16 : 0,
                         own.active ? own.height + 8 : 0)
        Item {   // its facts, and a code to scan
            id: told
            visible: row.facts.length > 0 || row.open && !!row.panel.qr
            x: 24; y: row.item.heading ? 4 : 12
            width: parent.width - 48
            height: Math.max(code.visible ? code.height : 0, factList.height)
            Rectangle {
                id: code
                visible: !!row.panel.qr
                width: 340; height: 340
                color: "white"
                Image {
                    anchors { fill: parent; margins: 20 }
                    source: code.visible ? "image://qr/" + encodeURIComponent(row.panel.qr) : ""
                    sourceSize: Qt.size(300, 300)
                    smooth: false
                    fillMode: Image.PreserveAspectFit
                }
            }
            Column {
                id: factList
                x: code.visible ? 364 : 0
                width: parent.width - x
                spacing: 12
                Repeater {
                    model: row.facts
                    Item {
                        id: fact
                        required property var modelData
                        readonly property bool alone: modelData.value === undefined || modelData.value === ""
                        width: parent.width
                        height: Math.max(32, factValue.height, alone ? factName.height : 0)
                        Text {
                            id: factName
                            width: fact.alone ? parent.width : 256
                            text: fact.modelData.label || ""
                            textFormat: Text.PlainText
                            color: Theme.textDim
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                            wrapMode: fact.alone ? Text.WordWrap : Text.NoWrap
                            elide: fact.alone ? Text.ElideNone : Text.ElideRight
                        }
                        Text {
                            id: factValue
                            visible: !fact.alone
                            x: 280
                            width: parent.width - x
                            text: fact.modelData.value || ""
                            textFormat: Text.PlainText
                            color: fact.modelData.tone === "bad" ? Theme.bad : fact.modelData.tone === "warn" ? Theme.warn
                                 : fact.modelData.tone === "good" ? Theme.good : Theme.text
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }
        }
        Image {   // what it looks like, over what can be done with it
            id: picture
            visible: row.open && !!row.panel.banner && !!row.panel.image
            x: 48; y: 8
            width: 872; height: 190
            source: visible ? row.panel.image : ""
            sourceSize: Qt.size(872, 0)
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            clip: true
        }
        Column {
            id: column
            visible: row.kids.length > 0
            y: told.visible ? told.y + told.height + 16 : picture.visible ? picture.y + picture.height + 12 : 0
            width: parent.width
            spacing: 4
            Repeater {
                id: choices
                model: row.kids.length
                TreeLine {
                    id: kid
                    required property int index
                    readonly property var entry: row.kids[index] || ({ item: {}, depth: 1 })
                    x: 48 * entry.depth
                    width: (row.panel.optionsWidth ? row.panel.optionsWidth + 48 : parent.width) - x
                    owner: row.list
                    item: entry.item
                    choice: true
                    tall: row.kids.length > 6 ? 72 : 84
                    open: row.list.openKid !== "" && entry.key === row.list.openKid
                    lit: row.mine && row.list.sub === index
                    onTapped: { row.list.currentIndex = row.index; row.list.sub = index; row.list.forceActiveFocus(); row.list.press() }
                }
            }
        }
        Loader {   // a picture or a map, beside the choices
            id: beside
            active: row.open && !!row.panel.beside
            x: row.panel.optionsWidth ? row.panel.optionsWidth + 72 : 824
            // Down with the choices, when there are more than fit.
            y: !active ? 0 : Math.max(0, Math.min(column.height - height, row.list.contentY - row.y - under.y))
            width: parent.width - x - 24
            sourceComponent: row.panel.beside || null
            property var choice: row.open && row.kids[row.list.sub] ? row.kids[row.list.sub].item : null
        }
        Loader {   // something of its own, which takes the controller
            id: own
            active: row.open && !!row.item.body
            width: parent.width
            sourceComponent: row.item.body || null
            readonly property bool has: !!item && item.activeFocus
            readonly property var hints: has ? item.shownHints || item.hints || [] : []
            onHintsChanged: if (row.list) row.list.bodyHints = hints
            onLoaded: Qt.callLater(() => { if (own.item && row.mine) own.item.forceActiveFocus() })
        }
    }
}
