import QtQuick
import Mudos

// The cross bar: categories across, and each one's entries in a column down
// from it. What moves it is three numbers: `pos`, the category under the
// cross; each column's own `at` (XmbColumn); and `depth`, how far into
// folders and pages the player is. Every icon and word is placed from those,
// so the row, the column that leaves and the one that arrives go together.
FocusScope {
    id: bar
    property var categories: []             // [{ name, icon, model, tall, badges, empty }]
    property int cat: 0
    property var levels: []                 // open folders: [{ name, model, made }]
    property bool opened: false             // a page is open from the chosen entry, in a folder's place
    property string openedName: ""
    property real rest: opened || levels.length ? 0 : 1      // the other categories: gone while something is open
    Behavior on rest { XmbSlide { } }
    readonly property var level: levels.length ? levels[levels.length - 1] : null
    property int made: 0                    // (itemAt does not say when a column comes)
    readonly property var column: made < 1 ? null : level ? folders.itemAt(levels.length - 1) : columns.itemAt(cat)
    readonly property var current: column ? column.current : null
    property string runningId: ""
    signal activated(var entry)
    signal options(var entry)
    signal leave()                          // B with no folder open

    property bool settled: false            // (the first place it takes is not a move)
    Component.onCompleted: Qt.callLater(() => bar.settled = true)
    property real pos: cat
    Behavior on pos { enabled: bar.settled; XmbSlide { } }
    property real depth: levels.length + (opened ? 1 : 0)
    Behavior on depth { enabled: bar.settled; XmbSlide { } }
    readonly property real inward: 262      // how far a folder pushes what it is in

    function choose(i) {
        if (i < 0 || i >= categories.length || i === cat) return
        closeAll()
        Sounds.play(i > cat ? "space-right" : "space-left")
        cat = i
    }
    function openFolder(f) {
        const at = levels.length
        if (at >= folders.count) return
        folders.itemAt(at).show(f)
        levels = levels.concat([f])
    }
    function closeFolder() { if (levels.length) levels = levels.slice(0, -1) }
    function closeAll() { levels = [] }
    // A title or subtitle may be a function: words that change without a new list.
    function said(words) { return typeof words === "function" ? words() : words }
    function titleOf(e) { return e ? (said(e.title) || (e.game ? e.game.title : "")) : "" }
    function linesOf(e) {
        if (!e) return ""
        if (e.subtitle !== undefined) return [said(e.subtitle), e.detail].filter(x => x).join("\n")
        const g = e.game
        if (!g) return e.detail || ""
        const busy = Busy.text("install:" + g.id) || Busy.text("favourite:" + g.id)
        if (busy) return busy
        if (runningId === g.id) return qsTr("Paused")
        return [Format.madeFor(g), g.lastPlayed ? qsTr("Played %1").arg(Format.ago(g.lastPlayed)) : ""].filter(x => x).join("\n")
    }
    function press() {
        if (!current) return
        if (said(current.enabled) === false) { Sounds.play("denied"); return }
        Sounds.play("confirm")
        if (current.folder) openFolder(current.folder); else activated(current)
    }

    Keys.onPressed: (event) => {
        const up = event.key === Qt.Key_Up, down = event.key === Qt.Key_Down
        if (up || down) {
            if (column && column.step(up ? -1 : 1)) Sounds.play("move")
            else if (!event.isAutoRepeat) Sounds.play("edge")
            event.accepted = true
        } else if (event.key === Qt.Key_Left) {
            if (level) { Sounds.play("back"); closeFolder() } else choose(cat - 1)
            event.accepted = true
        } else if (event.key === Qt.Key_Right) {
            if (!level) choose(cat + 1)
            else if (current && current.folder) press()
            event.accepted = true
        } else if (Buttons.is(event, Buttons.a) && current) { press(); event.accepted = true }
        else if (event.key === Buttons.y && current) { options(current); event.accepted = true }
        else if (Buttons.is(event, Buttons.b)) { if (level) { Sounds.play("back"); closeFolder() } else leave(); event.accepted = true }
    }

    // ---- across --------------------------------------------------------------
    Repeater {
        model: bar.categories
        Item {
            id: spot
            required property var modelData
            required property int index
            readonly property real off: index - bar.pos
            readonly property real near: Math.max(-1, Math.min(1, off))
            readonly property real lit: 1 - Math.abs(near)
            readonly property real into: Math.min(1, bar.depth)
            // Level with the chosen one's, and a little further off than from
            // each other. In a folder the rest close up and the chosen one leads.
            x: 566 + off * (200 - 12 * into) + near * (10 - 19 * into) - lit * into * bar.inward - Math.max(0, bar.depth - 1) * bar.inward * lit
            y: 291 + 6 * into * (1 - lit)
            z: lit
            opacity: lit * Math.max(0, Math.min(1, 2 - bar.depth)) + (1 - lit) * bar.rest * (off < 0 && off > -1.5 ? 1 - into : 1)
            visible: opacity > 0.01 && x > -80 && x < bar.width + 80
            XmbGlyph {
                size: 80 + 32 * spot.lit
                x: -width / 2; y: -height / 2
                name: spot.modelData.icon
                tone: 0.40 + 0.15 * spot.lit
            }
            Text {
                y: 60 - height / 2
                x: -width / 2
                opacity: Math.max(0, spot.lit * 1.6 - 0.6) * (1 - spot.into)
                text: spot.modelData.name
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall + 1
                font.weight: Font.Medium
            }
            TapHandler { enabled: bar.levels.length === 0; margin: 50; onTapped: { Ui.touchMode = true; bar.choose(spot.index) } }
        }
    }

    // ---- down ----------------------------------------------------------------
    Repeater {
        id: columns
        onItemAdded: bar.made++
        model: bar.categories.length
        XmbColumn {
            required property int index
            readonly property var of: bar.categories[index] || ({})
            readonly property real off: index - bar.pos
            cross: bar
            width: bar.width
            height: bar.height
            model: of.model || []
            tall: !!of.tall
            badges: !!of.badges
            shown: Math.abs(off) < 1
            opacity: Math.max(0, 1 - Math.abs(off) * 1.15) * Math.max(0, Math.min(1, 2 - bar.depth))
            wordsLit: Math.max(0, 1 - bar.depth * 1.5)
            behind: Math.min(1, bar.depth)
            centre: 566 + off * 210 - bar.depth * bar.inward
            Text {
                visible: parent.count === 0
                x: parent.centre + 104
                y: 505 - height / 2
                opacity: parent.wordsLit
                text: parent.of.empty || qsTr("Nothing here yet")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
            }
        }
    }
    Repeater {   // folders, one in another
        id: folders
        model: 4
        XmbColumn {
            id: folder
            required property int index
            readonly property real off: bar.depth - 1 - index      // 0: the open one
            property var of: ({})
            function show(f) {
                const old = of
                of = Object.assign({}, f, { model: f.make ? f.make() : f.model })
                put(0)
                if (old.make && old.model && old.model.destroy) Qt.callLater(() => old.model.destroy())
            }
            cross: bar
            width: bar.width
            height: bar.height
            inner: true
            behind: Math.max(0, Math.min(1, off))
            model: of.model || []
            tall: !!of.tall
            property real held: index < bar.levels.length ? 1 : 0     // (a page may be open where it was)
            Behavior on held { XmbSlide { } }
            shown: off > -1 && off < 2 && held > 0.01
            opacity: held * (off < 0 ? Math.max(0, 1 + off * 1.3) : Math.max(0, Math.min(1, 2 - off)))
            wordsLit: Math.max(0, 1 - Math.max(0, off) * 1.5)
            centre: 566 - Math.max(0, off) * bar.inward
            Text {
                visible: parent.count === 0
                x: parent.centre + 104
                y: 525 - height / 2
                opacity: parent.wordsLit
                text: qsTr("Nothing here yet")
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
            }
        }
    }

    // ---- into ----------------------------------------------------------------
    readonly property var outer: depth < 0.01 ? null : levels.length + (opened ? 1 : 0) < 2 ? columns.itemAt(cat) : folders.itemAt(levels.length + (opened ? 1 : 0) - 2)
    Text {   // what is open, under its icon
        visible: opacity > 0.01
        opacity: Math.max(0, Math.min(1, bar.depth * 2 - 1))
        width: 250
        x: 304 - width / 2
        y: (bar.outer ? bar.outer.chosenY + (bar.outer.tall ? 94 : 70) : 575)
        horizontalAlignment: Text.AlignHCenter
        text: bar.opened ? bar.openedName : bar.level ? bar.level.name : ""
        textFormat: Text.PlainText
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        font.weight: Font.Medium
        wrapMode: Text.WordWrap
        maximumLineCount: 2
        elide: Text.ElideRight
    }
    XmbGlyph {   // the way back
        visible: opacity > 0.01
        opacity: Math.max(0, Math.min(1, bar.depth * 2 - 1))
        name: "back"
        size: 34
        tone: 0.85
        x: (bar.level && bar.level.tall && !bar.opened ? 410 : 444) - width / 2      // clear of the pictures beside it
        y: (bar.outer ? bar.outer.chosenY : 505) - height / 2
    }
}
