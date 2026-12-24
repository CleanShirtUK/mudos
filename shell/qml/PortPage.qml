import QtQuick
import Mudos

// A PC port or recompilation from the Store. It installs by itself once the
// copy of the original game it is built on is at hand: from RomM, or sent
// from the player's phone with the QR code shown here (a one-time link; the
// console checks the copy is one the port takes). A port on a PC game the
// player owns (R.E.L.I.V.E. on Steam's Oddworld games) installs the game
// from its store too, and has a Play for each game. Installed, it is in the
// Library under PC Ports.
SubPage {
    id: page
    property var game: ({})          // the Store card: title, art, port
    property var info: null          // ports.detail
    property var request: null       // {url, expires}: the phone link, when the game is still needed
    readonly property var full: info || game
    readonly property var port: full.port || {}
    readonly property var needs: (info || {}).needs || []
    readonly property var missing: needs.filter(n => n.state === "missing")
    readonly property string gameId: (info || {}).gameId || ""
    readonly property var gameIds: (info || {}).gameIds || (gameId ? [gameId] : [])
    readonly property bool pc: (info || {}).how === "pc"
    readonly property var job: { Backend.jobs; for (const id of gameIds) { const j = page.shell.jobFor(id); if (j) return j } return null }
    // Installed games: [{id, title}]; the port's own title when it is one.
    readonly property var playable: {
        Backend.games.revision
        return gameIds.map(id => Backend.games.get(id) || {}).filter(g => g.installed)
    }
    readonly property bool installed: playable.length > 0
    readonly property bool allInstalled: playable.length >= needs.filter(n => n.state === "owned").length
    title: game.title || ""
    subtitle: (page.port && page.port.subheading) || game.subheading || ""
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    function load() {
        Backend.call("ports.detail", { slug: page.port.slug || page.game.port.slug }, (r, err) => {
            if (err) { page.shell.toast(err, "bad"); return }
            // A port is a way to play a game: when the game is in the library
            // (RomM, the console, a PC store), its page is where the port is.
            if (r.baseGameId && Backend.games.get(r.baseGameId).id) {
                const shell = page.shell
                shell.pop()
                shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: shell, gameId: r.baseGameId })
                return
            }
            page.info = r
            if (page.missing.length && !page.request && !r.noBuild) page.askPhone()
        })
    }
    function askPhone() { Busy.run("port-link:" + page.port.slug, qsTr("Making a link…"), "ports.requestRom", { slug: page.port.slug }, r => page.request = r) }
    // The RomM server being asked again: the refresh goes on after its reply.
    readonly property bool asking: Busy.on("refresh:romm") || Backend.providers.some(p => p.id === "romm" && p.refreshing)
    onAskingChanged: if (!asking) load()
    function install() {
        Busy.run("port:" + page.port.slug, qsTr("Starting the download…"), "ports.install", { slug: page.port.slug },
                 () => page.shell.toast(qsTr("Added to downloads"), "info"),
                 { recheck: finish => Backend.call("jobs.list", {}, (r, e) => finish(!e && !!r && r.some(j =>
                       ["queued", "running"].includes(j.state) && page.playable.concat([page.game]).some(g => g && g.id === j.gameId)))) })
    }
    Component.onCompleted: load()

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "companion.fulfilled" && params.key === "port:" + page.port.slug) {
                page.shell.toast("Received " + params.name, "good")
                page.request = null
                page.load()
            } else if (method === "ports.changed" && params.slug === page.port.slug) {
                page.load()
            }
        }
    }

    function stateText(n) {
        if (n.state === "owned")
            return n.ready ? "Installed from " + n.source : "You own it on " + n.source + ": installed with the port"
        return ({ console: "On the console", romm: "On your RomM server: fetched when you install",
                  supplied: "Already on the console: the one its emulator uses",
                  missing: "Not found yet: send it from your phone",
                  unowned: "Not in your Steam, GOG or Epic library" })[n.state] || ""
    }

    readonly property bool sendsFolder: (info || {}).how === "send"
    aside: page.info === null ? null : page.info.noBuild ? {
        title: "Not for this console yet",
        about: page.info.noBuild,
        facts: [{ label: "Original", value: (page.port.consoles || []).join(", ") }]
    } : page.missing.length ? {
        title: page.sendsFolder ? "Send the game's files" : "Send your copy",
        about: page.sendsFolder
               ? "Scan with your phone, or open the link on a computer on the same network: the files are big. "
                 + "Choose the game's folder, its image, or a zip. The console checks it before it is used."
               : "Scan with your phone's camera and choose the file. Zipped is fine. "
                 + "The console checks it is a copy this game can use before it is used.",
        facts: page.missing.map(n => ({ label: "Needs", value: n.label }))
               .concat(page.missing[0].versions.length ? [{ label: "Versions", value: page.missing[0].versions.join(", ") }] : [])
               .concat(page.info.rommSignedIn ? [{ label: qsTr("Or"), value: qsTr("Add it to your RomM server") }] : []),
        qr: page.request ? page.request.url : "",
        qrCaption: !page.request ? ""
                   : page.sendsFolder ? "On a computer, open " + page.request.url + ". It works for 30 minutes, for this game only."
                   : "The link works for 30 minutes, for this file only."
    } : {
        title: page.port.designation ? (page.port.designation + (page.port.project ? ", " + page.port.project : "")) : (page.port.project || page.title),
        about: (page.port.subheading ? page.port.subheading + "\n\n" : "") + (page.info.description || ""),
        facts: [{ label: "Original", value: (page.port.consoles || []).join(", ") }]
               .concat(page.info.version ? [{ label: "Version", value: page.info.version }] : [])
               .concat(page.info.developer ? [{ label: "Made by", value: page.info.developer }] : [])
               .concat(page.info.reports ? [{ label: "Players", value: page.info.liked + " of " + page.info.reports + " say it runs well" }] : [])
    }
    asideMinHeight: 640

    // The hero art, faint behind everything. Under Liquid it is whole and
    // shaded instead of see-through, and the page's glass refracts it (PageArt).
    PageArt {
        id: pageArt
        owner: page
        clip: true
        opacity: hero.status === Image.Ready ? (liquid ? 1 : 0.22) : 0
        Behavior on opacity { NumberAnimation { duration: Theme.normal } }
        Image {
            id: hero
            anchors.fill: parent
            source: (page.full.art || {}).hero || (page.full.art || {}).wide || ""
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
        }
        Rectangle {
            anchors.fill: parent
            visible: pageArt.liquid
            color: Theme.fade(Theme.background, 0.8)
        }
    }

    MenuList {
        id: menu
        focus: true
        width: page.listWidth
        items: {
            const list = []
            if (page.info === null) return list
            if (page.job)
                list.push({ text: page.job.kind === "uninstall" ? "Removing…" : "Installing…",
                            subtitle: page.job.stage || "", detail: page.job.progress >= 0 ? Math.round(page.job.progress * 100) + "%" : "",
                            action: () => {} })
            else if (page.installed) {
                for (const g of page.playable)
                    list.push({ text: page.playable.length > 1 || page.pc ? "Play " + g.title : "Play",
                                action: () => page.shell.launch(g.id) })
                if (!page.allInstalled)
                    list.push({ text: "Install the rest", subtitle: "Every game it plays that you own",
                                busy: Busy.text("port:" + page.port.slug), action: () => page.install() })
                list.push({ text: "Open in the Library", subtitle: "Artwork, uninstall and more",
                            action: () => page.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: page.shell, gameId: page.playable[0].id }) })
            } else if (page.pc && !page.needs.some(n => n.state === "owned")) {
                list.push({ text: "Not in your libraries", subtitle: "It plays " + page.needs.map(n => n.label).join(" or ")
                                  + " from Steam, GOG or Epic", action: () => {} })
            } else if (page.info.noBuild) {
                list.push({ text: "Not ready for this console yet", subtitle: page.info.noBuild, action: () => {} })
            } else if (page.missing.length) {
                list.push({ text: page.sendsFolder ? "Send it from a phone or computer" : "Send it from your phone",
                            subtitle: "Scan the code beside this list, or open its link",
                            busy: Busy.text("port-link:" + page.port.slug), action: () => page.askPhone() })
                if (!page.sendsFolder && page.info.rommSignedIn)
                    list.push({ text: "Check again", subtitle: "After adding it to RomM", busy: page.asking ? qsTr("Looking on your RomM server…") : "",
                                action: () => Busy.run("refresh:romm", "", "library.refresh", { provider: "romm" }) })
            } else
                list.push({ text: "Install", subtitle: page.pc ? "One download: your game from its store if it is not installed yet, then the native version"
                                                      : (page.info.how === "pick" ? "Downloads it; it asks for your game when it starts"
                                                                                  : "Downloads it and adds your copy of the game"),
                            busy: Busy.text("port:" + page.port.slug), action: () => page.install() })
            return list
        }
    }

    Backing { target: builtOn; padding: 24 }
    Column {   // what the port is built on, and where each file comes from
        id: builtOn
        anchors { top: menu.bottom; topMargin: 36; left: menu.left; leftMargin: 28 }
        width: page.listWidth - 56
        spacing: 14
        visible: page.needs.length > 0
        Text {
            text: page.pc ? "Plays your PC games, on their own files" : "Built on your copy of the original game"
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        Repeater {
            model: page.needs
            Row {
                required property var modelData
                spacing: 16
                width: parent.width
                Text {
                    id: mark
                    readonly property bool lacking: modelData.state === "missing" || modelData.state === "unowned"
                    text: lacking ? "✕" : "✓"
                    color: lacking ? Theme.warn : Theme.good
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                    font.weight: Font.Bold
                }
                Text {
                    width: parent.width - mark.width - 16
                    text: modelData.label + "\n" + page.stateText(modelData)
                    color: Theme.text
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    wrapMode: Text.WordWrap
                    lineHeight: 1.15
                }
            }
        }
    }
    // Until ports.detail answers: SubPage's empty rows and panel (no pop-in).
    loading: page.info === null
}
