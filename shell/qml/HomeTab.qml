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
    function commitHero() {
        if (heroDebounce.running) return
        const url = tab.pendingHeroUrl
        if (!url) return
        if (tab.useSlotB) {
            if (url === tab.heroUrlB || heroA.opacity > 0.01) return
            tab.heroUrlA = url
            if (heroA.status === Image.Ready) tab.useSlotB = false
        } else {
            if (url === tab.heroUrlA || heroB.opacity > 0.01) return
            tab.heroUrlB = url
            if (heroB.status === Image.Ready) tab.useSlotB = true
        }
    }
    Timer {
        id: heroDebounce
        interval: 260
        onTriggered: tab.commitHero()
    }
    onPendingHeroUrlChanged: heroDebounce.restart()
    Component.onCompleted: if (pendingHeroUrl) { heroUrlA = pendingHeroUrl; useSlotB = false }

    // In an item of their own: which is on top is between the two of them
    // (their z), and neither may cover the shade, the cards or the words.
    Item {
        anchors.fill: parent
        Image {
            id: heroA
            anchors.fill: parent
            source: tab.heroUrlA
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            cache: true
            sourceSize: Qt.size(1920, 1080)
            z: tab.useSlotB ? 0 : 1
            opacity: status !== Image.Ready ? 0.0 : !tab.useSlotB || heroB.opacity < 1 ? 1.0 : 0.0
            onStatusChanged: {
                if (status === Image.Ready && tab.heroUrlA === tab.pendingHeroUrl && tab.useSlotB
                        && !heroDebounce.running && heroA.opacity <= 0.01)
                    tab.useSlotB = false
                if (status === Image.Error) { Ui.markArtMissing(tab.heroUrlA); tab.heroFailures++ }
            }
            onOpacityChanged: if (opacity === 0) tab.commitHero()
            Behavior on opacity { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
        }
        Image {
            id: heroB
            anchors.fill: parent
            source: tab.heroUrlB
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            cache: true
            sourceSize: Qt.size(1920, 1080)
            z: tab.useSlotB ? 1 : 0
            opacity: status !== Image.Ready ? 0.0 : tab.useSlotB || heroA.opacity < 1 ? 1.0 : 0.0
            onStatusChanged: {
                if (status === Image.Ready && tab.heroUrlB === tab.pendingHeroUrl && !tab.useSlotB
                        && !heroDebounce.running && heroB.opacity <= 0.01)
                    tab.useSlotB = true
                if (status === Image.Error) { Ui.markArtMissing(tab.heroUrlB); tab.heroFailures++ }
            }
            onOpacityChanged: if (opacity === 0) tab.commitHero()
            Behavior on opacity { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
        }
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
        leftMargin: Theme.margin
        rightMargin: Theme.margin
        spacing: Theme.cardGap
        model: feed.model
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
            required property string key
            readonly property var modelData: feed.entryFor(key)
            required property int index
            readonly property bool isSel: ListView.isCurrentItem && row.activeFocus
            width: 240
            height: row.height
            z: isSel ? 2 : 1
            GameCard {
                anchors.verticalCenter: parent.verticalCenter
                game: slot.modelData.game
                badge: slot.modelData.badge === "Installed" ? "" : slot.modelData.badge   // said under the title
                badgeTone: slot.modelData.badgeTone
                readonly property var job: slot.modelData.game && slot.modelData.game.id ? tab.shell.jobFor(slot.modelData.game.id) : null
                progress: job ? job.progress : -2
                selected: slot.isSel
                caption: false   // named large below the row
            }
        }
        Keys.onPressed: (event) => {
            if (!tab.current) {
                if (Buttons.is(event, Buttons.a)) { tab.shell.takeFirstStep(); event.accepted = true }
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
                if (tab.currentRunning && !tab.shell.launchCover) return Format.spaced([qsTr("Paused"), Format.sourceName(g)])
                const parts = [Format.sourceName(g)]
                if (!g.installed) parts.push(qsTr("Recently added, ready to install"))
                else if (tab.currentEntry && tab.currentEntry.badge === "Installed") parts.push(qsTr("Recently installed"))
                const time = g.playtime >= 60 ? Format.duration(g.playtime) : ""
                if (g.lastPlayed) parts.push(time ? qsTr("Played %1, %2 in all").arg(Format.ago(g.lastPlayed)).arg(time)
                                                  : qsTr("Played %1").arg(Format.ago(g.lastPlayed)))
                else if (time) parts.push(qsTr("%1 played").arg(time))
                return Format.spaced(parts)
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

    // Empty console: point the player at the first step.
    Column {
        visible: feed.count === 0
        anchors.centerIn: parent
        spacing: 24
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: qsTr("No games installed yet")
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
            text: tab.shell ? tab.shell.firstStepLine : ""
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: !tab.current ? [{ button: "a", text: tab.shell ? tab.shell.firstStep : "" }]
             : tab.currentRunning ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Resume") }, { button: "y", text: qsTr("Quit game") }]
             : !tab.current.installed ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Install") }]
             : [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Play") }]
    }
}
