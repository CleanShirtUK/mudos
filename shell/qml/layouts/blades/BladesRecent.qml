import QtQuick
import Mudos

// The Home blade: installed games down the left, most recent first; the one
// selected shown large on the right with what it is and when it was played.
FocusScope {
    id: blade
    property var shell
    readonly property var current: list.currentItem && list.count ? list.currentItem.game : null
    readonly property bool currentRunning: !!current && shell.runningId === current.id

    GameFilter {
        id: games
        installedOnly: true
        sort: "recent"
        onCountChanged: if (count && (list.currentIndex < 0 || list.currentIndex >= count)) list.currentIndex = 0
    }

    ListView {
        id: list
        focus: true
        x: 52; y: 130
        width: 600
        height: parent.height - y - 110
        model: games
        clip: true
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 78
        highlightMoveDuration: Theme.fast
        spacing: 4
        delegate: Item {
            id: row
            required property var model
            readonly property var game: model.game
            readonly property bool chosen: ListView.isCurrentItem && list.activeFocus
            width: list.width
            height: 74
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
                color: Qt.rgba(0, 0, 0, 0.12)
            }
            GameArt {
                id: thumb
                x: 8; anchors.verticalCenter: parent.verticalCenter
                width: 39; height: 58
                art: row.game.art; title: ""; provider: row.game.provider
            }
            Text {
                anchors { left: thumb.right; leftMargin: 20; right: parent.right; rightMargin: 16; verticalCenter: parent.verticalCenter }
                text: row.game.title
                color: row.chosen ? "#1d2328" : "white"
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                font.weight: row.chosen ? Font.DemiBold : Font.Normal
                elide: Text.ElideRight
            }
        }
        Keys.onPressed: (event) => {
            if (!blade.current) {
                if (Buttons.is(event, Buttons.a)) { blade.shell.showTab(2); event.accepted = true }
                return
            }
            if (Buttons.is(event, Buttons.a)) { blade.shell.launch(blade.current.id); event.accepted = true }
            else if (event.key === Buttons.x) {
                blade.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: blade.shell, gameId: blade.current.id })
                event.accepted = true
            } else if (event.key === Buttons.y && blade.currentRunning) { blade.shell.quitGame(); event.accepted = true }
        }
    }

    // The selected game, large.
    Rectangle {
        id: tile
        visible: !!blade.current
        x: 700; y: 130
        width: Math.min(parent.width - x - 60, 900)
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
            elide: Text.ElideRight
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.25)
        }
        Text {
            text: {
                const g = blade.current
                if (!g) return ""
                if (blade.currentRunning) return "Paused · " + Format.sourceName(g)
                const parts = [Format.sourceName(g)]
                if (g.lastPlayed) parts.push("Played " + Format.ago(g.lastPlayed))
                if (g.playtime >= 60) parts.push(Format.duration(g.playtime))
                return parts.join("  ·  ")
            }
            color: Qt.rgba(1, 1, 1, 0.85)
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }
    Column {
        visible: games.count === 0
        anchors.centerIn: parent
        spacing: 16
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "No games installed yet"; color: "white"
               font.family: Theme.displayFont; font.pixelSize: Theme.textTitle; font.weight: Font.Bold }
        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Install what you own from Available."
               color: Qt.rgba(1, 1, 1, 0.85); font.family: Theme.font; font.pixelSize: Theme.textBody }
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: 48 }
        hints: !blade.current ? [{ button: "a", text: "Open Available" }]
             : blade.currentRunning ? [{ button: "a", text: "Resume" }, { button: "y", text: "Quit game" }, { button: "x", text: "Details" }]
             : [{ button: "a", text: "Play" }, { button: "x", text: "Details" }]
    }
}
