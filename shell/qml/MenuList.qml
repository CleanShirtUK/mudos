import QtQuick
import QtQuick.Effects
import Mudos

// A vertical list of actions navigated with the d-pad; A runs the selected one.
// items: [{text, detail?, enabled?, danger?, action: function}], and
// headings ({heading: "Console"}) the selection steps over. busy: what the
// row is doing since it was pressed ("Turning Wi-Fi off…", from Busy): shown
// in place of its text, with dots, and presses do nothing until it is done.
ListView {
    id: list
    property var items: []
    property int rowHeight: 84
    property bool onBlade: false
    // On a Blades guide sheet (OBS-03): the rows follow its curved edge,
    // x = width - bulge * t² down the sheet `curveRef` (t from -1 to 1).
    // Each row ends `curveClear` short of the edge's metal strip beside it
    // (PanelSurface.spineX: its true inner curve, wherever the list sits on
    // the sheet), so its highlight, rule and right-aligned detail never
    // reach the strip, and its text is set along the same curve. Off unless
    // a sheet is given.
    property Item curveRef: null
    property real curveBulge: 22
    property real curveClear: 24
    // Where the list sits on the sheet. Bound to x and y when it is the
    // sheet's own child (every guide sheet's list): mapToItem() alone is
    // read once, before anchoring places the list, and left the curve 0.
    readonly property real curveTop: !curveRef ? 0 : parent === curveRef ? y
                                     : (y, height, curveRef.height, mapToItem(curveRef, 0, 0).y)
    readonly property real curveLeft: !curveRef ? 0 : parent === curveRef ? x
                                      : (x, width, curveRef.width, mapToItem(curveRef, 0, 0).x)
    readonly property bool curveSpine: !!curveRef && typeof curveRef.spineX === "function"
    function curveT2(yInList) {
        if (!curveRef || curveBulge <= 0 || curveRef.height <= 0) return 0
        const half = curveRef.height / 2
        const t = Math.max(-1, Math.min(1, (curveTop + yInList - half) / half))
        return t * t
    }
    // How much shorter than the list the row at y must be.
    function curveInset(yInList) {
        if (!curveRef) return 0
        if (curveSpine)
            return Math.max(0, curveLeft + width - (curveRef.spineX(curveTop + yInList) - curveClear))
        return curveBulge * curveT2(yInList)
    }
    // How far the row's words step right, following the curve: most at the
    // middle of the sheet, none at its top and foot. Only for a list that
    // reaches the curve; one far from it (Controls) keeps a straight margin.
    readonly property bool curveNear: !!curveRef && (!curveSpine
        || curveLeft + width >= curveRef.spineX(curveRef.height / 2) - curveClear - 2 * curveBulge)
    function curveShift(yInList) { return curveNear ? curveBulge * (1 - curveT2(yInList)) : 0 }
    readonly property var selected: items[currentIndex] || null
    // No menu on the bare wallpaper (docs/themes/README.md): one that is not on a
    // panel gets one of its own, which its selection bends. `backed: false`
    // where something beside the list (not under it) already backs it.
    property bool backed: true
    readonly property bool onPanel: {
        if (!backed) return true   // it was told so: nothing to look up
        for (let p = parent; p; p = p.parent) {
            if (p.backsContent) return true
            const kids = p.parent ? p.parent.children : []
            // (Not its own panel: that asks this very question.)
            for (let i = 0; i < kids.length; i++) if (kids[i] && kids[i] !== ownBacking && kids[i].backs === p) return true
        }
        return false
    }
    // Its panel goes in its parent, or beside it when that is a positioner
    // (Column, Row: it would be laid out as one of their items).
    // One inside another (a Column in a Row) goes beside the outermost.
    readonly property Item backingHost: {
        let host = parent
        while (host && typeof host.forceLayout === "function") host = host.parent
        return host
    }
    // Where its own parent sits in that one: read step by step, so the panel
    // follows when any of them moves.
    readonly property point backingOffset: {
        let x = 0, y = 0
        for (let p = parent; p && p !== backingHost; p = p.parent) { x += p.x; y += p.y }
        return Qt.point(x, y)
    }
    Backing {
        id: ownBacking
        parent: list.backingHost
        offset: list.backingOffset
        target: list
        lensOwner: list
        wanted: list.ownPanel
        padding: 0   // the panel is the list's own box: the rows sit inset in it
        targetHeight: Math.min(list.height, list.contentHeight + list.topMargin + list.bottomMargin)
    }
    readonly property bool ownPanel: backed && items.length > 0 && !onPanel && !onBlade && Theme.bareWallpaper
    // Room inside its own panel, all round, so the rows (and the selection's
    // rim) sit well clear of the panel's edge.
    readonly property real inner: ownPanel ? 20 : 0
    topMargin: inner
    bottomMargin: inner
    leftMargin: inner
    rightMargin: inner
    onInnerChanged: contentX = -inner
    EdgeFade {
        id: listFade
        parent: list.backingHost
        offset: list.backingOffset
        target: list
        topInset: list.inner + (list.showSticky ? Math.max(0, list.stickyHeight + list.stickyOffset) : 0)
        topFadeHeight: list.hasTopOverflow ? 36 : 0
        bottomInset: list.hasBottomOverflow ? list.inner : 0
        fadeHeight: list.hasBottomOverflow ? 48 : 0
    }
    Item {
        id: pinnedBar
        parent: list.backingHost
        x: list.x + list.backingOffset.x + list.inner
        y: list.y + list.backingOffset.y + list.inner
        width: Math.max(0, list.width - 2 * list.inner)
        height: list.stickyHeight
        z: list.z + 2
        visible: list.visible && list.showSticky
        opacity: list.opacity
        clip: true
        Text {
            x: 28 + list.curveShift(list.inner + list.stickyHeight / 2)
            y: list.stickyOffset + list.stickyHeight - height - 8
            text: list.pinnedHeading ? list.pinnedHeading.heading : ""
            color: list.onBlade ? "#444b51" : Theme.accentText
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
            font.capitalization: Font.AllUppercase
            font.letterSpacing: 1.5
        }
    }
    readonly property real stickyHeight: 56
    readonly property real scrollTop: contentY - originY + topMargin
    readonly property bool hasTopOverflow: scrollTop > 2
    readonly property bool hasBottomOverflow: contentHeight + originY - contentY - topMargin > band + 2
    readonly property var headingOffsets: {
        const out = []
        let y = 0
        for (let i = 0; i < items.length; i++) {
            const it = items[i]
            const isH = !!(it && it.heading)
            if (isH) out.push({ index: i, heading: it.heading, y: y })
            y += (isH ? 56 : list.rowHeight) + list.spacing
        }
        return out
    }
    readonly property int activeHeadingIdx: {
        const offs = headingOffsets
        let found = -1
        for (let i = 0; i < offs.length; i++) {
            if (offs[i].y <= scrollTop + 1) found = i
            else break
        }
        return found
    }
    readonly property var pinnedHeading: activeHeadingIdx >= 0 ? headingOffsets[activeHeadingIdx] : null
    readonly property var nextHeading: activeHeadingIdx >= 0 && activeHeadingIdx + 1 < headingOffsets.length ? headingOffsets[activeHeadingIdx + 1] : null
    readonly property bool showSticky: !!pinnedHeading && scrollTop > pinnedHeading.y + 1
    readonly property real stickyOffset: (showSticky && nextHeading && (nextHeading.y - scrollTop) < stickyHeight)
        ? Math.max(-stickyHeight, (nextHeading.y - scrollTop) - stickyHeight) : 0
    layer.enabled: list.showSticky || list.hasTopOverflow || list.hasBottomOverflow
    layer.effect: MultiEffect {
        maskEnabled: true
        maskSource: listFade
        maskThresholdMin: 0.5
        maskSpreadAtMin: 1.0
    }
    MoreBelow { view: list; drop: list.ownPanel ? 0 : 14; color: list.onBlade ? "#1a2024" : Theme.text }
    // Scrolled with room under pinned headings and smooth edge fades.
    highlightRangeMode: ListView.NoHighlightRange
    readonly property real band: height - topMargin - bottomMargin
    function reveal() {
        if (height <= 0 || currentIndex < 0) return
        scroll.stop()               // where it was going may be another set of rows
        if (!itemAtIndex(currentIndex)) positionViewAtIndex(currentIndex, ListView.Contain)
        const cur = itemAtIndex(currentIndex)
        if (!cur) return
        let hasHeadingAbove = false
        for (let i = currentIndex - 1; i >= 0; i--) {
            if (isHeading(i)) { hasHeadingAbove = true; break }
        }
        const topPad = (hasHeadingAbove && !isHeading(currentIndex - 1)) ? (list.stickyHeight + 16) : 0
        const prev = itemAtIndex(currentIndex - 1), next = itemAtIndex(currentIndex + 1)
        let from = prev ? prev.y : cur.y, to = next ? next.y + next.height : cur.y + cur.height
        if (to - from > band) { from = cur.y; to = cur.y + cur.height }
        const top = contentY + topMargin
        let y = top
        if (from < top + topPad) y = from - topPad
        else if (to > top + band) {
            y = to - band
            for (let i = 0; i <= currentIndex; i++) {
                const it = itemAtIndex(i)
                if (it && it.y >= y - 0.5) { y = it.y; break }
            }
        }
        const lowest = originY - topMargin
        const highest = Math.max(lowest, originY + contentHeight + bottomMargin - height)
        y = Math.max(lowest, Math.min(highest, y - topMargin))
        if (Math.abs(y - contentY) > 0.5) { scroll.to = y; scroll.restart() }
    }
    NumberAnimation { id: scroll; target: list; property: "contentY"; duration: Theme.fast; easing.type: Easing.OutCubic
        // The list's length was a guess until its rows were made: look again.
        onFinished: if (list.currentItem && !list.currentItem.shown) list.reveal() }
    onBandChanged: Qt.callLater(reveal)
    // Pages rebuild `items` whenever what a row shows changes (a status, a
    // live sensor every few seconds). The model is only the row count, and
    // each row reads its entry from `items`, so a rebuild refreshes the rows
    // in place: the list is reset (rows recreated, scrolled to the top, then
    // animated back to the selection, which looked like the menu jumping)
    // only when the number of rows changes.
    onItemsChanged: {
        const at = keeper.follow(items, currentIndex)
        following = true
        if (model === items.length) { currentIndex = at; following = false; return }
        model = items.length
        currentIndex = at
        following = false
        scroll.stop()
        positionViewAtIndex(currentIndex, ListView.Contain)
        skipHeading(1)
        Qt.callLater(reveal)        // Contain knows nothing of the margins
    }
    Component.onCompleted: { model = items.length; skipHeading(1); keeper.see(items[currentIndex]) }
    RowKeeper { id: keeper }
    property bool following: false          // the rows moved it, not the player
    property alias settle: keeper.settle    // see RowKeeper
    // Never rest on a heading: go on the way the selection was moving (or
    // back, at either end).
    property int lastIndex: 0
    function isHeading(i) { return !!(items[i] && items[i].heading) }
    function skipHeading(dir) {
        if (!isHeading(currentIndex)) return
        let i = currentIndex
        while (isHeading(i) && i + dir >= 0 && i + dir < items.length) i += dir
        if (isHeading(i)) { i = currentIndex; while (isHeading(i) && i - dir >= 0 && i - dir < items.length) i -= dir }
        if (!isHeading(i)) currentIndex = i
    }
    onCurrentIndexChanged: {
        if (isHeading(currentIndex)) skipHeading(currentIndex >= lastIndex ? 1 : -1)
        lastIndex = currentIndex
        if (!following) keeper.chose(items[currentIndex])
        Qt.callLater(reveal)
    }
    // Up/down step over headings; at either end the key goes on to the
    // layout (to its tab bar, say), as a plain list's would.
    function step(dir) {
        for (let i = currentIndex + dir; i >= 0 && i < items.length; i += dir)
            if (!isHeading(i)) return i
        return -1
    }
    implicitHeight: contentHeight + topMargin + bottomMargin
    interactive: true
    boundsBehavior: Flickable.StopAtBounds
    spacing: 6
    currentIndex: 0
    keyNavigationEnabled: false      // step() does it, over headings
    highlightMoveDuration: Theme.fast
    // Liquid glass: one lens that flows from row to row (FlowLens), not a
    // selection that blinks from one row to the next.
    readonly property bool flowing: Theme.gel.material === "liquid" && !onBlade
    highlightFollowsCurrentItem: !flowing
    highlight: flowing ? lensComponent : null
    Component {
        id: lensComponent
        FlowLens {
            target: list.currentItem
            live: list.activeFocus && !!list.currentItem && !list.isHeading(list.currentIndex)
            z: 0
            radius: Theme.radius
            refraction: 46
            aberration: 0.8
            tint: Theme.fade(list.selected && list.selected.danger ? Theme.bad : Theme.accent, 0.38)
            opacity: live ? 1 : 0
        }
    }
    clip: true

    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Up || event.key === Qt.Key_Down) {
            const i = step(event.key === Qt.Key_Up ? -1 : 1)
            if (i >= 0) { currentIndex = i; Sounds.play("move"); event.accepted = true }
            else if (!event.isAutoRepeat) Qt.callLater(() => { if (list.activeFocus) Sounds.play("edge") })
            return
        }
        const item = selected
        if (item && item.busy && (Buttons.is(event, Buttons.a) || event.key === Buttons.x && item.alternate
                                  || (event.key === Qt.Key_Left || event.key === Qt.Key_Right) && item.adjust)) {
            event.accepted = true
            return
        }
        if (item && item.enabled !== false) {
            if ((event.key === Qt.Key_Left || event.key === Qt.Key_Right) && item.adjust) {
                item.adjust(event.key === Qt.Key_Left ? -1 : 1)
                Sounds.play("slider")
                event.accepted = true
                return
            }
            if (event.key === Buttons.x && item.alternate) {
                item.alternate()
                event.accepted = true
                return
            }
        }
        if (Buttons.is(event, Buttons.a)) {
            if (keeper.tooSoon()) event.accepted = true
            else if (item && item.enabled !== false && item.action) {
                Sounds.play("confirm")
                item.action()
                event.accepted = true
            } else if (item && item.enabled === false) {
                Sounds.play("denied")   // greyed: it says why
                event.accepted = true
            }
        }
    }

    delegate: Rectangle {
        id: row
        required property int index
        readonly property var modelData: list.items[index] || ({})
        readonly property bool current: ListView.isCurrentItem && list.activeFocus
        readonly property bool heading: !!modelData.heading
        readonly property real inset: list.curveInset(y - list.contentY + height / 2)
        readonly property real shift: list.curveShift(y - list.contentY + height / 2)
        width: list.width - 2 * list.inner - inset
        // Rows cascade in with a page that opens (Liquid).
        Choreo { id: rowEnter; target: row; kinds: ["enter"]; distance: 60 }
        transform: [rowEnter.shift]
        opacity: (modelData.busy ? 0.6 : modelData.enabled === false ? 0.45 : 1) * rowEnter.fade
        // A heading shows only with the row under it (never alone at the foot).
        readonly property bool shown: Ui.fits(y, height + (heading && index < list.count - 1 ? list.spacing + list.rowHeight : 0),
                                              list.contentY + list.topMargin, list.band)
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        height: heading ? 56 : list.rowHeight
        radius: Theme.radius
        color: "transparent"
        Text {
            visible: row.heading && !(list.showSticky && list.pinnedHeading && list.pinnedHeading.index === row.index)
            anchors { left: parent.left; leftMargin: 28 + row.shift; bottom: parent.bottom; bottomMargin: 8 }
            text: row.modelData.heading || ""
            color: list.onBlade ? "#444b51" : Theme.accentText
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
            font.capitalization: Font.AllUppercase
            font.letterSpacing: 1.5
        }
        Gel {
            anchors.fill: parent
            radius: Theme.radius
            visible: row.current && !list.onBlade && !list.flowing
            tint: row.modelData.danger ? Theme.bad : Theme.accent
        }
        Rectangle {
            anchors.fill: parent
            visible: row.current && list.onBlade
            radius: 4
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: "#f5ffffff" }
                GradientStop { position: 0.64; color: "#98ffffff" }
                GradientStop { position: 1; color: "#18ffffff" }
            }
        }
        Rectangle {
            visible: list.onBlade && !row.heading && row.index < list.count - 1
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 1
            color: "#40000000"
        }

        Rectangle {   // how far a slider is ({level: 0 to 1}), along the foot of its row
            visible: row.modelData.level !== undefined && !row.heading
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 28 + row.shift; rightMargin: 28; bottomMargin: 8 }
            height: 6; radius: 3
            color: list.onBlade ? "#38000000" : Theme.fade(Theme.text, 0.16)
            Rectangle {
                width: parent.width * Math.max(0, Math.min(1, row.modelData.level || 0))
                height: parent.height; radius: 3
                color: list.onBlade ? "#3f7f16" : Theme.accent
                Behavior on width { NumberAnimation { duration: Theme.fast } }
            }
        }
        Column {
            visible: !row.heading
            anchors { left: parent.left; leftMargin: 28 + row.shift
                      right: swatchDot.visible ? swatchDot.left : detailText.left; rightMargin: 20; verticalCenter: parent.verticalCenter }
            Text {
                width: parent.width
                text: row.modelData.busy || row.modelData.text || ""
                textFormat: Text.PlainText
                color: list.onBlade ? (row.modelData.danger ? "#86291e" : "#1a2024")
                                    : row.current ? Theme.selectedText : row.modelData.danger ? Theme.bad : Theme.text
                style: row.current && !list.onBlade ? Text.Raised : Text.Normal
                styleColor: Theme.emboss
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                font.weight: row.current ? Font.DemiBold : Font.Normal
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Theme.textSmall   // smaller is not readable: then it ends in "…"
                elide: Text.ElideRight
            }
            Text {
                width: parent.width
                visible: !!row.modelData.subtitle
                text: row.modelData.subtitle || ""
                textFormat: Text.PlainText
                color: list.onBlade ? "#444b51" : row.current ? Theme.selectedTextDim : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
            }
        }
        // A value not known yet ({pending: true}): a placeholder line there.
        Placeholder {
            visible: !!row.modelData.pending && !row.heading
            shape: "line"
            anchors { right: parent.right; rightMargin: 28; verticalCenter: parent.verticalCenter }
            width: 72
            height: 12
        }
        BusyDots {
            visible: !!row.modelData.busy && !row.heading
            anchors { right: parent.right; rightMargin: 28; verticalCenter: parent.verticalCenter }
            transformOrigin: Item.Right
            scale: 0.6
        }
        Rectangle {   // optional colour swatch dot ({swatch: "#rrggbb"}) left of detail text
            id: swatchDot
            visible: !row.heading && !row.modelData.pending && !row.modelData.busy && !!row.modelData.swatch
            anchors { right: detailText.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
            width: 18; height: 18; radius: 9
            color: row.modelData.swatch || "transparent"
            border.width: 1.5
            border.color: list.onBlade ? "#50000000" : Theme.fade(Theme.text, 0.35)
        }
        Text {
            id: detailText
            anchors { right: parent.right; rightMargin: 28; verticalCenter: parent.verticalCenter }
            width: Math.min(implicitWidth, parent.width * 0.45)
            visible: !row.heading && !row.modelData.pending && !row.modelData.busy
            text: row.modelData.detail || ""
            textFormat: Text.PlainText
            color: list.onBlade ? "#444b51" : row.current ? Theme.selectedTextDim : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.85)
            horizontalAlignment: Text.AlignRight
            elide: Text.ElideRight
        }
        TapHandler {
            onTapped: {
                if (row.heading) return
                Ui.touchMode = true
                list.currentIndex = row.index
                list.forceActiveFocus()
                if (!row.modelData.busy && row.modelData.enabled !== false && row.modelData.action) row.modelData.action()
            }
        }
    }
}
