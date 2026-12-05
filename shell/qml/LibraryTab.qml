import QtQuick
import Mudos

// Every game, filterable by provider. Y toggles installed-only.
FocusScope {
    id: tab
    property var shell
    property int filter: 0
    property bool installedOnly: true
    // All, each store, then one chip per emulated system (local ROMs and ROM
    // libraries such as RomM together), then the rest (ports).
    readonly property var filters: {
        const list = [{ id: "", platform: "", name: "All" }]
        const systems = {}
        for (const p of Backend.providers) {
            if (p.kind === "store" && p.id !== "romm") list.push({ id: p.id, platform: "", name: p.name })
            for (const pl of p.platforms || [])
                systems[pl.id] = systems[pl.id] || pl.name
        }
        Object.keys(systems).sort((a, b) => systems[a].localeCompare(systems[b]))
            .forEach(id => list.push({ id: "", platform: id, name: systems[id] }))
        for (const p of Backend.providers)
            if (p.kind !== "store" && p.kind !== "system") list.push({ id: p.id, platform: "", name: p.name })
        return list
    }

    GameFilter {
        id: games
        onCountChanged: if (count && (grid.currentIndex < 0 || grid.currentIndex >= count)) grid.currentIndex = 0
        provider: tab.filters[tab.filter] ? tab.filters[tab.filter].id : ""
        platform: tab.filters[tab.filter] ? tab.filters[tab.filter].platform : ""
        installedOnly: tab.installedOnly
    }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.lt) { filter = (filter - 1 + filters.length) % filters.length; event.accepted = true }
        else if (event.key === Buttons.rt) { filter = (filter + 1) % filters.length; event.accepted = true }
        else if (event.key === Buttons.y) { installedOnly = !installedOnly; event.accepted = true }
    }

    Item {
        id: chips
        anchors { left: parent.left; leftMargin: Theme.margin; right: countLabel.left; rightMargin: 32
                  top: parent.top; topMargin: 150 }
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
            model: tab.filters
            currentIndex: tab.filter
            highlightRangeMode: ListView.ApplyRange
            preferredHighlightBegin: 120
            preferredHighlightEnd: width - 120
            highlightMoveDuration: Theme.normal
            delegate: Rectangle {
                required property var modelData
                required property int index
                readonly property bool on: index === tab.filter
                height: 52
                width: label.implicitWidth + 44
                radius: 26
                color: on ? Theme.text : Theme.surface
                Text {
                    id: label
                    anchors.centerIn: parent
                    text: modelData.name
                    color: parent.on ? Theme.background : Theme.textDim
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
            // Right after the last chip while they fit; pinned to the edge once they scroll.
            x: Math.min(chipList.x + chipList.contentWidth + 16, parent.width - width)
        }
    }
    Text {
        id: countLabel
        anchors { right: parent.right; rightMargin: Theme.margin; verticalCenter: chips.verticalCenter }
        text: games.count + (tab.installedOnly ? " installed" : " games")
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
    }

    GridView {
        id: grid
        focus: true
        anchors { left: parent.left; right: parent.right; top: chips.bottom; bottom: parent.bottom
                  topMargin: 40; leftMargin: Theme.margin - 12 }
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
            required property var game
            width: grid.cellWidth
            height: grid.cellHeight
            GameCard {
                anchors.centerIn: parent
                game: parent.game
                readonly property var job: tab.shell.jobFor(parent.game.id)
                progress: job ? job.progress : -2
                selected: GridView.isCurrentItem && grid.activeFocus
            }
        }
        Keys.onPressed: (event) => {
            const g = games.get(currentIndex)
            if (!g.id) return
            if (Buttons.is(event, Buttons.a)) {
                if (g.installed) tab.shell.launch(g.id)
                else tab.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: tab.shell, gameId: g.id })
                event.accepted = true
            } else if (event.key === Buttons.x) {
                tab.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: tab.shell, gameId: g.id })
                event.accepted = true
            }
        }
    }

    Text {
        visible: games.count === 0
        anchors.centerIn: parent
        text: tab.installedOnly ? "Nothing installed here yet. Press Y to show everything you own."
                                : "No games from this source."
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Play" }, { button: "x", text: "Details" },
                { button: "y", text: tab.installedOnly ? "Show all" : "Installed only" }]
    }
}
