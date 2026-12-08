import QtQuick
import QtQuick.Effects
import Mudos

// A cross of icons and lists: categories run across, the chosen category's
// entries run down through it. The selected entry sits just under the icon
// row and the ones before it above, so the row always marks where you are.
// A folder opens in place; B (or left) closes it.
//
// categories: [{ name, icon, model, empty? }]: model is an array of entries
// or a GameFilter (its games become entries). An entry:
//   { title, subtitle?, icon?, game?, folder?: { name, icon, make() }, ... }
// folder.make() returns the folder's model; the bar destroys a made QObject
// when the folder closes.
FocusScope {
    id: bar
    property var categories: []
    property int cat: 0
    property var levels: []                 // open folders: [{ name, icon, model }]
    readonly property var level: levels.length ? levels[levels.length - 1] : null
    readonly property var current: list.currentItem ? list.currentItem.entry : null
    readonly property real rowY: 300        // centre of the icon row
    readonly property real anchorX: 520     // centre of the chosen column
    readonly property real selectedTop: 440 // top of the selected entry
    signal activated(var entry)
    signal options(var entry)
    signal leave()                          // B with no folder open

    // Where each category was left, so coming back finds the same entry.
    property var marks: ({})
    function choose(i) {
        if (i < 0 || i >= categories.length || i === cat) return
        const m = Object.assign({}, marks); m[cat] = list.currentIndex; marks = m
        closeAll()
        cat = i
        list.currentIndex = Math.min(marks[i] || 0, Math.max(0, list.count - 1))
        list.positionViewAtIndex(list.currentIndex, ListView.Beginning)
    }
    function openFolder(f) {
        const model = f.make ? f.make() : f.model
        levels = levels.concat([{ name: f.name, icon: f.icon || "folder", model: model, made: !!f.make,
                                  back: list.currentIndex }])
        list.currentIndex = 0
    }
    function closeFolder() {
        if (!levels.length) return
        const top = levels[levels.length - 1]
        levels = levels.slice(0, -1)
        list.currentIndex = top.back
        list.positionViewAtIndex(top.back, ListView.Beginning)
        if (top.made && top.model && top.model.destroy) Qt.callLater(() => top.model.destroy())
    }
    function closeAll() { while (levels.length) closeFolder() }
    function titleOf(e) { return e ? (e.title || (e.game ? e.game.title : "")) : "" }

    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Left) { if (level) closeFolder(); else choose(cat - 1); event.accepted = true }
        else if (event.key === Qt.Key_Right) { if (!level) choose(cat + 1); event.accepted = true }
        else if (Buttons.is(event, Buttons.a) && current) {
            if (current.folder) openFolder(current.folder); else activated(current)
            event.accepted = true
        } else if (event.key === Buttons.y && current) { options(current); event.accepted = true }
        else if (Buttons.is(event, Buttons.b)) { if (level) closeFolder(); else leave(); event.accepted = true }
    }

    // ---- the icon row -------------------------------------------------------
    Item {
        id: icons
        anchors.fill: parent
        opacity: bar.level ? 0 : 1
        Behavior on opacity { NumberAnimation { duration: Theme.normal } }
        Repeater {
            model: bar.categories
            Item {
                id: catItem
                required property var modelData
                required property int index
                readonly property bool chosen: index === bar.cat
                property real size: chosen ? 128 : 92
                width: size; height: size
                x: bar.anchorX + (index - bar.cat) * 220 - width / 2
                    + (index < bar.cat ? -60 : 0)           // room for the chosen column's name
                y: bar.rowY - height / 2
                opacity: chosen ? 1 : 0.55
                Behavior on x { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
                Behavior on size { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
                Behavior on opacity { NumberAnimation { duration: Theme.normal } }
                Image {
                    id: catIcon
                    anchors.fill: parent
                    source: "qrc:/qt/qml/Mudos/icons/" + catItem.modelData.icon + ".svg"
                    sourceSize: Qt.size(256, 256)
                    smooth: true
                    layer.enabled: catItem.chosen
                    layer.effect: MultiEffect { shadowEnabled: true; shadowColor: "white"; shadowBlur: 0.8
                                                shadowHorizontalOffset: 0; shadowVerticalOffset: 0; shadowOpacity: 0.7 }
                }
                Text {
                    visible: catItem.chosen
                    anchors { horizontalCenter: parent.horizontalCenter; top: parent.bottom; topMargin: 14 }
                    text: catItem.modelData.name
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    style: Text.Raised; styleColor: Theme.emboss
                }
            }
        }
    }
    // An open folder stands where the row was.
    Row {
        visible: opacity > 0
        opacity: bar.level ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.normal } }
        x: bar.anchorX - 64
        y: bar.rowY - 64
        spacing: 28
        Image {
            width: 128; height: 128
            source: bar.level ? "qrc:/qt/qml/Mudos/icons/" + bar.level.icon + ".svg" : ""
            sourceSize: Qt.size(256, 256)
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: bar.level ? bar.level.name : ""
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textTitle
            font.weight: Font.Light
            style: Text.Raised; styleColor: Theme.emboss
        }
    }

    // ---- the chosen column ---------------------------------------------------
    ListView {
        id: list
        focus: true
        x: bar.anchorX - 104
        width: parent.width - x - Theme.margin
        height: parent.height
        model: bar.level ? bar.level.model : (bar.categories[bar.cat] ? bar.categories[bar.cat].model : [])
        interactive: false
        keyNavigationEnabled: true
        highlightRangeMode: ListView.StrictlyEnforceRange
        preferredHighlightBegin: bar.selectedTop
        preferredHighlightEnd: bar.selectedTop + 130
        highlightMoveDuration: Theme.normal
        cacheBuffer: 800
        onModelChanged: if (currentIndex >= count) currentIndex = Math.max(0, count - 1)

        delegate: Item {
            id: entryItem
            required property int index
            required property var model
            readonly property var entry: model.modelData !== undefined ? model.modelData : ({ game: model.game })
            readonly property bool chosen: ListView.isCurrentItem
            readonly property int offset: index - list.currentIndex
            width: list.width
            height: 130
            // Before the selection: above the icon row. After it: clear of the
            // selection's larger size.
            transform: Translate {
                y: entryItem.offset < 0 ? -190 : entryItem.offset > 0 ? 40 : 0
                Behavior on y { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
            }
            opacity: chosen ? 1 : offset < 0 ? Math.max(0, 0.7 - (-offset - 1) * 0.25) : Math.max(0, 0.85 - offset * 0.08)
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }

            Item {
                id: tile
                x: 0
                anchors.verticalCenter: parent.verticalCenter
                width: 208; height: 117
                scale: entryItem.chosen ? 1.2 : 0.9
                transformOrigin: Item.Left
                Behavior on scale { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
                GameArt {
                    visible: !!entryItem.entry.game
                    anchors.fill: parent
                    kind: "hero"
                    art: entryItem.entry.game ? entryItem.entry.game.art : ({})
                    title: ""
                    provider: entryItem.entry.game ? entryItem.entry.game.provider : ""
                }
                Image {
                    visible: !entryItem.entry.game
                    anchors.centerIn: parent
                    width: 96; height: 96
                    source: entryItem.entry.game ? "" : "qrc:/qt/qml/Mudos/icons/" + (entryItem.entry.icon || "folder") + ".svg"
                    sourceSize: Qt.size(192, 192)
                }
            }
            Column {
                anchors { left: tile.right; leftMargin: entryItem.chosen ? 76 : 36; verticalCenter: parent.verticalCenter }
                width: parent.width - 320
                spacing: 6
                Behavior on anchors.leftMargin { NumberAnimation { duration: Theme.normal } }
                Text {
                    width: parent.width
                    text: bar.titleOf(entryItem.entry)
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: entryItem.chosen ? Theme.textLarge : Theme.textBody
                    elide: Text.ElideRight
                    layer.enabled: entryItem.chosen
                    layer.effect: MultiEffect { shadowEnabled: true; shadowColor: "white"; shadowBlur: 0.6
                                                shadowHorizontalOffset: 0; shadowVerticalOffset: 0; shadowOpacity: 0.55 }
                }
                Text {
                    width: parent.width
                    visible: entryItem.chosen && text !== ""
                    text: {
                        const e = entryItem.entry
                        if (e.subtitle !== undefined) return [e.subtitle, e.detail].filter(x => x).join("  ·  ")
                        const g = e.game
                        if (!g) return e.detail || ""
                        if (bar.runningId === g.id) return "Paused"
                        const parts = [Format.sourceName(g)]
                        if (g.lastPlayed) parts.push("Played " + Format.ago(g.lastPlayed))
                        return parts.join("  ·  ")
                    }
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    elide: Text.ElideRight
                }
            }
        }
    }
    property string runningId: ""

    Text {   // nothing in this column
        visible: list.count === 0
        x: bar.anchorX - 64
        y: bar.selectedTop + 40
        text: bar.level ? "Nothing here yet" : ((bar.categories[bar.cat] || {}).empty || "Nothing here yet")
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }
}
