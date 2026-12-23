import QtQuick
import QtCore
import QtQuick.Effects
import Mudos

// A grid of games that stays usable at thousands of entries: chips for the
// source (LT/RT), Y to search, Menu for sort / show / genre, View to jump by
// letter. The Library tab shows what is installed; each Available shelf's
// "See all" shows what can be installed.
FocusScope {
    id: browser
    // Its hints, for a bar shared between spaces (LiquidHome sets ownHints
    // false and draws them itself: one bar that rolls, not two crossing).
    property bool ownHints: true
    readonly property var hints: browserHints.visible || browserHints.docked ? (keyboard.visible ? [] : browserHints.hints) : []
    property var shell
    // Source chips [{id, platform, name}]; none for a fixed scope.
    property var chips: []
    property string provider: ""          // fixed scope when there are no chips
    property string platform: ""
    property bool availableMode: false    // games you can install, not installed ones
    property string settingsKey: "library"
    // One row of a grouped view, shown in full (BrowsePage from "See all").
    property string fixedGroupBy: ""
    property string fixedGroupKey: ""
    // Grid, or rows by a grouping (Format.groupings). Grouped, the chip bar
    // lists the groupings instead of sources, and LT/RT moves between them.
    property string view: "grid"
    property bool startSearch: false
    property string groupBy: "platform"
    readonly property bool grouped: view === "groups" && !fixedGroupBy
    readonly property var groupChips: Format.groupings.map(g => ({ name: g.text, groupBy: g.value }))
    readonly property var shownChips: grouped ? groupChips : chips
    readonly property int shownChip: grouped ? Math.max(0, Format.groupings.findIndex(g => g.value === groupBy)) : chip
    function moveShown(step) {
        if (grouped) groupBy = groupChips[(shownChip + step + groupChips.length) % groupChips.length].groupBy
        else moveChip(step)
    }
    readonly property Item active: grouped ? shelves : cover ? coverKeys : items ? itemGrid : grid
    // A chip whose source has nothing to list yet says why instead of a grid,
    // with the one thing that fixes it (Available: sign in, retry). Given
    // (chip, count), returns null for the grid, or { text, detail?, busy?,
    // action?: label for A, run?: function }.
    property var chipState: null
    readonly property var cover: !grouped && chipState && chips.length ? chipState(chips[chip] || {}, games.count) : null
    // A chip that lists something other than games (Available's Recomps &
    // Ports): given the chip, the cards to show in the grid's place (shown
    // as StoreCards; A emits itemOpened), or null for the games.
    property var chipItems: null
    readonly property var items: !grouped && chipItems && chips.length ? chipItems(chips[chip] || {}) : null
    readonly property int shownCount: items ? items.length : games.count
    signal itemOpened(var item)
    property real topInset: 150
    // A footer band the layout draws at the bottom of this space (Blades):
    // the content stops cleanly above it with a soft fade and the hints sit flat in it.
    property real footer: 0
    readonly property real side: footer > 0 ? 10 : Theme.margin

    // The chosen chip by key, so it survives chips coming and going.
    property string chipKey: ""
    readonly property int chip: Math.max(0, chips.findIndex(c => browser.keyOf(c) === chipKey))
    function keyOf(c) { return c.key || (c.id || "") + "/" + (c.platform || "") + "/" }
    function moveChip(step) { chipKey = keyOf(chips[(chip + step + chips.length) % chips.length]) }
    property string show: "all"            // all | favourites | hidden
    property string sort: "title"
    property string genre: ""
    property alias search: games.search
    // The grid changes over on the beat when what it shows changes (the
    // shelves do their own: GroupedShelves.regroup). Not while the page is
    // still being made.
    property bool made: false
    function regroup() {
        if (!made || !visible || grouped) return
        Sounds.play("chip")
        Motion.cue("regroup", { direction: "diagonal" })
    }
    onChipChanged: { followChip(); regroup() }
    onChipsChanged: followChip()
    onShowChanged: regroup()
    onSortChanged: regroup()
    onGenreChanged: regroup()
    onSearchChanged: regroup()

    Settings {
        category: "browser-" + browser.settingsKey
        property alias chipKey: browser.chipKey
        property alias show: browser.show
        property alias sort: browser.sort
        property alias view: browser.view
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
    // Settings saved by older versions may name a view that no longer exists.
    Component.onCompleted: {
        followChip()
        if (!shows.some(x => x.value === show)) show = "all"
        if (!Format.groupings.some(x => x.value === groupBy)) groupBy = "platform"
        if (startSearch) Qt.callLater(() => { browser.search = ""; browser.openSearch() })
        Qt.callLater(() => { browser.made = true })
    }
    readonly property var views: [{ value: "grid", text: "Grid" }, { value: "groups", text: "Grouped" }]
    function label(list, value) { const f = list.find(x => x.value === value); return f ? f.text : "" }

    // The chip the games are filtered by: a chip with its own cards (items)
    // leaves the games as they were, under its grid, rather than filtering
    // and sorting every game for nothing (~150 ms for 4,000 on a Deck).
    property var gameChip: ({})
    function followChip() { if (!items) gameChip = chips[chip] || {} }
    // The chip's own cards, kept while another chip is shown: handing the
    // grid its list again at each visit converted every item (815 ports) and
    // made its cards anew.
    property var keptItems: []
    onItemsChanged: { followChip(); if (items && items !== keptItems) keptItems = items }
    GameFilter {
        id: games
        onCountChanged: if (count && (grid.currentIndex < 0 || grid.currentIndex >= count)) grid.currentIndex = 0
        provider: browser.chips.length && !browser.grouped ? browser.gameChip.id || "" : browser.provider
        platform: browser.chips.length && !browser.grouped ? browser.gameChip.platform || "" : browser.platform
        groupBy: browser.fixedGroupBy
        groupKey: browser.fixedGroupKey
        installedOnly: !browser.availableMode
        notInstalledOnly: browser.availableMode
        favouritesOnly: browser.show === "favourites"
        hiddenOnly: browser.show === "hidden"
        genre: browser.genre
        sort: browser.sort
    }

    function openOptions() {
        const genres = games.genres()
        const rows = []
        if (!fixedGroupBy) {
            rows.push({ label: "View", value: label(views, view), current: view, choices: views,
                        pick: (v) => browser.view = v })
            rows.push({ label: "Group by", value: Format.groupingName(groupBy), current: groupBy,
                        choices: Format.groupings.map(g => ({ value: g.value, text: g.text, detail: g.detail })),
                        pick: (v) => { browser.groupBy = v; browser.view = "groups" } })
        }
        rows.push(
            { label: "Sort by", value: label(sorts, sort), current: sort, choices: sorts,
              pick: (v) => browser.sort = v },
            { label: "Show", value: label(shows, show), current: show, choices: shows,
              pick: (v) => browser.show = v })
        if (genres.length || genre)
            rows.push({ label: "Genre", value: genre || "Any", current: genre,
                        choices: [{ value: "", text: "Any" }].concat(genres.map(g => ({ value: g, text: g }))),
                        pick: (v) => browser.genre = v })
        rows.push({ label: "Search", value: search ? "“" + search + "”" : "", action: () => openSearch() })
        if (availableMode)
            rows.push({ label: "Refresh stores", value: "Check for newly purchased games",
                        action: () => { Backend.call("library.refresh", {}); browser.shell.toast("Refreshing your game stores…", "info") } })
        if (search || genre)
            rows.push({ label: "Clear search and genre", action: () => { browser.search = ""; browser.genre = "" } })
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
        if (sort !== "title") sort = "title"
        Qt.callLater(() => { jumper.letters = games.letters(); if (jumper.letters.length > 1) jumper.show(grid.currentIndex) })
    }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.lt && shownChips.length > 1) { moveShown(-1); event.accepted = true }
        else if (event.key === Buttons.rt && shownChips.length > 1) { moveShown(1); event.accepted = true }
        else if (event.key === Buttons.y) { openSearch(); event.accepted = true }
        else if (event.key === Buttons.start) { openOptions(); event.accepted = true }
        else if (event.key === Buttons.select && !grouped) { openLetters(); event.accepted = true }
    }

    // ---- source chips -------------------------------------------------------
    ChipBar {
        id: chipBar
        visible: browser.shownChips.length > 0
        anchors { left: parent.left; leftMargin: browser.side
                  right: countLabel.visible ? countLabel.left : parent.right
                  rightMargin: countLabel.visible ? 32 : browser.side
                  top: parent.top; topMargin: browser.topInset }
        chips: browser.shownChips
        current: browser.shownChip
        onPicked: (i) => {
            if (browser.grouped) browser.groupBy = browser.groupChips[i].groupBy
            else browser.chipKey = browser.keyOf(browser.chips[i])
        }
    }
    Halo { target: countLabel }   // a label: a soft glow behind it
    Text {
        id: countLabel
        // The Library needs no count beside its filters (B16): its grid says it.
        visible: browser.availableMode || browser.show !== "all" || browser.grouped
        anchors { right: parent.right; rightMargin: browser.side; top: parent.top; topMargin: browser.topInset + 12 }
        text: (browser.grouped ? shelves.count + (shelves.count === 1 ? " group · " : " groups · ") : "")
              + browser.shownCount + " " + (browser.show === "favourites" ? (browser.shownCount === 1 ? "favourite" : "favourites")
              : browser.show === "hidden" ? "hidden"
              // The Library: what is on the console now (Available installs, the Store finds).
              : !browser.availableMode ? "installed · ready to play"
              : browser.shownCount === 1 ? "game" : "games")
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        // A fixed width, so the chip bar does not shift as the count changes.
        width: Math.max(implicitWidth, 170)
        horizontalAlignment: Text.AlignRight
    }
    // What is narrowing the list, so an empty or short grid explains itself.
    Halo { target: refinements }   // a label: a soft glow behind it
    Text {
        id: refinements
        anchors { left: parent.left; leftMargin: browser.side; right: parent.right; rightMargin: browser.side
                  top: chipBar.visible ? chipBar.bottom : countLabel.bottom; topMargin: 18 }
        readonly property var parts: {
            const p = []
            if (browser.search) p.push("Search: “" + browser.search + "”")
            if (browser.genre) p.push(browser.genre)
            if (browser.sort !== "title") p.push("Sorted by " + browser.label(browser.sorts, browser.sort).toLowerCase())
            return p
        }
        visible: parts.length > 0
        text: parts.join("   ·   ")
        color: Theme.accent
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
        elide: Text.ElideRight
    }

    GroupedShelves {
        id: shelves
        visible: browser.grouped
        focus: browser.grouped
        // Ends above the hints and clips there and under the chips: a shelf
        // on its way out is cut at the edge, never drawn over them.
        clip: true
        footRoom: 0
        anchors {
            left: parent.left; leftMargin: browser.footer > 0 ? -28 : 0
            right: parent.right; rightMargin: browser.footer > 0 ? -28 : 0
            bottom: browserHints.top; bottomMargin: 6
            top: refinements.visible ? refinements.bottom : (chipBar.visible ? chipBar.bottom : countLabel.bottom)
            topMargin: 20
        }
        topInset: 0
        footer: browser.footer
        sideMargin: browser.footer > 0 ? 38 : Theme.margin
        shell: browser.shell
        provider: browser.provider
        platform: browser.platform
        availableMode: browser.availableMode
        groupBy: browser.groupBy
        show: browser.show
        sort: browser.sort
        search: browser.search
        genre: browser.genre
    }

    // A library still being checked: its grid of empty cards, not dots (no
    // pop-in). Messages (signed out, failed, nothing here) stay a Notice.
    readonly property bool coverWaits: !!(browser.cover && browser.cover.busy)
    Loading { id: coverWait; active: browser.coverWaits }
    Notice {
        id: coverNotice
        visible: !!browser.cover && !browser.coverWaits
        anchors.centerIn: gridBand
        maxWidth: Math.min(1000, parent.width - 2 * Theme.margin)
        text: browser.cover ? browser.cover.text || "" : ""
        detail: browser.cover ? browser.cover.detail || "" : ""
        busy: !!(browser.cover && browser.cover.busy)
    }
    Item {
        id: coverKeys
        visible: !!browser.cover
        focus: !browser.grouped && !!browser.cover
        Keys.onPressed: (event) => {
            const c = browser.cover
            if (c && c.run && Buttons.is(event, Buttons.a)) { c.run(); event.accepted = true }
        }
    }
    // The grids scroll inside a band from under the chips to above the hints:
    // at rest every card in it is whole (Ui.fits hides the rest), with room
    // for the chosen card's glow; on the move, a card leaving is cut at the
    // band's edge rather than drawn over the chips or the hints.
    Item {
        id: gridBand
        clip: true
        anchors {
            left: parent.left; right: parent.right
            top: refinements.visible ? refinements.bottom : (chipBar.visible ? chipBar.bottom : countLabel.bottom)
            bottom: browserHints.top
            topMargin: 6; bottomMargin: 6
            leftMargin: browser.footer > 0 ? -16 : 0
            rightMargin: browser.footer > 0 ? -16 : 0
        }
    GridView {   // a chip's own cards in the games' place (chipItems)
        id: itemGrid
        visible: !browser.grouped && !browser.cover && !!browser.items
        focus: visible
        anchors.fill: grid
        model: browser.keptItems
        cellWidth: grid.cellWidth
        cellHeight: grid.cellHeight
        snapMode: GridView.SnapToRow
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: Math.max(0, height - cellHeight)
        highlightMoveDuration: Theme.normal
        CardLens { id: itemLens; view: itemGrid }
        delegate: Item {
            id: itemCell
            required property var modelData
            required property int index
            readonly property Item lensTarget: itemCard.item
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, itemGrid.contentY, itemGrid.height) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            width: itemGrid.cellWidth
            height: itemGrid.cellHeight
            readonly property real cardH: Math.max(1, Math.min(360, itemGrid.cellHeight - 40))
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
                    lensed: itemLens.wanted
                    lean: itemLens.velocity
                    neighbour: Ui.besideChosen(itemGrid, itemCell.index)
                    game: itemCell.modelData
                    selected: itemGrid.activeFocus && itemCell.index === itemGrid.currentIndex
                    onActivated: { itemGrid.currentIndex = itemCell.index; browser.itemOpened(itemCell.modelData) }
                }
            }
        }
        Keys.onPressed: (event) => {
            if (Buttons.is(event, Buttons.a) && browser.items[currentIndex]) {
                browser.itemOpened(browser.items[currentIndex]); event.accepted = true
            }
        }
    }
    Grid {   // the empty cards, laid out as the grid's own
        visible: coverWait.shown && !browser.grouped
        x: grid.x
        y: grid.y
        columns: Math.max(1, Math.round(grid.width / grid.cellWidth))
        Repeater {
            model: parent.columns * grid.rowsVisible
            Item {
                width: grid.cellWidth
                height: grid.cellHeight
                Placeholder { anchors.centerIn: parent; shape: "card"; width: 240; height: 360 }
            }
        }
    }
    GridView {
        id: grid
        visible: !browser.grouped && !browser.cover && !browser.items
        focus: !browser.grouped && !browser.cover && !browser.items
        anchors {
            fill: parent
            topMargin: 16; bottomMargin: 6
            leftMargin: browser.footer > 0 ? 0 : Theme.margin - 20
            rightMargin: browser.footer > 0 ? 0 : Theme.margin - 20
        }
        // As many columns as fit, spread to the full width (no ragged gap on the right).
        cellWidth: width / Math.max(1, Math.floor(width / (Theme.surfaceStyle.material === "liquid" ? 292 : 268)))
        // Leave enough room at the edge of each row for the focused card's bezel.
        readonly property int rowsVisible: Math.max(1, Math.round(height / 400))
        cellHeight: Math.max(1, Math.floor(height / rowsVisible))
        model: games
        snapMode: GridView.SnapToRow
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: Math.max(0, height - cellHeight)
        highlightMoveDuration: Theme.normal
        cacheBuffer: 800
        // A chip change (a new filter) gives every card another game: the
        // grid keeps its cards and hands them on instead of making a new set
        // in one frame (the slowest thing a chip change did).
        reuseItems: true
        CardLens { id: gridLens; view: grid }
        delegate: Item {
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
                lean: gridLens.velocity
                neighbour: Ui.besideChosen(grid, cell.index)
                height: Math.max(1, Math.min(360, grid.cellHeight - 40))
                width: height * 2 / 3
                game: cell.game
                // A chip (or the page) of one store or one system says it already.
                storeShown: browser.chips.length ? !!browser.gameChip.id : browser.provider !== ""
                systemShown: browser.chips.length ? !!browser.gameChip.platform : browser.platform !== ""
                readonly property var job: browser.shell && cell.game ? browser.shell.jobFor(cell.game.id) : null
                progress: job ? job.progress : -2
                // The view's attached properties live on the delegate's root.
                selected: cell.GridView.isCurrentItem && grid.activeFocus
                onActivated: {
                    grid.currentIndex = cell.index
                    grid.forceActiveFocus()
                    if (!cell.game || !cell.game.id) return
                    browser.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: browser.shell, gameId: cell.game.id })
                }
            }
        }
        Keys.onPressed: (event) => {
            const g = games.get(currentIndex)
            if (!g.id) return
            // OBS-01: A opens the game's page; X plays or installs.
            if (Buttons.is(event, Buttons.a)) {
                browser.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: browser.shell, gameId: g.id })
                event.accepted = true
            } else if (event.key === Buttons.x) {
                if (g.installed) browser.shell.launch(g.id)
                else if (!g.unsupported) browser.shell.install(g.id)
                event.accepted = true
            }
        }
    }

    }
    Notice {
        visible: !browser.cover && !browser.items && games.count === 0 && (!browser.grouped || browser.search || browser.genre || browser.show !== "all")
        anchors.centerIn: parent
        maxWidth: parent.width - 2 * Theme.margin
        text: browser.search || browser.genre ? "Nothing matches. Press Menu to change the search or genre."
            : browser.show === "favourites" ? "No favourites here yet. Add one from a game's page."
            : browser.show === "hidden" ? "No hidden games here."
            : browser.availableMode ? "Everything from here is installed."
            : "Nothing installed yet. Install games you own from Available."
    }

    HintBar {
        id: browserHints
        docked: !browser.ownHints
        visible: !keyboard.visible && !docked && hints.length > 0
        pill: browser.footer <= 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: browser.footer > 0 ? 6 : Theme.margin; bottomMargin: browser.footer > 0 ? (browser.footer - height) / 2 : 48 }
        // X is a game's second action everywhere (Details here, Install in
        // Available); only what applies to the focused game is shown.
        // The letter strip open: only what it does (moving jumps as you go).
        hints: jumper.visible ? [{ button: "a", text: "Done" }, { button: "b", text: "Close" }]
            : browser.grouped
            ? shelves.hints.concat([{ button: "start", text: "Options" }])
            : browser.items
            ? [{ button: "a", text: qsTr("Open") }, { button: "y", text: qsTr("Search") }, { button: "start", text: qsTr("Options") }]
            : browser.cover
            ? (browser.cover.action ? [{ button: "a", text: browser.cover.action }] : [])
              .concat([{ button: "y", text: qsTr("Search") }, { button: "start", text: qsTr("Options") }])
            : browser.gridHints
    }
    readonly property var gridHints: {
        const n = games.count, jobs = Backend.jobs
        const g = n && grid.currentIndex >= 0 ? games.get(grid.currentIndex) : null
        const h = []
        if (g && g.id) {
            h.push({ button: "a", text: qsTr("Details") })
            if (g.installed) h.push({ button: "x", text: browser.shell.runningId === g.id ? qsTr("Resume") : qsTr("Play") })
            else if (!g.unsupported && !browser.shell.jobFor(g.id)) h.push({ button: "x", text: qsTr("Install") })
        }
        h.push({ button: "y", text: "Search" }, { button: "start", text: "Options" })
        if (n > 1) h.push({ button: "select", text: "Jump to letter" })
        return h
    }

    LetterJump {
        id: jumper
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom
                  leftMargin: Theme.margin; rightMargin: Theme.margin; bottomMargin: 140 }
        returnFocus: grid
        onJump: (row) => grid.positionViewAtIndex(grid.currentIndex = row, GridView.Beginning)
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
        border.color: Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: browser.search ? browser.search + "▏" : "Type to search titles"
            color: browser.search ? Theme.text : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            elide: Text.ElideLeft
        }
    }
    OnScreenKeyboard {
        id: keyboard
        visible: false
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 40 }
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
