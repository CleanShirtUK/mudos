import QtQuick
import QtQuick.Effects
import Mudos

// Games in rows by a grouping (Menu › Group by): one shelf per platform,
// genre, series, player mode... Shared by Library (installed games) and
// Available (games to install). Every shelf opens with a "View All" card.
FocusScope {
    id: view
    property var shell
    property string groupBy: "genre"
    property bool availableMode: false
    property string show: "all"        // all | favourites | hidden
    property string sort: "title"
    property string search: ""
    property string genre: ""
    property real topInset: 150
    property real footer: 0
    // Kept clear at the foot: the hints' band, when they are drawn over the list.
    property real footRoom: footer > 0 ? footer + 12 : 104
    property real sideMargin: Theme.margin
    property string provider: ""
    property string platform: ""

    readonly property var platformNames: {
        const names = {}
        for (const p of Backend.providers)
            for (const pl of p.platforms || []) names[pl.id] = names[pl.id] || pl.name
        return names
    }

    GameFilter {
        id: scope
        provider: view.provider
        platform: view.platform
        installedOnly: !view.availableMode
        notInstalledOnly: view.availableMode
        favouritesOnly: view.show === "favourites"
        hiddenOnly: view.show === "hidden"
        search: view.search
        genre: view.genre
    }
    readonly property var groups: {
        Backend.games.revision; scope.revision
        return scope.groups(view.groupBy).filter(g => !g.small)
    }
    readonly property int count: groups.length
    // The shelves, keyed by group (Ui.syncKeys): a library change moves,
    // adds or drains shelves; the others keep their cards (no pop-in).
    ListModel { id: shelfModel }
    onGroupsChanged: Ui.syncKeys(shelfModel, groups.map(g => String(g.key)))
    Component.onCompleted: Ui.syncKeys(shelfModel, groups.map(g => String(g.key)))
    function groupFor(key) { return groups.find(g => String(g.key) === key) || ({ key: key }) }
    // A new grouping, source, filter or sort: the shelves change over on a
    // diagonal front (Motion), the chosen chip having pressed in first.
    function regroup() { if (visible) Motion.cue("regroup", { direction: "diagonal" }) }
    onGroupByChanged: regroup()
    onProviderChanged: regroup()
    onPlatformChanged: regroup()
    onShowChanged: regroup()
    onSortChanged: regroup()
    onGenreChanged: regroup()
    Binding { target: Motion; property: "focusPull"; value: 0.45; when: view.visible && rows.activeFocus }
    // The ribbons rise as the list goes down.
    Connections {
        target: rows
        enabled: view.visible
        function onContentYChanged() { Motion.swell = Math.max(0, rows.contentY) / Math.max(1080, rows.contentHeight) * 0.25 }
    }
    onVisibleChanged: if (visible) Motion.swell = Math.max(0, rows.contentY) / Math.max(1080, rows.contentHeight) * 0.25

    ListView {
        id: rows
        focus: true
        // Never clipped (docs/themes/README.md, "Never clip"): each shelf's
        // title and row show while all of them is in view, above the hints,
        // and fade out whole when not (Ui.fits).
        function shows(shelf, item, inset) {
            return Ui.fits(shelf.y + item.y + inset, item.height - 2 * inset, contentY, height - view.footRoom)
        }
        anchors { fill: parent; topMargin: view.topInset }
        model: shelfModel
        spacing: 24
        // Liquid: shelves that make room slide to their place.
        displaced: Transition { enabled: Motion.full; NumberAnimation { properties: "y"; duration: Motion.ms(Theme.normal); easing.type: Easing.OutCubic } }
        topMargin: 8
        keyNavigationEnabled: true
        highlightRangeMode: ListView.NoHighlightRange
        // whole shelves at a time (Ui.wholeScroll), never one cut by the top
        function reveal() { const y = Ui.wholeScroll(rows, height - view.footRoom); if (Math.abs(y - contentY) > 0.5) { glide.to = y; glide.restart() } }
        onCurrentIndexChanged: { Qt.callLater(reveal); if (activeFocus) Sounds.play("move-shelf") }
        onHeightChanged: Qt.callLater(reveal)
        NumberAnimation { id: glide; target: rows; property: "contentY"; duration: Theme.normal; easing.type: Easing.OutCubic }
        highlightMoveDuration: Theme.normal
        bottomMargin: view.footRoom + 36
        cacheBuffer: 1200
        Connections {
            target: view
            function onGroupByChanged() { rows.currentIndex = 0; rows.positionViewAtBeginning() }
        }

        delegate: FocusScope {
            id: shelf
            required property string key
            required property int index
            readonly property var modelData: view.groupFor(key)
            readonly property string name: Format.groupName(view.groupBy, key, view.platformNames)
            readonly property bool onViewAll: games.count > 0 && row.currentIndex === 0
            readonly property var focusGame: games.count && row.currentIndex > 0 ? games.get(row.currentIndex - 1) : null
            width: rows.width
            height: header.height + 8 + Ui.shelfRowHeight + 8
            focus: ListView.isCurrentItem

            function openAll() {
                view.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
                    shell: view.shell, title: shelf.name, groupBy: view.groupBy, groupKey: shelf.key,
                    provider: view.provider, platform: view.platform,
                    availableMode: view.availableMode })
            }

            GameFilter {
                id: games
                provider: view.provider
                platform: view.platform
                installedOnly: !view.availableMode
                notInstalledOnly: view.availableMode
                favouritesOnly: view.show === "favourites"
                hiddenOnly: view.show === "hidden"
                search: view.search
                genre: view.genre
                sort: view.sort
                groupBy: view.groupBy
                groupKey: shelf.key
                function syncCards() { Ui.syncKeys(cardModel, count > 0 ? ["all"].concat(ids()) : []) }
                onCountChanged: {
                    syncCards()
                    if (count && (row.currentIndex < 0 || row.currentIndex > count)) row.currentIndex = 0
                }
                onRevisionChanged: syncCards()
                Component.onCompleted: syncCards()
            }
            // The cards, keyed by game: "all" (View All) first.
            ListModel { id: cardModel }

            ShelfHeader {   // title, its count under it (OBS-12)
                id: header
                // The title leads its cards on the beat.
                Choreo { id: headerEnter; target: header; extraDelay: -60; distance: 60 }
                transform: [headerEnter.shift, headerEnter.grow]
                opacity: (rows.shows(shelf, header, 0) ? 1 : 0) * headerEnter.fade
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                x: view.sideMargin
                width: shelf.width - 2 * view.sideMargin
                title: shelf.name
                subtitle: (games.count === 1 ? qsTr("1 game") : qsTr("%1 games").arg(Format.number(games.count)))
            }

            ListView {
                id: row
                opacity: rows.shows(shelf, row, 6) ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                focus: true
                anchors { left: parent.left; right: parent.right; top: header.bottom; topMargin: 12 }
                height: Ui.shelfRowHeight
                orientation: ListView.Horizontal
                leftMargin: view.sideMargin
                rightMargin: view.sideMargin
                spacing: Theme.surfaceStyle.material === "liquid" ? 48 : Theme.gap
                // Index 0 is "View All", indices 1..count are games.
                model: cardModel
                // Liquid: cards that make room for one arriving slide over.
                displaced: Transition { enabled: Motion.full; NumberAnimation { properties: "x"; duration: Motion.ms(Theme.normal); easing.type: Easing.OutCubic } }
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: view.sideMargin
                preferredHighlightEnd: width - view.sideMargin - Ui.shelfCardWidth
                highlightMoveDuration: Theme.normal
                cacheBuffer: 1200
                CardLens { id: shelfLens; view: row }
                property int lastIndex: 0
                onCurrentIndexChanged: {
                    if (activeFocus && currentIndex !== lastIndex) { Motion.nudge(currentIndex - lastIndex); Sounds.play("move") }
                    lastIndex = currentIndex
                }
                delegate: Item {
                    id: slot
                    readonly property Item lensTarget: isViewAll ? allCard : gameCard
                    readonly property int neighbour: row.activeFocus && Math.abs(index - row.currentIndex) === 1 ? index - row.currentIndex : 0
                    opacity: Ui.across(x, width, row, Theme.bareWallpaper) ? 1 : 0   // never cut but at the screen's edge
                    Behavior on opacity { NumberAnimation { duration: Theme.fast } }
                    required property int index
                    required property string key
                    readonly property bool isViewAll: key === "all"
                    readonly property var itemGame: { games.revision; Backend.games.revision; return isViewAll ? ({}) : Backend.games.get(key) }
                    readonly property bool isSel: ListView.isCurrentItem && row.activeFocus
                    width: Ui.shelfCardWidth
                    height: row.height
                    z: isSel ? 2 : 1

                    ViewAllCard {
                        id: allCard
                        anchors.verticalCenter: parent.verticalCenter
                        lensed: shelfLens.wanted
                        lean: shelfLens.velocity
                        neighbour: slot.neighbour
                        width: Ui.shelfCardWidth; height: Ui.shelfCardHeight
                        visible: slot.isViewAll
                        title: "View All"
                        count: games.count
                        selected: slot.isSel
                        onActivated: {
                            rows.currentIndex = shelf.index
                            row.currentIndex = 0
                            shelf.openAll()
                        }
                    }
                    GameCard {
                        id: gameCard
                        anchors.verticalCenter: parent.verticalCenter
                        lensed: shelfLens.wanted
                        lean: shelfLens.velocity
                        neighbour: slot.neighbour
                        width: Ui.shelfCardWidth; height: Ui.shelfCardHeight
                        visible: !slot.isViewAll
                        onActivated: {
                            rows.currentIndex = shelf.index
                            row.currentIndex = slot.index
                            if (slot.itemGame && slot.itemGame.id)
                                view.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: view.shell, gameId: slot.itemGame.id })
                        }
                        game: slot.itemGame
                        readonly property var job: slot.itemGame && slot.itemGame.id ? view.shell.jobFor(slot.itemGame.id) : null
                        progress: job ? job.progress : -2
                        selected: slot.isSel
                    }
                }
                Keys.onPressed: (event) => {
                    if (currentIndex === 0) {
                        if (Buttons.is(event, Buttons.a) || event.key === Buttons.y) {
                            shelf.openAll()
                            event.accepted = true
                        }
                        return
                    }
                    const g = games.get(currentIndex - 1)
                    if (!g || !g.id) return
                    // OBS-01: A opens the game's page; X plays or installs.
                    if (Buttons.is(event, Buttons.a)) {
                        view.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: view.shell, gameId: g.id })
                        event.accepted = true
                    } else if (event.key === Buttons.x) {
                        if (g.installed) view.shell.launch(g.id)
                        else if (!g.unsupported) view.shell.install(g.id)
                        event.accepted = true
                    } else if (event.key === Buttons.y) {
                        shelf.openAll()
                        event.accepted = true
                    }
                }
            }
        }
    }


    Text {
        visible: view.count === 0
        anchors.centerIn: parent
        text: view.availableMode ? "Everything you can install is already installed."
                                 : "Nothing installed yet. Install games you own from Available."
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }

    readonly property var hints: {
        const sh = rows.currentItem, jobs = Backend.jobs; Backend.games.revision
        if (sh && sh.onViewAll) return [{ button: "a", text: "View all" }]
        const g = sh ? sh.focusGame : null
        if (!g || !g.id) return []
        const h = [{ button: "a", text: qsTr("Details") }]
        if (g.installed) h.push({ button: "x", text: view.shell.runningId === g.id ? qsTr("Resume") : qsTr("Play") })
        else if (!g.unsupported && !view.shell.jobFor(g.id)) h.push({ button: "x", text: qsTr("Install") })
        h.push({ button: "y", text: "See all" })
        return h
    }
}
