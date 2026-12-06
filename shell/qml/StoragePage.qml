import QtQuick
import Mudos

// What fills the console's drive: installed games, largest first, each
// removable from here (A). The drive's totals sit beside the list.
SubPage {
    id: page
    title: "Storage"
    property var usage: ({})
    hints: installed.length ? [{ button: "a", text: "Uninstall" }, { button: "b", text: "Back" }]
                            : [{ button: "b", text: "Back" }]

    function refresh() { Backend.call("system.storage", {}, (r, e) => { if (!e) page.usage = r }) }
    Component.onCompleted: refresh()

    GameFilter { id: games; installedOnly: true }
    readonly property var installed: {
        games.revision; Backend.jobs   // an uninstall finishing changes both
        const list = []
        for (let i = 0; i < games.count; i++) list.push(games.get(i))
        return list.sort((a, b) => (b.installSize || 0) - (a.installSize || 0))
    }
    onInstalledChanged: refresh()
    readonly property real gamesTotal: installed.reduce((n, g) => n + (g.installSize || 0), 0)

    asideMinHeight: 560
    aside: ({
        title: "Console drive",
        about: page.usage.total ? Format.bytes(page.usage.free) + " free of " + Format.bytes(page.usage.total) : "",
        facts: page.usage.total ? [
            { label: "Free", value: Format.bytes(page.usage.free), tone: page.usage.free < page.usage.total * 0.05 ? "warn" : "good" },
            { label: "Installed games", value: Format.bytes(page.gamesTotal) + " · " + page.installed.length },
            { label: "Everything else", value: Format.bytes(Math.max(0, page.usage.used - page.gamesTotal)) },
            { label: "Drive size", value: Format.bytes(page.usage.total) },
        ] : [],
        note: "Uninstalling keeps your saves. A game can be installed again from Available at any time." })

    // Used space, at the top of the list.
    Rectangle {
        id: bar
        anchors { left: parent.left; top: parent.top }
        width: page.listWidth
        height: 16
        radius: 8
        color: Theme.surface
        ProgressStrip {
            anchors.fill: parent
            value: page.usage.total ? page.usage.used / page.usage.total : 0
        }
    }
    MenuList {
        id: menu
        anchors { left: parent.left; top: bar.bottom; topMargin: 36; bottom: parent.bottom }
        width: page.listWidth
        focus: true
        rowHeight: 88
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - rowHeight
        items: page.installed.map(g => ({
            text: g.title,
            subtitle: Format.sourceName(g),
            detail: g.installSize ? Format.bytes(g.installSize) : "",
            action: () => confirm.ask("Uninstall " + g.title + "?",
                                      "Frees " + (g.installSize ? Format.bytes(g.installSize) : "its space")
                                      + ". Your saves stay, and you can install it again from Available.",
                                      "Uninstall", () => Backend.call("library.uninstall", { gameId: g.id }, (r, err) => {
                                          page.shell.toast(err ? err : g.title + " is being uninstalled", err ? "bad" : "info")
                                      }))
        }))
    }
    Text {
        visible: page.installed.length === 0
        anchors { left: parent.left; top: bar.bottom; topMargin: 48 }
        text: "No games installed."
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
