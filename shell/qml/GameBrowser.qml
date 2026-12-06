import QtQuick
import QtCore
import QtQuick.Effects
import Mudos

// A grid of games that stays usable at thousands of entries: chips for the
// source (LT/RT), Y to search, Menu for sort / show / genre, View to jump by
// letter. The Library tab shows what is installed; each Collection shelf's
// "See all" shows what can be installed.
FocusScope {
    id: browser
    property var shell
    // Source chips [{id, platform, name}]; none for a fixed scope.
    property var chips: []
    property string provider: ""          // fixed scope when there are no chips
    property string platform: ""
    property string kind: ""               // ports: recomp | port | game
    property bool collectionMode: false    // games you can install, not installed ones
    property string settingsKey: "library"
    property real topInset: 150

    // The chosen chip by key, so it survives chips coming and going.
    property string chipKey: ""
    readonly property int chip: Math.max(0, chips.findIndex(c => browser.keyOf(c) === chipKey))
    function keyOf(c) { return (c.id || "") + "/" + (c.platform || "") + "/" + (c.kind || "") }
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
    }

    readonly property var sorts: [
        { value: "title", text: "Title" }, { value: "recent", text: "Recently played" },
        { value: "added", text: "Recently added" }, { value: "playtime", text: "Most played" },
        { value: "size", text: "Size" }, { value: "year", text: "Release year" },
        { value: "rating", text: "Rating" }]
    readonly property var shows: [
        { value: "all", text: collectionMode ? "Everything you can install" : "Everything installed" },
        { value: "favourites", text: "Favourites" }, { value: "hidden", text: "Hidden games" }]
    // Settings saved by older versions may name a view that no longer exists.
    Component.onCompleted: if (!shows.some(x => x.value === show)) show = "all"
    function label(list, value) { const f = list.find(x => x.value === value); return f ? f.text : "" }

    GameFilter {
        id: games
        onCountChanged: if (count && (grid.currentIndex < 0 || grid.currentIndex >= count)) grid.currentIndex = 0
        provider: browser.chips.length ? (browser.chips[browser.chip] || {}).id || "" : browser.provider
        platform: browser.chips.length ? (browser.chips[browser.chip] || {}).platform || "" : browser.platform
        kind: browser.chips.length ? (browser.chips[browser.chip] || {}).kind || "" : browser.kind
        installedOnly: !browser.collectionMode
        notInstalledOnly: browser.collectionMode
        favouritesOnly: browser.show === "favourites"
        hiddenOnly: browser.show === "hidden"
        genre: browser.genre
        sort: browser.sort
    }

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
        if (event.key === Buttons.lt && chips.length > 1) { moveChip(-1); event.accepted = true }
        else if (event.key === Buttons.rt && chips.length > 1) { moveChip(1); event.accepted = true }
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
            // Chips running past an end fade out there instead of being cut.
            readonly property bool overflows: contentWidth > width + 1
            layer.enabled: overflows
            layer.effect: MultiEffect {
                maskEnabled: true
                maskSource: chipFade
                maskThresholdMin: 0.5
                maskSpreadAtMin: 1.0
            }
            interactive: false
            model: browser.chips
            currentIndex: browser.chip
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
            x: Math.min(chipList.x + chipList.contentWidth + 16, parent.width - width)
        }
    }
    Text {
        id: countLabel
        anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: browser.topInset + 12 }
        text: games.count + " " + (browser.show === "favourites" ? (games.count === 1 ? "favourite" : "favourites")
              : browser.show === "hidden" ? "hidden" : games.count === 1 ? "game" : "games")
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
                  bottom: parent.bottom; topMargin: 28; leftMargin: Theme.margin - 14; rightMargin: Theme.margin - 14 }
        // As many columns as fit, spread to the full width (no ragged gap on the right).
        cellWidth: width / Math.max(1, Math.floor(width / 268))
        cellHeight: 408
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
                if (!browser.collectionMode) browser.shell.launch(g.id)
                else browser.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: browser.shell, gameId: g.id })
                event.accepted = true
            } else if (event.key === Buttons.x && browser.collectionMode) {
                if (g.blocked) browser.shell.toast(g.blocked, "warn")
                else if (!g.installed && !g.unsupported) browser.shell.install(g.id)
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
            : browser.show === "favourites" ? "No favourites here yet. Add one from a game's page."
            : browser.show === "hidden" ? "No hidden games here."
            : browser.collectionMode ? "Everything from here is installed."
            : "Nothing installed yet. Install games you own from the Collection."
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
        // X is a game's second action everywhere (Details here, Install in
        // the Collection); only what applies to the focused game is shown.
        hints: {
            const n = games.count, jobs = Backend.jobs
            const g = n && grid.currentIndex >= 0 ? games.get(grid.currentIndex) : null
            const h = []
            if (g && g.id) {
                h.push({ button: "a", text: browser.collectionMode ? "Details" : "Play" })
                if (!browser.collectionMode) h.push({ button: "x", text: "Details" })
                else if (!g.blocked && !g.installed && !g.unsupported && !browser.shell.jobFor(g.id))
                    h.push({ button: "x", text: "Install" })
            }
            h.push({ button: "y", text: "Search" }, { button: "start", text: "Options" })
            if (n > 1) h.push({ button: "select", text: "Jump to letter" })
            return h
        }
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
