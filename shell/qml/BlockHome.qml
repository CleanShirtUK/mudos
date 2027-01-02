import QtQuick
import Mudos

// Home where the theme is hard-edged: the chosen game's art with its facts and
// its name, and under a line the games played lately, all on this console.
FocusScope {
    id: tab
    property var shell
    // The shelf keeps its height and its place over the hints; the art has the rest.
    readonly property real line: height - 520
    HomeFeed { id: feed; maxAvailable: 0; runningId: tab.shell ? tab.shell.runningId : "" }
    readonly property var entry: feed.items[row.currentIndex] || null
    readonly property var current: entry ? entry.game : null
    readonly property bool running: !!current && !!shell && shell.runningId === current.id
    function open() { shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: shell, gameId: current.id }) }

    Rectangle { y: Theme.barHeight; width: parent.width; height: tab.line - y; color: Theme.background }
    Item {
        y: Theme.barHeight
        width: parent.width
        height: tab.line - y
        clip: true
        HeroArt { width: parent.width; height: tab.line + 100; pictures: (tab.current && tab.current.art) || ({}) }
    }
    Rectangle {   // dark at the left, for the words
        y: Theme.barHeight
        width: parent.width
        height: tab.line - y
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Theme.fade(Theme.background, 0.94) }
            GradientStop { position: 0.36; color: Theme.fade(Theme.background, 0.76) }
            GradientStop { position: 0.68; color: Theme.fade(Theme.background, 0.14) }
            GradientStop { position: 1.0; color: Theme.fade(Theme.background, 0.04) }
        }
    }
    Facts {
        x: 92; y: 148
        width: 900
        items: Format.homeFacts(tab.entry, tab.running && !tab.shell.launchCover)
    }
    HeroTitle { visible: !!tab.current; x: 92; y: tab.line - 144; width: parent.width - x - Theme.margin; text: tab.current ? tab.current.title : "" }
    Rectangle { y: tab.line; width: parent.width; height: Theme.edge; color: Theme.rule }

    Text {
        visible: feed.count > 0
        x: Theme.margin; y: tab.line + 39
        text: qsTr("Recently played")
        color: Theme.text
        font.family: Theme.headingFont
        font.pixelSize: Theme.textBody
        font.weight: Theme.labelWeight
    }
    Text {
        visible: true
        anchors { right: parent.right; rightMargin: Theme.margin }
        y: tab.line + 39
        text: qsTr("Apps ›")
        color: Theme.textDim
        font.family: Theme.headingFont
        font.pixelSize: Theme.textBody
        font.weight: Theme.labelWeight
        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: tab.shell.push(Qt.resolvedUrl("AppsPage.qml"), { shell: tab.shell })
        }
    }
    ListView {
        id: row
        focus: true
        y: tab.line + 82
        width: parent.width
        height: 312
        orientation: ListView.Horizontal
        leftMargin: Theme.margin
        rightMargin: Theme.margin
        spacing: 40
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: Theme.margin
        preferredHighlightEnd: width - Theme.margin
        highlightMoveDuration: Theme.normal
        cacheBuffer: 1200
        model: feed.model
        onCountChanged: if (count && (currentIndex < 0 || currentIndex >= count)) currentIndex = 0
        delegate: Item {
            id: slot
            required property string key
            required property int index
            readonly property var entry: feed.entryFor(key)
            readonly property bool chosen: ListView.isCurrentItem && row.activeFocus
            // The gap beside the chosen one is measured from its shadow.
            width: chosen ? 524 : 480
            height: 312
            z: chosen ? 2 : 1
            WideCard {
                y: slot.chosen ? 12 : 27
                width: slot.chosen ? 512 : 480
                height: slot.chosen ? 288 : 270
                game: slot.entry.game
                badge: slot.entry.badge === "Playing" ? qsTr("Playing") : ""
                badgeTone: slot.entry.badgeTone || "accent"
                readonly property var job: game && game.id && tab.shell ? tab.shell.jobFor(game.id) : null
                progress: job ? job.progress : -2
                selected: slot.chosen
                onActivated: { row.currentIndex = slot.index; row.forceActiveFocus(); tab.open() }
            }
        }
        Keys.onPressed: (event) => {
            const a = Buttons.is(event, Buttons.a)
            if (!tab.current) { if (a) { tab.shell.takeFirstStep(); event.accepted = true } return }
            // OBS-01: A always opens the game's page; X plays it.
            if (a) { tab.open(); event.accepted = true }
            else if (event.key === Buttons.x) { tab.shell.launch(tab.current.id); event.accepted = true }
            else if (event.key === Buttons.y && tab.running) { tab.shell.askQuitGame(); event.accepted = true }
            else if (Buttons.is(event, Buttons.select)) { tab.shell.push(Qt.resolvedUrl("AppsPage.qml"), { shell: tab.shell }); event.accepted = true }
            else Sounds.step(row, event, "across")
        }
    }
    Notice {   // a new console: what to do first
        visible: feed.count === 0
        anchors.centerIn: parent
        maxWidth: 1100
        emphasis: true
        text: qsTr("No games installed yet")
        detail: tab.shell ? tab.shell.firstStepLine : ""
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; rightMargin: rise; bottomMargin: rise }
        hints: !tab.current ? (tab.shell && tab.shell.firstStep ? [{ button: "a", text: tab.shell.firstStep }] : [{ button: "select", text: qsTr("Apps") }])
            : [{ button: "a", text: qsTr("Details") }, { button: "x", text: tab.running ? qsTr("Resume") : qsTr("Play") }]
              .concat(tab.running ? [{ button: "y", text: qsTr("Quit game") }] : [], [{ button: "select", text: qsTr("Apps") }])
    }
}
