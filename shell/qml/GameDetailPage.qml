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
    Component.onCompleted: {
        actions.forceActiveFocus()
        loadFrameGen()
    }
    // Frame generation for this game: default (the console setting), on or off.
    property var frameGen: null
    function loadFrameGen() {
        Backend.call("framegen.game", { gameId: gameId }, (r, err) => { if (!err) page.frameGen = r })
    }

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
        } else if (g.blocked) {
            // A base ROM is nowhere to be found: look again once it is added.
            items.push({ text: "Check RomM again", action: () => {
                Backend.call("library.refresh", { provider: "romm" })
                Backend.call("library.refresh", { provider: "ports" })
                shell.toast("Looking on your RomM server…")
            } })
        } else {
            items.push({ text: "Install", detail: Format.bytes(g.downloadSize), action: () => shell.install(g.id) })
        }
        if (g.installed && !running && !job)
            items.push({ text: "Uninstall", detail: Format.bytes(g.installSize), danger: true,
                         action: () => confirm.ask("Uninstall " + g.title + "?",
                                                   "Your saves stay on the console.", "Uninstall",
                                                   () => Backend.call("library.uninstall", { gameId: g.id })) })
        items.push({ text: "More…", action: () => page.openMore() })
        items.push({ text: "Back", action: () => shell.pop() })
        return items
    }

    function openMore() {
        const g = game
        more.rows = [
            { label: g.favourite ? "Remove from favourites" : "Add to favourites",
              action: () => Backend.call("library.setFavourite", { gameId: g.id, favourite: !g.favourite }, (r, err) => {
                  if (err) shell.toast(err, "bad")
                  else shell.toast(g.favourite ? "Removed from favourites" : "Added to favourites", "good")
              }) },
            { label: "Change artwork",
              action: () => shell.push(Qt.resolvedUrl("ArtworkPage.qml"), { shell: shell, gameId: g.id }) },
            { label: "Look up game info again",
              action: () => Backend.call("metadata.refresh", { gameId: g.id }, (r, err) => {
                  shell.toast(err ? err : "Looking up " + g.title + "…", err ? "bad" : "info")
              }) },
            page.frameGen && page.frameGen.reason
            ? { label: "Frame generation", value: "Not set up",   // the Tools page says what is missing
                action: () => shell.push(Qt.resolvedUrl("FrameGenPage.qml"), { shell: shell }) }
            : { label: "Frame generation",
              value: !page.frameGen ? "" : page.frameGen.mode === "default"
                     ? "Console setting (" + (page.frameGen.enabled ? "on" : "off") + ")"
                     : page.frameGen.mode === "on" ? "On" : "Off",
              current: page.frameGen ? page.frameGen.mode : "default",
              choices: [{ value: "default", text: "Use the console setting", detail: "Tools › Frame generation" },
                        { value: "on", text: "On" }, { value: "off", text: "Off" }],
              pick: (v) => Backend.call("framegen.setGame", { gameId: g.id, mode: v }, (r, err) => {
                  if (err) shell.toast(err, "bad")
                  else { page.frameGen = r; shell.toast("Frame generation " + (r.enabled ? "on" : "off") + " for " + g.title, "good") }
              }) },
            { label: g.hidden ? "Show in the library again" : "Hide from the library",
              action: () => Backend.call("library.setHidden", { gameId: g.id, hidden: !g.hidden }, (r, err) => {
                  if (err) shell.toast(err, "bad")
                  else shell.toast(g.hidden ? g.title + " is back in the library"
                                            : g.title + " is hidden. Options › Show › Hidden games lists it.", "good")
              }) }]
        more.show()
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
            GradientStop { position: 0.0; color: Theme.fade(Theme.background, 0.96) }
            GradientStop { position: 0.55; color: Theme.fade(Theme.background, 0.8) }
            GradientStop { position: 1.0; color: Theme.fade(Theme.background, 0.2) }
        }
    }

    Column {
        anchors { left: parent.left; top: parent.top; leftMargin: Theme.margin; topMargin: 140 }
        width: 860
        spacing: 22
        Text {
            text: Format.sourceName(page.game)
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
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.pixelSize: Theme.textHero
            font.weight: Font.Bold
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        Text {   // what the game is: year, genres, maker, rating
            visible: text !== ""
            width: parent.width
            text: {
                const g = page.game
                const parts = []
                if (g.favourite) parts.push("★ Favourite")
                if (g.year) parts.push(g.year)
                if ((g.genres || []).length) parts.push(g.genres.slice(0, 3).join(", "))
                if (g.developer) parts.push(g.developer)
                if (g.rating) parts.push("Rated " + g.rating)
                return parts.join("  ·  ")
            }
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            elide: Text.ElideRight
        }
        Text {
            text: {
                const g = page.game
                const parts = []
                if (g.installed && g.installSize) parts.push(Format.bytes(g.installSize) + " installed")
                if (g.playtime >= 60) parts.push(Format.duration(g.playtime) + " played")
                if (g.lastPlayed) parts.push("Last played " + Format.ago(g.lastPlayed))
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
            color: Theme.fade(page.game.unsupported ? Theme.bad : Theme.warn, 0.2)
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
        Rectangle {   // base files a port needs, and where each comes from
            readonly property var reqs: (page.game.requires || []).filter(r => r.state !== "ready" || !page.game.installed)
            visible: reqs.length > 0
            width: parent.width
            height: reqList.implicitHeight + 40
            radius: Theme.radius
            readonly property color edge: page.game.blocked ? Theme.warn : Theme.glassRim
            color: page.game.blocked ? Theme.fade(Theme.warn, 0.2) : Theme.glass
            border.color: edge
            Column {
                id: reqList
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 20 }
                spacing: 10
                Repeater {
                    model: parent.parent.reqs
                    Row {
                        required property var modelData
                        width: reqList.width
                        spacing: 16
                        Text {
                            id: mark
                            text: modelData.state === "missing" ? "✕" : "✓"
                            color: modelData.state === "missing" ? Theme.warn : Theme.good
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                            font.weight: Font.Bold
                        }
                        Text {
                            width: parent.width - mark.width - 16
                            text: modelData.name + "  ·  " + ({
                                ready: "in place",
                                console: "on the console",
                                romm: "on your RomM server, fetched when you install",
                                missing: "not found on your RomM server"
                            })[modelData.state]
                            color: Theme.text
                            font.family: Theme.font
                            font.pixelSize: Theme.textSmall
                            wrapMode: Text.WordWrap
                        }
                    }
                }
                Text {
                    visible: !!page.game.blocked
                    width: reqList.width
                    // The name is on the line above: say only what to do.
                    text: (Backend.providers.find(p => p.id === "romm") || {}).account
                          ? "Add it to your RomM server (the exact dump: other revisions are refused), then check again."
                          : "Sign in to RomM in System › Accounts, or copy it to the console with Tools › Files from your phone."
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    wrapMode: Text.WordWrap
                }
            }
        }
        Column {   // install progress
            visible: !!page.job
            width: parent.width
            spacing: 10
            Text {
                text: page.job ? page.job.stage + (page.job.progress >= 0 ? "  " + Math.round(page.job.progress * 100) + "%" : "")
                                 + (page.job.rate > 0 ? "  ·  " + Format.bytes(page.job.rate) + "/s" : "") : ""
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
    OptionsSheet { id: more; anchors.fill: parent; title: page.game.title || ""; returnFocus: actions }

    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]
    }
}
