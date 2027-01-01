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
                  missing: qsTr("Not found yet: send it from your phone"),
                  unowned: qsTr("Not owned on Steam, GOG or Epic") })[n.state] || ""
    }

    readonly property bool sendsFolder: (info || {}).how === "send"
    aside: page.info === null ? null : page.info.noBuild ? {
        title: qsTr("Not for this console yet"),
        about: page.info.noBuild,
        facts: [{ icon: "gamepad", label: qsTr("Original"), value: (page.port.consoles || []).join(", ") }]
    } : page.missing.length ? {
        title: page.sendsFolder ? qsTr("Send the game's files") : qsTr("Send your copy"),
        about: page.sendsFolder
               ? qsTr("Scan with your phone, or open the link on a computer on the same network: the files are big. Choose the game's folder, its image, or a zip. The console checks it before it is used.")
               : qsTr("Scan with your phone's camera and choose the file. Zipped is fine. The console checks it is a copy this game can use before it is used."),
        facts: page.missing.map(n => ({ icon: "info", label: qsTr("Needs"), value: n.label }))
               .concat(page.missing[0].versions.length ? [{ icon: "versions", label: qsTr("Versions"), value: page.missing[0].versions.join(", ") }] : [])
               .concat(page.info.rommSignedIn ? [{ icon: "cloud", label: qsTr("Or"), value: qsTr("Add it to your RomM server") }] : []),
        qr: page.request ? page.request.url : "",
        qrCaption: !page.request ? ""
                   : page.sendsFolder ? qsTr("On a computer, open %1. It works for 30 minutes, for this game only.").arg(page.request.url)
                   : qsTr("The link works for 30 minutes, for this file only.")
    } : {
        title: page.port.designation ? (page.port.designation + (page.port.project ? ", " + page.port.project : "")) : (page.port.project || page.title),
        about: (page.port.subheading ? page.port.subheading + "\n\n" : "") + (page.info.description || ""),
        facts: [{ icon: "gamepad", label: qsTr("Original"), value: (page.port.consoles || []).join(", ") }]
               .concat(page.info.version ? [{ icon: "tag", label: qsTr("Version"), value: page.info.version }] : [])
               .concat(page.info.developer ? [{ icon: "tools", label: qsTr("Made by"), value: page.info.developer }] : [])
               .concat(page.info.reports ? [{ icon: "people", label: qsTr("Players"), value: qsTr("%1 of %2 say it runs well").arg(Format.number(page.info.liked)).arg(Format.number(page.info.reports)) }] : []),
        note: page.installed || page.job ? ""
              : page.pc ? (page.needs.some(n => n.state === "owned") ? qsTr("One download: your game from its store if it is not installed yet, then the native version.")
                                                                      : qsTr("It plays %1 from Steam, GOG or Epic.").arg(page.needs.map(n => n.label).join(qsTr(" or "))))
              : page.info.how === "pick" ? qsTr("It asks for your game when it starts.") : qsTr("Your copy of the game is added to it.")
    }
    asideMinHeight: 640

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

    MenuList {
        id: menu
        focus: true
        y: Theme.panes ? 380 : 0
        width: page.listWidth
        height: Theme.panes ? parent.height - y : implicitHeight
        // Hard-edged, what it is built on goes in the same list.
        items: !Theme.panes ? choices : choices.map((c, i) => i === 0 && page.aside ? Object.assign({ about: page.aside.note || "" }, c) : c)
            .concat(page.needs.length ? [{ heading: builtOnText.text }] : [],
                    page.needs.map(n => ({ key: "need:" + n.label, text: n.label, value: n.state === "missing" || n.state === "unowned" ? qsTr("Missing") : qsTr("Ready"), about: page.stateText(n), tells: true })))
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
            } else if (page.missing.length) {
                list.push({ text: page.sendsFolder ? qsTr("Send it from a phone or computer") : qsTr("Send it from your phone"),
                            busy: Busy.text("port-link:" + page.port.slug), action: () => page.askPhone() })
                if (!page.sendsFolder && page.info.rommSignedIn)
                    list.push({ text: qsTr("Check RomM again"), busy: page.asking ? qsTr("Looking on your RomM server…") : "",
                                action: () => Busy.run("refresh:romm", "", "library.refresh", { provider: "romm" }) })
            } else
                list.push({ text: qsTr("Install"), busy: Busy.text("port:" + page.port.slug), action: () => page.install() })
            return list
        }
    }

    Column {   // hard-edged: what the side panel says elsewhere, its facts a line each
        id: told
        visible: Theme.panes && !!page.aside
        x: Theme.bladed ? 268 : 24
        width: Theme.bladed ? 700 : 900
        spacing: 24
        readonly property real room: 340
        component Words: Text {
            width: told.width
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
        Words {
            text: page.aside && page.aside.about || ""
            maximumLineCount: Math.max(2, Math.floor((told.room - (known.visible ? known.height + told.spacing : 0) - (caption.visible ? caption.height + told.spacing : 0)) / 32))
        }
        Facts { id: known; width: parent.width; items: (page.aside && page.aside.facts || []).map(f => ({ icon: f.icon, text: f.value ? qsTr("%1: %2").arg(f.label).arg(f.value) : "" })) }
        Words { id: caption; text: page.aside && page.aside.qrCaption || ""; maximumLineCount: 2 }
    }
    Rectangle {   // Blades: its cover, in a frame of light
        visible: Theme.bladed
        width: 236; height: 340
        radius: Theme.radius
        color: Qt.rgba(1, 1, 1, 0.5)
        border.width: 2; border.color: Qt.rgba(0, 0, 0, 0.45)
        GameArt { anchors { fill: parent; margins: 9 } art: page.full.art || ({}); title: page.game.title || "" }
    }
    QrBox { visible: Theme.panes && link !== ""; x: 1012; link: page.aside && page.aside.qr || ""; reach: Theme.bladed || !Ui.liquidStage ? 0 : Ui.liquidStage.width - 480 - x + 20 }
    Backing { quiet: true; target: builtOn; padding: Theme.inset }
    Column {   // what the port is built on, and where each file comes from
        id: builtOn
        anchors { top: menu.bottom; topMargin: 24 + (Theme.boxed ? Theme.inset : 0); left: menu.left; leftMargin: Theme.boxed ? Theme.inset : Theme.panes ? 24 : 0 }
        width: page.listWidth - 2 * Theme.inset
        spacing: 14
        visible: page.needs.length > 0 && !Theme.panes
        Text {
            id: builtOnText
            text: page.pc ? qsTr("Plays your PC games, on their own files") : qsTr("Built on your copy of the original game")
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
                    font.pixelSize: Theme.panes ? Theme.textSmall : Theme.textBody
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
