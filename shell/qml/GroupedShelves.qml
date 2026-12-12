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

    ListView {
        id: rows
        focus: true
        layer.enabled: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: rowsFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        anchors { fill: parent; topMargin: view.topInset }
        model: view.groups
        spacing: 32
        topMargin: 8
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 500
        highlightMoveDuration: Theme.normal
        bottomMargin: view.footer > 0 ? 116 : 140
        cacheBuffer: 1200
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
            readonly property bool onViewAll: games.count > 0 && row.currentIndex === 0
            readonly property var focusGame: games.count && row.currentIndex > 0 ? games.get(row.currentIndex - 1) : null
            width: rows.width
            height: 64 + 448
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
                onCountChanged: if (count && (row.currentIndex < 0 || row.currentIndex > count)) row.currentIndex = 0
            }

            Row {
                id: header
                x: view.sideMargin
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
                height: 432
                orientation: ListView.Horizontal
                clip: true
                layer.enabled: !atXBeginning || !atXEnd
                layer.effect: MultiEffect { maskEnabled: true; maskSource: rowFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
                leftMargin: view.sideMargin
                rightMargin: view.sideMargin
                spacing: Theme.surfaceStyle.material === "liquid" ? 48 : Theme.gap
                // Index 0 is "View All", indices 1..count are games.
                model: games.count > 0 ? games.count + 1 : 0
                keyNavigationEnabled: true
                highlightRangeMode: ListView.ApplyRange
                preferredHighlightBegin: view.sideMargin
                preferredHighlightEnd: width - view.sideMargin - 240
                highlightMoveDuration: Theme.normal
                cacheBuffer: 1200
                delegate: Item {
                    id: slot
                    required property int index
                    readonly property bool isViewAll: index === 0
                    readonly property var itemGame: { games.revision; return index > 0 ? games.get(index - 1) : ({}) }
                    readonly property bool isSel: ListView.isCurrentItem && row.activeFocus
                    width: 240
                    height: 360
                    anchors.verticalCenter: parent ? parent.verticalCenter : undefined
                    z: isSel ? 2 : 1

                    ViewAllCard {
                        anchors.fill: parent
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
                        anchors.fill: parent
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
                    if (Buttons.is(event, Buttons.a)) {
                        if (view.availableMode)
                            view.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: view.shell, gameId: g.id })
                        else
                            view.shell.launch(g.id)
                        event.accepted = true
                    } else if (event.key === Buttons.x) {
                        if (!view.availableMode)
                            view.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: view.shell, gameId: g.id })
                        else if (!g.unsupported) view.shell.install(g.id)
                        event.accepted = true
                    } else if (event.key === Buttons.y) {
                        shelf.openAll()
                        event.accepted = true
                    }
                }
            }
            EdgeFade {
                id: rowFade
                target: row
                fadeHeight: 0
                leftFadeWidth: row.atXBeginning ? 0 : 96
                rightFadeWidth: row.atXEnd ? 0 : 96
            }
        }
    }

    EdgeFade {
        id: rowsFade
        target: rows
        topFadeHeight: rows.contentY > rows.originY + rows.topMargin + 4 ? 72 : 0
        fadeHeight: rows.atYEnd ? 0 : (view.footer > 0 ? 115 : 140)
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
        const h = [{ button: "a", text: view.availableMode ? "Details" : "Play" }]
        if (!view.availableMode) h.push({ button: "x", text: "Details" })
        else if (!g.installed && !g.unsupported && !view.shell.jobFor(g.id))
            h.push({ button: "x", text: "Install" })
        h.push({ button: "y", text: "See all" })
        return h
    }
}
