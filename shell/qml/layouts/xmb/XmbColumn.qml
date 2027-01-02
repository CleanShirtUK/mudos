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
    property real behind: 0             // 1: an entry of it is open, and has its name under it
    property bool still: false          // put there, not moved there
    readonly property bool listed: Array.isArray(model)
    readonly property int count: !model ? 0 : (listed ? model.length : model.count) || 0
    readonly property int stamp: !model || listed ? 0 : model.revision || 0
    property real at: index
    Behavior on at { enabled: !col.still; XmbSlide { } }

    readonly property real chosenY: tall ? 458 : inner ? 525 : 505
    readonly property real nextY: tall ? 630 : inner ? 689 : 680
    readonly property real prevY: inner ? (tall ? 300 : 350) : tall ? 108 : 119
    readonly property real pitch: tall ? 124 : 80      // between the others
    function place(o) {
        return o >= 1 ? nextY + (tall ? 56 * behind : 0) + (o - 1) * pitch : o >= 0 ? chosenY + (nextY - chosenY) * o
             : o >= -1 ? chosenY + (chosenY - prevY) * o : prevY + (o + 1) * pitch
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
            visible: !!entry && y > -130 && y < col.height + 80
            // Its picture is level with all of its words, the name and what is under it.
            readonly property int lines: off > -1.5 && off < 1.5 && entry ? Math.min(4, col.cross.linesOf(entry).split("\n").filter(l => l).length) : 0
            readonly property real drop: lines ? (lines * 29 - 4) / 2 * lit * col.wordsLit : 0
            y: col.place(off)
            z: lit
            Loader {
                active: !!slot.game && slot.visible
                x: col.centre - 128; y: slot.drop - height / 2        // in line down their left
                width: 192 + 64 * slot.lit; height: width * 9 / 16
                sourceComponent: GamePicture { game: slot.game; named: false; decodeSize: Qt.size(512, 288) }
            }
            XmbGlyph {
                visible: !slot.game
                badge: col.badges
                name: slot.entry && !slot.game ? slot.entry.icon || "folder" : ""
                size: (col.badges ? 62 : 72) + (col.badges ? 64 : 52) * slot.lit
                tone: 0.58 + 0.1 * slot.lit
                x: col.centre - width / 2; y: slot.drop - height / 2
            }
            XmbWords {
                id: name
                lit: slot.lit
                opacity: (dim + (1 - dim) * lit) * col.wordsLit * (slot.entry && col.cross.said(slot.entry.enabled) === false ? 0.5 : 1)
                x: col.centre + (col.tall ? 164 : 104)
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
