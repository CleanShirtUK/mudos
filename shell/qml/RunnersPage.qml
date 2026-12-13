import QtQuick
import Mudos

// Manage Proton & Wine compatibility tools: inspect installed builds, set the
// global default, download latest GE-Proton / Proton-CachyOS / Proton-XO from
// GitHub, or remove user-installed builds.
SubPage {
    id: page
    title: "Windows Game Compatibility Settings"
    subtitle: "Proton lets Windows games play here. Mudos picks a version for each game; newer ones can fix games that do not start"
    property var installed: []
    property string defaultProton: ""
    property var available: []
    property bool loadingAvail: false
    property string activeFamily: "ge-proton"
    readonly property var families: [
        { id: "ge-proton", name: "GE-Proton" },
        { id: "proton-cachyos", name: "Proton-CachyOS" },
        { id: "proton-xo", name: "Proton-XO" }
    ]
    hints: [{ button: "a", text: "Select" }, { button: "x", text: "Get a newer version" }, { button: "b", text: "Back" }]

    function sourceName(id) {
        return ({ "ge-proton": "GE-Proton", "proton-cachyos": "Proton-CachyOS", "proton-xo": "Proton-XO",
                  custom: "Added by you", system: "Built in", steam: "From Steam" })[id] || id || ""
    }
    function refresh() {
        Backend.call("runners.list", {}, (r, err) => {
            if (err || !r) return
            page.installed = r.installed || []
            page.defaultProton = r.defaultProton || ""
        })
    }
    function loadAvailable(fam) {
        page.activeFamily = fam || page.activeFamily
        page.loadingAvail = true
        Backend.call("runners.available", { family: page.activeFamily }, (r, err) => {
            page.loadingAvail = false
            if (!err && r) page.available = r
        })
    }
    Component.onCompleted: { refresh(); loadAvailable("ge-proton") }

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "runners.changed" && params) {
                page.installed = params.installed || []
                page.defaultProton = params.defaultProton || ""
            }
        }
    }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.x) {
            openDownloader()
            event.accepted = true
        }
    }

    function openDownloader() {
        const famChoices = page.families.map(f => ({
            value: f.id, text: f.name,
            detail: f.id === "proton-xo" ? "For Xbox and Game Pass games"
                  : f.id === "proton-cachyos" ? "Tuned for this system: try it if a game stutters"
                  : "Recommended: suits most games"
        }))
        sheet.title = "Get a newer Proton"
        sheet.rows = [
            { label: "Which kind", value: page.activeFamily, current: page.activeFamily,
              choices: famChoices,
              pick: (fam) => {
                  page.shell.toast("Looking for new versions…", "info")
                  Backend.call("runners.available", { family: fam }, (r, err) => {
                      if (err || !r || !r.length) {
                          page.shell.toast(err || "No versions found online. Is the console connected?", "warn")
                          return
                      }
                      sheet.title = "Install " + fam
                      sheet.rows = r.slice(0, 6).map(rel => ({
                          label: rel.tag,
                          value: rel.installed ? "Installed" : Format.bytes(rel.size || 0),
                          action: () => {
                              Backend.call("runners.install", { tag: rel.tag, family: fam }, (jr, jerr) => {
                                  page.shell.toast(jerr ? jerr : "Downloading " + rel.tag + "…", jerr ? "bad" : "info")
                              })
                          }
                      }))
                      sheet.show()
                  })
              } }
        ]
        sheet.show()
    }

    asideMinHeight: 520
    aside: ({
        title: "Proton",
        about: page.defaultProton ? "Every Windows game uses " + page.defaultProton + " unless you choose another for it."
                                  : "Mudos chooses a version for each Windows game by itself. Pick one below to use it for every game instead.",
        facts: [
            { label: "Versions on the console", value: String(page.installed.length) },
            { label: "Default", value: page.defaultProton || "Automatic", tone: page.defaultProton ? "good" : "" },
        ],
        note: "One game only: its page › More… › Launch options."
    })

    readonly property var menuItems: {
        const items = [{
            text: "Get a newer version…",
            subtitle: "Newer versions can fix games that do not start",
            action: () => page.openDownloader()
        }]
        for (const r of page.installed) {
            items.push({
                text: r.name,
                subtitle: (r.default ? "Default for every Windows game · " : "") + page.sourceName(r.source),
                detail: r.default ? "Default" : (r.removable ? "Options" : "Built in"),
                action: () => {
                    const rows = []
                    if (!r.default) {
                        rows.push({
                            label: "Use for every Windows game",
                            action: () => Backend.call("runners.setDefault", { runnerId: r.id }, (res, err) => {
                                page.shell.toast(err ? err : r.name + " set as default", err ? "bad" : "good")
                            })
                        })
                    }
                    if (r.removable) {
                        rows.push({
                            label: "Remove " + r.name,
                            action: () => confirm.ask("Remove " + r.name + "?",
                                "Games set to use it go back to the default.", "Remove",
                                () => Backend.call("runners.remove", { runnerId: r.id }, (res, err) => {
                                    page.shell.toast(err ? err : "Removed " + r.name, err ? "bad" : "good")
                                }))
                        })
                    }
                    if (rows.length) {
                        sheet.title = r.name
                        sheet.rows = rows
                        sheet.show()
                    }
                }
            })
        }
        return items
    }

    MenuList {
        id: menu
        anchors { top: parent.top; bottom: parent.bottom; left: parent.left }
        width: page.listWidth
        focus: true
        rowHeight: 88
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - rowHeight
        items: page.menuItems
    }

    OptionsSheet { id: sheet; parent: page; anchors.fill: parent; returnFocus: menu }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
