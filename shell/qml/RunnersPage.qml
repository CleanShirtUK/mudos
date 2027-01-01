import QtQuick
import QtQuick.Controls
import Mudos

// Manage Proton & Wine compatibility tools: inspect installed builds, set the
// global default, download latest GE-Proton / Proton-CachyOS / Proton-XO from
// GitHub, or remove user-installed builds.
SubPage {
    id: page
    title: qsTr("Proton versions")
    category: "proton"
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
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

    function sourceName(id) {
        return ({ "ge-proton": "GE-Proton", "proton-cachyos": "Proton-CachyOS", "proton-xo": "Proton-XO",
                  custom: qsTr("Added by you"), system: qsTr("Came with Mudos"), steam: qsTr("From Steam") })[id] || id || ""
    }
    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => { refresh(); loadAvailable(page.activeFamily) }
    function refresh() {
        Backend.call("runners.list", {}, (r, err) => {
            if (!page.answered(err || (r ? "" : qsTr("no answer")))) return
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
    Component.onCompleted: { refresh(); if (Theme.panes) page.families.forEach(f => page.look(f.id)); else loadAvailable("ge-proton") }

    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "runners.changed" && params) {
                page.installed = params.installed || []
                page.defaultProton = params.defaultProton || ""
            }
        }
    }

    property int lookup: 0   // the newest search for versions still wanted
    function openDownloader() {
        const famChoices = page.families.map(f => ({
            value: f.id, text: f.name,
            subtitle: f.id === "proton-xo" ? qsTr("For Xbox and Game Pass games")
                  : f.id === "proton-cachyos" ? qsTr("Try it if a game stutters")
                  : qsTr("Best for most games")
        }))
        sheet.title = qsTr("Download a Proton version")
        sheet.choose({ label: qsTr("Kind"), current: "",
              choices: famChoices,
              pick: (fam) => {
                  const mine = ++page.lookup
                  Busy.run("runners", qsTr("Looking for new versions…"), "runners.available", { family: fam }, r => {
                      // The player is doing something else by now: not over that.
                      if (mine !== page.lookup || sheet.visible || confirm.visible
                          || page.StackView.status !== StackView.Active) return
                      if (!r || !r.length) {
                          page.shell.toast(qsTr("No versions found. Is the console online?"), "warn")
                          return
                      }
                      sheet.title = page.sourceName(fam)
                      sheet.rows = r.slice(0, 6).map(rel => ({
                          label: rel.tag,
                          value: rel.installed ? qsTr("Installed") : Format.bytes(rel.size || 0),
                          action: () => {
                              Busy.run("runners", qsTr("Starting the download…"), "runners.install", { tag: rel.tag, family: fam },
                                       () => page.shell.toast(qsTr("Downloading %1…").arg(rel.tag), "info"))
                          }
                      }))
                      sheet.show()
                  })
              } })
    }

    // Hard-edged: each version's choices, and the versions to download, open in
    // the list itself.
    property var offers: ({})
    function look(fam) {
        if (offers[fam]) return
        Backend.call("runners.available", { family: fam }, (r, err) => page.offers = Object.assign({}, page.offers, { [fam]: err || !r ? [] : r }))
    }
    readonly property var flatRows: [{
        key: "download", text: qsTr("Download a Proton version"), busy: Busy.text("runners"),
        quiet: true, about: qsTr("GE for most games, CachyOS for stutter, XO for Xbox games."),
        rows: page.families.map(f => ({
            key: f.id, text: f.name, value: page.offers[f.id] && !page.offers[f.id].length ? qsTr("No versions found. Is the console online?") : "",
            rows: !page.offers[f.id] ? [{ text: qsTr("Looking for new versions…"), enabled: false, value: "" }] : page.offers[f.id].slice(0, 6).map(rel => ({
                key: rel.tag, text: rel.tag, value: rel.installed ? qsTr("Installed") : Format.bytes(rel.size || 0), enabled: !rel.installed, closes: true, hint: qsTr("Download"),
                action: () => Busy.run("runners", qsTr("Starting the download…"), "runners.install", { tag: rel.tag, family: f.id },
                                       () => page.shell.toast(qsTr("Downloading %1…").arg(rel.tag), "info")) })) })) }, { key: "default", text: qsTr("Default Proton version"), busy: page.installed.map(r => Busy.text("runner:" + r.id)).find(x => x) || "",
        value: !page.installed.length ? qsTr("None installed") : (page.installed.find(r => r.default) || {}).name || qsTr("Not chosen"),
        enabled: page.installed.length > 0,
        panel: { options: page.installed.map(r => ({ text: r.name, value: r.id })), current: (page.installed.find(r => r.default) || {}).id || "",
                 pick: id => page.makeDefault(page.installed.find(r => r.id === id)) } },
    ].concat(!page.installed.some(r => r.removable) ? [] : [{ key: "remove", text: qsTr("Remove a Proton version"),
        rows: page.installed.filter(r => r.removable).map(r => ({ key: r.id, text: r.name, hint: qsTr("Remove"), action: () => page.askRemove(r) })) }])
    function makeDefault(r) {
        Busy.run("runner:" + r.id, qsTr("Changing…"), "runners.setDefault", { runnerId: r.id },
                 () => page.shell.toast(qsTr("%1 is now the default for Windows games").arg(r.name), "good"))
    }
    function askRemove(r) {
        confirm.ask(qsTr("Remove %1?").arg(r.name), qsTr("Games set to use it go back to the default."), qsTr("Remove"),
                    () => Busy.run("runner:" + r.id, qsTr("Removing %1…").arg(r.name), "runners.remove", { runnerId: r.id },
                                   () => page.shell.toast(qsTr("Removed %1").arg(r.name), "good"), { limit: 120000 }))
    }
    readonly property var menuItems: {
        if (Theme.panes) return page.flatRows
        const items = []
        for (const r of page.installed) {
            items.push({
                text: r.name,
                busy: Busy.text("runner:" + r.id),
                inUse: !!r.default,
                action: () => {
                    page.lookup++
                    const rows = []
                    if (!r.default) {
                        rows.push({
                            label: qsTr("Make this the default"),
                            action: () => page.makeDefault(r)
                        })
                    }
                    if (r.removable) {
                        rows.push({
                            label: qsTr("Remove"),
                            action: () => page.askRemove(r)
                        })
                    }
                    if (rows.length) {
                        sheet.title = r.name
                        sheet.rows = rows
                        sheet.show()
                    } else page.shell.toast(qsTr("%1 is already the default for Windows games").arg(r.name), "info")
                }
            })
        }
        items.push({ text: qsTr("Download a Proton version"), busy: Busy.text("runners"), action: () => page.openDownloader() })
        return items
    }

    MenuList {
        id: menu
        anchors { top: parent.top; bottom: parent.bottom; left: parent.left }
        width: page.listWidth
        focus: true
        items: page.menuItems
    }

    OptionsSheet { id: sheet; parent: page; anchors.fill: parent; returnFocus: menu }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
