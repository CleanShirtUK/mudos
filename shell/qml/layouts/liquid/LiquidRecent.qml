import QtQuick
import Mudos

// Liquid Home: unified GameCard design with clean spacing (zero card overlap),
// subtle glass bezel, badges for Recently Installed / Recently Added, and smooth
// hero backdrop updates.
FocusScope {
    id: tab
    property var shell
    readonly property var currentEntry: row.currentIndex >= 0 && row.currentIndex < feed.items.length ? feed.items[row.currentIndex] : null
    readonly property var current: currentEntry ? currentEntry.game : null
    readonly property bool currentRunning: !!current && shell && shell.runningId === current.id
    onCurrentChanged: if (activeFocus || visible) Ui.liquidHero = current
    onVisibleChanged: if (visible) Ui.liquidHero = current

    // The lines lean towards the chosen card while the row has the controller.
    Binding { target: Motion; property: "focusPull"; value: 0.9; when: tab.visible && row.activeFocus }
    HomeFeed {
        id: feed
        runningId: tab.shell ? tab.shell.runningId : ""
        onCountChanged: if (count && (row.currentIndex < 0 || row.currentIndex >= count)) row.currentIndex = 0
    }

    Halo { target: heroWords }   // over the hero art: a soft glow behind the words
    Column {
        id: heroWords
        visible: !!tab.current
        // At boot the title rises in after the bar, before the cards.
        Choreo { id: wordsEnter; target: heroWords; kinds: ["boot"]; bootDelay: 760; distance: 50 }
        transform: [wordsEnter.shift]
        opacity: wordsEnter.fade
        x: Theme.margin; y: 210
        width: parent.width - 2 * Theme.margin
        spacing: 12
        Text {
            width: parent.width
            text: tab.current ? tab.current.title : ""
            color: "white"
            font.family: Theme.displayFont
            font.pixelSize: Theme.textHero
            font.weight: Font.Bold
            wrapMode: Text.WordWrap   // the whole title, never cut (F22)
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.35)
        }
        Text {
            text: {
                const g = tab.current
                if (!g) return ""
                if (tab.currentRunning) return "Paused ·\u00a0" + Format.sourceName(g)
                const parts = [Format.sourceName(g)]
                if (!g.installed) parts.push("Recently added ·\u00a0Available to install")
                else if (tab.currentEntry && tab.currentEntry.badge === "Installed") parts.push("Recently installed")
                if (g.lastPlayed) parts.push("Played " + Format.ago(g.lastPlayed))
                if (g.playtime >= 60) parts.push(Format.duration(g.playtime))
                return parts.join("  ·\u00a0")
            }
            color: Qt.rgba(1, 1, 1, 0.88)
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }

    ListView {
        id: row
        focus: true
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; bottomMargin: 130 }
        height: 432
        orientation: ListView.Horizontal
        leftMargin: Theme.margin
        rightMargin: Theme.margin
        // Generous gap: 240px card + 8px glass margin each side + 1.06 scale leaves >20px crisp gap.
        spacing: 48
        model: feed.items
        // Keep LiquidGlass cards out of an offscreen FBO so screen-space refraction
        // stays aligned and never drops cards on Liquid Home.
        clip: false
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: Theme.margin
        preferredHighlightEnd: width - Theme.margin - 260
        highlightMoveDuration: Theme.normal
        keyNavigationEnabled: true
        cacheBuffer: 1200
        // The selection flows along the row; the ribbons drift with it.
        CardLens { id: homeLens; view: row }
        property int lastIndex: 0
        onCurrentIndexChanged: {
            if (activeFocus && currentIndex !== lastIndex) {
                Motion.nudge(currentIndex - lastIndex)
                Sounds.play("move")
            }
            lastIndex = currentIndex
        }
        delegate: Item {
            id: slot
            required property var modelData
            required property int index
            readonly property bool isSel: ListView.isCurrentItem && row.activeFocus
            readonly property Item lensTarget: homeCard
            width: 240
            height: row.height
            z: isSel ? 2 : 1
            GameCard {
                id: homeCard
                anchors.verticalCenter: parent.verticalCenter
                lensed: homeLens.wanted
                lean: homeLens.velocity
                neighbour: row.activeFocus && Math.abs(slot.index - row.currentIndex) === 1 ? slot.index - row.currentIndex : 0
                game: slot.modelData.game
                badge: slot.modelData.badge
                badgeTone: slot.modelData.badgeTone
                readonly property var job: slot.modelData.game && slot.modelData.game.id ? tab.shell.jobFor(slot.modelData.game.id) : null
                progress: job ? job.progress : -2
                selected: slot.isSel
                caption: false
                onActivated: {
                    row.currentIndex = slot.index
                    if (slot.modelData.game && slot.modelData.game.id)
                        tab.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: tab.shell, gameId: slot.modelData.game.id })
                }
            }
        }
        Keys.onPressed: (event) => {
            if (!tab.current) {
                if (Buttons.is(event, Buttons.a)) { tab.shell.showTab(2); event.accepted = true }
                return
            }
            // OBS-01: A always opens the game's page (as SteamOS does);
            // X is the shortcut: Play / Resume, or Install.
            if (Buttons.is(event, Buttons.a)) {
                tab.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: tab.shell, gameId: tab.current.id })
                event.accepted = true
            } else if (event.key === Buttons.x) {
                if (tab.current.installed) tab.shell.launch(tab.current.id)
                else tab.shell.install(tab.current.id)
                event.accepted = true
            } else if (event.key === Buttons.y && tab.currentRunning) {
                tab.shell.quitGame(); event.accepted = true
            }
        }
    }

    Notice {   // a new console: what to do first
        visible: feed.count === 0
        anchors.centerIn: parent
        maxWidth: 1100
        emphasis: true
        text: qsTr("No games installed yet")
        detail: qsTr("Press A to see the games you own and install one. Stores you have not signed in to yet are in System › Accounts.")
    }

    HintBar {
        id: homeHints
        Choreo { id: hintsEnter; target: homeHints; kinds: ["boot"]; bootDelay: 1300; distance: 30 }
        transform: [hintsEnter.shift]
        opacity: hintsEnter.fade
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 48 }
        hints: !tab.current ? [{ button: "a", text: "Open Available" }]
             : tab.currentRunning ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Resume") }, { button: "y", text: qsTr("Quit game") }]
             : !tab.current.installed ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Install") }]
             : [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Play") }]
    }
}
