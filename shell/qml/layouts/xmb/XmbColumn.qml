import QtQuick
import Mudos

// One column of the cross bar: its entries above and below the chosen one,
// which is always in the same place. Every entry's place, size and light come
// from one number, how far it is from `at`, so nothing can part company on
// the way. Only the entries near the screen exist: a few slots take turns.
Item {
    id: col
    property XmbBar cross
    property var model: []              // a list of entries, or games (GameFilter)
    property int index: 0
    property bool tall: false           // pictures of games: more room round the chosen one
    property bool inner: false          // in a folder: nothing above it to step over
    property bool badges: false         // settings: a spanner on each
    property bool shown: true
    property real wordsLit: 1           // its words, fading as what is in an entry opens
    property real centre: 566           // of its icons
    property bool still: false          // put there, not moved there
    readonly property bool listed: Array.isArray(model)
    readonly property int count: !model ? 0 : listed ? model.length : model.count
    readonly property int stamp: !model || listed ? 0 : model.revision
    property real at: index
    Behavior on at { enabled: !col.still; XmbSlide { } }

    readonly property real chosenY: tall ? 458 : inner ? 525 : 505
    readonly property real nextY: tall ? 656 : inner ? 689 : 680
    readonly property real prevY: inner ? (tall ? 275 : 350) : tall ? 108 : 119
    function place(o) {
        return o >= 1 ? nextY + (o - 1) * 80 : o >= 0 ? chosenY + (nextY - chosenY) * o
             : o >= -1 ? chosenY + (chosenY - prevY) * o : prevY + (o + 1) * 80
    }
    function entryAt(i) { return !model || i < 0 || i >= count ? null : listed ? model[i] : { game: model.get(i) } }
    readonly property var current: { stamp; return entryAt(index) }
    function put(i) { still = true; index = Math.max(0, Math.min(count - 1, i)); still = false }
    function step(by) {
        const to = index + by
        if (to < 0 || to >= count) return false
        index = to
        return true
    }
    // A list made anew (a game installed, a friend online): the same entry stays chosen.
    function keyOf(e) { return !e ? "" : e.game ? e.game.id : String(e.id || (typeof e.title === "function" ? "" : e.title) || "") }
    property string chosenKey: ""
    onIndexChanged: chosenKey = keyOf(entryAt(index))
    onModelChanged: Qt.callLater(follow)
    onCountChanged: Qt.callLater(follow)
    function follow() {
        if (!count) return
        if (chosenKey !== "" && keyOf(entryAt(index)) !== chosenKey)
            for (let i = 0; i < Math.min(count, 400); i++) if (keyOf(entryAt(i)) === chosenKey) { put(i); return }
        if (index >= count) put(count - 1)
        chosenKey = keyOf(entryAt(index))
    }

    visible: shown && opacity > 0.004
    Repeater {
        model: col.visible ? 16 : 0
        Item {
            id: slot
            required property int index
            readonly property int first: Math.round(col.at) - 5
            readonly property int i: first + (((index - first) % 16) + 16) % 16
            readonly property var entry: { col.stamp; return col.entryAt(i) }
            readonly property real off: i - col.at
            readonly property real lit: Math.max(0, 1 - Math.abs(off))
            readonly property var game: entry && entry.game || null
            visible: !!entry && y > -90 && y < col.height + 60
            y: col.place(off)
            z: lit
            Loader {
                active: !!slot.game && slot.visible
                x: col.centre - width / 2; y: -height / 2
                width: 138 + 40 * slot.lit; height: width * 9 / 16
                sourceComponent: GameArt {
                    kind: "hero"
                    decodeSize: Qt.size(512, 288)
                    art: slot.game.art || ({})
                    title: ""
                    provider: slot.game.provider || ""
                }
            }
            XmbGlyph {
                visible: !slot.game
                badge: col.badges
                name: slot.entry && !slot.game ? slot.entry.icon || "folder" : ""
                size: (col.badges ? 62 : 72) + (col.badges ? 64 : 52) * slot.lit
                tone: 0.58 + 0.1 * slot.lit
                x: col.centre - width / 2; y: -height / 2
            }
            XmbWords {
                id: name
                lit: slot.lit
                opacity: (dim + (1 - dim) * lit) * col.wordsLit
                x: col.centre + 104
                y: -height / 2
                width: Math.max(0, col.width - x - Theme.margin)
                text: col.cross.titleOf(slot.entry)
            }
            Column {   // a fact a line
                x: name.x
                y: name.height / 2 - 4
                width: name.width
                opacity: Math.max(0, slot.lit * 2 - 1) * col.wordsLit
                visible: opacity > 0.01
                Text {
                    width: parent.width
                    text: slot.lit > 0.4 ? col.cross.linesOf(slot.entry) : ""
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    lineHeight: 29
                    lineHeightMode: Text.FixedHeight
                    maximumLineCount: 4
                    elide: Text.ElideRight
                }
            }
            TapHandler {
                enabled: slot.visible && col.wordsLit > 0.5
                onTapped: { Ui.touchMode = true; if (col.index === slot.i) col.cross.press(); else col.index = slot.i }
            }
            width: col.width; height: 1
        }
    }
}
