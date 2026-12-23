import QtQuick
import QtQuick.Effects
import Mudos

// Home: recently played, recently installed ("Installed" badge), and recently
// added Available games ("New" badge). Smooth double-buffered hero crossfade.
FocusScope {
    id: tab
    property var shell
    property real topInset: 150      // room for the layout's own bar
    readonly property var currentEntry: row.currentIndex >= 0 && row.currentIndex < feed.items.length ? feed.items[row.currentIndex] : null
    readonly property var current: currentEntry ? currentEntry.game : null
    readonly property bool currentRunning: !!current && shell && shell.runningId === current.id

    HomeFeed {
        id: feed
        runningId: tab.shell ? tab.shell.runningId : ""
        onCountChanged: if (count && (row.currentIndex < 0 || row.currentIndex >= count)) row.currentIndex = 0
    }

    // Smooth double-buffered hero crossfade (debounced slightly on fast scroll)
    // The first art not known to fail (Ui.missingArt), as GameArt does.
    property int heroFailures: 0
    property string pendingHeroUrl: {
        heroFailures
        const a = current && current.art
        return a ? [a.hero, a.landscape, a.cover].find(u => u && !Ui.artMissing(u)) || "" : ""
    }
    property bool useSlotB: false
    property string heroUrlA: ""
    property string heroUrlB: ""
    Timer {
        id: heroDebounce
        interval: 80
        onTriggered: {
            const url = tab.pendingHeroUrl
            if (!url) return
            if (tab.useSlotB) {
                if (url === tab.heroUrlB) return
                tab.heroUrlA = url
            } else {
                if (url === tab.heroUrlA) return
                tab.heroUrlB = url
            }
        }
    }
    onPendingHeroUrlChanged: heroDebounce.restart()
    Component.onCompleted: if (pendingHeroUrl) { heroUrlA = pendingHeroUrl; useSlotB = false }

    Image {
        id: heroA
        anchors.fill: parent
        source: tab.heroUrlA
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        cache: true
        sourceSize: Qt.size(1920, 1080)
        opacity: (!tab.useSlotB && status === Image.Ready) ? 1.0 : 0.0
        onStatusChanged: {
            if (status === Image.Ready && tab.heroUrlA === tab.pendingHeroUrl && tab.useSlotB) tab.useSlotB = false
            if (status === Image.Error) { Ui.markArtMissing(tab.heroUrlA); tab.heroFailures++ }
        }
        Behavior on opacity { NumberAnimation { duration: 420; easing.type: Easing.InOutCubic } }
    }
    Image {
        id: heroB
        anchors.fill: parent
        source: tab.heroUrlB
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        cache: true
        sourceSize: Qt.size(1920, 1080)
        opacity: (tab.useSlotB && status === Image.Ready) ? 1.0 : 0.0
        onStatusChanged: {
            if (status === Image.Ready && tab.heroUrlB === tab.pendingHeroUrl && !tab.useSlotB) tab.useSlotB = true
            if (status === Image.Error) { Ui.markArtMissing(tab.heroUrlB); tab.heroFailures++ }
        }
        Behavior on opacity { NumberAnimation { duration: 420; easing.type: Easing.InOutCubic } }
    }

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.fade(Theme.background, 0.9) }
            GradientStop { position: 0.45; color: Theme.fade(Theme.background, 0.4) }
            GradientStop { position: 1.0; color: Theme.fade(Theme.background, 0.95) }
        }
    }

    ListView {
        id: row
        focus: true
        anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: tab.topInset + 12 }
        height: 432
        orientation: ListView.Horizontal
        clip: true
        layer.enabled: !atXBeginning || !atXEnd
        layer.effect: MultiEffect { maskEnabled: true; maskSource: rowFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        leftMargin: Theme.margin
        rightMargin: Theme.margin
        spacing: Theme.gap
        model: feed.items
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: Theme.margin
        preferredHighlightEnd: width - Theme.margin - 240
        highlightMoveDuration: Theme.normal
        keyNavigationEnabled: true
        cacheBuffer: 1200
        delegate: Item {
            id: slot
            opacity: Ui.across(x, width, row, Theme.bareWallpaper) ? 1 : 0   // never cut but at the screen's edge
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            required property var modelData
            required property int index
            readonly property bool isSel: ListView.isCurrentItem && row.activeFocus
            width: 240
            height: row.height
            z: isSel ? 2 : 1
            GameCard {
                anchors.verticalCenter: parent.verticalCenter
                game: slot.modelData.game
                badge: slot.modelData.badge
                badgeTone: slot.modelData.badgeTone
                readonly property var job: slot.modelData.game && slot.modelData.game.id ? tab.shell.jobFor(slot.modelData.game.id) : null
                progress: job ? job.progress : -2
                selected: slot.isSel
                caption: false   // named large below the row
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
                tab.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: tab.shell, gameId: tab.current.id })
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
    EdgeFade {
        id: rowFade
        target: row
        fadeHeight: 0
        leftFadeWidth: row.atXBeginning ? 0 : 96
        rightFadeWidth: row.atXEnd ? 0 : 96
    }

    // Selected game details.
    Column {
        visible: !!tab.current
        anchors { left: parent.left; leftMargin: Theme.margin; top: row.bottom; topMargin: 48; right: parent.right }
        spacing: 16
        Text {
            text: tab.current ? tab.current.title : ""
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.pixelSize: Theme.textHero
            font.weight: Font.Bold
            width: parent.width - Theme.margin
            wrapMode: Text.WordWrap   // the whole title, never cut (F22)
        }
        Text {
            text: {
                const g = tab.current
                if (!g) return ""
                if (tab.currentRunning) return "Paused · " + Format.sourceName(g)
                const parts = [Format.sourceName(g)]
                if (!g.installed) parts.push("Recently added · Available to install")
                else if (tab.currentEntry && tab.currentEntry.badge === "Installed") parts.push("Recently installed")
                if (g.lastPlayed) parts.push("Played " + Format.ago(g.lastPlayed))
                if (g.playtime >= 60) parts.push(Format.duration(g.playtime))
                return parts.join("  ·  ")
            }
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            width: parent.width - Theme.margin
            wrapMode: Text.WordWrap   // a long source and history wrap, never run off (OBS-12)
            maximumLineCount: 2
            elide: Text.ElideRight
        }
    }

    // Empty console: point the player at Available.
    Column {
        visible: feed.count === 0
        anchors.centerIn: parent
        spacing: 24
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "No games installed yet"
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.pixelSize: Theme.textTitle
            font.weight: Font.DemiBold
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(implicitWidth, tab.width - 2 * Theme.margin)
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: "Sign in to your stores, then install what you own from Available."
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: !tab.current ? [{ button: "a", text: "Open Available" }]
             : tab.currentRunning ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Resume") }, { button: "y", text: qsTr("Quit game") }]
             : !tab.current.installed ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Install") }]
             : [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Play") }]
    }
}
