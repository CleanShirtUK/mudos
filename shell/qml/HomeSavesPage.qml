import QtQuick
import Mudos

// Saves of games no store's cloud keeps (Epic and GOG games without cloud
// saves), backed up with Ludusavi to a computer at home over SSH. The
// password is used once, to add the console's own key there; it is not kept.
SubPage {
    id: page
    title: "Home Saves"
    property var status: ({})
    property bool editing: false
    property bool working: false
    property string error: ""
    property string migrationMessage: ""
    // Opened from first-start setup: done goes back there.
    property bool fromSetup: false
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() { Backend.call("saves.homeStatus", {}, (r, err) => { if (page.answered(err)) page.status = r }) }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "saves.homeChanged") page.status = params
            else if (method === "saves.homeMigration") page.migrationMessage = (params && params.message) || ""
        }
    }
    // Keep window activeFocus when switching between menu and form (hiding
    // the focused item in Qt Quick otherwise drops window focus to null).
    onEditingChanged: Qt.callLater(() => { if (page.editing) form.forceActiveFocus(); else menu.forceActiveFocus() })
    onBack: function() {
        if (switchConfirm.visible) { switchConfirm.close(); return true }
        if (page.working) return true
        if (page.editing) { page.editing = false; return true }
        return false
    }

    function setUp(values, skipPull) {
        if (page.working) return
        page.error = ""
        page.migrationMessage = ""
        page.working = true
        Backend.call("saves.homeSetUp", {
            host: values.host, user: values.user, password: values.password || "",
            folder: values.folder || "mudos-saves",
            allowSwitchConfirm: true, skipPull: !!skipPull
        }, (r, err) => {
            page.working = false
            page.migrationMessage = ""
            // The error shows in the form: open it (filled in) if a menu
            // action failed, so a failure is never silent.
            if (err) { page.error = err; page.editing = true; return }
            if (r && r.needsConfirm) {
                switchConfirm.ask(
                    qsTr("Could not reach %1").arg(r.oldName || qsTr("previous destination")),
                    r.message || qsTr("Switch anyway using this console's local backups?"),
                    qsTr("Switch anyway"),
                    () => page.setUp(values, true),
                    true
                )
                return
            }
            page.status = r
            page.editing = false
            menu.forceActiveFocus()
            if (r && r.migration && r.migration.migrated) {
                page.shell.toast(
                    r.migration.source === "local"
                        ? qsTr("Switched to %1 with local backups").arg(r.host)
                        : qsTr("Switched to %1 and copied saves from %2").arg(r.host).arg(r.migration.from),
                    "good"
                )
            } else {
                page.shell.toast(qsTr("Saves back up to %1").arg(r.host), "good")
            }
            if (page.fromSetup) page.shell.pop()
        })
    }

    aside: page.editing ? null : {
        title: page.status.cloud || "Saves no store keeps",
        about: page.status.cloud ? "Backups go to " + page.status.cloud + " before and after play. A local copy stays on this console." : "Steam, and most Epic and GOG games, keep your saves in their own cloud, and emulated games keep "
             + "theirs in RomM. For the rest, the console backs saves up to a computer at home after you play, "
             + "and brings them back before you play, with Ludusavi. Your password is used once, to let the "
             + "console in with its own key; it is not kept.",
        facts: [
            { label: "Status", value: page.status.on ? "On" : page.status.host && !page.status.hostKey ? "Not finished: needs your password once"
                                    : (page.status.cloud || page.status.host) ? "Off" : "Not set up",
              tone: page.status.on ? "good" : page.status.host && !page.status.hostKey ? "warn" : "" },
            { label: "Server", value: page.status.cloud || (page.status.host ? page.status.user + "@" + page.status.host : "—") },
            { label: "Folder", value: (page.status.cloud || page.status.host) ? page.status.folder : "—" },
        ].concat(page.status.hostKey ? [{ label: "Server's key", value: page.status.hostKey.replace("SHA256:", "").slice(0, 16) + "…" }] : []),
        note: page.status.cloud ? "Choose a destination to reconnect or switch services." : "Your server needs SSH turned on. Backups also stay on the console, in Games › saves › home." }
    asideMinHeight: 520

    MenuList {
        id: menu
        visible: !page.editing
        width: page.listWidth
        rowHeight: 96
        focus: !page.editing
        items: [{ text: page.status.host ? "Change server" : "Set up SSH server", action: () => page.editing = true }]
               .concat((page.status.services || []).map(service => ({
                   text: "Connect " + service.name,
                   action: () => page.shell.push(Qt.resolvedUrl("CloudSavesPage.qml"), {shell: page.shell, service: service})
               })))
               // Set up before (the console's key is on the server): turn back on
               // with the key. Never finished (filled in from the seed, so no
               // key there yet): ask for the password once, in the form.
               .concat(page.status.host && !page.status.on ? [page.status.hostKey
                   ? { text: "Turn back on", busy: page.working ? qsTr("Connecting…") : "", action: () =>
                       page.setUp({ host: page.status.host + ":" + page.status.port, user: page.status.user, folder: page.status.folder }) }
                   : { text: "Finish setting up", detail: "Needs your password once", action: () => { page.error = ""; page.editing = true } }] : [])
               .concat(page.status.on ? [{ text: "Turn off", danger: true, busy: Busy.text("home-saves"),
                   action: () => Busy.run("home-saves", qsTr("Turning Home Saves off…"), "saves.homeTurnOff", {}, r => {
                       page.status = r; page.shell.toast("Home Saves off", "good")
                   }) }] : [])
    }

    FormSignIn {
        id: form
        visible: page.editing
        focus: page.editing
        anchors.fill: parent
        submitText: qsTr("Connect")
        busy: page.working ? (page.migrationMessage ? qsTr("Migrating…") : qsTr("Connecting…")) : ""
        requireAll: false
        message: page.error || (page.working
                 ? (page.migrationMessage || qsTr("Connecting to the server and adding the console's key…"))
                 : qsTr("The server's name or address, your user name and password there, and a folder in your home for the saves."))
        error: !!page.error
        fields: [{ id: "host", label: "Server", value: page.status.host ? page.status.host + (page.status.port && page.status.port !== 22 ? ":" + page.status.port : "") : "" },
                 { id: "user", label: "User name", value: page.status.user || "" },
                 { id: "password", label: "Password", kind: "secret", saved: !!page.status.on, savedText: "Key added" },
                 { id: "folder", label: "Folder", value: page.status.folder || "mudos-saves" }]
        onSubmitted: (values) => {
            if (page.working) return
            if (!(values.host || "").trim() || !(values.user || "").trim()) { page.error = "Enter the server and your user name there."; return }
            page.setUp({ host: values.host.trim(), user: values.user.trim(), password: values.password || "", folder: (values.folder || "").trim() })
        }
    }

    ConfirmDialog {
        id: switchConfirm
        parent: page
        anchors.fill: parent
        returnFocus: page.editing ? form : menu
    }
}
