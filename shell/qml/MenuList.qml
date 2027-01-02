import QtQuick
import QtQuick.Effects
import Mudos
import "layouts/xmb" as Xmb

// A vertical list of actions navigated with the d-pad; A runs the selected one.
// items: [{text, icon?, detail?, enabled?, danger?, action: function}], and
// headings ({heading: "Console"}) the selection steps over. busy: what the
// row is doing since it was pressed ("Turning Wi-Fi off…", from Busy): shown
// in place of its text, with dots, and presses do nothing until it is done.
// inUse: this is the one in use (grey where the theme is hard-edged, a tick
// elsewhere). panel.options: what it can be set to, beside the list
// (DetailPanel): A and Right go into them.
ListView {
    id: list
    property var items: []
    property int rowHeight: Theme.row
    // The one thing a page is for (Play, Install): a block of its own, its
    // word large, standing out from the menu under it even when not chosen.
    property bool primary: false
    // Hard-edged, a form: each value beside its name, not at the row's end.
    property bool valuesBeside: false
    property bool grooved: false       // Blades: a groove beside it draws the lines round the chosen row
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
    // ---- hard-edged, in a page's right pane: everything in this one list ----
    // A row's choices open straight under it, set in, and push the rest down
    // (TreeRow); nothing is shown beside the list. `items` and `currentIndex`
    // stay those of the rows themselves: `sub` is where the player is in what
    // is open. Besides the fields above, a row may say: value (how it stands),
    // about (its one line), rows (more rows under it), body (a component of its
    // own under it), hint (what A does).
    readonly property Item pane: {
        if (!Theme.panes || primary || valuesBeside) return null
        for (let p = parent; p; p = p.parent) if (p.growsLists === true) return p
        return null
    }
    readonly property bool tree: pane !== null
    // ---- a page of the cross (XmbRow): its one list, the height of the screen ----
    // The chosen row is always at the same height and the others pass above
    // and below it, each placed from how far it is from `flowAt`.
    readonly property Item flowIn: {
        if (!Theme.crossed || primary) return null
        let down = y
        for (let p = parent; p; p = p.parent) {
            if (p.crossesLists === true) return down < 1 ? p : null
            if (p.backsContent === true) return null
            down += p.y
        }
        return null
    }
    readonly property bool flow: flowIn !== null
    property Item flowTellsOf: null
    function tellFlow() {       // the page: what is behind it may show between the rows
        const on = visible && flowIn ? flowIn : null
        if (flowTellsOf && flowTellsOf !== on) flowTellsOf.flowing = false
        flowTellsOf = on
        if (on) on.flowing = true
    }
    onFlowInChanged: Qt.callLater(tellFlow)
    onVisibleChanged: if (Theme.crossed) Qt.callLater(tellFlow)
    property real flowAt: currentIndex
    property bool flowStill: true
    Behavior on flowAt { enabled: list.flow && !list.flowStill; NumberAnimation { duration: Motion.reduced ? 0 : Motion.ms(480); easing.type: Easing.OutExpo } }
    property real flowTold: 0           // how tall what is said of the chosen one is
    property real flowMore: Math.max(0, flowTold - 92)
    Behavior on flowMore { enabled: !list.flowStill; NumberAnimation { duration: Motion.reduced ? 0 : Motion.ms(480); easing.type: Easing.OutExpo } }
    readonly property real flowTop: !flow ? 0 : 485 - flowIn.y   // the chosen row's top, in the list
    function flowPlace(o) {             // of a row `o` from it, from there
        return o >= 1 ? 164 + flowMore + (o - 1) * 80 : o >= 0 ? (164 + flowMore) * o
             : o >= -1 ? 175 * o : o >= -2 ? -175 + 91 * (o + 1) : -266 + 80 * (o + 2)
    }
    displayMarginBeginning: flow ? 700 : 0
    displayMarginEnd: flow ? 900 : 0
    Binding { target: list; property: "contentY"; when: list.flow; value: list.originY + list.flowAt * 80 - list.flowTop; restoreMode: Binding.RestoreNone }
    Timer { id: flowStart; interval: 60; running: list.flow; onTriggered: list.flowStill = false }
    property string openKey: ""
    property string openKid: ""
    property int sub: -1
    property var bodyHints: []         // of a row's own component, while it has the controller
    readonly property int openRow: openKey === "" ? -1 : items.findIndex(i => i && keyOf(i) === openKey)
    function keyOf(i) { return String(i.key !== undefined ? i.key : i.id || i.text || "") }
    function standing(i) {
        const p = i.panel || {}
        if (i.value !== undefined) return String(i.value)
        if (i.detail) return i.detail
        if (p.options && "current" in p) { const o = p.options.find(o => "value" in o && o.value === p.current); if (o) return o.text }
        if (i.enabled === false) return i.panel || i.action || i.rows ? qsTr("Unavailable") : ""
        return !i.option && p.facts && p.facts.length === 1 && p.facts[0].value ? p.facts[0].value : ""
    }
    // (`quiet`: its line is for the other layouts' side panel only.)
    function aboutOf(i) { if (i.quiet) return ""; const p = i.panel || {}; return i.about !== undefined ? i.about : i.subtitle || p.about || p.note || "" }
    function toggles(i) { return !!i.panel && !!i.panel.toggle }
    function opens(i) {
        if (!i || i.enabled === false || i.busy || toggles(i)) return false
        const p = i.panel || {}
        return !!(i.body || i.rows && i.rows.length || p.options && p.options.length
                  || !i.action && (p.qr || p.facts && p.facts.length > 1))
    }
    function choicesOf(i) {
        const p = i.panel || {}
        return (p.options || []).map(o => Object.assign({}, o, {
            option: true, sets: "value" in o && "current" in p, value: o.detail || "", inUse: "value" in o && "current" in p && o.value === p.current,
            action: o.rows || o.panel ? undefined : () => { if (o.action) o.action(); else if (p.pick && o.value !== p.current) p.pick(o.value) },
        })).concat(i.rows || [])
    }
    // What is open, a level set in under another: [{ item, depth, key }].
    readonly property var kids: {
        const top = openRow >= 0 ? items[openRow] : null
        if (!top || !opens(top)) return []
        const out = []
        for (const k of choicesOf(top)) {
            const key = keyOf(k)
            out.push({ item: k, depth: 1, key: key })
            if (openKid !== "" && key === openKid && opens(k)) for (const c of choicesOf(k)) out.push({ item: c, depth: 2, key: key + "/" + keyOf(c) })
        }
        return out
    }
    onKidsChanged: {
        if (sub >= kids.length) sub = kids.length - 1
        // What an open row was waiting for has come: on to the first of it.
        if (sub < 0 && openRow >= 0 && openRow === currentIndex && kids.length) sub = firstOf(0)
    }
    onOpenRowChanged: if (openRow < 0 && openKey !== "") shut()
    onSubChanged: if (tree) Qt.callLater(reveal)
    readonly property var lit: !tree ? selected : sub >= 0 && kids[sub] ? kids[sub].item : selected
    // What A does now, for the hints.
    readonly property string verb: {
        const i = lit
        if (!i || i.enabled === false) return ""
        if (i.edits) return setting ? qsTr("Confirm") : qsTr("Change")
        if (i.hint !== undefined && i.hint !== "") return i.hint || ""      // (null: nothing)
        if (i.option && !i.action) return qsTr("Open")
        if (i.option) return i.sets ? qsTr("Use") : qsTr("Select")
        if (toggles(i) || i.panel && i.panel.options && "current" in i.panel) return qsTr("Change")
        return opens(i) || i.opens ? qsTr("Open") : i.action ? qsTr("Select") : ""
    }
    onActiveFocusChanged: { if (activeFocus && pane && "menu" in pane) pane.menu = list; if (!activeFocus) settingKey = "" }
    // A level set where it stands (`adjust` with `edits`): A puts arrows round
    // it, and Left and Right change it until the button `edits` names (or the
    // other of A and B) says it is right.
    property string settingKey: ""
    readonly property bool setting: settingKey !== "" && !!lit && !!lit.edits && keyOf(lit) === settingKey
    // Where the row that opened was on screen, for it to be there again once
    // what was under it has gone.
    property real openAtY: NaN
    property real kidAtY: NaN
    property real backAtY: NaN
    function placeOf(n) { const c = itemAtIndex(currentIndex); return c && c.spanOf ? c.y + c.spanOf(n).y - contentY : NaN }
    function shut() {
        if (openRow >= 0 && openRow === currentIndex) { backAtY = openAtY; Qt.callLater(reveal) }
        openKey = ""; openKid = ""; sub = -1; bodyHints = []
    }
    function shutKid() { backAtY = kidAtY; sub = kids.findIndex(k => k.key === openKid); openKid = ""; Qt.callLater(reveal) }
    function firstOf(from) {
        const here = kids.slice(from)
        let i = here.findIndex(k => k.item.inUse)
        if (i < 0) i = here.findIndex(k => !k.item.heading && k.item.enabled !== false)
        return i < 0 ? -1 : from + i
    }
    function openItem(i) { if (openRow < 0) openAtY = placeOf(-1); openKid = ""; sub = -1; openKey = keyOf(i); sub = firstOf(0) }
    // Opens the row with this key, or the one in it: for a page opened at one.
    function openAt(key) {
        const at = items.findIndex(i => i && keyOf(i) === key)
        if (at < 0) return false
        currentIndex = at
        if (opens(items[at])) openItem(items[at])
        return true
    }
    function press() {
        const i = lit
        if (!i || i.heading || i.busy) return
        if (i.enabled === false) { Sounds.play("denied"); return }
        Sounds.play("confirm")
        if (i.edits) { settingKey = setting ? "" : keyOf(i); return }
        if (sub < 0) {
            if (toggles(i)) i.panel.pick(!i.panel.current)
            else if (openRow === currentIndex) shut()
            else if (opens(i)) openItem(i)
            else if (i.action) i.action()
            return
        }
        const k = kids[sub]
        if (k.depth === 1 && toggles(i)) i.panel.pick(!i.panel.current)
        else if (k.depth === 1 && opens(i)) {
            if (openKid === k.key) { shutKid(); return }
            if (openKid === "") kidAtY = placeOf(sub)
            else kidAtY = NaN
            openKid = ""
            openKid = k.key
            const at = kids.findIndex(x => x.key === k.key)
            sub = at
            const first = firstOf(at + 1)
            if (kids[first] && kids[first].depth === 2) sub = first
        } else if (i.action) {
            const over = !!i.option && "value" in i && !i.stays || !!i.closes
            // Chosen in a row that is itself under another: back to that one.
            if (over && k.depth === 2 && !i.closes) shutKid()
            else if (over) shut()
            i.action()
        }
    }
    function treeKey(event) {
        const up = event.key === Qt.Key_Up, down = event.key === Qt.Key_Down
        if (setting) {
            if (Nav.isSide(event)) { lit.adjust(event.key === Qt.Key_Left ? -1 : 1); Sounds.play("slider") }
            else if ((Buttons.is(event, Buttons.a) || Buttons.is(event, Buttons.b)) && !event.isAutoRepeat) { settingKey = ""; Sounds.play("confirm") }
            return !(event.key === Buttons.lb || event.key === Buttons.rb)
        }
        if ((up || down) && sub >= 0) {
            let i = sub + (up ? -1 : 1)
            while (kids[i] && kids[i].item.heading) i += up ? -1 : 1
            if (kids[i]) { sub = i; Sounds.play("move") }
            else if (!event.isAutoRepeat) Sounds.play("edge")
            return true
        }
        if (up || down) {
            const i = step(up ? -1 : 1)
            if (i < 0) { if (openRow >= 0) shut(); return false }
            if (openRow >= 0) { shut(); backAtY = NaN; forceActiveFocus() }
            currentIndex = i
            Sounds.play("move")
            return true
        }
        const i = lit
        // Blocks side by side in the row (`cells`): along them first.
        if (sub < 0 && i && i.cells && Nav.isSide(event)) {
            const to = i.at + (event.key === Qt.Key_Left ? -1 : 1)
            if (i.cells[to]) { shut(); i.move(to); Sounds.play("move"); return true }
            if (event.key === Qt.Key_Right) { if (!event.isAutoRepeat) Sounds.play("edge"); return true }
        }
        if (i && i.adjust && !i.edits && Nav.isSide(event)) {
            if (i.busy || i.enabled === false) return true
            i.adjust(event.key === Qt.Key_Left ? -1 : 1)
            Sounds.play("slider")
            return true
        }
        if (Nav.goesOut(event)) {
            if (openRow < 0) return false
            Sounds.play("back")
            if (sub >= 0 && kids[sub].depth === 2) shutKid()
            else shut()
            forceActiveFocus()
            return true
        }
        if (!Nav.tiers && event.key === Qt.Key_Right) {
            if (i && !i.busy && opens(i) && !(sub < 0 && openRow === currentIndex)) { press(); return true }
            return true
        }
        if (event.key === Buttons.x && i && i.alternate && !i.busy && i.enabled !== false) { i.alternate(); return true }
        if (Buttons.is(event, Buttons.a)) { if (!keeper.tooSoon()) press(); return true }
        return false
    }
    readonly property bool ownPanel: backed && items.length > 0 && !onPanel && !Theme.panes && Theme.bareWallpaper
    // Room inside its own panel, all round, so the rows (and the selection's
    // rim) sit well clear of the panel's edge.
    readonly property real inner: ownPanel ? 16 : 0
    readonly property real drop: 0
    readonly property real rowWidth: width - 2 * inner - Math.max(0, drop - inner)
    // With icons, every row's words start after them.
    readonly property bool iconed: items.some(i => i && i.icon)
    readonly property real textLeft: iconed ? 80 : 24
    // The values share a column, just past the longest name that has one:
    // never pushed to the far edge, and on the name's own line: a subtitle
    // runs under both.
    readonly property real valueX: {
        if (Theme.panes) return 0
        let words = 200, value = 0
        for (const i of items) {
            if (!i || i.heading || !(i.detail || i.pending || i.inUse)) continue
            words = Math.max(words, rowFont.advanceWidth(i.text || ""))
            value = Math.max(value, i.detail ? smallFont.advanceWidth(i.detail) + (i.swatch ? 30 : 0) + (i.inUse ? 34 : 0) : i.inUse ? 26 : 72)
        }
        return Math.min(textLeft + words + 56, rowWidth - 24 - Math.min(value + 4, rowWidth * 0.5))
    }
    // A row whose words do not fit before that column pushes its own value on.
    function valueXFor(i) {
        // Hard-edged: at the end of the row.
        if (Theme.panes && valuesBeside) return Math.min(textLeft + rowFont.advanceWidth(i.text || "") + 56, rowWidth * 0.6)
        const end = i.detail || (i.inUse ? qsTr("In use") : "")
        if (Theme.panes) return rowWidth - 24 - (end ? Math.min(Math.ceil(smallFont.advanceWidth(end)) + 2, rowWidth * 0.5) + (i.swatch ? 30 : 0) : 72)
        const words = rowFont.advanceWidth(i.text || "")
        if (textLeft + words * 0.94 + 24 <= valueX) return valueX   // set a touch smaller instead
        const value = i.detail ? smallFont.advanceWidth(i.detail) + (i.swatch ? 30 : 0) : 72
        return Math.max(valueX, Math.min(textLeft + words + 32, rowWidth - 28 - value))
    }
    // A second line needs a taller row (not where a list is made to fit).
    function rowHeightOf(i) { return i && i.subtitle && rowHeight >= Theme.row ? Math.max(rowHeight, 96) : rowHeight }
    FontMetrics { id: rowFont; font.family: Theme.headingFont; font.pixelSize: Theme.textBody; font.weight: Theme.labelWeight }
    FontMetrics { id: smallFont; font.family: Theme.font; font.pixelSize: Theme.textSmall }
    // Off the controller its row keeps a plain mark: where you are (System's
    // sections, while their settings are chosen from).
    property bool marks: false
    // The player is choosing from its options, beside it (DetailPanel).
    property bool choosing: false
    function enterOptions() {
        const i = selected
        if (!i || i.enabled === false || i.busy || !i.panel || !i.panel.options || !i.panel.options.length) return false
        for (let p = parent; p; p = p.parent) if (typeof p.enterOptions === "function") return p.enterOptions(list)
        return false
    }
    topMargin: flow ? flowTop : inner
    bottomMargin: flow ? 2000 : tree ? height >= contentHeight + inner - 1 ? 0 : pane.footRoom || 0 : Math.max(inner, drop, Theme.chosenLift)     // (its last row's shadow)
    leftMargin: inner
    rightMargin: inner
    onInnerChanged: contentX = -inner
    EdgeFade {
        id: listFade
        parent: list.backingHost
        offset: list.backingOffset
        target: list
        topInset: list.inner + (list.showSticky ? Math.max(0, list.stickyHeight + list.stickyOffset) : 0)
        topFadeHeight: !list.tree && list.hasTopOverflow && !Theme.panes ? 36 : 0
        bottomInset: list.hasBottomOverflow ? list.inner : 0
        fadeHeight: list.hasBottomOverflow && !Theme.panes ? 48 : 0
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
            x: 24
            y: list.stickyOffset + list.stickyHeight - height - 8
            text: list.pinnedHeading ? list.pinnedHeading.heading : ""
            color: Theme.accentText
            font.family: Theme.labelFont
            font.pixelSize: Theme.textSmall
            font.weight: Theme.panes ? Theme.labelWeight : Theme.headingWeight
            font.capitalization: Theme.labelCaps
            font.letterSpacing: Theme.labelSpacing
        }
    }
    readonly property real stickyHeight: 56
    readonly property real scrollTop: contentY - originY + topMargin
    readonly property bool hasTopOverflow: !flow && scrollTop > 2
    readonly property bool hasBottomOverflow: !flow && contentHeight + originY - contentY - topMargin > band + 2
    readonly property var headingOffsets: {
        const out = []
        let y = 0
        for (let i = 0; i < items.length; i++) {
            const it = items[i]
            const isH = !!(it && it.heading)
            if (isH) out.push({ index: i, heading: it.heading, y: y })
            y += (isH ? 56 : list.rowHeightOf(it)) + list.spacing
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
    readonly property bool showSticky: !tree && !flow && !!pinnedHeading && scrollTop > pinnedHeading.y + 1
    readonly property real stickyOffset: (showSticky && nextHeading && (nextHeading.y - scrollTop) < stickyHeight)
        ? Math.max(-stickyHeight, (nextHeading.y - scrollTop) - stickyHeight) : 0
    layer.enabled: list.showSticky || !Theme.panes && (list.hasTopOverflow || list.hasBottomOverflow)
    layer.effect: MultiEffect {
        maskEnabled: true
        maskSource: listFade
        maskThresholdMin: 0.5
        maskSpreadAtMin: 1.0
    }
    MoreBelow { view: list; hidden: list.tree || list.flow; drop: list.ownPanel ? 0 : 14; color: Theme.text }
    // Scrolled with room under pinned headings and smooth edge fades.
    highlightRangeMode: ListView.NoHighlightRange
    readonly property real band: height - topMargin - bottomMargin
    // All of what is open, if it fits, and always where the player is in it.
    function revealIn(cur) {
        const room = height - bottomMargin, span = cur.spanOf(sub), back = !isNaN(backAtY)
        let y = back ? cur.y + span.y - backAtY : contentY
        backAtY = NaN
        // (Taller than there is room for: its top, and left at that.)
        const into = (from, to) => { to = Math.min(to, from + room); if (from < y) y = from; else if (to > y + room) y = to - room }
        if (!back && cur.height <= room) into(cur.y, cur.y + cur.height)
        into(cur.y + span.y, cur.y + span.y + span.h)
        if (sub < 0 && step(1) < 0 && originY + contentHeight - cur.y <= room) y = Math.max(y, originY + contentHeight - room)   // the last: with what is told after it
        if (step(-1) < 0 && sub < 0) y = originY      // the first: with any heading over it
        const highest = Math.max(originY, originY + contentHeight - room)
        y = Math.max(originY, Math.min(highest, y))
        if (back) contentY = y
        else if (Math.abs(y - contentY) > 0.5) { scroll.to = y; scroll.restart() }
    }
    function reveal() {
        if (height <= 0 || currentIndex < 0 || !list || flow) return     // (or it is going)
        scroll.stop()               // where it was going may be another set of rows
        if (!itemAtIndex(currentIndex)) positionViewAtIndex(currentIndex, ListView.Contain)
        const cur = itemAtIndex(currentIndex)
        if (!cur) return
        if (tree && cur.settle) { cur.settle(); forceLayout() }     // as long as it now is, not as it was
        if (tree) { if (cur.spanOf) list.revealIn(cur); return }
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
        onFinished: if (list.tree || list.currentItem && !list.currentItem.shown) list.reveal() }
    onBandChanged: Qt.callLater(reveal)
    onContentHeightChanged: if (tree && !moving && !scroll.running) Qt.callLater(reveal)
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
        if (!flow) positionViewAtIndex(currentIndex, ListView.Contain)
        skipHeading(1)
        Qt.callLater(reveal)        // Contain knows nothing of the margins
    }
    Component.onCompleted: { model = (items || []).length; skipHeading(1); if (items) keeper.see(items[currentIndex]) }
    RowKeeper { id: keeper }
    property bool following: false          // the rows moved it, not the player
    property alias settle: keeper.settle    // see RowKeeper
    // Never rest on a heading: go on the way the selection was moving (or
    // back, at either end).
    property int lastIndex: 0
    function isHeading(i) { return !!(items && items[i] && items[i].heading) }
    function skipHeading(dir) {
        if (!items || !isHeading(currentIndex)) return
        let i = currentIndex
        while (isHeading(i) && i + dir >= 0 && i + dir < items.length) i += dir
        if (isHeading(i)) { i = currentIndex; while (isHeading(i) && i - dir >= 0 && i - dir < items.length) i -= dir }
        if (!isHeading(i)) currentIndex = i
    }
    onCurrentIndexChanged: {
        if (isHeading(currentIndex)) skipHeading(currentIndex >= lastIndex ? 1 : -1)
        lastIndex = currentIndex
        if (items && !following) keeper.chose(items[currentIndex])
        if (openKey !== "" && openRow !== currentIndex) shut()
        Qt.callLater(reveal)
    }
    // Up/down step over headings; at either end the key goes on to the
    // layout (to its tab bar, say), as a plain list's would.
    function step(dir) {
        for (let i = currentIndex + dir; i >= 0 && i < items.length; i += dir)
            if (!isHeading(i)) return i
        return -1
    }
    implicitHeight: flow ? contentHeight : contentHeight + topMargin + (tree ? 0 : bottomMargin)
    interactive: !flow
    boundsBehavior: Flickable.StopAtBounds
    spacing: flow ? 0 : tree ? 4 : 8
    cacheBuffer: tree ? 3000 : 320
    currentIndex: 0
    keyNavigationEnabled: false      // step() does it, over headings
    highlightMoveDuration: Theme.fast
    // Liquid glass: one lens that slides from row to row (FlowLens), not a
    // selection that blinks from one row to the next.
    readonly property bool flowing: Theme.gel.material === "liquid"
    highlightFollowsCurrentItem: !flowing
    highlight: flowing ? lensComponent : null
    Component {
        id: lensComponent
        FlowLens {
            id: lens
            target: list.currentItem
            live: list.activeFocus && !!list.currentItem && !list.isHeading(list.currentIndex)
                  && !(list.tree && list.currentItem.elsewhere)
            // In a tree, the line of the row that is lit, not all that is open under it.
            // Glass on a page; flat on a dialog or sheet, which is the glass.
            slab: list.tree || Theme.glassy && !list.onPanel
            sub: list.tree && list.currentItem ? line : null
            Item {
                id: line
                readonly property var at: list.tree && list.currentItem && list.currentItem.spanOf ? list.currentItem.spanOf(list.sub) : null
                parent: list
                visible: false
                x: at && at.x || 0; y: at ? at.y : 0
                width: at && at.w || list.width
                height: at ? at.h : 0
            }
            z: 0
            radius: Theme.radius
            tint: slab ? (list.selected && list.selected.danger && !list.tree ? Theme.bad : Theme.accent) : Theme.fade(list.selected && list.selected.danger ? Theme.bad : Theme.accent, list.primary ? 0.9 : 0.5)
            opacity: live ? 1 : 0
        }
    }
    clip: !flow

    Keys.onPressed: (event) => {
        if (list.tree) { if (list.treeKey(event)) event.accepted = true; return }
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
        if (event.key === Qt.Key_Right && item && !item.adjust && enterOptions()) { Sounds.play("move"); event.accepted = true; return }
        if (Buttons.is(event, Buttons.a)) {
            if (!keeper.tooSoon() && item && !item.action && enterOptions()) { Sounds.play("confirm"); event.accepted = true }
            else if (keeper.tooSoon()) event.accepted = true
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

    delegate: tree ? treeRow : flow ? flowRow : plainRow
    Component { id: flowRow; Xmb.XmbRow { } }
    Component { id: treeRow; TreeRow { } }
    Component {
    id: plainRow
    Rectangle {
        id: row
        required property int index
        readonly property var modelData: list.items[index] || ({})
        readonly property bool current: ListView.isCurrentItem && list.activeFocus
        readonly property bool heading: !!modelData.heading
        // Other themes say what is in use with a tick.
        readonly property string said: [modelData.detail || "", used && !Theme.hard && !(Theme.panes && modelData.detail) ? "\u2713" : ""].filter(x => x).join(" ")
        readonly property bool valued: !modelData.busy && !!(said || modelData.pending)
        readonly property bool filled: current
        readonly property bool dull: modelData.enabled === false
        readonly property bool used: !!modelData.inUse && !heading
        width: list.rowWidth
        z: current ? 1 : 0
        readonly property bool here: (list.marks || list.choosing) && ListView.isCurrentItem && !list.activeFocus && !heading
        // Chosen but greyed, hard-edged: only its words are faint.
        opacity: Theme.panes && !shown && !list.moving && !scroll.running ? 0 : modelData.busy ? 0.6 : dull ? (!current ? 0.45 : Theme.panes ? 1 : 0.6) : 1
        // A heading shows only with the row under it (never alone at the foot).
        readonly property bool shown: Ui.fits(y, height + (heading && index < list.count - 1 ? list.spacing + list.rowHeight : 0),
                                              list.contentY + list.topMargin, list.band)
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        height: heading ? 56 : list.rowHeightOf(modelData)
        readonly property real valueX: valued ? list.valueXFor(modelData) : list.valueX
        radius: Theme.radius
        color: "transparent"
        Text {
            visible: row.heading && !(list.showSticky && list.pinnedHeading && list.pinnedHeading.index === row.index)
            anchors { left: parent.left; leftMargin: 24; bottom: parent.bottom; bottomMargin: 8 }
            text: row.modelData.heading || ""
            color: Theme.accentText
            font.family: Theme.labelFont
            font.pixelSize: Theme.textSmall
            font.weight: Theme.panes ? Theme.labelWeight : Theme.headingWeight
            font.capitalization: Theme.labelCaps
            font.letterSpacing: Theme.labelSpacing
        }
        BladeRule { visible: Theme.bladed && !list.primary && !row.heading; width: parent.width; anchors { bottom: parent.bottom; bottomMargin: -5 } }
        Rectangle {   // the main action, not chosen
            anchors.fill: parent
            visible: list.primary && !row.filled
            radius: Theme.radius
            color: Theme.hard ? Theme.glass : Theme.fade(Theme.background, 0.78)
            border.width: Theme.hard ? Theme.edge : 2
            border.color: Theme.accent
        }
        Rectangle {   // where you are, not chosen
            anchors.fill: parent
            visible: row.here && !Theme.hard
            radius: Theme.radius
            color: Theme.fade(Theme.text, 0.14)
        }
        ChosenBlock {
            anchors { fill: parent; rightMargin: Theme.chosenLift }
            visible: !list.flowing
            chosen: row.filled
            inUse: row.here || row.used
            tint: row.modelData.danger && !Theme.panes ? Theme.bad : Theme.accent
        }
        Rectangle {   // how far a slider is ({level: 0 to 1}), along the foot of its row
            visible: row.modelData.level !== undefined && !row.heading
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 24; rightMargin: 24; bottomMargin: 8 }
            height: 6; radius: Theme.corner(3)
            color: Theme.fade(Theme.panes && row.current ? Theme.selectedText : Theme.text, Theme.panes ? 0.3 : 0.16)
            Rectangle {
                width: parent.width * Math.max(0, Math.min(1, row.modelData.level || 0))
                height: parent.height; radius: Theme.corner(3)
                color: !Theme.panes ? Theme.accent : row.current ? Theme.selectedText : Theme.text
                Behavior on width { NumberAnimation { duration: Theme.fast } }
            }
        }
        readonly property color ink: current && dull && Theme.panes ? Theme.fade(Theme.selectedText, 0.6) : current ? Theme.selectedText
            : modelData.danger && !Theme.panes ? Theme.bad : Theme.text   // hard: red beside the accent reads as chosen
        Icon {
            visible: !row.heading && !!row.modelData.icon
            x: 24
            anchors.verticalCenter: parent.verticalCenter
            name: row.modelData.icon || ""
            size: 34
            color: row.ink
        }
        // The middle of the name's line: where its value goes.
        readonly property real lineY: !modelData.subtitle ? height / 2 : words.y + nameText.y + nameText.height / 2
        Column {
            id: words
            visible: !row.heading
            x: list.textLeft
            anchors.verticalCenter: parent.verticalCenter
            readonly property real room: row.width - (row.modelData.busy ? 96 : 0) - 24 - x
            readonly property real nameRoom: !row.valued ? room
                : row.valueX - 24 - x
            width: room
            Text {
                id: nameText
                width: words.nameRoom
                text: row.modelData.busy || row.modelData.text || ""
                textFormat: Text.PlainText
                color: row.ink
                style: row.current ? Text.Raised : Text.Normal
                styleColor: Theme.emboss
                font.family: Theme.headingFont
                font.pixelSize: list.primary && !Theme.panes ? Theme.textLarge : Theme.textBody
                font.weight: Theme.panes ? Theme.labelWeight : list.primary ? Font.Bold : row.current || row.here ? Font.DemiBold : Font.Normal
                fontSizeMode: Theme.panes ? Text.FixedSize : Text.HorizontalFit
                minimumPixelSize: Theme.textSmall   // smaller is not readable: then it ends in "…"
                elide: Text.ElideRight
            }
            Text {
                width: parent.width
                visible: !!row.modelData.subtitle
                text: row.modelData.subtitle || ""
                textFormat: Text.PlainText
                color: row.filled ? Theme.selectedTextDim : Theme.hard && (row.here || row.used) ? Theme.text : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                fontSizeMode: Theme.panes ? Text.FixedSize : Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
            }
        }
        // A value not known yet ({pending: true}): a placeholder line there.
        Placeholder {
            visible: !!row.modelData.pending && !row.heading
            shape: "line"
            x: row.valueX
            y: row.lineY - height / 2
            width: 72
            height: 12
        }
        BusyDots {
            visible: !!row.modelData.busy && !row.heading
            anchors { right: parent.right; rightMargin: 24; verticalCenter: parent.verticalCenter }
            transformOrigin: Item.Right
            scale: 0.6
        }
        Rectangle {   // optional colour swatch dot ({swatch: "#rrggbb"}) left of detail text
            id: swatchDot
            visible: !row.heading && !row.modelData.pending && !row.modelData.busy && !!row.modelData.swatch
            x: row.modelData.detail ? row.valueX : row.width - 24 - width
            y: row.lineY - height / 2
            width: 18; height: 18; radius: 9
            color: row.modelData.swatch || "transparent"
            border.width: 1.5
            border.color: Theme.fade(Theme.text, 0.35)
        }
        Text {
            id: detailText
            x: row.valueX + (swatchDot.visible ? 30 : 0)
            y: row.lineY - height / 2
            width: parent.width - 24 - x
            visible: !row.heading && !row.modelData.pending && !row.modelData.busy
            text: row.said
            textFormat: Text.PlainText
            color: row.filled ? Theme.selectedTextDim : Theme.hard && (row.here || row.used) ? Theme.text : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            fontSizeMode: Theme.panes ? Text.FixedSize : Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.85)
            horizontalAlignment: Theme.panes && !list.valuesBeside ? Text.AlignRight : Text.AlignLeft
            elide: Text.ElideRight
        }
        TapHandler {
            onTapped: {
                if (row.heading) return
                Ui.touchMode = true
                list.currentIndex = row.index
                list.forceActiveFocus()
                if (row.modelData.busy || row.modelData.enabled === false) return
                if (row.modelData.action) row.modelData.action()
                else list.enterOptions()
            }
        }
    }
    }
}
