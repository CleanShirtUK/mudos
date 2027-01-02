import QtQuick
import Mudos

// A PC port or recompilation from the Store. It installs by itself once the
// copy of the original game it is built on is at hand: from RomM, or sent
// from the player's phone or computer with the link shown here (the console
// checks the copy is one the port takes). A port on a PC game the
// player owns (R.E.L.I.V.E. on Steam's Oddworld games) installs the game
// from its store too, and has a Play for each game. Installed, it is in the
// Library under PC Ports.
SubPage {
    id: page
    property var game: ({})          // the Store card: title, art, port
    property var info: null          // ports.detail
    property var request: null       // {url, kind, facts}: the link to send the next file still needed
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
    zone: "store"
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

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
    // One look everywhere the file could be: the console's ROM folders, the
    // inbox and RomM. What came of it is said under the row.
    property string looked: ""
    function checkFiles() {
        looked = ""
        Busy.run("port-check:" + page.port.slug, qsTr("Looking for the files…"), "ports.checkFiles", { slug: page.port.slug }, r => {
            const found = (r.found || []).map(f => f.where === "romm" ? qsTr("Found %1 on your RomM server.").arg(f.label) : qsTr("Found %1 on the console.").arg(f.label))
            const left = (r.missing || []).length ? r.why || qsTr("%1 was not found.").arg(r.missing[0]) : ""
            page.looked = found.concat(left ? [left] : []).join(" ")
            if (!left && found.length) page.shell.toast(page.looked, "good")
            if (found.length) { page.request = null; page.load() }
        }, { limit: 300000 })
    }
    function install() {
        Busy.run("port:" + page.port.slug, qsTr("Starting the download…"), "ports.install", { slug: page.port.slug },
                 () => page.shell.toast(qsTr("Added to downloads"), "info"),
                 { recheck: finish => Backend.call("jobs.list", {}, (r, e) => finish(!e && !!r && r.some(j =>
                       ["queued", "running"].includes(j.state) && page.playable.concat([page.game]).some(g => g && g.id === j.gameId)))) })
    }
    Component.onCompleted: load()

    Connections {
        target: Backend
        function onConnectedChanged() { if (Backend.connected) { page.request = null; page.load() } }    // its links ended with the service
        function onNotification(method, params) {
            if (method === "companion.fulfilled" && params.key === "port:" + page.port.slug) {
                page.shell.toast(qsTr("Received %1").arg(params.name), "good")
                page.request = null
                page.load()
            } else if (method === "ports.changed" && params.slug === page.port.slug) {
                page.load()
            }
        }
    }

    function stateText(n) {
        if (n.state === "owned")
            return n.ready ? qsTr("Installed from %1").arg(n.source) : qsTr("You own it on %1: installed with the port").arg(n.source)
        return ({ console: qsTr("On the console"), romm: qsTr("On your RomM server: fetched when you install"),
                  supplied: qsTr("Already on the console: the one its emulator uses"),
                  missing: qsTr("Not found yet"),
                  unowned: qsTr("Not owned on Steam, GOG or Epic") })[n.state] || ""
    }

    readonly property string kind: (request || {}).kind || "rom"
    readonly property bool asks: info !== null && !info.noBuild && missing.length > 0 && !installed && !job
    readonly property string sendWords: kind === "folder"
        ? qsTr("Scan the QR code or visit the URL above to provide the game's folder. Make sure it's the correct version, platform and format.")
        : kind === "file" ? qsTr("Scan the QR code or visit the URL above to provide the file required. Make sure it's the correct version, platform and format.")
        : qsTr("Scan the QR code or visit the URL above to provide the ROM file required. Make sure it's the correct version, platform and format.")
    readonly property var wanted: {
        const f = (request || {}).facts || {}
        return [{ icon: kind === "rom" ? "gamepad" : "folder", text: f.name || "" }, { icon: "display", text: f.platform || "" },
                { icon: "globe", text: f.version || "" }, { icon: "disk", text: f.formats || "" }]
    }
    readonly property var known: info === null ? [] : [
        { icon: "tag", text: port.designation || "" },
        { icon: "gamepad", text: (port.consoles || []).join(", ") },
        { icon: "versions", text: info.version || "" },
        { icon: "tools", text: info.developer || port.project || "" },
        { icon: "people", text: info.reports ? qsTr("%1 of %2 say it runs well").arg(Format.number(info.liked)).arg(Format.number(info.reports)) : "" },
    ]
    // Before the list: what Install does, or why there is none.
    readonly property string note: info === null || asks || installed || job ? ""
        : info.noBuild ? info.noBuild
        : pc ? (needs.some(n => n.state === "owned") ? qsTr("One download: your game from its store if it is not installed yet, then the native version.")
                                                     : qsTr("It plays %1 from Steam, GOG or Epic.").arg(needs.map(n => n.label).join(qsTr(" or "))))
        : info.how === "pick" ? qsTr("It asks for your game when it starts.") : qsTr("Your copy of the game is added to it.")

    // The hero art, faint behind everything. Under Liquid it is whole and
    // shaded instead of see-through, and the page's glass refracts it (PageArt).
    PageArt {
        id: pageArt
        owner: page
        visible: !Theme.panes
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

    component Words: Text {
        visible: text !== ""
        textFormat: Text.PlainText
        color: Theme.text
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        lineHeight: 32
        lineHeightMode: Text.FixedHeight
        wrapMode: Text.WordWrap
        elide: Text.ElideRight
    }
    // ---- the left half: the game ------------------------------------------------
    Item {
        id: left
        x: Theme.panes ? 24 : Theme.crossed ? 0 : Theme.inset
        width: Math.round((parent.width - x - 72) / 2)
        height: parent.height
        visible: page.info !== null
        Rectangle {   // Blades: its cover, in a frame of light
            id: cover
            width: 264; height: 388
            radius: Theme.radius
            color: Theme.bladed ? Qt.rgba(1, 1, 1, 0.5) : "transparent"
            border.width: Theme.bladed ? 2 : 0; border.color: Qt.rgba(0, 0, 0, 0.45)
            GameArt { anchors { fill: parent; margins: Theme.bladed ? 9 : 0 } art: page.full.art || ({}); title: page.game.title || "" }
        }
        Column {
            x: cover.width + 36
            width: parent.width - x
            spacing: 24
            Text {
                width: parent.width
                visible: Theme.panes && !Theme.bladed      // (elsewhere the page is headed with it)
                text: page.game.title || ""
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.headingFont
                font.pixelSize: Theme.textLarge
                font.weight: Font.Bold
                wrapMode: Text.WordWrap
                maximumLineCount: 3
                elide: Text.ElideRight
            }
            Facts { width: parent.width; items: page.known }
        }
        Words {
            y: cover.height + 32
            width: parent.width
            text: page.info ? (page.info.description || page.port.subheading || "").replace(/\s+/g, " ").trim() : ""
            maximumLineCount: Math.max(2, Math.floor((left.height - y) / 32))
        }
    }

    // ---- the right half: what to do ----------------------------------------------
    Item {
        id: right
        x: left.x + left.width + 72
        width: left.width
        height: parent.height
        visible: page.info !== null
        // The code takes what the rest leaves.
        QrBox {
            id: code
            visible: page.asks
            width: Math.max(220, Math.min(340, right.height - sent.height - 24 - 24 - (Theme.panes ? 112 : 100)))
            height: width
            link: page.request ? page.request.url : ""
            reach: Ui.liquidStage ? Ui.liquidStage.width - page.area.x - right.x + 20 : 0
        }
        Column {
            id: sent
            visible: page.asks
            y: code.height + 24
            width: parent.width
            spacing: 20
            Text {   // to be typed: as easy to read as it can be
                width: parent.width
                text: page.request ? page.request.url.replace(/^https?:\/\//, "") : " "
                textFormat: Text.PlainText
                color: Theme.text
                font.family: Theme.headingFont
                font.pixelSize: Theme.textLarge
                font.weight: Font.Bold
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Theme.textSmall
            }
            Facts { width: parent.width; items: page.wanted }
            Words { width: parent.width; text: page.request ? page.sendWords : "" }
        }
        Words {
            id: noted
            width: parent.width
            text: page.note
        }
        MenuList {
            id: menu
            focus: true
            x: Theme.panes ? -24 : 0
            y: page.asks ? sent.y + sent.height + 24 : noted.visible ? noted.height + 24 : 0
            width: parent.width - x
            height: Theme.panes ? parent.height - y : implicitHeight
            // Several PC games it plays: how each stands.
            items: !page.pc || page.needs.length < 2 ? choices : choices.concat([{ heading: qsTr("Plays your PC games, on their own files") }],
                        page.needs.map(n => ({ key: "need:" + n.label, text: n.label, detail: n.state === "missing" || n.state === "unowned" ? qsTr("Missing") : qsTr("Ready"), about: page.stateText(n), subtitle: page.stateText(n), tells: true, action: () => {} })))
            readonly property var choices: {
                const list = []
                if (page.info === null) return list
                if (page.job)
                    list.push({ text: page.job.kind === "uninstall" ? qsTr("Removing…") : qsTr("Installing…"),
                                detail: page.job.progress >= 0 ? qsTr("%1%").arg(Format.number(Math.round(page.job.progress * 100))) : "",
                                action: () => {} })
                else if (page.installed) {
                    for (const g of page.playable)
                        list.push({ text: page.playable.length > 1 || page.pc ? qsTr("Play %1").arg(g.title) : qsTr("Play"),
                                    action: () => page.shell.launch(g.id) })
                    if (!page.allInstalled)
                        list.push({ text: qsTr("Install the rest"),
                                    busy: Busy.text("port:" + page.port.slug), action: () => page.install() })
                    list.push({ text: qsTr("Open in Installed"),
                                action: () => page.shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: page.shell, gameId: page.playable[0].id }) })
                } else if (page.pc && !page.needs.some(n => n.state === "owned")) {
                    list.push({ text: qsTr("Not owned yet"), enabled: false,
                                action: () => {} })
                } else if (page.info.noBuild) {
                    list.push({ text: qsTr("Not ready for this console yet"), enabled: false, action: () => {} })
                } else if (page.asks) {
                    if (!page.request && Busy.text("port-link:" + page.port.slug) === "")
                        list.push({ text: qsTr("Make a new link"), action: () => page.askPhone() })
                    list.push({ key: "check", text: qsTr("Check for files"), busy: Busy.text("port-check:" + page.port.slug), about: page.looked, subtitle: page.looked, action: () => page.checkFiles() })
                } else
                    list.push({ text: qsTr("Install"), busy: Busy.text("port:" + page.port.slug), action: () => page.install() })
                return list
            }
        }

    }
    // Until ports.detail answers: SubPage's empty rows and panel (no pop-in).
    loading: page.info === null
}
