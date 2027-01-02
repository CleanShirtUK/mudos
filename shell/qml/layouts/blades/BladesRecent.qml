import QtQuick
import Mudos

// The Home blade: what was played last, newest first, and at the foot Search.
// Beside them, the chosen game: its picture in a frame, its facts, and what it
// is.
FocusScope {
    id: blade
    property var shell
    signal searching()
    HomeFeed { id: feed; maxAvailable: 0; maxItems: 8; runningId: blade.shell ? blade.shell.runningId : "" }
    readonly property var entry: feed.items[list.currentIndex] || null
    readonly property var current: entry ? entry.game : null
    readonly property bool running: !!current && !!shell && shell.runningId === current.id
    readonly property real listTop: Theme.barHeight + 24
    readonly property real room: Ui.wholeRows(finder.y - 24 - listTop, true)   // the list's: eight, so it stays put
    readonly property real col: 600
    function openGame() { if (current) shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: shell, gameId: current.id }) }
    function play(event) {
        if (event.key === Buttons.x && current) { shell.launch(current.id); event.accepted = true }
        else if (event.key === Buttons.y && running) { shell.askQuitGame(); event.accepted = true }
    }

    Text {
        x: 60; y: Theme.barHeight - 18 - height
        text: qsTr("Home")
        color: Theme.barText
        style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.4)
        font.family: Theme.headingFont
        font.pixelSize: Theme.textLarge
    }

    // ---- played last -------------------------------------------------------------
    Item {
        x: 36; y: blade.listTop
        width: blade.col; height: blade.room
        BlockGrid {
            id: list
            focus: true
            clip: true
            grooved: true
            model: feed.model
            delegate: Item {
                id: cell
                required property int index
                required property string key
                readonly property var entry: feed.entryFor(key)
                width: list.cellWidth; height: list.cellHeight
                BlockCard {
                    width: list.cardWidth; height: list.cardHeight
                    art: cell.entry.game.art
                    title: cell.entry.game.title || ""
                    about: Format.madeFor(cell.entry.game)
                    readonly property var job: blade.shell && cell.entry.game.id ? blade.shell.jobFor(cell.entry.game.id) : null
                    progress: job ? job.progress : -2
                    selected: cell.GridView.isCurrentItem && list.activeFocus
                    onActivated: { list.currentIndex = cell.index; list.forceActiveFocus(); blade.openGame() }
                }
            }
            Keys.onPressed: (event) => {
                if (Nav.sideways(event)) return
                if (event.key === Qt.Key_Up && currentIndex <= 0) { if (!event.isAutoRepeat) Sounds.play("edge"); event.accepted = true }
                else if (event.key === Qt.Key_Down && currentIndex >= count - 1) { if (!event.isAutoRepeat) { Sounds.play("move"); finder.forceActiveFocus() } event.accepted = true }
                else if (Buttons.is(event, Buttons.a) && blade.current) { Sounds.play("confirm"); blade.openGame(); event.accepted = true }
                else { blade.play(event); if (!event.accepted) Sounds.step(list, event) }
            }
        }
    }
    BladeGroove {
        visible: feed.count > 0
        x: 36; y: blade.listTop
        width: blade.col + 14; height: blade.room
        open: list.activeFocus
        from: list.currentIndex * 74 - list.contentY - 2
        to: from + 74 + 44 + 2
    }

    // ---- search, where the original had its disc tray -----------------------------
    Item {
        id: finder
        x: 36; y: parent.height - Theme.footHeight - 92
        width: parent.width - 2 * x; height: 72
        Keys.onPressed: (event) => {
            if (event.key === Qt.Key_Up) { Sounds.play("move"); list.forceActiveFocus(); event.accepted = true }
            else if (event.key === Qt.Key_Down) { if (!event.isAutoRepeat) Sounds.play("edge"); event.accepted = true }
            else if (Buttons.is(event, Buttons.a)) { Sounds.play("confirm"); blade.searching(); event.accepted = true }
        }
        Rectangle { x: 20; y: 6; width: parent.width - 20; height: 60; radius: 30; color: Qt.rgba(0, 0, 0, 0.06); border.width: 2; border.color: Qt.rgba(0, 0, 0, 0.36) }
        BladeLight { visible: finder.activeFocus; x: 20; y: 6; width: parent.width - 20; height: 60; tile: true; radius: 30 }
        Rectangle {
            width: 72; height: 72; radius: 36
            color: Theme.background
            border.width: 2; border.color: Qt.rgba(0, 0, 0, 0.42)
            Icon { anchors.centerIn: parent; name: "search"; size: 34; color: Theme.text }
        }
        Text {
            x: 100; anchors.verticalCenter: parent.verticalCenter
            text: qsTr("Search your games and every store")
            color: Theme.text
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
        }
        TapHandler { onTapped: { Ui.touchMode = true; blade.searching() } }
    }

    // ---- the chosen one ---------------------------------------------------------
    Item {
        id: about
        visible: !!blade.current
        readonly property var g: blade.current || ({})
        x: 36 + blade.col + 52; y: blade.listTop
        width: parent.width - x - 50
        height: finder.y - y - 24
        Rectangle {   // a picture in a frame of light
            id: frame
            width: parent.width; height: Math.round((width - 18) * 9 / 16) + 18
            radius: Theme.radius
            color: Qt.rgba(1, 1, 1, 0.5)
            border.width: 2; border.color: Qt.rgba(0, 0, 0, 0.45)
            GamePicture { anchors { fill: parent; margins: 9 } game: about.g; decodeSize: Qt.size(960, 540) }
        }
        Text {
            id: name
            y: frame.height + 20
            width: parent.width
            text: about.g.title || ""
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
            font.weight: Font.Bold
            elide: Text.ElideRight
        }
        Facts { id: facts; y: name.y + name.height + 14; width: parent.width; room: 32 * 3 + 24; items: Format.homeFacts(blade.entry, blade.running && !blade.shell.launchCover) }
        Text {
            y: facts.y + facts.height + 16
            width: parent.width
            height: parent.height - y
            visible: height > 60
            text: (about.g.description || "").replace(/\s+/g, " ").trim()
            textFormat: Text.PlainText
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            lineHeight: 1.14
            wrapMode: Text.WordWrap
            maximumLineCount: Math.max(1, Math.floor(height / (Theme.textSmall * 1.36)))
            elide: Text.ElideRight
        }
    }
    Notice {   // a new console: what to do first
        id: first
        visible: feed.count === 0
        anchors.centerIn: parent
        maxWidth: 900
        emphasis: true
        text: qsTr("No games installed yet")
        detail: blade.shell ? blade.shell.firstStepLine : ""
    }
    Keys.onPressed: (event) => { if (!blade.current && Buttons.is(event, Buttons.a)) { blade.shell.takeFirstStep(); event.accepted = true } }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom }
        inset: 56
        hints: finder.activeFocus ? [{ button: "a", text: qsTr("Search") }]
             : !blade.current ? (blade.shell && blade.shell.firstStep ? [{ button: "a", text: blade.shell.firstStep }] : [])
             : [{ button: "a", text: qsTr("Details") }, { button: "x", text: blade.running ? qsTr("Resume") : qsTr("Play") },
                blade.running ? { button: "y", text: qsTr("Quit game") } : { button: "y", text: qsTr("Search") }]
    }
}
