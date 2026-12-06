import QtQuick
import QtQuick.Effects
import Mudos

// Games in rows by a grouping (Menu › Group by): one shelf per platform,
// genre, series, player mode... Shared by Library (installed games) and
// Available (games to install). Each row filters on its own, and rows are
// only made as they scroll into view, so thousands of games stay quick.
// A plays (Library) or opens details (Available); X is the second action;
// Y opens the row in full.
FocusScope {
    id: view
    property var shell
    property string groupBy: "genre"
    property bool availableMode: false
    // The surrounding browser's choices, applied to every row.
    property string show: "all"        // all | favourites | hidden
    property string sort: "title"
    property string search: ""
    property string genre: ""
    property real topInset: 150
    // A fixed source, when the browser has one (a store's "See all").
    property string provider: ""
    property string platform: ""
    property string kind: ""

    // System ids to names, from every provider's systems.
    readonly property var platformNames: {
        const names = {}
        for (const p of Backend.providers)
            for (const pl of p.platforms || []) names[pl.id] = names[pl.id] || pl.name
        return names
    }

    GameFilter {   // the whole scope, to list the groups
        id: scope
        provider: view.provider
        platform: view.platform
        kind: view.kind
        installedOnly: !view.availableMode
        notInstalledOnly: view.availableMode
        favouritesOnly: view.show === "favourites"
        hiddenOnly: view.show === "hidden"
        search: view.search
        genre: view.genre
    }
    readonly property var groups: {
        Backend.games.revision; scope.revision
        // Groups folded into "other" (a series with one game...) get no row.
        return scope.groups(view.groupBy).filter(g => !g.small)
    }
    readonly property int count: groups.length

    ListView {
        id: rows
        focus: true
        // Dissolves under the button hints instead of running behind them.
        layer.enabled: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: rowsFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        anchors { fill: parent; topMargin: view.topInset }
        model: view.groups
        spacing: 36
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 520
        highlightMoveDuration: Theme.normal
        bottomMargin: 160
        cacheBuffer: 1200
        // A different grouping is a different list: start at its top.
        Connections {
            target: view
            function onGroupByChanged() { rows.currentIndex = 0; rows.positionViewAtBeginning() }
        }

        delegate: FocusScope {
            id: shelf
            required property var modelData
            required property int index
            readonly property string key: modelData.key
            readonly property string name: Format.groupName(view.groupBy, key, view.platformNames)
            // The focused game, for the hints.
            readonly property var focusGame: games.count && row.currentIndex >= 0 ? games.get(row.currentIndex) : null
            width: rows.width
            height: 64 + 430
            focus: ListView.isCurrentItem

            GameFilter {
                id: games
                provider: view.provider
                platform: view.platform
                kind: view.kind
                installedOnly: !view.availableMode
                notInstalledOnly: view.availableMode
                favouritesOnly: view.show === "favourites"
                hiddenOnly: view.show === "hidden"
                search: view.search
                genre: view.genre
                sort: view.sort
                groupBy: view.groupBy
                groupKey: shelf.key
                onCountChanged: if (count && (row.currentIndex < 0 || row.currentIndex >= count)) row.currentIndex = 0
            }

            Row {
                id: header
                x: Theme.margin
                spacing: 20
                height: 56
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: shelf.name
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.DemiBold
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: games.count + (games.count === 1 ? " game" : " games")
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                }
            }

            ListView {
                id: row
                focus: true
                anchors { left: parent.left; right: parent.right; top: header.bottom; topMargin: 12 }
                height: 410
                orientation: ListView.Horizontal
                leftMargin: Theme.margin
                rightMargin: Theme.margin
                spacing: Theme.gap
                model: games
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: Theme.margin
                preferredHighlightEnd: width - Theme.margin - 240
                highlightMoveDuration: Theme.normal
                cacheBuffer: 1200
                delegate: GameCard {
                    required property var model
                    anchors.verticalCenter: parent ? parent.verticalCenter : undefined
                    game: model.game
                    readonly property var job: view.shell.jobFor(model.game.id)
                    progress: job ? job.progress : -2
                    selected: ListView.isCurrentItem && row.activeFocus
                }
                Keys.onPressed: (event) => {
                    const g = games.get(currentIndex)
                    if (!g.id) return
                    if (Buttons.is(event, Buttons.a)) {
                        if (view.availableMode)
                            view.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: view.shell, gameId: g.id })
                        else
                            view.shell.launch(g.id)
                        event.accepted = true
                    } else if (event.key === Buttons.x) {
                        if (!view.availableMode)
                            view.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: view.shell, gameId: g.id })
                        else if (g.blocked) view.shell.toast(g.blocked, "warn")
                        else if (!g.unsupported) view.shell.install(g.id)
                        event.accepted = true
                    } else if (event.key === Buttons.y) {
                        view.shell.push(Qt.resolvedUrl("BrowsePage.qml"), {
                            shell: view.shell, title: shelf.name, groupBy: view.groupBy, groupKey: shelf.key,
                            provider: view.provider, platform: view.platform, kind: view.kind,
                            availableMode: view.availableMode })
                        event.accepted = true
                    }
                }
            }
        }
    }

    EdgeFade { id: rowsFade; target: rows }

    Text {
        visible: view.count === 0
        anchors.centerIn: parent
        text: view.availableMode ? "Everything you can install is already installed."
                                 : "Nothing installed yet. Install games you own from Available."
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }

    // Only what applies to the focused game.
    readonly property var hints: {
        const sh = rows.currentItem, g = sh ? sh.focusGame : null, jobs = Backend.jobs; Backend.games.revision
        if (!g || !g.id) return []
        const h = [{ button: "a", text: view.availableMode ? "Details" : "Play" }]
        if (!view.availableMode) h.push({ button: "x", text: "Details" })
        else if (!g.blocked && !g.installed && !g.unsupported && !view.shell.jobFor(g.id))
            h.push({ button: "x", text: "Install" })
        h.push({ button: "y", text: "See all" })
        return h
    }
}
