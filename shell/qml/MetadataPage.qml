import QtQuick
import Mudos

// Descriptions, genres and missing artwork from IGDB and SteamGridDB, with
// the player's own keys (entered here or from a phone, once).
SubPage {
    id: page
    title: "Game info & artwork"
    property var status: ({})
    property bool editing: false
    property string error: ""
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    function refresh() { Backend.call("metadata.status", {}, (r, err) => { if (!err) page.status = r }) }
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
        if (s.running) return "Looking up " + s.done + " of " + s.total + " games · " + s.matched + " found so far"
        if (s.error) return s.error
        if (s.total) return "Last look-up: " + s.matched + " of " + s.total + " games found"
        return s.igdb || s.sgdb ? "Every game has been looked up." : ""
    }

    aside: page.editing ? null : {
        title: "Where game info comes from",
        about: "Descriptions, genres, series, release years and any missing covers, backgrounds and logos "
             + "come from IGDB and SteamGridDB. Both are free but need your own key: SteamGridDB under "
             + "Preferences › API on steamgriddb.com, IGDB as a client id and secret from an application "
             + "registered at dev.twitch.tv.",
        facts: [
            { label: "SteamGridDB", value: page.status.sgdb ? "Key saved" : "No key yet", tone: page.status.sgdb ? "good" : "warn" },
            { label: "IGDB", value: page.status.igdb ? "Key saved" : "No key yet", tone: page.status.igdb ? "good" : "warn" },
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
            color: page.status.error && !page.status.running ? Theme.warn : Theme.accent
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
                { text: "Enter keys from your phone", action: () => page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }) },
                { text: "Look every game up again", enabled: !!(page.status.igdb || page.status.sgdb) && !page.status.running,
                  action: () => Backend.call("metadata.refresh", {}, (r, err) => { if (err) page.shell.toast(err, "bad") }) },
            ]
        }
    }

    FormSignIn {
        id: form
        visible: page.editing
        focus: page.editing
        anchors.fill: parent
        submitText: "Save keys"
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
            Backend.call("metadata.setKeys", params, (r, err) => {
                if (err) { page.error = err; return }
                page.status = r
                page.editing = false
                menu.forceActiveFocus()
                page.shell.toast("Keys saved. Looking your games up…", "good")
            })
        }
    }
}
