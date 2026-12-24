import QtQuick
import Mudos

// Saves of games no store's cloud keeps (Epic and GOG games without cloud
// saves), backed up with Ludusavi to a computer at home over SSH. The
// password is used once, to add the console's own key there; it is not kept.
SubPage {
    id: page
    title: qsTr("Saves")
    property var status: ({})
    property bool editing: false
    property bool working: false
    property string error: ""
    property string migrationMessage: ""
    // Opened from first-start setup: done goes back there.
    property bool fromSetup: false
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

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
                    qsTr("Could not reach %1").arg(r.oldName || qsTr("the place used before")),
                    r.message || qsTr("Switch anyway, with the copies on this console?"),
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
                        ? qsTr("Saves are now copied to %1").arg(r.host)
                        : qsTr("Saves are now copied to %1, with those from %2").arg(r.host).arg(r.migration.from),
                    "good"
                )
            } else {
                page.shell.toast(qsTr("Saves are now copied to %1").arg(r.host), "good")
            }
            if (page.fromSetup) page.shell.pop()
        })
    }

    aside: page.editing ? null : {
        title: qsTr("Copies of your saves"),
        about: qsTr("Steam and most stores keep your saves online by themselves. For games that don't, Mudos can copy the saves somewhere else after you play, and bring them back before you play on another console."),
        facts: [
            { label: qsTr("Status"), value: page.status.on ? qsTr("On") : page.status.host && !page.status.hostKey ? qsTr("Needs your password once")
                                    : (page.status.cloud || page.status.host) ? qsTr("Off") : qsTr("Not set up"),
              tone: !page.status.on && page.status.host && !page.status.hostKey ? "warn" : "" },
        ].concat(page.status.cloud || page.status.host ? [
            { label: qsTr("Copied to"), value: page.status.cloud || page.status.host },
            { label: qsTr("Folder"), value: page.status.folder || "—" },
        ] : []),
        note: qsTr("One copy always stays on this console.") }

    MenuList {
        id: menu
        visible: !page.editing
        width: page.listWidth
        rowHeight: 96
        focus: !page.editing
        items: [{ text: page.status.host ? qsTr("Change the home computer") : qsTr("Use a computer at home"), action: () => page.editing = true }]
               .concat((page.status.services || []).map(service => ({
                   text: qsTr("Use %1").arg(service.name),
                   action: () => page.shell.push(Qt.resolvedUrl("CloudSavesPage.qml"), {shell: page.shell, service: service})
               })))
               // Set up before (the console's key is on the server): turn back on
               // with the key. Never finished (filled in from the seed, so no
               // key there yet): ask for the password once, in the form.
               .concat(page.status.host && !page.status.on ? [page.status.hostKey
                   ? { text: qsTr("Turn back on"), busy: page.working ? qsTr("Connecting…") : "", action: () =>
                       page.setUp({ host: page.status.host + ":" + page.status.port, user: page.status.user, folder: page.status.folder }) }
                   : { text: qsTr("Finish setting up"), action: () => { page.error = ""; page.editing = true } }] : [])
               .concat(page.status.on ? [{ text: qsTr("Turn off"), busy: Busy.text("home-saves"),
                   action: () => Busy.run("home-saves", qsTr("Turning off…"), "saves.homeTurnOff", {}, r => {
                       page.status = r; page.shell.toast(qsTr("Saves are no longer copied"), "good")
                   }) }] : [])
    }

    FormSignIn {
        id: form
        visible: page.editing
        focus: page.editing
        anchors.fill: parent
        submitText: qsTr("Connect")
        busy: page.working ? (page.migrationMessage ? qsTr("Copying your saves…") : qsTr("Connecting…")) : ""
        requireAll: false
        message: page.error || (page.working
                 ? (page.migrationMessage || qsTr("Connecting to the computer…"))
                 : qsTr("The computer must be on and allow remote sign-in (SSH). Your password is used once and not kept."))
        error: !!page.error
        fields: [{ id: "host", label: qsTr("Computer's name or address"), value: page.status.host ? page.status.host + (page.status.port && page.status.port !== 22 ? ":" + page.status.port : "") : "" },
                 { id: "user", label: qsTr("User name there"), value: page.status.user || "" },
                 { id: "password", label: qsTr("Password there"), kind: "secret", saved: !!page.status.on, savedText: qsTr("Not needed again") },
                 { id: "folder", label: qsTr("Folder for the saves"), value: page.status.folder || "mudos-saves" }]
        onSubmitted: (values) => {
            if (page.working) return
            if (!(values.host || "").trim() || !(values.user || "").trim()) { page.error = qsTr("Fill in the computer and your user name there."); return }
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
