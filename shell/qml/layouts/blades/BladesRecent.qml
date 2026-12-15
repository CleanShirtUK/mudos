import QtQuick
import QtQuick.Effects
import Mudos

// The Home blade: installed games down the left, most recent first; the one
// selected shown large on the right with what it is and when it was played.
FocusScope {
    id: blade
    property var shell
    readonly property var currentEntry: list.currentIndex >= 0 && list.currentIndex < feed.items.length ? feed.items[list.currentIndex] : null
    readonly property var current: currentEntry ? currentEntry.game : null
    readonly property bool currentRunning: !!current && shell.runningId === current.id

    HomeFeed {
        id: feed
        runningId: blade.shell ? blade.shell.runningId : ""
        onCountChanged: if (count && (list.currentIndex < 0 || list.currentIndex >= count)) list.currentIndex = 0
    }

    Rectangle {   // the list sits in a shallow tray
        x: list.x - 8; y: list.y - 8
        width: list.width + 16; height: list.height + 16
        radius: 16
        color: Qt.rgba(0, 0, 0, 0.10)
        border.color: Qt.rgba(1, 1, 1, 0.32)
        border.width: 2
    }
    ListView {
        id: list
        focus: true
        x: 10; y: 10
        width: 640
        height: parent.height - y - 118
        model: feed.items
        clip: true
        layer.enabled: !atYBeginning || !atYEnd
        layer.effect: MultiEffect { maskEnabled: true; maskSource: listFade; maskThresholdMin: 0.5; maskSpreadAtMin: 1.0 }
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 90
        highlightMoveDuration: Theme.fast
        spacing: 4
        delegate: Item {
            id: row
            required property var modelData
            readonly property var game: modelData.game
            readonly property string badge: modelData.badge || ""
            readonly property string badgeTone: modelData.badgeTone || "accent"
            readonly property bool chosen: ListView.isCurrentItem && list.activeFocus
            width: list.width
            height: 86
            Rectangle {
                anchors.fill: parent
                radius: 4
                visible: row.chosen
                gradient: Gradient {
                    GradientStop { position: 0; color: "#ffffff" }
                    GradientStop { position: 1; color: "#dfe6ea" }
                }
                border.color: Qt.rgba(0, 0, 0, 0.15)
            }
            Rectangle {
                anchors.fill: parent
                radius: 4
                visible: !row.chosen
                color: Qt.rgba(1, 1, 1, 0.07)
            }
            GameArt {
                id: thumb
                x: 8; anchors.verticalCenter: parent.verticalCenter
                width: 48; height: 70
                art: row.game.art; title: ""; provider: row.game.provider
            }
            Column {
                anchors { left: thumb.right; leftMargin: 20; right: parent.right; rightMargin: 16; verticalCenter: parent.verticalCenter }
                Text {
                    width: parent.width
                    text: row.game.title
                    color: row.chosen ? "#1d2328" : "white"
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    text: Format.sourceName(row.game) + (row.badge ? " ·\u00a0" + row.badge : "")
                    color: row.chosen ? "#4a5359" : Qt.rgba(1, 1, 1, 0.8)
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                    elide: Text.ElideRight
                }
            }
        }
        Keys.onPressed: (event) => {
            if (!blade.current) {
                if (Buttons.is(event, Buttons.a)) { blade.shell.showTab(2); event.accepted = true }
                return
            }
            if (Buttons.is(event, Buttons.a)) {
                if (blade.current.installed) blade.shell.launch(blade.current.id)
                else blade.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: blade.shell, gameId: blade.current.id })
                event.accepted = true
            } else if (event.key === Buttons.x) {
                if (!blade.current.installed) blade.shell.install(blade.current.id)
                else blade.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: blade.shell, gameId: blade.current.id })
                event.accepted = true
            } else if (event.key === Buttons.y && blade.currentRunning) { blade.shell.quitGame(); event.accepted = true }
        }
    }
    EdgeFade {
        id: listFade
        target: list
        topFadeHeight: list.atYBeginning ? 0 : 28
        fadeHeight: list.atYEnd ? 0 : 42
    }

    // The selected game, large.
    Rectangle {
        id: tile
        visible: !!blade.current
        x: 690; y: 10
        width: Math.min(parent.width - x - 10, 900)
        height: width * 9 / 16
        color: "white"
        radius: 6
        GameArt {
            anchors { fill: parent; margins: 6 }
            kind: "hero"
            art: blade.current ? blade.current.art : ({})
            title: blade.current ? blade.current.title : ""
            provider: blade.current ? blade.current.provider : ""
        }
    }
    Column {
        visible: !!blade.current
        anchors { left: tile.left; right: tile.right; top: tile.bottom; topMargin: 28 }
        spacing: 10
        Text {
            width: parent.width
            text: blade.current ? blade.current.title : ""
            color: "white"
            font.family: Theme.displayFont
            font.pixelSize: Theme.textTitle
            font.weight: Font.Bold
            wrapMode: Text.WordWrap   // the whole title, never cut (F22)
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.25)
        }
        Text {
            text: {
                const g = blade.current
                if (!g) return ""
                if (blade.currentRunning) return "Paused ·\u00a0" + Format.sourceName(g)
                const parts = [Format.sourceName(g)]
                if (g.lastPlayed) parts.push("Played " + Format.ago(g.lastPlayed))
                if (g.playtime >= 60) parts.push(Format.duration(g.playtime))
                return parts.join("  ·\u00a0")
            }
            color: Qt.rgba(1, 1, 1, 0.85)
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }
    Column {
        visible: feed.count === 0
        anchors.centerIn: parent
        spacing: 16
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "No games installed yet"; color: "white"
               font.family: Theme.displayFont; font.pixelSize: Theme.textTitle; font.weight: Font.Bold }
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Install what you own from Available."
               color: Qt.rgba(1, 1, 1, 0.85); font.family: Theme.font; font.pixelSize: Theme.textBody }
    }
    HintBar {
        pill: false
        anchors { right: parent.right; rightMargin: 6; bottom: parent.bottom; bottomMargin: (96 - height) / 2 }
        hints: !blade.current ? [{ button: "a", text: "Open Available" }]
             : blade.currentRunning ? [{ button: "a", text: "Resume" }, { button: "y", text: "Quit game" }, { button: "x", text: "Details" }]
             : [{ button: "a", text: "Play" }, { button: "x", text: "Details" }]
    }
}
