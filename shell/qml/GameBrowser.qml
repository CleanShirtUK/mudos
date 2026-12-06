import QtQuick
import QtCore
import Mudos

// A grid of games that stays usable at thousands of entries: chips for the
// source (LT/RT), Y to search, Menu for sort / show / genre, View to jump by
// letter. Used by the Library tab and by each Store shelf's "See all".
FocusScope {
    id: browser
    property var shell
    // Source chips [{id, platform, name}]; none for a fixed scope.
    property var chips: []
    property string provider: ""          // fixed scope when there are no chips
    property string platform: ""
    property bool storeMode: false         // games you can get: not installed ones
    property string settingsKey: "library"
    property real topInset: 150

    property int chip: 0
    property string show: storeMode ? "all" : "installed"     // installed | all | favourites | hidden
    property string sort: "title"
    property string genre: ""
    property alias search: games.search

    Settings {
        category: "browser-" + browser.settingsKey
        property alias chip: browser.chip
        property alias show: browser.show
        property alias sort: browser.sort
    }

    readonly property var sorts: [
        { value: "title", text: "Title" }, { value: "recent", text: "Recently played" },
        { value: "added", text: "Recently added" }, { value: "playtime", text: "Most played" },
        { value: "size", text: "Size" }, { value: "year", text: "Release year" },
        { value: "rating", text: "Rating" }]
    readonly property var shows: storeMode
        ? [{ value: "all", text: "Everything" }, { value: "favourites", text: "Favourites" },
           { value: "hidden", text: "Hidden games" }]
        : [{ value: "installed", text: "Installed" }, { value: "all", text: "Everything you own" },
           { value: "favourites", text: "Favourites" }, { value: "hidden", text: "Hidden games" }]
    function label(list, value) { const f = list.find(x => x.value === value); return f ? f.text : "" }

    GameFilter {
        id: games
        onCountChanged: if (count && (grid.currentIndex < 0 || grid.currentIndex >= count)) grid.currentIndex = 0
        provider: browser.chips.length ? (browser.chips[browser.chip] || {}).id || "" : browser.provider
        platform: browser.chips.length ? (browser.chips[browser.chip] || {}).platform || "" : browser.platform
        installedOnly: browser.show === "installed"
        notInstalledOnly: browser.storeMode && browser.show === "all"
        favouritesOnly: browser.show === "favourites"
        hiddenOnly: browser.show === "hidden"
        genre: browser.genre
        sort: browser.sort
    }
    onChipsChanged: if (chip >= chips.length) chip = 0

    function openOptions() {
        const genres = games.genres()
        const rows = [
            { label: "Sort by", value: label(sorts, sort), current: sort, choices: sorts,
              pick: (v) => browser.sort = v },
            { label: "Show", value: label(shows, show), current: show, choices: shows,
              pick: (v) => browser.show = v }]
        if (genres.length || genre)
            rows.push({ label: "Genre", value: genre || "Any", current: genre,
                        choices: [{ value: "", text: "Any" }].concat(genres.map(g => ({ value: g, text: g }))),
                        pick: (v) => browser.genre = v })
        rows.push({ label: "Search", value: search ? "“" + search + "”" : "", action: () => openSearch() })
        if (search || genre)
            rows.push({ label: "Clear search and genre", action: () => { browser.search = ""; browser.genre = "" } })
        options.rows = rows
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
        if (event.key === Buttons.lt && chips.length) { chip = (chip - 1 + chips.length) % chips.length; event.accepted = true }
        else if (event.key === Buttons.rt && chips.length) { chip = (chip + 1) % chips.length; event.accepted = true }
        else if (event.key === Buttons.y) { openSearch(); event.accepted = true }
        else if (event.key === Buttons.start) { openOptions(); event.accepted = true }
        else if (event.key === Buttons.select) { openLetters(); event.accepted = true }
    }

    // ---- source chips -------------------------------------------------------
    Item {
        id: chipBar
        visible: browser.chips.length > 0
        anchors { left: parent.left; leftMargin: Theme.margin; right: countLabel.left; rightMargin: 32
                  top: parent.top; topMargin: browser.topInset }
        height: 52
        ButtonHint { id: lt; button: "lt"; anchors.verticalCenter: parent.verticalCenter }
        ListView {
            id: chipList
            anchors { left: lt.right; leftMargin: 16; right: rt.left; rightMargin: 16
                      top: parent.top; bottom: parent.bottom }
            orientation: ListView.Horizontal
            spacing: 16
            clip: true
            interactive: false
            model: browser.chips
            currentIndex: browser.chip
            highlightRangeMode: ListView.ApplyRange
            preferredHighlightBegin: 120
            preferredHighlightEnd: width - 120
            highlightMoveDuration: Theme.normal
            delegate: Rectangle {
                required property var modelData
                required property int index
                readonly property bool on: index === browser.chip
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
            }
        }
        ButtonHint {
            id: rt
            button: "rt"
            anchors.verticalCenter: parent.verticalCenter
            x: Math.min(chipList.x + chipList.contentWidth + 16, parent.width - width)
        }
    }
    Text {
        id: countLabel
        anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: browser.topInset + 12 }
        text: games.count + " " + (browser.show === "installed" ? "installed"
              : browser.show === "favourites" ? "favourites" : browser.show === "hidden" ? "hidden" : "games")
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
    }
    // What is narrowing the list, so an empty or short grid explains itself.
    Text {
        id: refinements
        anchors { left: parent.left; leftMargin: Theme.margin; right: parent.right; rightMargin: Theme.margin
                  top: chipBar.visible ? chipBar.bottom : countLabel.bottom; topMargin: 18 }
        readonly property var parts: {
            const p = []
            if (browser.search) p.push("Search: “" + browser.search + "”")
            if (browser.genre) p.push(browser.genre)
            if (browser.sort !== "title") p.push("Sorted by " + browser.label(browser.sorts, browser.sort).toLowerCase())
            return p
        }
        visible: parts.length > 0
        height: visible ? implicitHeight : 0
        text: parts.join("   ·   ")
        color: Theme.accent
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        elide: Text.ElideRight
    }

    GridView {
        id: grid
        focus: true
        anchors { left: parent.left; right: parent.right; top: refinements.visible ? refinements.bottom : (chipBar.visible ? chipBar.bottom : countLabel.bottom)
                  bottom: parent.bottom; topMargin: 28; leftMargin: Theme.margin - 12 }
        cellWidth: 288
        cellHeight: 392
        model: games
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: 40
        preferredHighlightEnd: height - 120
        highlightMoveDuration: Theme.normal
        cacheBuffer: 800
        topMargin: 16
        bottomMargin: 140
        delegate: Item {
            id: cell
            required property var game
            width: grid.cellWidth
            height: grid.cellHeight
            GameCard {
                anchors.centerIn: parent
                game: cell.game
                readonly property var job: browser.shell.jobFor(cell.game.id)
                progress: job ? job.progress : -2
                // The view's attached properties live on the delegate's root.
                selected: cell.GridView.isCurrentItem && grid.activeFocus
            }
        }
        Keys.onPressed: (event) => {
            const g = games.get(currentIndex)
            if (!g.id) return
            if (Buttons.is(event, Buttons.a)) {
                if (g.installed && !browser.storeMode) browser.shell.launch(g.id)
                else browser.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: browser.shell, gameId: g.id })
                event.accepted = true
            } else if (event.key === Buttons.x && browser.storeMode) {
                if (!g.installed && !g.unsupported) browser.shell.install(g.id)
                event.accepted = true
            } else if (event.key === Buttons.x) {
                browser.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: browser.shell, gameId: g.id })
                event.accepted = true
            }
        }
    }

    Text {
        visible: games.count === 0
        anchors.centerIn: parent
        width: parent.width - 2 * Theme.margin
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.WordWrap
        text: browser.search || browser.genre ? "Nothing matches. Press Menu to change the search or genre."
            : browser.show === "installed" ? "Nothing installed here yet. Press Menu › Show › Everything you own."
            : browser.show === "favourites" ? "No favourites here yet. Add one from a game's page."
            : browser.show === "hidden" ? "No hidden games here."
            : "No games from this source."
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }

    Rectangle {   // keeps the hints readable over the grid
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: 220
        gradient: Gradient {
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.7; color: Theme.background }
        }
    }
    HintBar {
        visible: !keyboard.visible
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: browser.storeMode ? "Details" : "Play" },
                { button: "x", text: browser.storeMode ? "Install" : "Details" },
                { button: "y", text: "Search" }, { button: "start", text: "Options" },
                { button: "select", text: "Jump to letter" }]
    }

    LetterJump {
        id: jumper
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom
                  leftMargin: Theme.margin; rightMargin: Theme.margin; bottomMargin: 140 }
        returnFocus: grid
        onJump: (row) => grid.positionViewAtIndex(grid.currentIndex = row, GridView.Beginning)
    }

    // Search as you type: the grid narrows with every letter.
    Rectangle {
        visible: keyboard.visible
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 20 }
        width: 900
        height: 84
        radius: Theme.pill(height)
        color: Theme.glass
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
        function done() { visible = false; grid.currentIndex = 0; grid.forceActiveFocus() }
        onTyped: (text) => browser.search = browser.search + text
        onBackspace: browser.search = browser.search.slice(0, -1)
        onEnter: done()
        onClosed: done()
    }

    OptionsSheet {
        id: options
        anchors.fill: parent
        returnFocus: grid
    }
}
