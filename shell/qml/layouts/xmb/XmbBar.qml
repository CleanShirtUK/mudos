import QtQuick
import QtQuick.Effects
import Mudos

// Faithful PS3-style XMB (Cross Media Bar):
// Categories run horizontally across `rowY`, the active category's entries run
// vertically along `anchorX` with the selected item cleanly below the category
// label, previous items cleanly above the icon bar (never overlapping), and
// subsequent items cascading below without colliding with the footer hints.
FocusScope {
    id: bar
    property var categories: []
    property int cat: 0
    property var levels: []                 // open folders: [{ name, icon, model, back, made }]
    readonly property var level: levels.length ? levels[levels.length - 1] : null
    readonly property var current: list.currentItem ? list.currentItem.entry : null
    readonly property real rowY: 280        // vertical center of horizontal category bar
    readonly property real anchorX: 520     // horizontal center of active column
    readonly property real selectedTop: 430 // top of the active vertical item (below category label)
    property string runningId: ""
    signal activated(var entry)
    signal options(var entry)
    signal leave()                          // B with no folder open

    property var marks: ({})

    function snapSelection() {
        if (list.count > 0 && list.currentIndex >= 0)
            list.positionViewAtIndex(list.currentIndex, ListView.SnapPosition)
    }

    function choose(i) {
        if (i < 0 || i >= categories.length || i === cat) return
        const m = Object.assign({}, marks); m[cat] = list.currentIndex; marks = m
        closeAll()
        Sounds.play(i > cat ? "space-right" : "space-left")
        cat = i
        list.currentIndex = Math.min(marks[i] || 0, Math.max(0, list.count - 1))
        Qt.callLater(snapSelection)
    }
    function openFolder(f) {
        const model = f.make ? f.make() : f.model
        levels = levels.concat([{ name: f.name, icon: f.icon || "folder", model: model, made: !!f.make,
                                  back: list.currentIndex }])
        list.currentIndex = 0
        Qt.callLater(snapSelection)
    }
    function closeFolder() {
        if (!levels.length) return
        const top = levels[levels.length - 1]
        levels = levels.slice(0, -1)
        list.currentIndex = Math.min(top.back, Math.max(0, list.count - 1))
        Qt.callLater(snapSelection)
        if (top.made && top.model && top.model.destroy) Qt.callLater(() => top.model.destroy())
    }
    function closeAll() { while (levels.length) closeFolder() }
    // A title or subtitle may be a function: words that change without a new list.
    function said(words) { return typeof words === "function" ? words() : words }
    function titleOf(e) { return e ? (said(e.title) || (e.game ? e.game.title : "")) : "" }

    Component.onCompleted: Qt.callLater(snapSelection)

    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Left) { if (level) closeFolder(); else choose(cat - 1); event.accepted = true }
        else if (event.key === Qt.Key_Right) { if (!level) choose(cat + 1); event.accepted = true }
        else if (Buttons.is(event, Buttons.a) && current) {
            if (current.folder) openFolder(current.folder); else activated(current)
            event.accepted = true
        } else if (event.key === Buttons.y && current) { options(current); event.accepted = true }
        else if (Buttons.is(event, Buttons.b)) { if (level) closeFolder(); else leave(); event.accepted = true }
    }

    // ---- horizontal category bar (strictly aligned at rowY) -----------------
    Item {
        id: icons
        anchors.fill: parent
        z: 5
        opacity: bar.level ? 0 : 1
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
        Repeater {
            model: bar.categories
            Item {
                id: catItem
                required property var modelData
                required property int index
                readonly property bool chosen: index === bar.cat
                property real size: chosen ? 112 : 84
                width: size; height: size
                // Symmetric horizontal spacing around anchorX like authentic XMB
                x: bar.anchorX + (index - bar.cat) * 196 - width / 2
                y: bar.rowY - height / 2
                opacity: chosen ? 1.0 : Math.max(0.28, 0.62 - Math.abs(index - bar.cat) * 0.1)
                Behavior on x { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
                Behavior on size { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
                Behavior on opacity { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
                Image {
                    id: catIcon
                    anchors.fill: parent
                    source: "qrc:/qt/qml/Mudos/icons/" + catItem.modelData.icon + ".svg"
                    sourceSize: Qt.size(224, 224)
                    smooth: true
                    layer.enabled: catItem.chosen
                    layer.effect: MultiEffect { shadowEnabled: true; shadowColor: "white"; shadowBlur: 0.75
                                                shadowHorizontalOffset: 0; shadowVerticalOffset: 0; shadowOpacity: 0.65 }
                }
                Text {
                    visible: catItem.chosen
                    anchors { horizontalCenter: parent.horizontalCenter; top: parent.bottom; topMargin: 12 }
                    text: catItem.modelData.name
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    font.weight: Font.Medium
                    style: Text.Raised; styleColor: Theme.emboss
                }
            }
        }
    }

    // ---- PS3-style breadcrumb header when inside a folder -------------------
    Item {
        z: 5
        anchors.fill: parent
        visible: opacity > 0.01
        opacity: bar.level ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }

        // Dimmed parent category icon to the left
        Image {
            x: bar.anchorX - 244
            y: bar.rowY - 40
            width: 80; height: 80
            opacity: 0.45
            source: bar.categories[bar.cat] ? "qrc:/qt/qml/Mudos/icons/" + bar.categories[bar.cat].icon + ".svg" : ""
            sourceSize: Qt.size(160, 160)
        }
        Text {
            x: bar.anchorX - 140
            y: bar.rowY - 22
            text: "‹"
            color: Theme.textDim
            opacity: 0.6
            font.family: Theme.font
            font.pixelSize: 38
        }
        Row {
            x: bar.anchorX - 56
            y: bar.rowY - 56
            spacing: 24
            Image {
                width: 112; height: 112
                source: bar.level ? "qrc:/qt/qml/Mudos/icons/" + bar.level.icon + ".svg" : ""
                sourceSize: Qt.size(224, 224)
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
    }

    // ---- vertical column of items (clipped cleanly above HintBar) -----------
    ListView {
        id: list
        focus: true
        z: 2
        x: bar.anchorX - 104
        y: 0
        width: parent.width - x - Theme.margin
        height: parent.height - 96
        clip: true
        model: bar.level ? bar.level.model : (bar.categories[bar.cat] ? bar.categories[bar.cat].model : [])
        interactive: false
        keyNavigationEnabled: true
        snapMode: ListView.SnapToItem
        highlightRangeMode: ListView.StrictlyEnforceRange
        preferredHighlightBegin: bar.selectedTop
        preferredHighlightEnd: bar.selectedTop + 120
        highlightMoveDuration: Motion.moveTime
        cacheBuffer: 600
        layer.enabled: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: listFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        onModelChanged: {
            if (currentIndex >= count) currentIndex = Math.max(0, count - 1)
            Qt.callLater(bar.snapSelection)
        }
        onCountChanged: if (count > 0 && currentIndex < 0) { currentIndex = 0; Qt.callLater(bar.snapSelection) }

        delegate: Item {
            id: entryItem
            required property int index
            required property var model
            readonly property var entry: model.modelData !== undefined ? model.modelData : ({ game: model.game })
            readonly property bool chosen: ListView.isCurrentItem
            readonly property int offset: index - list.currentIndex
            width: list.width
            height: 120
            // Previous items lift cleanly ABOVE the horizontal category row (rowY=280, top=224).
            // Next items sit cleanly BELOW the selected row with breathing room.
            transform: Translate {
                y: entryItem.offset < 0 ? -248 : entryItem.offset > 0 ? 28 : 0
                Behavior on y { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
            }
            // Only show at most 1-2 items above the bar (fading out cleanly before top edge)
            // and cascade items below without clutter.
            opacity: chosen ? 1.0
                   : offset === -1 ? 0.58
                   : offset < -1 ? 0.0
                   : Math.max(0.0, 0.78 - (offset - 1) * 0.14)
            visible: opacity > 0.01
            Behavior on opacity { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }

            Item {
                id: tile
                x: 0
                anchors.verticalCenter: parent.verticalCenter
                width: 208; height: 112
                scale: entryItem.chosen ? 1.12 : 0.84
                transformOrigin: Item.Center
                Behavior on scale { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
                Rounded {
                    visible: !!entryItem.entry.game
                    anchors.fill: parent
                    radius: 8
                    GameArt {
                        anchors.fill: parent
                        kind: "hero"
                        art: entryItem.entry.game ? entryItem.entry.game.art : ({})
                        title: ""
                        provider: entryItem.entry.game ? entryItem.entry.game.provider : ""
                    }
                }
                Image {
                    visible: !entryItem.entry.game
                    anchors.centerIn: parent
                    width: 84; height: 84
                    source: entryItem.entry.game ? "" : "qrc:/qt/qml/Mudos/icons/" + (entryItem.entry.icon || "folder") + ".svg"
                    sourceSize: Qt.size(168, 168)
                }
            }
            Column {
                anchors { left: tile.right; leftMargin: entryItem.chosen ? 44 : 28; verticalCenter: parent.verticalCenter }
                width: parent.width - 280
                spacing: 5
                Behavior on anchors.leftMargin { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
                Text {
                    width: parent.width
                    text: bar.titleOf(entryItem.entry)
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: entryItem.chosen ? Theme.textLarge : Theme.textBody
                    font.weight: entryItem.chosen ? Font.Medium : Font.Normal
                    elide: Text.ElideRight
                    layer.enabled: entryItem.chosen
                    layer.effect: MultiEffect { shadowEnabled: true; shadowColor: "white"; shadowBlur: 0.55
                                                shadowHorizontalOffset: 0; shadowVerticalOffset: 0; shadowOpacity: 0.5 }
                }
                Text {
                    width: parent.width
                    visible: entryItem.chosen && text !== ""
                    text: {
                        const e = entryItem.entry
                        if (e.subtitle !== undefined) return Format.spaced([bar.said(e.subtitle), e.detail])
                        const g = e.game
                        if (!g) return e.detail || ""
                        const busy = Busy.text("install:" + g.id) || Busy.text("favourite:" + g.id)
                        if (busy) return busy
                        if (bar.runningId === g.id) return "Paused"
                        const parts = [Format.sourceName(g)]
                        if (g.lastPlayed) parts.push("Played " + Format.ago(g.lastPlayed))
                        return Format.spaced(parts)
                    }
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    elide: Text.ElideRight
                }
            }
        }
    }

    EdgeFade { id: listFade; target: list; fadeHeight: 110 }

    Text {
        visible: list.count === 0
        x: bar.anchorX - 64
        y: bar.selectedTop + 36
        text: bar.level ? "Nothing here yet" : ((bar.categories[bar.cat] || {}).empty || "Nothing here yet")
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }
}
