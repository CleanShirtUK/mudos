import QtQuick
import Mudos

// The Home blade: installed games down the left, most recent first; the one
// selected gets its hero art and what there is to know about it on the right.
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
        width: Math.round(parent.width * 0.41)
        height: Math.max(86, Math.floor((parent.height - y - 94 + spacing) / (86 + spacing)) * (86 + spacing) - spacing)
        model: feed.items
        keyNavigationEnabled: true
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - 90
        highlightMoveDuration: Theme.fast
        spacing: 4
        delegate: Item {
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, list.contentY, list.height) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            id: row
            required property var modelData
            readonly property var game: modelData.game
            readonly property string badge: modelData.badge || ""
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
                    text: Format.sourceName(row.game) + (row.badge === "Paused" ? " ·\u00a0" + row.badge : "")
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
            // OBS-01: A always opens the game's page (as SteamOS does);
            // X is the shortcut: Play / Resume, or Install.
            if (Buttons.is(event, Buttons.a)) {
                blade.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: blade.shell, gameId: blade.current.id })
                event.accepted = true
            } else if (event.key === Buttons.x) {
                if (blade.current.installed) blade.shell.launch(blade.current.id)
                else blade.shell.install(blade.current.id)
                event.accepted = true
            } else if (event.key === Buttons.y && blade.currentRunning) { blade.shell.quitGame(); event.accepted = true }
        }
    }
    // OBS-06: the selected game's hero art as a header, not the whole side,
    // and what there is to know about it below: when it was last played,
    // for how long, its genre, who it is for, and what it is.
    Item {
        id: preview
        visible: !!blade.current
        readonly property var g: blade.current || ({})
        anchors { left: list.right; leftMargin: 32; top: list.top
                  right: parent.right; rightMargin: 10; bottom: list.bottom }
        Rectangle {
            id: header
            anchors { top: parent.top; left: parent.left; right: parent.right }
            // Wide art's own shape (about 2:1), at most two fifths of the side.
            height: Math.round(Math.min(width / 2.1, parent.height * 0.4))
            color: "#eef3f6"
            radius: 6
            GameArt {
                anchors { fill: parent; margins: 6 }
                kind: "hero"        // hero, else landscape, else the cover, else a placeholder
                art: preview.g.art || ({})
                title: ""           // named just below
                provider: preview.g.provider || ""
            }
        }
        Column {
            id: about
            anchors { top: header.bottom; topMargin: 22; left: parent.left; leftMargin: 4; right: parent.right; rightMargin: 4 }
            spacing: 14
            Text {
                width: parent.width
                text: preview.g.title || ""
                color: "white"
                font.family: Theme.displayFont
                font.pixelSize: Theme.textTitle
                font.weight: Font.Bold
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Theme.textBody
                elide: Text.ElideRight
            }
            Grid {
                id: facts
                width: parent.width
                columns: 2
                columnSpacing: 28
                rowSpacing: 6
                readonly property var rows: {
                    const g = preview.g, out = []
                    if (g.lastPlayed) out.push([qsTr("Last played"), Format.ago(g.lastPlayed)])
                    if (g.playtime >= 60) out.push([qsTr("Play time"), Format.duration(g.playtime)])
                    if ((g.genres || []).length) out.push([qsTr("Genre"), g.genres.slice(0, 3).join(", ")])
                    if ((g.modes || []).length) out.push([qsTr("Players"), g.modes.slice(0, 3).join(", ")])
                    if (g.developer || g.year)
                        out.push([qsTr("Developer"), [g.developer, g.year ? String(g.year) : ""].filter(x => x).join("  ·\u00a0")])
                    return out
                }
                Repeater {
                    model: facts.rows.length * 2
                    Text {
                        required property int index
                        readonly property bool label: index % 2 === 0
                        width: label ? Math.min(implicitWidth, facts.width * 0.3) : facts.width - facts.columnSpacing - labelWidth.width
                        text: facts.rows[Math.floor(index / 2)][label ? 0 : 1]
                        color: label ? Qt.rgba(1, 1, 1, 0.62) : Qt.rgba(1, 1, 1, 0.92)
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        font.weight: label ? Font.DemiBold : Font.Normal
                        font.capitalization: label ? Font.AllUppercase : Font.MixedCase
                        font.letterSpacing: label ? 1 : 0
                        elide: Text.ElideRight
                    }
                }
                TextMetrics {   // the widest label, so values line up
                    id: labelWidth
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    font.weight: Font.DemiBold
                    font.capitalization: Font.AllUppercase
                    font.letterSpacing: 1
                    text: qsTr("Last played").length > qsTr("Developer").length ? qsTr("Last played") : qsTr("Developer")
                }
            }
        }
        Text {   // what it is, in as many lines as fit
            anchors { top: about.bottom; topMargin: 16; left: about.left; right: about.right; bottom: parent.bottom }
            visible: !!preview.g.description
            text: (preview.g.description || "").replace(/\s+/g, " ").trim()
            color: Qt.rgba(1, 1, 1, 0.82)
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            wrapMode: Text.WordWrap
            lineHeight: 1.12
            elide: Text.ElideRight
            maximumLineCount: Math.max(1, Math.floor(height / (font.pixelSize * 1.12 * 1.3)))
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
             : blade.currentRunning ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Resume") }, { button: "y", text: qsTr("Quit game") }]
             : !blade.current.installed ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Install") }]
             : [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Play") }]
    }
}
