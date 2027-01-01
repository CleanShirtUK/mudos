import QtQuick
import Mudos

// Descriptions, genres and missing artwork from IGDB and SteamGridDB, with
// the player's own keys (entered here or from a phone, once).
SubPage {
    id: page
    title: qsTr("Artwork and game details")
    paneTitle: editing ? qsTr("Type the API keys here") : ""
    category: "artwork"
    property var status: ({})
    property bool editing: false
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
        if (page.editing) { page.editing = false; return true }
        return false
    }

    readonly property string progressText: {
        const s = status
        // The count only once it is known: never "0 of 0" while a look-up starts.
        if (s.running) return s.total ? qsTr("%1 of %2 games").arg(Format.number(s.done)).arg(Format.number(s.total)) : qsTr("Starting…")
        if (s.error) return s.error
        if (s.total) return qsTr("Found %1 of %2 games").arg(Format.number(s.matched)).arg(Format.number(s.total))
        return s.igdb || s.sgdb ? qsTr("Every game looked up") : ""
    }

    readonly property var sources: [
        { label: "SteamGridDB", value: page.status.sgdb ? qsTr("In use") : qsTr("Not used") },
        { label: "IGDB", value: page.status.igdb ? qsTr("In use") : qsTr("Not used") }]
    aside: page.editing ? null : menu.selected && menu.selected.panel || ({})

    MenuList {
        id: menu
        visible: !page.editing
        width: page.listWidth
        focus: !page.editing
        items: [
            { text: qsTr("Copy the API keys from a phone or computer"),
              panel: { title: qsTr("Copy the API keys from a phone or computer"), facts: page.sources,
                       about: qsTr("Two free websites fill in pictures and descriptions your stores don't have. You can skip this.") },
              action: () => page.shell.openCompanion() },
            { text: qsTr("Type the API keys here"),
              panel: { title: qsTr("Type the API keys here"), about: qsTr("Free from SteamGridDB and IGDB. Fills in missing artwork."), facts: page.sources },
              action: () => page.editing = true },
            { text: qsTr("Refresh all artwork and details"), value: page.progressText, enabled: !page.status.running, busy: Busy.text("metadata"),
              panel: { title: qsTr("Refresh all artwork and details"), about: qsTr("Looks up every game again. Keeps artwork you chose."),
                       facts: page.progressText && !Theme.panes ? [{ label: page.status.running ? qsTr("Looking up") : qsTr("Last search"), value: page.progressText,
                                                     tone: page.status.error && !page.status.running ? "bad" : "" }] : [] },
              action: () => Busy.run("metadata", qsTr("Starting…"), "metadata.refresh", {}) },
        ].concat(Theme.panes ? [{ heading: qsTr("Where artwork comes from"), facts: page.sources }] : [])
    }

    FormSignIn {
        id: form
        visible: page.editing
        focus: page.editing
        anchors.fill: parent
        submitText: qsTr("Save keys")
        busy: Busy.text("metadata-keys")
        requireAll: false
        message: page.error || qsTr("Fill in what you have. An empty field keeps the key already saved.")
        error: !!page.error
        fields: [{ id: "sgdbKey", label: qsTr("SteamGridDB key"), kind: "secret", saved: !!page.status.sgdb },
                 { id: "igdbClientId", label: qsTr("IGDB client ID"), saved: !!page.status.igdb },
                 { id: "igdbClientSecret", label: qsTr("IGDB client secret"), kind: "secret", saved: !!page.status.igdb }]
        onSubmitted: (values) => {
            const params = {}
            for (const k in values) if ((values[k] || "").trim()) params[k] = values[k].trim()
            page.error = ""
            Busy.run("metadata-keys", qsTr("Checking the keys…"), "metadata.setKeys", params, r => {
                page.status = r
                page.editing = false
                menu.forceActiveFocus()
                page.shell.toast(qsTr("Keys saved. Searching for your games…"), "good")
            }, { limit: 60000, failed: err => page.error = err })
        }
    }
}
