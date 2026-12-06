import QtQuick
import Mudos

// One game: art, facts, and every action for it.
FocusScope {
    id: page
    property var shell
    property string gameId: ""
    property var game: Backend.games.get(gameId)
    readonly property var job: shell.jobFor(gameId)
    readonly property bool running: shell.runningId === gameId

    Connections {
        target: Backend.games
        function onGameChanged(id) { if (id === page.gameId) page.game = Backend.games.get(page.gameId) }
    }
    Component.onCompleted: actions.forceActiveFocus()

    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.pop(); event.accepted = true }
    }

    readonly property var actionItems: {
        const g = game
        if (!g || !g.id) return []
        const items = []
        if (running) {
            items.push({ text: "Resume", action: () => shell.resumeGame() })
            items.push({ text: "Quit game", danger: true, action: () => shell.quitGame() })
        } else if (job) {
            items.push({ text: "Cancel " + (job.kind === "uninstall" ? "uninstall" : "download"),
                         subtitle: job.stage, action: () => Backend.call("jobs.cancel", { jobId: job.id }) })
        } else if (g.unsupported) {
            // Nothing to install or play: the reason is shown above.
        } else if (g.installed) {
            items.push({ text: "Play", action: () => shell.launch(g.id) })
        } else {
            items.push({ text: "Install", detail: Theme.bytes(g.downloadSize), action: () => shell.install(g.id) })
        }
        if (g.installed && !running && !job)
            items.push({ text: "Uninstall", detail: Theme.bytes(g.installSize), danger: true,
                         action: () => confirm.ask("Uninstall " + g.title + "?",
                                                   "Your saves stay on the console.", "Uninstall",
                                                   () => Backend.call("library.uninstall", { gameId: g.id })) })
        items.push({ text: "Back", action: () => shell.pop() })
        return items
    }

    GameArt {
        anchors.fill: parent
        kind: "hero"
        art: page.game.art || {}
        title: ""
        provider: page.game.provider || ""
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: "#f50b0e14" }
            GradientStop { position: 0.55; color: "#cc0b0e14" }
            GradientStop { position: 1.0; color: "#330b0e14" }
        }
    }

    Column {
        anchors { left: parent.left; top: parent.top; leftMargin: Theme.margin; topMargin: 140 }
        width: 860
        spacing: 22
        Text {
            text: Theme.sourceName(page.game)
            color: Theme.accent
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
            font.capitalization: Font.AllUppercase
            font.letterSpacing: 2
        }
        Text {
            width: parent.width
            text: page.game.title || ""
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textHero
            font.weight: Font.Bold
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        Text {
            text: {
                const g = page.game
                const parts = []
                if (g.installed && g.installSize) parts.push(Theme.bytes(g.installSize) + " installed")
                if (g.playtime >= 60) parts.push(Theme.duration(g.playtime) + " played")
                if (g.lastPlayed) parts.push("Last played " + Theme.ago(g.lastPlayed))
                return parts.join("  ·  ")
            }
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        Text {
            width: parent.width
            visible: !!page.game.description
            text: page.game.description || ""
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            wrapMode: Text.WordWrap
            maximumLineCount: 4
            elide: Text.ElideRight
            lineHeight: 1.15
        }
        Rectangle {   // anti-cheat: cannot run here, or online play blocked
            visible: !!(page.game.unsupported || page.game.warning)
            width: parent.width
            height: unsupportedText.implicitHeight + 40
            radius: Theme.radius
            color: page.game.unsupported ? "#33ff5c5c" : "#33ffbf47"
            border.color: page.game.unsupported ? Theme.bad : Theme.warn
            Text {
                id: unsupportedText
                anchors { fill: parent; margins: 20 }
                text: page.game.unsupported || page.game.warning || ""
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }
        Rectangle {   // files the player still has to supply (ports)
            visible: (page.game.needs || []).length > 0
            width: parent.width
            height: needsText.implicitHeight + 40
            radius: Theme.radius
            color: "#33ffbf47"
            border.color: Theme.warn
            Text {
                id: needsText
                anchors { fill: parent; margins: 20 }
                text: "Needs your own copy of: " + (page.game.needs || []).join(", ")
                      + ".\nAdd it from your phone (System › Transfer files) or a USB stick."
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }
        Column {   // install progress
            visible: !!page.job
            width: parent.width
            spacing: 10
            Text {
                text: page.job ? page.job.stage + (page.job.progress >= 0 ? "  " + Math.round(page.job.progress * 100) + "%" : "")
                                 + (page.job.rate > 0 ? "  ·  " + Theme.bytes(page.job.rate) + "/s" : "") : ""
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
            }
            ProgressStrip { width: parent.width; height: 10; value: page.job ? page.job.progress : 0 }
        }
        Item { width: 1; height: 12 }
        MenuList {
            id: actions
            width: 620
            focus: true
            items: page.actionItems
        }
    }

    ConfirmDialog { id: confirm; anchors.fill: parent; returnFocus: actions }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
    }
}
