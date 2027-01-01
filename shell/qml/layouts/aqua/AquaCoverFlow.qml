import QtQuick
import Mudos

// Installed games as a flow of covers on black, most recent first: the
// chosen one faces you, the rest turn away to either side, each over its
// reflection. Its name and details below. A plays, X opens its page.
FocusScope {
    id: flow
    property var shell
    readonly property var currentEntry: view.currentIndex >= 0 && view.currentIndex < feed.items.length ? feed.items[view.currentIndex] : null
    readonly property var current: currentEntry ? currentEntry.game : null
    readonly property bool currentRunning: !!current && shell && shell.runningId === current.id

    HomeFeed { id: feed; runningId: flow.shell ? flow.shell.runningId : "" }

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#2a2a2a" }
            GradientStop { position: 0.08; color: "#000000" }
            GradientStop { position: 1.0; color: "#000000" }
        }
    }
    PathView {
        id: view
        focus: true
        anchors.fill: parent
        model: feed.model   // keyed by game: no rebuild on a library change
        pathItemCount: 13
        preferredHighlightBegin: 0.5
        preferredHighlightEnd: 0.5
        highlightRangeMode: PathView.StrictlyEnforceRange
        highlightMoveDuration: Theme.normal + 60
        interactive: false
        readonly property real cy: 300
        path: Path {
            startX: -150; startY: view.cy
            PathAttribute { name: "angle"; value: 62 }
            PathAttribute { name: "depth"; value: 0 }
            PathAttribute { name: "size"; value: 0.82 }
            PathLine { x: view.width / 2 - 250; y: view.cy }
            PathPercent { value: 0.44 }
            PathAttribute { name: "angle"; value: 62 }
            PathAttribute { name: "depth"; value: 50 }
            PathAttribute { name: "size"; value: 0.86 }
            PathLine { x: view.width / 2; y: view.cy }
            PathPercent { value: 0.5 }
            PathAttribute { name: "angle"; value: 0 }
            PathAttribute { name: "depth"; value: 100 }
            PathAttribute { name: "size"; value: 1.0 }
            PathLine { x: view.width / 2 + 250; y: view.cy }
            PathPercent { value: 0.56 }
            PathAttribute { name: "angle"; value: -62 }
            PathAttribute { name: "depth"; value: 50 }
            PathAttribute { name: "size"; value: 0.86 }
            PathLine { x: view.width + 150; y: view.cy }
            PathPercent { value: 1.0 }
            PathAttribute { name: "angle"; value: -62 }
            PathAttribute { name: "depth"; value: 0 }
            PathAttribute { name: "size"; value: 0.82 }
        }
        delegate: Item {
            id: cover
            required property string key
            readonly property var modelData: feed.entryFor(key)
            readonly property var game: modelData.game
            readonly property string badge: modelData.badge || ""
            readonly property string badgeTone: modelData.badgeTone || "accent"
            width: 300; height: 450
            z: PathView.depth
            scale: PathView.size
            transform: Rotation {
                origin.x: cover.width / 2; origin.y: cover.height / 2
                axis { x: 0; y: 1; z: 0 }
                angle: cover.PathView.angle
            }
            GameArt {
                id: art
                anchors.fill: parent
                art: cover.game.art
                title: cover.game.title
                provider: cover.game.provider
            }
            Rectangle {
                visible: cover.badge !== ""
                anchors { left: art.left; top: art.top; margins: 14 }
                width: badgeTxt.implicitWidth + 22
                height: 32
                radius: Theme.pill(32)
                color: cover.badgeTone === "good" ? Theme.good : Theme.accent
                Text {
                    id: badgeTxt
                    anchors.centerIn: parent
                    text: cover.badge
                    color: "white"
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall - 2
                    font.weight: Font.Bold
                }
            }
            Item {   // reflection
                anchors.top: art.bottom
                anchors.topMargin: 2
                width: parent.width; height: parent.height * 0.45
                clip: true
                GameArt {
                    width: cover.width; height: cover.height
                    art: cover.game.art
                    title: ""
                    provider: cover.game.provider
                    transform: Scale { yScale: -1; origin.y: cover.height / 2 }
                    opacity: 0.35
                }
                Rectangle {
                    anchors.fill: parent
                    gradient: Gradient {
                        GradientStop { position: 0; color: Qt.rgba(0, 0, 0, 0.35) }
                        GradientStop { position: 1; color: "#000000" }
                    }
                }
            }
        }
        Keys.onPressed: (event) => {
            if (event.key === Qt.Key_Left) { decrementCurrentIndex(); event.accepted = true }
            else if (event.key === Qt.Key_Right) { incrementCurrentIndex(); event.accepted = true }
            else if (!flow.current) return
            else if (Buttons.is(event, Buttons.a)) {   // OBS-01: A opens the page, X plays or installs
                flow.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: flow.shell, gameId: flow.current.id })
                event.accepted = true
            } else if (event.key === Buttons.x) {
                if (flow.current.installed) flow.shell.launch(flow.current.id)
                else flow.shell.install(flow.current.id)
                event.accepted = true
            } else if (event.key === Buttons.y && flow.currentRunning) { flow.shell.askQuitGame(); event.accepted = true }
        }
    }
    Column {
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 110 }
        spacing: 8
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: flow.current ? flow.current.title : qsTr("No games installed yet")
            color: "white"
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            font.weight: Font.Bold
        }
        Repeater {   // how it stands, a fact a line
            model: {
                const g = flow.current
                if (!g) return [flow.shell ? flow.shell.firstStepLine : ""]
                const busy = Busy.text("install:" + g.id)
                return busy ? [busy] : [flow.currentRunning && !flow.shell.launchCover ? qsTr("Paused") : "", Format.madeFor(g),
                                        g.lastPlayed ? qsTr("Played %1").arg(Format.ago(g.lastPlayed)) : ""].filter(x => x)
            }
            Text {
                required property string modelData
                anchors.horizontalCenter: parent.horizontalCenter
                text: modelData
                color: "#a8a8a8"
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
        }
    }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: 28 }
        hints: !flow.current ? []
             : flow.currentRunning ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Resume") }, { button: "y", text: qsTr("Quit game") }]
             : !flow.current.installed ? [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Install") }]
             : [{ button: "a", text: qsTr("Details") }, { button: "x", text: qsTr("Play") }]
    }
}
