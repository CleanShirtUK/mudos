import QtQuick
import Mudos

// Manage Proton & Wine compatibility tools: inspect installed builds, set the
// global default, download latest GE-Proton / Proton-CachyOS / Proton-XO from
// GitHub, or remove user-installed builds.
SubPage {
    id: page
    title: "Proton & Runners"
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
    hints: [{ button: "a", text: "Select" }, { button: "x", text: "Download latest" }, { button: "b", text: "Back" }]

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
            detail: f.id === "proton-xo" ? "For Xbox / Game Pass (Xodus)"
                  : f.id === "proton-cachyos" ? "CachyOS NTSYNC / Wayland"
                  : "Recommended all-rounder"
        }))
        sheet.title = "Download Proton"
        sheet.rows = [
            { label: "Choose release family", value: page.activeFamily, current: page.activeFamily,
              choices: famChoices,
              pick: (fam) => {
                  page.shell.toast("Fetching " + fam + " releases…", "info")
                  Backend.call("runners.available", { family: fam }, (r, err) => {
                      if (err || !r || !r.length) {
                          page.shell.toast(err || "No releases found online", "warn")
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
        title: "Compatibility Tools",
        about: page.defaultProton ? "Global default: " + page.defaultProton : "No Proton builds detected yet.",
        facts: [
            { label: "Installed builds", value: String(page.installed.length) },
            { label: "Global default", value: page.defaultProton || "Auto", tone: page.defaultProton ? "good" : "warn" },
        ],
        note: "You can also override the Proton version and custom launch arguments per game from Game Details › More… › Launch options."
    })

    readonly property var menuItems: {
        const items = [{
            text: "Download Proton build…",
            subtitle: "Fetch latest GE-Proton, Proton-CachyOS, or Proton-XO from GitHub",
            detail: "X",
            action: () => page.openDownloader()
        }]
        for (const r of page.installed) {
            items.push({
                text: r.name,
                subtitle: r.default ? "Global default · " + r.source : r.source,
                detail: r.default ? "Default" : (r.removable ? "Options" : "System"),
                action: () => {
                    const rows = []
                    if (!r.default) {
                        rows.push({
                            label: "Set as global default",
                            action: () => Backend.call("runners.setDefault", { runnerId: r.id }, (res, err) => {
                                page.shell.toast(err ? err : r.name + " set as default", err ? "bad" : "good")
                            })
                        })
                    }
                    if (r.removable) {
                        rows.push({
                            label: "Remove " + r.name,
                            action: () => confirm.ask("Remove " + r.name + "?",
                                "Deletes this Proton build from compatibilitytools.d.", "Remove",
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
        anchors.fill: parent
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
