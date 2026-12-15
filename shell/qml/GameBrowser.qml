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
    property string groupBy: "platform"
    readonly property bool grouped: view === "groups" && !fixedGroupBy
    readonly property var groupChips: Format.groupings.map(g => ({ name: g.text, groupBy: g.value }))
    readonly property var shownChips: grouped ? groupChips : chips
    readonly property int shownChip: grouped ? Math.max(0, Format.groupings.findIndex(g => g.value === groupBy)) : chip
    function moveShown(step) {
        if (grouped) groupBy = groupChips[(shownChip + step + groupChips.length) % groupChips.length].groupBy
        else moveChip(step)
    }
    readonly property Item active: grouped ? shelves : grid
    property real topInset: 150
    // A footer band the layout draws at the bottom of this space (Blades):
    // the content stops cleanly above it with a soft fade and the hints sit flat in it.
    property real footer: 0
    readonly property real side: footer > 0 ? 10 : Theme.margin

    // The chosen chip by key, so it survives chips coming and going.
    property string chipKey: ""
    readonly property int chip: Math.max(0, chips.findIndex(c => browser.keyOf(c) === chipKey))
    function keyOf(c) { return (c.id || "") + "/" + (c.platform || "") + "/" }
    function moveChip(step) { chipKey = keyOf(chips[(chip + step + chips.length) % chips.length]) }
    property string show: "all"            // all | favourites | hidden
    property string sort: "title"
    property string genre: ""
    property alias search: games.search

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
        if (!shows.some(x => x.value === show)) show = "all"
        if (!Format.groupings.some(x => x.value === groupBy)) groupBy = "platform"
    }
    readonly property var views: [{ value: "grid", text: "Grid" }, { value: "groups", text: "Grouped" }]
    function label(list, value) { const f = list.find(x => x.value === value); return f ? f.text : "" }

    GameFilter {
        id: games
        onCountChanged: if (count && (grid.currentIndex < 0 || grid.currentIndex >= count)) grid.currentIndex = 0
        provider: browser.chips.length && !browser.grouped ? (browser.chips[browser.chip] || {}).id || "" : browser.provider
        platform: browser.chips.length && !browser.grouped ? (browser.chips[browser.chip] || {}).platform || "" : browser.platform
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
    Item {
        id: chipBar
        visible: browser.shownChips.length > 0
        anchors { left: parent.left; leftMargin: browser.side
                  right: countLabel.visible ? countLabel.left : parent.right
                  rightMargin: countLabel.visible ? 32 : browser.side
                  top: parent.top; topMargin: browser.topInset }
        height: 52
        ButtonHint { id: lt; button: "lt"; anchors.verticalCenter: parent.verticalCenter }
        ListView {
            id: chipList
            anchors { left: lt.right; leftMargin: 24; right: parent.right; rightMargin: rt.width + 24
                      top: parent.top; bottom: parent.bottom }
            orientation: ListView.Horizontal
            spacing: 16
            // Chips running past an end fade out there instead of being cut.
            readonly property bool overflows: contentWidth > width + 1
            // Keep LiquidGlass chips out of an offscreen FBO so screen-space refraction stays aligned.
            layer.enabled: overflows && Theme.surfaceStyle.material !== "liquid"
            // Without the fade (Liquid), chips past the ends are cut at the
            // list's edge, not drawn under the LT/RT hints (B16).
            clip: overflows && !layer.enabled
            layer.effect: MultiEffect {
                maskEnabled: true
                maskSource: chipFade
                maskThresholdMin: 0.5
                maskSpreadAtMin: 1.0
            }
            interactive: false
            model: browser.shownChips
            currentIndex: browser.shownChip
            // The chosen chip stays clear of the faded ends (12% each side),
            // scrolled there explicitly: a range without a highlight item
            // left it under the fade.
            function reveal() {
                const it = currentItem
                if (!it || !overflows) { contentX = originX; return }
                const edge = Math.round(width * 0.14)
                let x = contentX
                if (it.x - x < edge) x = it.x - edge
                if (it.x + it.width - x > width - edge) x = it.x + it.width - width + edge
                contentX = Math.max(originX, Math.min(x, originX + contentWidth - width))
            }
            onCurrentIndexChanged: Qt.callLater(reveal)
            onWidthChanged: Qt.callLater(reveal)
            onContentWidthChanged: Qt.callLater(reveal)
            Behavior on contentX { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
            highlightFollowsCurrentItem: false
            delegate: Rectangle {
                required property var modelData
                required property int index
                readonly property bool on: index === browser.shownChip
                height: 52
                width: chipText.implicitWidth + 44
                radius: Theme.pill(height)
                color: on ? "transparent" : Theme.glass
                border.width: on ? 0 : 1
                border.color: Theme.glassRim
                Gel { anchors.fill: parent; visible: parent.on }
                Text {
                    id: chipText
                    anchors.centerIn: parent
                    text: modelData.name
                    color: parent.on ? Theme.selectedText : Theme.textDim
                    z: 1
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    font.weight: Font.DemiBold
                }
                TapHandler {
                    onTapped: {
                        Ui.touchMode = true
                        browser.chip = browser.chips.indexOf(modelData)
                    }
                }
            }
        }
        Rectangle {   // the fade: opaque in the middle, clear at an end with more chips past it
            id: chipFade
            anchors.fill: chipList
            visible: false
            layer.enabled: true
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0.0; color: chipList.atXBeginning ? "white" : "transparent" }
                GradientStop { position: 0.12; color: "white" }
                GradientStop { position: 0.88; color: "white" }
                GradientStop { position: 1.0; color: chipList.atXEnd ? "white" : "transparent" }
            }
        }
        ButtonHint {
            id: rt
            button: "rt"
            anchors.verticalCenter: parent.verticalCenter
            x: Math.min(chipList.x + chipList.contentWidth + 24, parent.width - width)
        }
    }
    Text {
        id: countLabel
        // The Library needs no count beside its filters (B16): its grid says it.
        visible: browser.availableMode || browser.show !== "all" || browser.grouped
        anchors { right: parent.right; rightMargin: browser.side; top: parent.top; topMargin: browser.topInset + 12 }
        text: (browser.grouped ? shelves.count + (shelves.count === 1 ? " group · " : " groups · ") : "")
              + games.count + " " + (browser.show === "favourites" ? (games.count === 1 ? "favourite" : "favourites")
              : browser.show === "hidden" ? "hidden"
              // The Library: what is on the console now (Available installs, the Store finds).
              : !browser.availableMode ? "installed · ready to play"
              : games.count === 1 ? "game" : "games")
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        // A fixed width, so the chip bar does not shift as the count changes.
        width: Math.max(implicitWidth, 170)
        horizontalAlignment: Text.AlignRight
    }
    // What is narrowing the list, so an empty or short grid explains itself.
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
        anchors {
            left: parent.left; leftMargin: browser.footer > 0 ? -28 : 0
            right: parent.right; rightMargin: browser.footer > 0 ? -28 : 0
            bottom: parent.bottom; bottomMargin: browser.footer > 0 ? browser.footer + 4 : 0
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

    EdgeFade {
        id: gridFade
        target: grid
        topFadeHeight: grid.contentY > grid.originY + grid.topMargin + 4 ? 72 : 0
        fadeHeight: grid.atYEnd ? 0 : (browser.footer > 0 ? 115 : 140)
    }

    GridView {
        id: grid
        visible: !browser.grouped
        focus: !browser.grouped
        anchors {
            left: parent.left; right: parent.right
            top: refinements.visible ? refinements.bottom : (chipBar.visible ? chipBar.bottom : countLabel.bottom)
            bottom: parent.bottom; bottomMargin: browser.footer > 0 ? browser.footer + 4 : 0
            topMargin: 22
            leftMargin: browser.footer > 0 ? -16 : Theme.margin - 20
            rightMargin: browser.footer > 0 ? -16 : Theme.margin - 20
        }
        // As many columns as fit, spread to the full width (no ragged gap on the right).
        cellWidth: width / Math.max(1, Math.floor(width / (Theme.surfaceStyle.material === "liquid" ? 292 : 268)))
        cellHeight: Theme.surfaceStyle.material === "liquid" ? 426 : 408
        model: games
        clip: true
        // Softly dissolves at top & bottom without hard-clipping artwork.
        layer.enabled: visible
        layer.effect: MultiEffect { maskEnabled: true; maskSource: gridFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 40
        preferredHighlightEnd: height - 120
        highlightMoveDuration: Theme.normal
        cacheBuffer: 800
        topMargin: 24
        bottomMargin: browser.footer > 0 ? 116 : 148
        delegate: Item {
            id: cell
            required property var game
            required property int index
            width: grid.cellWidth
            height: grid.cellHeight
            GameCard {
                anchors.centerIn: parent
                game: cell.game
                // A chip (or the page) of one store or one system says it already.
                storeShown: browser.chips.length ? !!(browser.chips[browser.chip] || {}).id : browser.provider !== ""
                systemShown: browser.chips.length ? !!(browser.chips[browser.chip] || {}).platform : browser.platform !== ""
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
            if (Buttons.is(event, Buttons.a)) {
                if (!browser.availableMode) browser.shell.launch(g.id)
                else browser.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: browser.shell, gameId: g.id })
                event.accepted = true
            } else if (event.key === Buttons.x && browser.availableMode) {
                if (!g.installed && !g.unsupported) browser.shell.install(g.id)
                event.accepted = true
            } else if (event.key === Buttons.x) {
                browser.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: browser.shell, gameId: g.id })
                event.accepted = true
            }
        }
    }

    Text {
        visible: games.count === 0 && (!browser.grouped || browser.search || browser.genre || browser.show !== "all")
        anchors.centerIn: parent
        width: parent.width - 2 * Theme.margin
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: browser.search || browser.genre ? "Nothing matches. Press Menu to change the search or genre."
            : browser.show === "favourites" ? "No favourites here yet. Add one from a game's page."
            : browser.show === "hidden" ? "No hidden games here."
            : browser.availableMode ? "Everything from here is installed."
            : "Nothing installed yet. Install games you own from Available."
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }

    HintBar {
        visible: !keyboard.visible
        pill: browser.footer <= 0
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin
                  rightMargin: browser.footer > 0 ? 6 : Theme.margin; bottomMargin: browser.footer > 0 ? (browser.footer - height) / 2 : 48 }
        // X is a game's second action everywhere (Details here, Install in
        // Available); only what applies to the focused game is shown.
        // The letter strip open: only what it does (moving jumps as you go).
        hints: jumper.visible ? [{ button: "a", text: "Done" }, { button: "b", text: "Close" }]
            : browser.grouped
            ? shelves.hints.concat([{ button: "start", text: "Options" }])
            : browser.gridHints
    }
    readonly property var gridHints: {
        const n = games.count, jobs = Backend.jobs
        const g = n && grid.currentIndex >= 0 ? games.get(grid.currentIndex) : null
        const h = []
        if (g && g.id) {
            h.push({ button: "a", text: browser.availableMode ? "Details" : "Play" })
            if (!browser.availableMode) h.push({ button: "x", text: "Details" })
            else if (!g.installed && !g.unsupported && !browser.shell.jobFor(g.id))
                h.push({ button: "x", text: "Install" })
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
