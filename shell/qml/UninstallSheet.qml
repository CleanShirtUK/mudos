import QtQuick
import Mudos

// What goes when a game is uninstalled: the game and every version and client
// installed for it, each with its size and a tick, all ticked to begin with.
// With only one thing to remove it is a question (`question`, the page's ConfirmDialog).
OptionsSheet {
    id: sheet
    property var question: null
    property var shell: null
    property var game: ({})
    property var parts: []           // library.uninstallParts
    property var kept: ({})          // those unticked, by id
    property var started: null       // called once it is on its way
    readonly property var going: parts.filter(p => !kept[p.id])
    readonly property bool gameGoes: going.some(p => p.kind === "game")
    title: qsTr("Uninstall %1?").arg(game.title || "")
    note: qsTr("Your saves stay on the console.")
    function ask(g, done) {
        game = g
        started = done || null
        Backend.call("library.uninstallParts", { gameId: g.id }, (r, err) => {
            if (err || !r.length) { shell.toast(err || qsTr("Nothing to uninstall"), "bad"); return }
            parts = r
            kept = ({})
            if (r.length > 1) show()
            else question.ask(title, note + (r[0].onlyCopy ? " " + once : ""), qsTr("Uninstall"), () => sheet.send())
        })
    }
    readonly property string once: qsTr("This is your only copy: it can't be downloaded again.")
    function nameOf(p) { return p.kind === "game" ? Format.originalName(game) : p.title }
    function saysOf(p) {
        if (p.onlyCopy && !kept[p.id]) return once
        return p.needsGame && kept[p.id] && gameGoes ? qsTr("Won't run without the game") : ""
    }
    function send() {
        Busy.run("uninstall:" + game.id, qsTr("Uninstalling…"), "library.uninstall", { gameId: game.id, parts: going.map(p => p.id) }, () => { if (started) started() })
    }
    rows: parts.map(p => ({ label: nameOf(p), says: saysOf(p), icon: kept[p.id] ? "unticked" : "ticked", detail: p.size > 0 ? Format.bytes(p.size) : "", stays: true,
                            action: () => { kept = Object.assign({}, kept, { [p.id]: !kept[p.id] }) } }))
        .concat([{ label: qsTr("Uninstall"), icon: "trash", danger: true, enabled: going.length > 0,
                   detail: freed > 0 ? qsTr("Frees %1").arg(Format.bytes(freed)) : "", action: () => sheet.send() }])
    readonly property real freed: going.reduce((n, p) => n + (p.size || 0), 0)
}
