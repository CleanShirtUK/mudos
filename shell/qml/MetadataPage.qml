import QtQuick
import Mudos

// Descriptions, genres and missing artwork from IGDB and SteamGridDB, with
// the player's own keys (entered here or from a phone, once).
SubPage {
    id: page
    title: qsTr("Artwork and game details")
    paneTitle: !editing ? "" : editing === "sgdb" ? "SteamGridDB" : editing === "igdb" ? "IGDB" : qsTr("Type the API keys here")
    category: "artwork"
    property var status: ({})
    property string editing: ""        // whose keys are being typed: "sgdb", "igdb" or "all"
    property string error: ""
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() { Backend.call("metadata.status", {}, (r, err) => { if (page.answered(err)) page.status = r }) }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) { if (method === "metadata.changed") page.status = params }
    }
    onEditingChanged: Qt.callLater(() => { if (page.editing) form.forceActiveFocus(); else menu.forceActiveFocus() })
    onBack: function() {
        if (page.editing) { page.editing = ""; return true }
        return false
    }

    readonly property string progressText: {
        const s = status
        // The count only once it is known: never "0 of 0" while a look-up starts.
        if (s.running) return s.total ? qsTr("%1 of %2 games").arg(Format.number(s.done)).arg(Format.number(s.total)) : qsTr("Starting…")
        if (s.error) return s.error
        if (s.total && !Theme.panes) return qsTr("Found %1 of %2 games").arg(Format.number(s.matched)).arg(Format.number(s.total))
        return ""
    }

    function edit(what) { page.error = ""; page.editing = what }
    // One row a source: on or off, and its keys. Off, they stay.
    function sourceRow(id, name) {
        const has = !!page.status[id], on = page.status[id + "On"] !== undefined ? !!page.status[id + "On"] : has
        return { key: id, text: name, busy: Busy.about("metadata-source") === id ? Busy.text("metadata-source") : "",
            value: !has ? qsTr("Not set up") : on ? qsTr("On") : qsTr("Off"),
            panel: Theme.panes ? undefined : { title: name, facts: [{ label: qsTr("Status"), value: !has ? qsTr("Not set up") : on ? qsTr("In use") : qsTr("Not used") }] },
            rows: [
                { key: id + "-on", text: qsTr("Use %1").arg(name), enabled: has, value: has ? undefined : qsTr("Needs a key"),
                  panel: Ui.onOff(on, v => Busy.run("metadata-source", qsTr("Changing…"), "metadata.setSource", { source: id, on: v }, r => page.status = r, { about: id })) },
                { key: id + "-keys", text: id === "sgdb" ? qsTr("API key") : qsTr("Client ID and secret"), value: has ? qsTr("Saved") : qsTr("Not set"), hint: has ? qsTr("Change") : qsTr("Add"), opens: true,
                  action: () => page.edit(id) },
                { key: id + "-phone", text: qsTr("Copy from a phone or computer"), opens: true, action: () => page.shell.openCompanion() }] }
    }
    function switchRow(id, name) { const r = sourceRow(id, name); return { key: id, text: name, enabled: !!page.status[id], busy: r.busy, panel: Object.assign({ title: name }, r.rows[0].panel) } }
    readonly property var refreshRow: ({ key: "refresh", text: qsTr("Refresh all artwork and details"), value: page.progressText, enabled: !page.status.running, busy: Busy.text("metadata"),
              panel: { title: qsTr("Refresh all artwork and details"),
                       facts: page.progressText && !Theme.panes ? [{ label: page.status.running ? qsTr("Looking up") : qsTr("Last search"), value: page.progressText,
                                                     tone: page.status.error && !page.status.running ? "bad" : "" }] : [] },
              action: () => Busy.run("metadata", qsTr("Starting…"), "metadata.refresh", {}) })
    readonly property var sources: [
        { label: "SteamGridDB", value: page.status.sgdbOn ? qsTr("In use") : qsTr("Not used") },
        { label: "IGDB", value: page.status.igdbOn ? qsTr("In use") : qsTr("Not used") }]
    aside: page.editing ? null : menu.selected && menu.selected.panel || ({})

    MenuList {
        id: menu
        visible: page.editing === ""
        width: page.listWidth
        height: parent.height
        focus: page.editing === ""
        items: Theme.panes ? [page.sourceRow("sgdb", "SteamGridDB"), page.sourceRow("igdb", "IGDB"), page.refreshRow] : [
            page.switchRow("sgdb", "SteamGridDB"), page.switchRow("igdb", "IGDB"),
            { text: qsTr("Copy the API keys from a phone or computer"),
              panel: { title: qsTr("Copy the API keys from a phone or computer"), facts: page.sources,
                       about: qsTr("Two free websites fill in pictures and descriptions your stores don't have. You can skip this.") },
              action: () => page.shell.openCompanion() },
            { text: qsTr("Type the API keys here"),
              panel: { title: qsTr("Type the API keys here"), about: qsTr("Free from SteamGridDB and IGDB. Fills in missing artwork."), facts: page.sources },
              action: () => page.edit("all") },
            page.refreshRow,
        ]
    }

    FormSignIn {
        id: form
        visible: page.editing !== ""
        focus: page.editing !== ""
        anchors.fill: parent
        submitText: qsTr("Save keys")
        busy: Busy.text("metadata-keys")
        requireAll: false
        message: page.error || qsTr("Fill in what you have. An empty field keeps the key already saved.")
        error: !!page.error
        fields: [{ id: "sgdbKey", label: qsTr("SteamGridDB key"), kind: "secret", saved: !!page.status.sgdb },
                 { id: "igdbClientId", label: qsTr("IGDB client ID"), saved: !!page.status.igdb },
                 { id: "igdbClientSecret", label: qsTr("IGDB client secret"), kind: "secret", saved: !!page.status.igdb }]
                .filter(f => page.editing !== "sgdb" && page.editing !== "igdb" || f.id.startsWith(page.editing))
        onSubmitted: (values) => {
            const params = {}
            for (const k in values) if ((values[k] || "").trim()) params[k] = values[k].trim()
            page.error = ""
            Busy.run("metadata-keys", qsTr("Checking the keys…"), "metadata.setKeys", params, r => {
                page.status = r
                page.editing = ""
                menu.forceActiveFocus()
                page.shell.toast(qsTr("Keys saved. Searching for your games…"), "good")
            }, { limit: 60000, failed: err => page.error = err })
        }
    }
}
