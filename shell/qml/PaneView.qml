import QtQuick
import Mudos

// The one layout of every hard-edged menu, list and grid: categories on a pane
// down the left under the area's name, and what is in the open one on the
// right under its own. Moving onto a category opens it at once. What goes in
// and comes back is Nav's to say; Up from the top goes on to the bar.
//   PaneView { title: "Settings"; rows: [{ key, text }]; at: "network"; heading: "Network"; ... }
// Its content sits in the right pane, whose left edge and first row are `area`.
FocusScope {
    id: view
    property string title: ""
    property var rows: []
    property string at: ""
    property string heading: ""
    property string detail: ""
    property var hints: []
    property bool still: false        // the left pane only says where this is
    property bool over: false         // over a running game: no backdrop of its own
    property bool backLeaves: false   // B goes back from the right pane too
    property bool hintsOn: true
    property var onBack: null         // what B does first in the right pane: true if it did something
    signal opened(string key)
    signal tapped(string key)         // `still`: a category touched
    default property alias content: body.data
    readonly property alias slot: body
    // Blades: two tiers on one blade (Nav.tiers). The categories, with what is
    // in the open one beside them; going in, that takes the blade (`deep`,
    // until the player comes back out). `info`: what there is to know about the
    // chosen row (BladePanel), beside a list half as wide. `tabs`: no first
    // tier, the categories are along the top (the in-game menu).
    property bool deep: false
    property bool tabs: false
    property var info: null
    property bool halved: false
    property real side: still && !Ui.laid(width) ? 120 : 36      // a page's margin, or a blade's
    readonly property bool wide: Theme.bladed && (still || deep || tabs || !rows.length)
    readonly property bool tabbed: Theme.bladed && tabs && rows.length > 1
    readonly property real paneTop: Theme.barHeight + (tabbed ? 96 : 24)
    readonly property real paneWidth: width - 2 * side
    readonly property real catsWidth: Math.round(paneWidth * 0.38)
    readonly property rect area: !Theme.bladed ? Qt.rect(480, 204, width - 552, height - 204 - Theme.footHeight)
        : wide ? Qt.rect(side, paneTop, halved ? Math.round(paneWidth * 0.5) - 24 : paneWidth, height - Theme.footHeight - paneTop - 12)
        : Qt.rect(side + catsWidth + 36, paneTop, paneWidth - catsWidth - 36, height - Theme.footHeight - paneTop - 12)
    property bool awaited: false       // asked for its categories before it had any (the Store's)
    onInsideChanged: if (inside && !awaited) deep = true
    onRowsChanged: if (awaited && rows.length) { awaited = false; if (activeFocus) Qt.callLater(toCategories) }
    readonly property bool inside: body.activeFocus
    // One tier gives way to the other in place, with a quick fade.
    property real shown: 1
    onDeepChanged: if (Theme.bladed && !still) came.restart()
    NumberAnimation { id: came; target: view; property: "shown"; from: 0; to: 1; duration: Motion.settleTime; easing.type: Motion.curve }
    readonly property int current: rows.findIndex(r => r.key === at)
    function enter() { body.forceActiveFocus() }
    function toCategories() {
        awaited = Theme.bladed && !still && !tabs && !rows.length
        if (awaited) deep = false
        if (!still && rows.length) { deep = false; cats.forceActiveFocus() }
    }
    Keys.onPressed: (event) => {
        if (!tabbed || event.key !== Buttons.lt && event.key !== Buttons.rt) return
        turn(event.key === Buttons.lt ? -1 : 1)
        event.accepted = true
    }
    function turn(by) {
        const to = rows[current + by]
        if (to) { Sounds.play("chip"); opened(to.key); Qt.callLater(enter) } else Sounds.play("edge")
    }

    component Title: Text {
        y: Theme.bladed ? Theme.barHeight - 18 - height : 120
        textFormat: Text.PlainText
        color: Theme.barText
        style: Theme.bladed ? Text.Raised : Text.Normal
        styleColor: Qt.rgba(0, 0, 0, 0.4)
        font.family: Theme.headingFont
        font.pixelSize: Theme.textLarge
        font.weight: Theme.headingWeight
        elide: Text.ElideRight
    }
    FocusScope {
        id: body
        focus: true
        // Lists in here open their rows in place (MenuList.tree).
        readonly property bool growsLists: true
        readonly property real footRoom: 12
        property var menu: null
        x: view.area.x
        y: view.area.y
        width: view.area.width
        height: view.area.height
        opacity: view.shown
        Keys.onPressed: (event) => {
            if (Buttons.is(event, Buttons.b) && view.onBack && view.onBack()) { event.accepted = true; return }
            if (view.still || !view.rows.length) return
            if (Nav.goesOut(event) && !(view.backLeaves && Buttons.is(event, Buttons.b))) {
                if (event.isAutoRepeat && event.key === Qt.Key_Left) { event.accepted = true; return }
                Sounds.play("back"); view.toCategories(); event.accepted = true
            }
        }
    }
    Title { visible: !Theme.bladed || view.wide; x: Theme.bladed ? view.side + 24 : 504; width: Math.max(0, view.width - 96 - x - (more.visible ? more.width + 24 : 0) - (Theme.bladed ? 360 : 0)); text: view.tabbed ? view.title : !Theme.bladed || view.still || !view.title ? view.heading : view.title + "  ›  " + view.heading; id: headingTitle }
    Text {
        id: more
        visible: text !== "" && (!Theme.bladed || view.wide)
        x: Theme.bladed ? headingTitle.x + Math.min(headingTitle.implicitWidth, headingTitle.width) + 32 : parent.width - 96 - width
        y: Theme.bladed ? Theme.barHeight - 24 - height : 129
        width: Math.min(implicitWidth, 640)
        text: view.detail
        textFormat: Text.PlainText
        color: Theme.bladed ? Theme.barText : Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        elide: Text.ElideRight
    }
    Rectangle {
        visible: !Theme.bladed
        y: Theme.barHeight
        width: 456
        height: parent.height - y - (view.hintsOn || view.still ? Theme.footHeight : 0)
        color: Theme.surface
        Rectangle { visible: Theme.hard; x: 456; width: Theme.edge; height: parent.height; color: Theme.rule }
    }
    Title {   // (a game's name may take more lines: the categories start under it)
        id: areaTitle
        visible: !view.wide; x: Theme.bladed ? view.side + 24 : 48; width: Theme.bladed ? view.width - 420 : 384; text: view.title
        wrapMode: Theme.bladed ? Text.NoWrap : Text.Wrap
        maximumLineCount: Theme.bladed ? 1 : 4
        readonly property real more: lineCount > 1 ? contentHeight * (1 - 1 / lineCount) : 0
    }
    ListView {   // Blades: the categories along the top, the open one first
        id: strip
        visible: view.tabbed
        x: view.side; y: Theme.barHeight + 20
        width: view.paneWidth
        height: 60
        orientation: ListView.Horizontal
        interactive: false
        clip: true
        spacing: 56
        model: view.tabbed ? view.rows.length : 0
        currentIndex: view.current
        highlightRangeMode: ListView.StrictlyEnforceRange
        preferredHighlightBegin: 24
        preferredHighlightEnd: 24
        highlightMoveDuration: Theme.normal
        delegate: Text {
            required property int index
            readonly property bool on: index === view.current
            height: strip.height
            verticalAlignment: Text.AlignVCenter
            // Those going off at the end fade with it.
            opacity: on ? 1 : Math.max(0, Math.min(0.72, (strip.width - (x + width - strip.contentX)) / 200))
            text: (view.rows[index] || {}).text || ""
            textFormat: Text.PlainText
            color: on ? Theme.text : Theme.textDim
            font.weight: on ? Font.Bold : Font.Normal
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody + 3
            TapHandler { onTapped: { Ui.touchMode = true; view.opened(view.rows[index].key) } }
        }
    }
    BladePanel {
        opacity: view.shown
        visible: view.wide && view.halved && !!info
        x: view.side + Math.round(view.paneWidth * 0.5) + 24
        y: view.paneTop
        width: view.paneWidth - x + view.side
        height: view.area.height
        info: view.info
    }
    BladeGroove {   // beside the categories, running into the open one
        visible: Theme.bladed && !view.wide && view.rows.length > 0
        x: cats.x; y: cats.y
        z: 1
        width: cats.width + 14; height: cats.height
        readonly property real rowTop: view.current * (cats.rowHeight + cats.spacing) - cats.contentY
        from: rowTop - 2; to: rowTop + cats.rowHeight + 1
    }
    ListView {
        id: cats
        opacity: view.shown
        readonly property int rowHeight: Theme.bladed ? 70 : 72
        visible: !view.wide
        x: Theme.bladed ? view.side : 24
        y: Theme.bladed ? view.paneTop : 204 + Math.round(areaTitle.more)
        width: Theme.bladed ? view.catsWidth : 408 + Theme.chosenLift
        height: parent.height - y - Theme.footHeight - (Theme.bladed ? 12 : 0)
        clip: true
        spacing: 4
        bottomMargin: Theme.bladed ? 0 : 24
        boundsBehavior: Flickable.StopAtBounds
        keyNavigationEnabled: false
        model: view.rows.length
        cacheBuffer: 2000
        highlightFollowsCurrentItem: false
        highlight: Theme.glassy ? slider : null
        Component {
            id: slider
            FlowLens { target: cats.currentItem; live: cats.activeFocus; slab: true; radius: Theme.radius; tint: Theme.accent; z: 0 }
        }
        // A name too long for its line takes two.
        function heightOf(i) { return Theme.bladed || catFont.advanceWidth((view.rows[i] || {}).text || "") <= 360 ? rowHeight : rowHeight + 36 }
        FontMetrics { id: catFont; font.family: Theme.headingFont; font.pixelSize: Theme.textBody; font.weight: Theme.labelWeight }
        function follow() {
            const i = view.current
            if (i < 0) return
            currentIndex = i
            let top = 0
            for (let k = 0; k < i; k++) top += heightOf(k) + spacing
            const tall = heightOf(i), room = height - bottomMargin
            if (top < contentY) contentY = Math.max(0, i === 0 ? 0 : top)
            else if (top + tall > contentY + room) contentY = top + tall - room
        }
        Behavior on contentY { enabled: cats.activeFocus; NumberAnimation { duration: Theme.fast } }
        Connections { target: view; function onCurrentChanged() { cats.follow() } }
        onHeightChanged: follow()
        Component.onCompleted: follow()
        delegate: Item {
            id: cat
            required property int index
            readonly property var entry: view.rows[index] || ({})
            readonly property bool on: index === view.current
            readonly property bool lit: on && cats.activeFocus
            width: Theme.bladed ? cats.width : 408
            height: cats.heightOf(index)
            ChosenBlock { visible: !Theme.bladed; anchors.fill: parent; chosen: cat.lit && !Theme.glassy; inUse: cat.on && !cat.lit }
            BladeLight { visible: Theme.bladed && cat.on; opacity: cat.lit ? 1 : 0.35; anchors.fill: parent }
            BladeRule { visible: Theme.bladed && cat.index !== view.current && cat.index !== view.current - 1; width: parent.width - 16; anchors { bottom: parent.bottom; bottomMargin: -4 } }
            Icon { id: mark; visible: Theme.bladed && !!cat.entry.icon; x: 20; anchors.verticalCenter: parent.verticalCenter; name: cat.entry.icon || ""; size: 36; color: "#ffffff"; opacity: 0.95 }
            Text {
                x: mark.visible ? 76 : 24
                width: parent.width - x - 24
                anchors.verticalCenter: parent.verticalCenter
                text: cat.entry.text || ""
                textFormat: Text.PlainText
                color: cat.lit ? Theme.selectedText : cat.on || Theme.bladed ? Theme.text : Theme.textDim
                font.family: Theme.headingFont
                font.pixelSize: Theme.textBody
                font.weight: Theme.labelWeight
                wrapMode: Theme.bladed ? Text.NoWrap : Text.WordWrap
                maximumLineCount: Theme.bladed ? 1 : 2
                elide: Text.ElideRight
            }
            TapHandler {
                onTapped: {
                    Ui.touchMode = true
                    if (view.still) { view.tapped(cat.entry.key); return }
                    if (!cat.on) view.opened(cat.entry.key)
                    view.enter()
                }
            }
        }
        Keys.onPressed: (event) => {
            if (event.key === Qt.Key_Up || event.key === Qt.Key_Down) {
                const to = view.rows[view.current + (event.key === Qt.Key_Up ? -1 : 1)]
                if (to) { Sounds.play("move"); view.opened(to.key); event.accepted = true }
                else if (event.key === Qt.Key_Down) { if (!event.isAutoRepeat) Sounds.play("edge"); event.accepted = true }
            } else if (Nav.goesIn(event)) {
                Sounds.play(event.key === Qt.Key_Right ? "move" : "confirm"); view.enter(); event.accepted = true
            } else if (!Nav.tiers && event.key === Qt.Key_Left) event.accepted = true
        }
    }
    HintBar {
        visible: view.hintsOn && hints.length > 0 && !docked
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: rise; bottomMargin: rise }
        z: 5
        areas: Theme.panes && !(Theme.bladed && view.over)
        inset: Math.max(56, view.side)
        hints: cats.activeFocus ? [{ button: "a", text: qsTr("Open") }, { button: "b", text: view.backLeaves ? qsTr("Back to game") : qsTr("Back") }] : view.tabbed && view.hints.length ? view.hints.concat([{ button: view.over ? "bumpers" : "triggers", text: qsTr("Change list") }]) : view.hints
    }
}
