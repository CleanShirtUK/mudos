import QtQuick
import QtCore
import QtQuick.Effects
import Mudos

// The Library and Ready to install: a collection of thousands, in three plain
// steps, each a page of its own (B goes back one):
//   front    a spotlight (the last game played, one worth installing), then a
//            set number of tiles: all of it, each kind of machine, favourites,
//            new ones, Search
//   sources  one kind's stores and systems, as tiles; only where the kind is
//            big enough to need it
//   grid     the covers, with what there is to know about the chosen one down
//            the left, a fact a line
// Y searches everything, Menu sorts and narrows the grid, View jumps by letter.
FocusScope {
    id: browser
    // Its hints, for a bar shared between spaces (its layout sets ownHints
    // false and draws them itself: one bar that rolls, not two crossing).
    property bool ownHints: true
    readonly property var hints: browserHints.visible || browserHints.docked ? (keyboard.visible || options.visible ? [] : browserHints.hints) : []
    property var shell
    // What is in it: [{key, id, platform, platforms, name, count, sources: [the
    // same]}] (Sources.kinds): all of it first, then each kind of machine.
    property var kinds: []
    property bool availableMode: false    // games you can install, not installed ones
    property string settingsKey: "library"
    property var refreshAction: null
    property bool refreshingExtra: false
    readonly property bool refreshing: Busy.on("refresh") || Backend.providers.some(p => !!p.refreshing) || refreshingExtra
    function triggerRefresh() { if (refreshAction) refreshAction(); else if (shell) shell.refreshStores() }
    // Hard-edged: what it is divided into is down the left and the covers fill
    // the right pane (PaneView): no pages of tiles, nothing beside the grid.
    // `pages`: categories that are a page of their own ([{ key, name, page }]).
    property var pages: []
    readonly property bool flat: Theme.panes
    readonly property bool sheetOpen: keyboard.visible || options.visible || jumper.visible
    // What those are is the player's choice, in Options (`groupBy`): the kinds
    // of machine with a few lists of their own, the stores and systems, how many
    // can play, or the genres. A game is in every one that fits it.
    property string groupBy: "categories"
    readonly property string grouping: groupings.some(g => g.value === groupBy) ? groupBy : "categories"    // one no longer offered is the categories
    readonly property var groupings: [
        { value: "categories", text: qsTr("Categories") }, { value: "source", text: qsTr("Provider and platform") },
        { value: "mode", text: qsTr("Player mode") }, { value: "genre", text: qsTr("Genre") }]
    function groupsIn(prefix, order) {
        const at = n => order.includes(n) ? order.indexOf(n) : order.length
        return Object.keys(overview).filter(k => k.startsWith(prefix) && overview[k].count).map(k => k.slice(prefix.length))
            .sort((a, b) => at(a) - at(b) || a.localeCompare(b))
    }
    readonly property var grouped: {
        const all = Object.assign({}, kinds.find(k => k.key === "all") || {}, { name: qsTr("All games") })
        if (!all.key) return []
        const ports = kinds.filter(k => k.ports && k.count)
        if (grouping === "source")
            return [all].concat((all.sources || []).filter(s => s.count).map(s => Object.assign({}, s, { key: s.platform ? "platform:" + s.platform : "provider:" + s.id })), ports)
        if (grouping === "mode")
            return [all].concat(groupsIn("mode:", ["Single player", "Multiplayer", "Co-op", "Split screen"]).map(m => ({ key: "mode:" + m, name: m, mode: m, count: overview["mode:" + m].count })))
        return [all].concat(groupsIn("genre:", []).map(g => ({ key: "genre:" + g, name: g, genre: g, count: overview["genre:" + g].count })))
    }
    readonly property var places: !flat ? [] : grouping !== "categories" ? grouped.concat(grouped.length ? pages : []) : kinds.filter(k => k.key === "all" || k.count)
        .map(k => k.key === "all" ? Object.assign({}, k, { name: qsTr("All games") }) : k)
        .concat((availableMode ? [] : [["favourites", qsTr("Favourites"), { show: "favourites" }]])
            .concat([["recent", qsTr("Recently added"), { sort: availableMode ? "added" : "installed" }]],
                    availableMode ? [] : [["unplayed", qsTr("Not played yet"), { unplayed: true }]],
                    availableMode ? [] : [["rated", qsTr("Highly rated"), { minRating: 80, sort: "rating" }]])
            .filter(p => (overview[p[0]] || {}).count)
            .map(p => Object.assign({ key: p[0], name: p[1], count: overview[p[0]].count }, p[2])), pages)
    readonly property int placeAt: Math.max(0, places.findIndex(p => p.key === place.key))
    onPlacesChanged: if (flat && places.length) {
        const now = places.find(p => p.key === place.key)
        if (!now) openPlace(places[0])
        else if (now.platforms && JSON.stringify(now.platforms) !== JSON.stringify(place.platforms)) place = now
    }
    function arrive() { if (flat && places.length) openPlace(places[0]) }
    readonly property Item active: place.page ? pageLoader : cover ? coverKeys : stage === "front" ? front : stage === "sources" ? sourcesPage : items ? itemGrid : grid
    // The controller follows the page shown, unless a sheet over it has it.
    onActiveChanged: Qt.callLater(refocus)
    function refocus() { if (!keyboard.visible && !options.visible && !jumper.visible) active.focus = true }
    // A place whose source has nothing to list yet says why instead, with the
    // one thing that fixes it (Ready to install: sign in, retry). Given
    // (place, count), returns null for its games, or { text, detail?, busy?,
    // action?: label for A, run?: function }.
    property var placeState: null
    // Nothing narrows the list: an empty one is then really empty.
    readonly property bool narrowed: search !== "" || genre !== "" || show !== "all"
    readonly property var cover: !placeState || place.page ? null
        : stage === "grid" ? placeState(place, games.count) : placeState(kinds[0] || ({}), total)
    // A place that lists something other than games (Ready to install's
    // Remade classics): given the place, the cards to show in the grid's
    // place (StoreCards; A emits itemOpened), or null for the games.
    property var placeItems: null
    readonly property var items: placeItems && stage === "grid" ? placeItems(place) : null
    readonly property int shownCount: items ? items.length : games.count
    signal itemOpened(var item)
    property real topInset: 150
    readonly property real side: Theme.margin

    // ---- where in it the player is -------------------------------------------
    property string stage: flat ? "grid" : "front"        // front | sources | grid
    property var kind: null               // the kind whose sources are shown, and B goes back to
    // What the grid lists: a kind, a store, a system, or a slice of them all
    // ({ key, name, count, id?, platform?, platforms?, show?, sort?, genre?,
    // unplayed?, minRating?, ports?, provider? }).
    property var place: ({})
    function openPlace(next) {
        place = next
        search = ""
        genre = next.genre || ""
        show = next.show || "all"
        placeSort = next.sort || ""
        grid.currentIndex = 0
        itemGrid.currentIndex = 0
        grid.contentY = grid.originY - grid.topMargin
        itemGrid.contentY = itemGrid.originY - itemGrid.topMargin
        turnTo("grid")
    }
    // A kind too big to browse whole asks which store or system first.
    function openKind(next) {
        const own = (next.sources || []).filter(s => s.count > 0)
        if (next.key === "all" || own.length < 2 || next.count <= 100) { openPlace(next); return }
        openSources({ name: next.name, count: next.count, sources: own, whole: next })
    }
    function openSources(next) {
        kind = next
        sourcesPage.start()
        turnTo("sources")
    }
    function openTile(tile) {
        if (tile.search) { openPlace(kinds[0] || ({})); openSearch() }
        else if (tile.waiting) openSources({ name: tile.title, count: 0, sources: tile.waiting })
        else if (tile.kind) openKind(tile.kind)
        else if (tile.place) openPlace(tile.place)
    }
    function back() {
        if (stage === "grid" && kind) turnTo("sources")
        else { kind = null; turnTo("front") }
    }
    function turnTo(next) {
        if (flat) next = "grid"
        stage = next
        if (!flat) Sounds.play("chip")
        Motion.cue("regroup", { direction: "diagonal" })
    }

    // Its counts and the covers that stand for each part of it: read in one
    // pass over the games, while a page that shows them is on screen.
    property var overview: ({})
    readonly property int total: (overview.all || {}).count || 0
    readonly property int revision: Backend.games ? Backend.games.revision : 0
    readonly property bool surveying: visible && (flat || stage !== "grid")
    function survey() { if (surveying && Backend.games && Backend.games.overview) overview = Backend.games.overview(!availableMode) }
    onRevisionChanged: survey()
    onSurveyingChanged: survey()
    // The best covers of these groups; one another tile has not shown first.
    function covers(keys, used) {
        const all = [].concat(...keys.map(k => (overview[k] || {}).items || [])).sort((a, b) => b.score - a.score)
        const fresh = all.filter(g => !used[g.id])
        const list = fresh.concat(all.filter(g => used[g.id])).slice(0, 3)
        list.forEach(g => used[g.id] = true)
        return list
    }
    function groupsOf(k) { return k.id ? ["provider:" + k.id] : k.platform ? ["platform:" + k.platform]
                                 : k.platforms && k.platforms.length ? k.platforms.map(p => "platform:" + p) : ["all"] }
    readonly property int tileCount: front.columns === 3 ? 9 : 8
    // The front page's tiles: always as many as fill it, in the same order.
    // What the collection has no games for gives its place to the next.
    readonly property var tiles: {
        const used = {}, list = []
        const slice = (key, title, more) => {
            const n = (overview[key] || {}).count || 0
            if (n) list.push({ key: key, title: title, line: key === "recent" ? qsTr("Newest first") : Format.games(n), groups: [key],
                               place: Object.assign({ key: key, name: title, count: n }, more) })
        }
        for (const k of kinds)
            if (k.ports) list.push({ key: k.key, title: k.name, line: Format.games(k.count), items: k.covers, place: k })
            else if (k.count) list.push({ key: k.key, title: k.key === "all" ? (availableMode ? qsTr("Everything") : qsTr("All games")) : k.name,
                                          line: Format.games(k.count), groups: groupsOf(k), kind: k })
        // Stores with nothing to list until they are set up.
        const waiting = availableMode ? ((kinds[0] || {}).sources || []).filter(s => s.provider && !s.count) : []
        const last = waiting.length ? [{ key: "connect", icon: "key", title: qsTr("Connect a store"),
                                         line: waiting.length === 1 ? waiting[0].name : qsTr("%1 not connected").arg(Format.number(waiting.length)),
                                         waiting: waiting }] : []
        last.push({ key: "search", search: true, title: qsTr("Search"), line: qsTr("Every title here") })
        if (!availableMode) slice("favourites", qsTr("Favourites"), { show: "favourites" })
        slice("recent", qsTr("Recently added"), { sort: availableMode ? "added" : "installed" })
        if (!availableMode) slice("unplayed", qsTr("Not played yet"), { unplayed: true })
        slice("rated", qsTr("Highly rated"), { minRating: 80, sort: "rating" })
        Object.keys(overview).filter(k => k.startsWith("genre:") && overview[k].count > 2 && overview[k].count < total)
            .sort((a, b) => overview[b].count - overview[a].count || a.localeCompare(b)).slice(0, 8)
            .forEach(k => slice(k, k.slice(6), { genre: k.slice(6) }))
        const shown = list.slice(0, tileCount - last.length).concat(last)
        for (const t of shown) if (t.groups) t.items = covers(t.groups, used)
        return shown
    }
    // One kind's stores and systems, all of it first.
    readonly property var sourceTiles: {
        if (!kind) return []
        const used = {}
        return (kind.whole ? [{ key: "whole", title: qsTr("Everything"), line: Format.games(kind.count),
                                items: covers(groupsOf(kind.whole), used), place: kind.whole }] : [])
            .concat(kind.sources.map(s => ({ key: (s.id || "") + "/" + (s.platform || ""), title: s.name,
                line: s.count ? Format.games(s.count) : s.provider && s.provider.needsAccount && !s.provider.account ? qsTr("Sign in") : qsTr("Nothing to show yet"),
                icon: s.count ? "" : "key", items: s.count ? covers(groupsOf(s), used) : [],
                place: Object.assign({ key: s.platform || s.id }, s) })))
    }
    // What the front page leads with: the game to carry on with, else the
    // newest; to install, a different highly rated one each day.
    readonly property var lead: {
        const of = key => ((overview[key] || {}).items || []).filter(g => (g.art || {}).hero || (g.art || {}).landscape)
        const day = Math.floor(Date.now() / 86400000), pick = list => list[day % list.length]
        if (availableMode)
            return of("rated").length ? { kicker: qsTr("Worth a look"), game: pick(of("rated")) }
                 : of("recent").length ? { kicker: qsTr("New here"), game: of("recent")[0] }
                 : of("all").length ? { kicker: qsTr("Worth a look"), game: pick(of("all")) } : null
        const last = ((overview.played || {}).items || [])[0]
        if (last) return { kicker: qsTr("Carry on"), game: last }
        const first = of("recent")[0] || of("all")[0]
        return first ? { kicker: qsTr("Ready to play"), game: first } : null
    }

    readonly property var leadGame: revision >= 0 && lead ? Backend.games.get(lead.game.id) : null
    property string show: "all"            // all | favourites | hidden
    property string sort: "title"          // the player's own choice, kept
    property string placeSort: ""          // the place's (Recently added: newest first), until they choose
    readonly property string order: placeSort || sort
    property string genre: ""
    property alias search: games.search
    // The grid changes over on the beat when what it shows changes. Not
    // while the page is still being made.
    property bool made: false
    function regroup() {
        if (!made || !visible || stage !== "grid") return
        Motion.cue("regroup", { direction: "diagonal" })
    }
    onShowChanged: regroup()
    onOrderChanged: regroup()
    onGenreChanged: regroup()
    onSearchChanged: regroup()

    Settings {
        category: "browser-" + browser.settingsKey
        property alias sort: browser.sort
        property alias groupBy: browser.groupBy
    }

    readonly property var sorts: [
        { value: "title", text: "Title" }, { value: "recent", text: "Recently played" },
        { value: "added", text: "Recently added" }, { value: "playtime", text: "Most played" },
        { value: "size", text: "Size" }, { value: "year", text: "Release year" },
        { value: "rating", text: "Rating" }]
    readonly property var shows: [
        { value: "all", text: availableMode ? "Everything you can install" : "Everything installed" },
        { value: "favourites", text: "Favourites" }, { value: "hidden", text: "Hidden games" }]
    Component.onCompleted: {
        if (!sorts.some(x => x.value === sort)) sort = "title"   // saved by an older version
        survey()
        refocus()
        Qt.callLater(() => { browser.made = true })
    }
    function label(list, value) { const f = list.find(x => x.value === value); return f ? f.text : "" }

    // The place the games are filtered by: one with its own cards (items)
    // leaves the games as they were, rather than filtering and sorting every
    // game for nothing (~150 ms for 4,000 on a Deck).
    property var gamePlace: ({})
    onPlaceChanged: if (!(placeItems && placeItems(place))) gamePlace = place
    // Those cards, kept once shown: handing the grid its list again at each
    // visit converted every item (815 ports) and made its cards anew.
    property var keptItems: []
    onItemsChanged: if (items && items !== keptItems) keptItems = items
    GameFilter {
        id: games
        onCountChanged: if (count && (grid.currentIndex < 0 || grid.currentIndex >= count)) grid.currentIndex = 0
        provider: browser.gamePlace.id || ""
        platform: browser.gamePlace.platform || ""
        platforms: !browser.gamePlace.platform && !browser.gamePlace.id ? browser.gamePlace.platforms || [] : []
        installedOnly: !browser.availableMode
        notInstalledOnly: browser.availableMode
        favouritesOnly: browser.show === "favourites"
        hiddenOnly: browser.show === "hidden"
        unplayedOnly: !!browser.gamePlace.unplayed
        minRating: browser.gamePlace.minRating || 0
        genre: browser.genre
        mode: browser.gamePlace.mode || ""
        sort: browser.order
    }

    function openOptions() {
        const genres = games.genres()
        const rows = []
        rows.push(
            { label: "Sort by", value: label(sorts, order), current: order, choices: sorts,
              pick: (v) => { browser.sort = v; browser.placeSort = "" } },
            { label: "Show", value: label(shows, show), current: show, choices: shows,
              pick: (v) => browser.show = v })
        if (flat)
            rows.splice(1, 0, { label: qsTr("Group sidebar by"), value: label(groupings, grouping), current: grouping, choices: groupings,
                                pick: (v) => browser.groupBy = v })
        if ((genres.length || genre) && !place.genre)
            rows.push({ label: "Genre", value: genre || "Any", current: genre,
                        choices: [{ value: "", text: "Any" }].concat(genres.map(g => ({ value: g, text: g }))),
                        pick: (v) => browser.genre = v })
        rows.push({ label: qsTr("Search"), value: search ? "“" + search + "”" : "", action: () => openSearch() })
        rows.push({ label: qsTr("Refresh"), action: () => browser.triggerRefresh() })
        if (stage !== "grid") rows.length = 0   // the tiles: nothing to sort or narrow
        if (stage !== "grid") rows.push({ label: qsTr("Search"), action: () => openTile({ search: true }) },
                                        { label: qsTr("Refresh"), action: () => browser.triggerRefresh() })
        else if (search || genre !== (place.genre || ""))
            rows.push({ label: qsTr("Clear search and genre"), action: () => { browser.search = ""; browser.genre = browser.place.genre || "" } })
        options.title = qsTr("Options")
        options.rows = rows
        // The sheet may rise over the page's heading: a grid that starts low
        // (Crossbar) would leave it room for only a few rows.
        options.anchors.topMargin = -Math.max(0, browser.mapToItem(null, 0, 0).y - 40)
        options.show()
    }
    function openSearch() {
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }
    function openLetters() {
        if (order !== "title") { sort = "title"; placeSort = "" }
        Qt.callLater(() => { jumper.letters = games.letters(); if (jumper.letters.length > 1) jumper.show(grid.currentIndex) })
    }

    Keys.onPressed: (event) => {
        if (keyboard.visible || options.visible || jumper.visible) return
        if (place.page) return
        if (!flat && stage !== "front" && Buttons.is(event, Buttons.b)) { back(); event.accepted = true }
        else if (event.key === Buttons.x && focusGame && focusGame.id && !focusGame.unsupported) { playOrInstall(focusGame); event.accepted = true }
        else if (event.key === Buttons.y) { if (stage === "grid") openSearch(); else openTile({ search: true }); event.accepted = true }
        else if (event.key === Buttons.start) { openOptions(); event.accepted = true }
        else if (event.key === Buttons.select && stage === "grid" && !items && !cover) { openLetters(); event.accepted = true }
    }
    // The pane beside a page opened from here.
    function paneFor(close) {
        return { title: categories.title, rows: categories.rows, at: place.key, pick: key => { close(); openPlace(places.find(p => p.key === key)) } }
    }
    function toLeft(view, event) { return flat && Nav.fromGrid(view, grid.fit.columns, event, categories.toCategories) }
    function playOrInstall(g) { if (g.installed) shell.launch(g.id); else shell.install(g.id) }
    function openGame(id) { if (id) shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: shell, gameId: id }) }

    readonly property real foot: 124    // the hints' band
    // The game the controller is on, for X, the hints and the facts beside the grid.
    readonly property var focusGame: {
        if (cover || place.page) return null
        if (stage === "front") return front.onSpot ? leadGame : null
        if (stage !== "grid" || items || !games.count || grid.currentIndex < 0) return null
        games.revision
        return games.get(grid.currentIndex)
    }

    function toList() { categories.toCategories() }
    readonly property string chosenTitle: Theme.bladed || !flat ? ""
        : items ? (itemGrid.activeFocus && items[itemGrid.currentIndex] || {}).title || ""
        : grid.activeFocus && focusGame && focusGame.title || ""
    // Blades: what there is to know about the chosen row, beside the list.
    readonly property var shownFacts: {
        if (!Theme.bladed || !categories.wide) return null
        if (items) {
            const it = items[itemGrid.currentIndex]
            return !it ? null : { kicker: place.name || "", title: it.title || "", art: it.art, facts: itemFacts(it), about: it.description || "" }
        }
        const g = focusGame
        return !g || !g.id ? null : { kicker: Format.madeFor(g), title: g.title, art: g.art, provider: g.provider, facts: Format.facts(g), about: g.description || "" }
    }

    PaneView {
        id: categories
        visible: browser.flat
        focus: browser.flat
        anchors.fill: parent
        title: browser.availableMode ? qsTr("Owned") : qsTr("Installed")
        halved: !browser.place.page && !browser.cover
        info: browser.shownFacts
        rows: browser.places.map(p => ({ key: p.key, text: p.name }))
        at: browser.place.key || ""
        // In the covers, the chosen game's name: the category is lit beside it.
        heading: browser.chosenTitle || browser.place.name || ""
        detail: pageLoader.item ? pageLoader.item.detail : browser.cover ? "" : [browser.search ? "“" + browser.search + "”" : "",
            browser.genre !== (browser.place.genre || "") ? browser.genre || qsTr("Any genre") : "",
            browser.show !== (browser.place.show || "all") ? browser.label(browser.shows, browser.show) : "",
            Format.games(browser.shownCount)].filter(x => x).join(", ")
        hints: pageLoader.item ? pageLoader.item.shownHints : browser.hints
        hintsOn: !browser.sheetOpen || jumper.visible
        onOpened: key => browser.openPlace(browser.places.find(p => p.key === key))
        onBack: () => { if (!browser.search) return false; browser.search = ""; return true }
        Loader {
            id: pageLoader
            anchors.fill: parent
            active: !!browser.place.page
            focus: active
            source: browser.place.page ? Qt.resolvedUrl(browser.place.page) : ""
            onLoaded: { item.bare = true; item.shell = Qt.binding(() => browser.shell); item.focus = true; if (activeFocus) item.forceActiveFocus() }
        }
    }

    // ---- the front page -------------------------------------------------------
    FocusScope {
        id: front
        readonly property bool onSpot: spotlight.activeFocus
        // The first thing chosen, once it is known what it is; after that the
        // page keeps its place.
        readonly property bool led: !!browser.lead
        onLedChanged: (led ? spotlight : frontTiles).focus = true
        readonly property alias columns: frontTiles.columns
        anchors { fill: parent; topMargin: browser.topInset; bottomMargin: browser.foot }
        visible: browser.stage === "front" && !browser.cover
        Spotlight {
            id: spotlight
            focus: true
            visible: !!browser.lead
            x: browser.side
            y: 12
            width: parent.width - 2 * browser.side
            height: visible ? 340 : 0
            game: browser.lead ? browser.lead.game : null
            kicker: browser.lead ? browser.lead.kicker : ""
            facts: browser.lead ? Format.facts(browser.leadGame, ["runs", "genre", "developer", "year"]).slice(0, 4) : []
            onChosen: browser.openGame(browser.lead.game.id)
            Keys.onDownPressed: frontTiles.forceActiveFocus()
        }
        TileGrid {
            id: frontTiles
            x: spotlight.x - gap / 2
            width: spotlight.width + gap
            y: spotlight.y + spotlight.height + (spotlight.visible ? 32 : 0) - gap / 2
            height: Math.max(0, parent.height - y + gap / 2)
            rowsShown: columns === 3 ? 3 : 2   // tileCount of them
            entries: browser.tiles
            onActivated: (tile) => browser.openTile(tile)
            onLeftTop: if (spotlight.visible) spotlight.forceActiveFocus()
        }
    }

    // ---- one kind's stores and systems ----------------------------------------
    FocusScope {
        id: sourcesPage
        anchors { fill: parent; topMargin: browser.topInset; bottomMargin: browser.foot }
        visible: browser.stage === "sources" && !browser.cover
        function start() { sourceGrid.currentIndex = 0; sourceGrid.positionViewAtBeginning() }
        Halo { target: sourcesHeading }
        BrowserHeading {
            id: sourcesHeading
            x: browser.side
            y: 12
            width: parent.width - 2 * browser.side
            title: browser.kind ? browser.kind.name : ""
            facts: browser.kind && browser.kind.count ? [{ icon: "library", text: Format.games(browser.kind.count) }] : []
        }
        TileGrid {
            id: sourceGrid
            focus: true
            x: browser.side - gap / 2
            width: parent.width - 2 * browser.side + gap
            y: sourcesHeading.y + sourcesHeading.height + 32 - gap / 2
            height: Math.max(0, parent.height - y + gap / 2)
            entries: browser.sourceTiles
            onActivated: (tile) => browser.openPlace(tile.place)
        }
    }

    // ---- the games ------------------------------------------------------------
    // Down the left: where this is, then the chosen game and what there is to
    // know about it, a fact a line, straight on the page. The covers then
    // carry no words of their own.
    readonly property real paneWidth: Math.round(Math.min(420, width * 0.25))
    Halo { target: pane }
    Column {
        id: pane
        visible: browser.stage === "grid" && !browser.cover && !browser.flat
        anchors { left: parent.left; leftMargin: browser.side; top: browser.flat ? undefined : gridBand.top; topMargin: grid.y + grid.fit.gapY / 2 }
        width: browser.paneWidth
        spacing: 40
        BrowserHeading {
            id: placeHeading
            width: parent.width
            title: browser.place.key === "all" ? (browser.availableMode ? qsTr("Everything") : qsTr("All games")) : browser.place.name || ""
            facts: [
                { icon: "library", text: Format.games(browser.shownCount) },
                // What is narrowing the list, so an empty or short grid explains itself.
                { icon: "search", text: browser.search ? "“" + browser.search + "”" : "" },
                { icon: "tag", text: browser.genre !== (browser.place.genre || "") ? browser.genre || qsTr("Any genre") : "" },
                { icon: "star", text: browser.show !== (browser.place.show || "all") ? browser.label(browser.shows, browser.show) : "" },
                { icon: "sort", text: browser.items || browser.placeSort || browser.sort === "title" ? "" : qsTr("Sorted by %1").arg(browser.label(browser.sorts, browser.sort).toLowerCase()) },
            ]
        }
        Column {
            id: chosenWords
            width: parent.width
            spacing: 20
            readonly property var card: browser.items ? browser.items[itemGrid.currentIndex] || null : browser.focusGame
            visible: !!card && !!card.title
            Text {
                id: chosenTitle
                width: parent.width
                text: chosenWords.card ? chosenWords.card.title || "" : ""
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
                font.weight: Font.Bold
                wrapMode: Text.WordWrap
                maximumLineCount: 4
                elide: Text.ElideRight
            }
            Facts {
                width: parent.width
                room: gridBand.height - placeHeading.height - pane.spacing - chosenTitle.height - chosenWords.spacing - 24
                items: browser.items ? browser.itemFacts(chosenWords.card)
                     : Format.facts(browser.focusGame, browser.gamePlace.id || browser.gamePlace.platform ? ["source", "store"] : [])
            }
        }
    }
    // What a card that is not a game says beside the grid.
    property var itemFacts: (item) => []

    // A library still being checked: its grid of empty cards, not dots (no
    // pop-in). Messages (signed out, failed, nothing here) stay a Notice.
    readonly property bool coverWaits: !!(browser.cover && browser.cover.busy && browser.stage === "grid")
    Loading { id: coverWait; active: browser.coverWaits }
    Notice {
        id: coverNotice
        parent: browser.flat ? categories.slot : browser
        visible: !!browser.cover && !browser.coverWaits
        anchors.centerIn: parent
        maxWidth: Math.min(1000, parent.width - 2 * Theme.margin)
        text: browser.cover ? browser.cover.text || "" : ""
        detail: browser.cover ? browser.cover.detail || "" : ""
        busy: !!(browser.cover && browser.cover.busy)
    }
    Item {
        id: coverKeys
        parent: browser.flat ? categories.slot : browser
        visible: !!browser.cover
        Keys.onPressed: (event) => {
            const c = browser.cover
            if (c && c.run && Buttons.is(event, Buttons.a)) { c.run(); event.accepted = true }
        }
    }
    // The grids scroll inside a band from under the tabs to above the hints:
    // at rest every card in it is whole (Ui.fits hides the rest), with room
    // for the chosen card's glow; on the move, a card leaving is cut at the
    // band's edge rather than drawn over the tabs or the hints.
    Item {
        id: gridBand
        parent: browser.flat ? categories.slot : browser
        clip: true
        states: State {
            when: browser.flat
            PropertyChanges { target: gridBand; anchors.topMargin: Theme.bladed ? 0 : -20; anchors.bottomMargin: 0; anchors.leftMargin: 0; anchors.rightMargin: 0 }
        }
        anchors {
            left: parent.left; right: parent.right; top: parent.top; bottom: parent.bottom
            topMargin: Math.max(0, browser.topInset - 12); bottomMargin: browser.foot - 16
            leftMargin: browser.side + browser.paneWidth + 24
        }
        visible: browser.stage === "grid" && !browser.place.page
    GridView {   // a place's own cards, in the games' place (placeItems)
        id: itemGrid
        visible: !browser.cover && !!browser.items
        anchors.fill: grid
        clip: Theme.bladed
        topMargin: grid.topMargin
        bottomMargin: grid.bottomMargin
        model: browser.keptItems
        cellWidth: grid.cellWidth
        cellHeight: grid.cellHeight
        snapMode: browser.flat ? GridView.NoSnap : GridView.SnapToRow
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: grid.topMargin
        preferredHighlightEnd: browser.flat ? height - bottomMargin : Math.max(0, height - cellHeight)
        highlightMoveDuration: Theme.normal
        CardLens { id: itemLens; view: itemGrid }
        delegate: browser.flat ? itemBlock : itemPlain
        Component {
        id: itemBlock
        Item {
            id: blockCell
            required property var modelData
            required property int index
            readonly property var offer: Format.offerTag(modelData)
            width: itemGrid.cellWidth
            height: itemGrid.cellHeight
            z: block.selected ? 2 : 1
            BlockCard {
                id: block
                anchors.centerIn: parent
                width: grid.fit.cardWidth
                height: grid.fit.cardHeight
                art: blockCell.modelData.art
                title: blockCell.modelData.title || ""
                tag: blockCell.offer.tag
                selected: itemGrid.activeFocus && blockCell.index === itemGrid.currentIndex
                onActivated: { itemGrid.currentIndex = blockCell.index; browser.itemOpened(blockCell.modelData) }
            }
        }
        }
        Component {
        id: itemPlain
        Item {
            id: itemCell
            required property var modelData
            required property int index
            readonly property Item lensTarget: itemCard.item ? itemCard : null   // the card's place in the cell (it is at 0, 0 in its Loader)
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, itemGrid.contentY, itemGrid.height) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            width: itemGrid.cellWidth
            height: itemGrid.cellHeight
            readonly property real cardH: grid.fit.cardHeight
            // Made over a few frames, not all in the one the chip changes in;
            // each shows its empty shape until it is there (no pop-in).
            Placeholder { anchors.centerIn: parent; shape: "card"; height: itemCell.cardH; width: height * 2 / 3; visible: !itemCard.item }
            Loader {
                id: itemCard
                anchors.centerIn: parent
                height: itemCell.cardH
                width: height * 2 / 3
                asynchronous: true
                sourceComponent: StoreCard {
                    plain: true   // its words are beside the grid (pane)
                    lensed: itemLens.wanted
                    game: itemCell.modelData
                    selected: itemGrid.activeFocus && itemCell.index === itemGrid.currentIndex
                    onActivated: { itemGrid.currentIndex = itemCell.index; browser.itemOpened(itemCell.modelData) }
                }
            }
        }
        }
        Keys.onPressed: (event) => {
            if (browser.toLeft(itemGrid, event)) return
            Sounds.step(itemGrid, event)
            if (Buttons.is(event, Buttons.a) && browser.items[currentIndex]) {
                browser.itemOpened(browser.items[currentIndex]); event.accepted = true
            }
        }
    }
    Grid {   // the empty cards, laid out as the grid's own
        visible: coverWait.shown
        x: grid.x
        y: grid.y
        columns: grid.fit.columns
        Repeater {
            model: parent.columns * grid.fit.rows
            Item {
                width: grid.cellWidth
                height: grid.cellHeight
                Placeholder { anchors.centerIn: parent; shape: "card"; height: grid.fit.cardHeight; width: grid.fit.cardWidth }
            }
        }
    }
    GridView {
        id: grid
        visible: !browser.cover && !browser.items
        // The covers run from margin to margin, the same gap all round each
        // (Ui.gridFit); half of it is above the first row, for its focus.
        // A big place shows more, smaller covers (three rows); a small one, two.
        readonly property bool dense: !browser.items && (browser.place.count || 0) > 40 && gridBand.height > 720
        readonly property real bandLeft: 24
        readonly property real bandRight: browser.side - gridBand.anchors.rightMargin
        readonly property var fit: browser.flat ? Object.assign({}, Ui.paneFit(gridBand.width), { height: Theme.bladed ? Ui.wholeRows(gridBand.height, grid.activeFocus || itemGrid.activeFocus) : gridBand.height })
                                                : Ui.gridFit(gridBand.width - bandLeft - bandRight, gridBand.height - 8, Theme.cardGap, dense ? 3 : 0)
        clip: Theme.bladed
        x: Theme.bladed ? 0 : bandLeft - fit.gapX / 2
        y: browser.flat ? 0 : 8
        bottomMargin: Theme.bladed ? 44 : browser.flat ? Ui.rest(height, cellHeight) : 0    // on whole rows
        width: fit.width
        height: fit.height
        cellWidth: fit.cellWidth
        cellHeight: fit.cellHeight
        model: games
        snapMode: browser.flat ? GridView.NoSnap : GridView.SnapToRow
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: topMargin
        preferredHighlightEnd: browser.flat ? height - bottomMargin : Math.max(0, height - cellHeight)
        highlightMoveDuration: Theme.normal
        cacheBuffer: 800
        // A chip change (a new filter) gives every card another game: the
        // grid keeps its cards and hands them on instead of making a new set
        // in one frame (the slowest thing a chip change did).
        reuseItems: true
        CardLens { id: gridLens; view: grid }
        delegate: browser.flat ? gameBlock : gamePlain
        Component {
        id: gameBlock
        Item {
            id: gameCell
            required property var game
            required property int index
            width: grid.cellWidth
            height: grid.cellHeight
            z: cover.selected ? 2 : 1
            BlockCard {
                id: cover
                anchors.centerIn: parent
                width: grid.fit.cardWidth
                height: grid.fit.cardHeight
                art: gameCell.game ? gameCell.game.art : null
                title: (gameCell.game && gameCell.game.title) || ""
                about: !gameCell.game ? "" : Format.madeFor(gameCell.game)
                // What it is doing, or what stops it, where the strip is.
                tag: !gameCell.game ? "" : Busy.text("install:" + gameCell.game.id) || (gameCell.game.driveDisconnected ? qsTr("Drive unplugged")
                     : gameCell.game.unsupported ? qsTr("Unsupported") : "")
                readonly property var job: browser.shell && gameCell.game ? browser.shell.jobFor(gameCell.game.id) : null
                progress: job ? job.progress : -2
                selected: gameCell.GridView.isCurrentItem && grid.activeFocus
                onActivated: {
                    grid.currentIndex = gameCell.index
                    grid.forceActiveFocus()
                    if (gameCell.game) browser.openGame(gameCell.game.id)
                }
            }
        }
        }
        Component {
        id: gamePlain
        Item {
            id: cell
            GridView.onReused: cellCard.reused()
            required property var game
            required property int index
            readonly property Item lensTarget: cellCard
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, grid.contentY, grid.height) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            width: grid.cellWidth
            height: grid.cellHeight
            GameCard {
                id: cellCard
                anchors.centerIn: parent
                lensed: gridLens.wanted
                height: grid.fit.cardHeight
                width: grid.fit.cardWidth
                game: cell.game
                markMissing: !browser.availableMode   // there, none is installed
                // Its name, store and warnings are beside the grid (pane).
                caption: false
                showSource: false
                showCompat: false
                readonly property var job: browser.shell && cell.game ? browser.shell.jobFor(cell.game.id) : null
                progress: job ? job.progress : -2
                // The view's attached properties live on the delegate's root.
                selected: cell.GridView.isCurrentItem && grid.activeFocus
                onActivated: {
                    grid.currentIndex = cell.index
                    grid.forceActiveFocus()
                    if (cell.game) browser.openGame(cell.game.id)
                }
            }
        }
        }
        Keys.onPressed: (event) => {
            if (browser.toLeft(grid, event)) return
            Sounds.step(grid, event)
            const g = games.get(currentIndex)
            if (!g.id) return
            // A opens the game's page; X plays or installs it (handled by browser).
            if (Buttons.is(event, Buttons.a)) { browser.openGame(g.id); event.accepted = true }
        }
    }

    }
    Notice {
        visible: browser.stage === "grid" && !browser.place.page && !browser.cover && !browser.items && games.count === 0
        anchors.centerIn: gridBand
        maxWidth: gridBand.width - 2 * Theme.margin
        text: browser.search || browser.genre ? qsTr("Nothing matches. Press Menu to change the search or genre.")
            : browser.show === "favourites" ? qsTr("No favourites here yet. Add one from a game's page.")
            : browser.show === "hidden" ? qsTr("No hidden games here.")
            : browser.availableMode ? qsTr("Every game you own here is installed.")
            : qsTr("No games installed yet")
    }

    HintBar {
        id: browserHints
        docked: !browser.ownHints || browser.flat      // on its pane there
        visible: !keyboard.visible && !docked && hints.length > 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: Theme.margin; bottomMargin: 48 }
        hints: {
            const search = { button: "y", text: qsTr("Search") }, menu = { button: "start", text: qsTr("Options") }
            const back = browser.stage === "front" && !browser.flat ? [] : [{ button: "b", text: browser.flat && browser.search ? qsTr("Clear search") : qsTr("Back") }]
            // The letter strip open: only what it does (moving jumps as you go).
            if (jumper.visible) return [{ button: "a", text: qsTr("Done") }, { button: "b", text: qsTr("Close") }]
            if (browser.cover) return (browser.cover.action ? [{ button: "a", text: browser.cover.action }] : []).concat([search, menu], back)
            const g = browser.focusGame
            // X is a game's second action everywhere (Home's too).
            if (g && g.id)
                return [{ button: "a", text: qsTr("Details") }].concat(g.unsupported ? [] : [{ button: "x", text: g.installed ? qsTr("Play") : qsTr("Install") }], [search, menu])
                    .concat(browser.stage === "grid" && games.count > 1 ? [{ button: "select", text: qsTr("Jump to letter") }] : [], back)
            return (browser.stage === "grid" && !browser.shownCount ? [] : [{ button: "a", text: qsTr("Open") }]).concat([search, menu], back)
        }
    }

    LetterJump {
        id: jumper
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom
                  leftMargin: Theme.margin; rightMargin: Theme.margin; bottomMargin: 140 }
        returnFocus: grid
        onJump: (row) => { grid.currentIndex = row; if (!browser.flat) grid.positionViewAtIndex(row, GridView.Beginning) }
    }

    // Search as you type: the grid narrows with every letter, so only the
    // part under the keyboard is dimmed; the results above stay in view.
    Rectangle {
        visible: keyboard.visible
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; top: searchField.top; topMargin: -120 }
        gradient: Gradient {
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.35; color: Theme.scrim }
            GradientStop { position: 1.0; color: Theme.scrim }
        }
    }
    Rectangle {
        id: searchField
        visible: keyboard.visible
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 20 }
        width: 900
        height: 84
        radius: Theme.pill(height)
        color: Theme.background
        border.color: Theme.hard ? Theme.text : Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: browser.search ? browser.search + "▏" : qsTr("Type to search titles")
            color: browser.search ? Theme.text : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            elide: Text.ElideLeft
        }
    }
    OnScreenKeyboard {
        id: keyboard
        visible: false
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: browser.flat ? 147 : 40 }
        function done() { visible = false; grid.currentIndex = 0; browser.active.forceActiveFocus() }
        onTyped: (text) => browser.search = browser.search + text
        onBackspace: browser.search = browser.search.slice(0, -1)
        onEnter: done()
        onClosed: done()
    }

    OptionsSheet {
        id: options
        anchors.fill: parent
        returnFocus: browser.active
    }
}
