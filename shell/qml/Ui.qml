pragma Singleton
import QtQuick

// Shell-wide state no single page owns.
QtObject {
    // A switch's two options, for its panel (DetailPanel): pick(true or false).
    function onOff(on, pick) {
        return { options: [{ text: qsTr("On"), value: true }, { text: qsTr("Off"), value: false }], current: !!on, pick: pick, toggle: true }
    }
    // Side sheets open now (OptionsSheet): the top bar steps back under them.
    property int sheetsOpen: 0
    // How much of the top right, from the screen's edge, a page needs kept
    // clear of notices: a code to scan is there.
    property real cornerTaken: 0
    // Sheets and questions on screen. While one is open, the button hints of
    // the page behind it step back (HintBar): its own say what works now.
    property var modals: []
    function modalShown(item, shown) {
        const rest = modals.filter(x => x !== item)
        modals = shown ? rest.concat([item]) : rest
    }
    function within(item, ancestor) {
        for (let p = item; p; p = p.parent) if (p === ancestor) return true
        return false
    }
    function behindModal(item) {
        return modals.some(m => m && m.parent && within(item, m.parent) && !within(item, m))
    }
    // What covers the whole screen (a question, a sheet, the keyboard) belongs
    // to the page that fills it, not to one drawn in its right pane.
    function whole(item) {
        if (Theme.panes) for (let p = item; p; p = p.parent) if (p.wholeScreen === true) return p
        return item
    }
    // Stores that need an account are here, and none has one.
    function nobodySignedIn(providers) {
        const stores = (providers || []).filter(p => p.available && p.needsAccount)
        return stores.length > 0 && !stores.some(p => p.account)
    }
    // Ambient motion (focus glow, animated backdrops) runs while someone is
    // using the console; after a minute without input it pauses, so an idle
    // console stops redrawing 60 times a second (Main.qml sets it).
    property bool ambient: true
    // Pages over the home screen.
    property int pagesOpen: 0
    // Desktop Big Picture mode (`mudos-shell --desktop`): hides console-only OS settings.
    property bool desktopMode: false
    // Blades: a page opened from a blade is laid on it (`openBlade`, its place
    // on the screen, from the layout), between the blades left standing. Only
    // setup and web pages are `covered`: those have the screen to themselves.
    property rect openBlade: Qt.rect(0, 0, 0, 0)
    property bool covered: false
    property string bladeZone: ""        // the area of the blade that is open (Main)
    readonly property bool onBlade: Theme.layered && pagesOpen > 0 && !covered
    // Is something this wide laid on a blade, not across the screen?
    function laid(w) { return Theme.layered && !!liquidStage && w > 0 && w < liquidStage.width }
    // A question, a sheet or the keyboard over such a page still has the whole
    // screen: how far past the page it goes, left and right.
    function overLeft(page) { return onPage(page) ? -openBlade.x : 0 }
    function overRight(page) { return onPage(page) ? openBlade.x + openBlade.width - liquidStage.width : 0 }
    function onPage(page) { return onBlade && !!page && laid(page.width) && Math.abs(page.width - openBlade.width) < 1 }
    // Liquid glass: the scene glass refracts (a texture of the backdrop, made
    // by the console window's backdrop).
    property Item liquidScene: null
    // The background of the page on screen (PageArt): drawn into that scene,
    // so glass on the page refracts the page's own art.
    property Item liquidPageArt: null
    // The console's stage (backdrop, pages, overlays), which solid panels
    // keep a picture of as they open, and how many such panels are open.
    property Item liquidStage: null
    // Liquid's panel shade: every panel's glass and every card on the
    // backdrop that carries words (Store tiles) is darkened by this much.
    readonly property color liquidPanelShade: Qt.rgba(0.09, 0.085, 0.11, 0.86)
    property int liquidPanels: 0
    // Those panels (Glass.countedPanel): a lens looks for its own among these
    // (LiquidGlass.panel) instead of searching the items around it.
    property var liquidPanelList: []
    function panelShown(g, shown) {
        const rest = liquidPanelList.filter(x => x !== g)
        liquidPanelList = shown ? rest.concat([g]) : rest
    }
    // Nothing is ever cut off except by the screen's edge (docs/themes/README.md,
    // "Never clip"): in a scrolling view an item shows only while all of it is
    // inside the view, and fades out as a whole once it is not. True when the
    // span [pos, pos + size] lies within [viewPos, viewPos + viewSize].
    // A grid of 2:3 covers in a space `w` by `h`: whole rows, as near 400 px
    // each as they come, and as many columns as leave the same gap (`gap`,
    // Theme.cardGap) beside a card as under it, to within 12 px. The first and
    // last cards end flush with the space's sides, so the view is `gapX` wider
    // than it (`width`, starting `gapX / 2` before it). `height` is what the
    // rows take: never part of a row more.
    // Beside the categories (PaneView): five covers across, or, on a blade, a
    // list with a game to a row.
    // (As many whole rows as there is room for, and the chosen one's growth.)
    function wholeRows(h, chosen) { return chosen ? Math.floor((h - 44) / 74) * 74 + 44 : Math.floor(h / 74) * 74 }
    // `foot`: room under each picture for what it says; the cards are then a
    // little smaller where two rows would not fit in `h` (from half a gap over it).
    function paneFit(w, foot, h) {
        return Theme.bladed ? { columns: 1, rows: 9, cardWidth: w, cardHeight: 74, gapX: 0, gapY: 0, cellWidth: w, cellHeight: 74, width: w }
            : paneCards(foot || 0, h || 0)
    }
    function paneCards(foot, h) {
        const whole = 388 + foot, tight = foot > 0 && h > 0 && 2 * whole > h + 20, gapY = tight ? 26 : 40
        const cellHeight = tight ? Math.floor((h + gapY / 2) / 2) : whole, cardHeight = cellHeight - gapY
        return { columns: 5, rows: 3, cardWidth: Math.round((cardHeight - foot) * 2 / 3), cardHeight: cardHeight, gapX: 40, gapY: gapY,
                 cellWidth: 272, cellHeight: cellHeight, width: 1360.5 }
    }
    // How much of a grid's height its whole rows leave at the foot: with this
    // as its bottomMargin the chosen row is always on a whole one.
    function rest(h, cell) { return h - Math.max(1, Math.floor(h / cell)) * cell }
    function gridFit(w, h, gap, wanted) {
        const rows = wanted || Math.max(1, Math.round(h / 400)), rowH = Math.max(gap + 1, h / rows)
        const tall = Math.min(360, rowH - gap)
        let cardW = tall * 2 / 3
        let cols = Math.max(1, Math.floor((w + gap) / (cardW + gap)))
        let gapX = cols > 1 ? (w - cols * cardW) / (cols - 1) : gap
        if (cols > 1 && gapX > gap + 12) {   // one more column, its cards a little smaller
            cols += 1
            cardW = (w - (cols - 1) * gap) / cols
            gapX = gap
        }
        const cardH = cardW * 1.5
        const gapY = Math.max(gap, Math.min(rowH - cardH, gapX + 12))
        return { columns: cols, rows: rows, cardWidth: cardW, cardHeight: cardH, gapX: gapX, gapY: gapY,
                 cellWidth: cardW + gapX, cellHeight: cardH + gapY,
                 // (A hair more, or rounding would lose the last column.)
                 width: cols * (cardW + gapX) + 0.5, height: rows * (cardH + gapY) }
    }
    function fits(pos, size, viewPos, viewSize) {
        return pos >= viewPos - 1 && pos + size <= viewPos + viewSize + 1
    }
    // A card in a sideways row: shown unless the row would cut it somewhere
    // other than the screen's edge. `toEdges`: the row runs across the whole
    // screen (Liquid), so its ends are the screen's and may cut; one inside a
    // panel (Blades) may not, and a card it would cut is hidden whole.
    function across(x, w, view, toEdges) {
        return toEdges || fits(x, w, view.contentX, view.width)
    }
    // Where a list of tall items (shelves) scrolls to so the current one is
    // all in view and the top of the view is the top of an item (or the
    // list's start), never part-way down one, which would have to hide.
    // `room`: the view's height less the band at its foot.
    function wholeScroll(view, room) {
        const cur = view.currentItem
        const start = view.originY - view.topMargin
        if (!cur || view.currentIndex <= 0) return start
        let y = view.contentY
        if (cur.y < y) y = cur.y
        else if (cur.y + cur.height > y + room) {
            y = cur.y + cur.height - room
            for (let i = 0; i <= view.currentIndex; i++) {
                const it = view.itemAtIndex(i)
                if (it && it.y >= y - 0.5) { y = it.y; break }
            }
        }
        const highest = Math.max(start, view.originY + view.contentHeight + view.bottomMargin - view.height)
        return Math.max(start, Math.min(highest, y))
    }
    // Scrolled text: where a cut may fall, never through a line. The top of
    // each line of `item` (a Text, or a Column of Texts and other items, which
    // are whole), and the foot of the last, in `item`'s coordinates.
    function lineStops(item) {
        const out = [0]
        const add = (c, dy) => {
            if (c.lineCount !== undefined && c.lineCount > 0) {
                const lh = c.contentHeight / c.lineCount
                for (let k = 0; k <= c.lineCount; k++) out.push(dy + c.topPadding + k * lh)
            } else out.push(dy, dy + c.height)
        }
        if (item.lineCount !== undefined) add(item, 0)
        else for (const c of item.children) if (c.visible && c.height > 0) add(c, c.y)
        out.push(item.height)
        return out.sort((a, b) => a - b)
    }
    // How much of a view `avail` high, scrolled to `from` (a stop), to show:
    // down to the last stop that fits.
    function cutAt(stops, from, avail) {
        let cut = 0
        for (const s of stops) if (s >= from && s - from <= avail + 0.5) cut = s - from
        return cut
    }
    // The stop to scroll to from `from` by about `delta`, in its direction,
    // never past the one that shows the end.
    function scrollStop(stops, from, delta, avail) {
        const end = stops[stops.length - 1]
        const last = stops.find(s => s >= end - avail - 0.5) ?? 0
        const want = Math.max(0, Math.min(last, from + delta))
        let best = from, gap = Infinity
        for (const s of stops) {
            if (s > last + 0.5 || (delta > 0 ? s <= from + 0.5 : s >= from - 0.5)) continue
            if (Math.abs(s - want) < gap) { gap = Math.abs(s - want); best = s }
        }
        return best
    }
    // Active hardware profile ("pc" | "bc250" | "handheld") and touch/handheld state.
    property string hardwareProfile: "pc"
    property bool touchMode: hardwareProfile === "handheld"
    // Artwork addresses that failed to load (404s: some Steam library art and
    // libretro thumbnails), remembered for the session so a card never asks
    // for them again each time it is shown. Plain object: no bindings fire.
    property var missingArt: ({})
    function artMissing(url) { return !!url && missingArt[url] === true }
    function markArtMissing(url) { if (url) missingArt[url] = true }
    property var handheldStatus: ({ supported: false, battery: { present: false, percent: -1, charging: false, plugged: false, watts: 0, minutesRemaining: -1 } })

    // The connection (network.status), kept current by network.changed: Main.qml.
    property var network: null

    // Make a ListModel's entries (role "key") follow `keys` by moving,
    // inserting and removing entries, never resetting: a view keyed this way
    // keeps the delegates it has (no rebuild, no reloaded art) as data
    // arrives, and its selection follows its item (no pop-in).
    function syncKeys(model, keys) {
        const want = new Set(keys)
        // Neighbours go together, and all at once when none stay: a scrolled
        // ListView left delegates behind (index -1, drawn over the live rows)
        // when rows whose height changes were taken out one by one.
        let kept = 0
        for (let i = 0; i < model.count; i++) if (want.has(model.get(i).key)) kept++
        if (!kept) { if (model.count) model.clear() }
        else for (let end = model.count - 1; end >= 0; end--) {
            if (want.has(model.get(end).key)) continue
            let start = end
            while (start > 0 && !want.has(model.get(start - 1).key)) start--
            model.remove(start, end - start + 1)
            end = start
        }
        for (let i = 0; i < keys.length; i++) {
            if (i < model.count && model.get(i).key === keys[i]) continue
            let j = -1
            for (let k = i + 1; k < model.count; k++) if (model.get(k).key === keys[i]) { j = k; break }
            if (j >= 0) model.move(j, i, 1)
            else model.insert(i, { key: keys[i] })
        }
    }
}
