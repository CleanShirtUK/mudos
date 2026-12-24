import QtQuick
import Mudos

// Descriptions, genres and missing artwork from IGDB and SteamGridDB, with
// the player's own keys (entered here or from a phone, once).
SubPage {
    id: page
    title: "Artwork & Game Info"
    property var status: ({})
    property bool editing: false
    property string error: ""
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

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
        if (s.running) return s.total ? "Looking up " + s.done + " of " + s.total + " games, " + s.matched + " found so far"
                                      : "Looking up artwork and details…"
        if (s.error) return s.error
        if (s.total) return "Last look-up: " + s.matched + " of " + s.total + " games found"
        return s.igdb || s.sgdb ? "Every game has been looked up." : ""
    }

    aside: page.editing ? null : {
        title: "Optional: richer artwork and descriptions",
        about: "Games already get artwork from their stores (and from Steam's public store for the rest), with "
             + "no setup. Recommended, but not required: free IGDB and SteamGridDB keys add descriptions, "
             + "genres, series and more artwork. SteamGridDB's is under Preferences › API on steamgriddb.com; "
             + "IGDB's is a client id and secret from an application registered at dev.twitch.tv. Skip anytime.",
        facts: [
            { label: "SteamGridDB (optional)", value: page.status.sgdb ? "Key saved" : "Not used", tone: page.status.sgdb ? "good" : "" },
            { label: "IGDB (optional)", value: page.status.igdb ? "Key saved" : "Not used", tone: page.status.igdb ? "good" : "" },
        ],
        note: "Typing keys is easiest from your phone. What a store already says about a game always wins." }
    asideMinHeight: 520

    Column {
        visible: !page.editing
        width: page.listWidth
        spacing: 28
        Text {
            visible: text !== ""
            width: parent.width
            wrapMode: Text.WordWrap
            text: page.progressText
            color: page.status.error && !page.status.running ? Theme.warn : Theme.accentText
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        MenuList {
            id: menu
            width: parent.width
            rowHeight: 96
            focus: !page.editing
            items: [
                { text: "SteamGridDB", detail: page.status.sgdb ? "Key set" : "Not set", action: () => page.editing = true },
                { text: "IGDB", detail: page.status.igdb ? "Key set" : "Not set", action: () => page.editing = true },
                { text: qsTr("Enter keys from phone or computer"), action: () => page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }) },
                { text: "Look every game up again", enabled: !page.status.running, busy: Busy.text("metadata"),
                  action: () => Busy.run("metadata", qsTr("Starting…"), "metadata.refresh", {}) },
            ]
        }
    }

    FormSignIn {
        id: form
        visible: page.editing
        focus: page.editing
        anchors.fill: parent
        submitText: "Save keys"
        busy: Busy.text("metadata-keys")
        requireAll: false
        message: page.error || "Enter what you have; a field left empty keeps the key already set."
        error: !!page.error
        fields: [{ id: "sgdbKey", label: "SteamGridDB API key", kind: "secret", saved: !!page.status.sgdb },
                 { id: "igdbClientId", label: "IGDB client id", saved: !!page.status.igdb },
                 { id: "igdbClientSecret", label: "IGDB client secret", kind: "secret", saved: !!page.status.igdb }]
        onSubmitted: (values) => {
            const params = {}
            for (const k in values) if ((values[k] || "").trim()) params[k] = values[k].trim()
            page.error = ""
            Busy.run("metadata-keys", qsTr("Checking the keys…"), "metadata.setKeys", params, r => {
                page.status = r
                page.editing = false
                menu.forceActiveFocus()
                page.shell.toast("Keys saved. Looking your games up…", "good")
            }, { limit: 60000, failed: err => page.error = err })
        }
    }
}
