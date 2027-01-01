import QtQuick
import Mudos

// Saves of games no store's cloud keeps (Epic and GOG games without cloud
// saves), backed up with Ludusavi to a computer at home over SSH. The
// password is used once, to add the console's own key there; it is not kept.
SubPage {
    id: page
    title: qsTr("Saves")
    paneTitle: editing ? qsTr("Change computer") : ""
    category: "saves"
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

    aside: page.editing ? null : menu.selected && menu.selected.panel || ({})
    function choose(where) {
        const s = page.status
        if (where === "off") Busy.run("home-saves", qsTr("Turning off…"), "saves.homeTurnOff", {}, r => {
            page.status = r; page.shell.toast(qsTr("Saves are no longer copied"), "good")
        })
        // Set up before (the console's key is on the server): back on with the
        // key. Never finished (filled in from the seed, so no key there yet):
        // its password once, in the form.
        else if (where !== "home") page.shell.push(Qt.resolvedUrl("CloudSavesPage.qml"), { shell: page.shell, service: s.services.find(x => x.id === where) })
        else if (s.host && s.hostKey) page.setUp({ host: s.host + ":" + s.port, user: s.user, folder: s.folder })
        else { page.error = ""; page.editing = true }
    }

    MenuList {
        id: menu
        visible: !page.editing
        width: page.listWidth
        height: parent.height
        focus: !page.editing
        items: [
            { text: qsTr("Sync saves with"), busy: page.working ? qsTr("Connecting…") : Busy.text("home-saves"),
              panel: { title: qsTr("Sync saves with"),
                       about: qsTr("For games whose store keeps no saves online. Sent after you play, and brought back before you play."),
                       options: [{ text: qsTr("Home computer (SSH)"), value: "home" }]
                           .concat((page.status.services || []).map(s => ({ text: s.name, value: s.id })), [{ text: qsTr("Off"), value: "off" }]),
                       current: !page.status.on ? "off" : page.status.cloud ? ((page.status.services || []).find(s => s.name === page.status.cloud) || {}).id : "home",
                       pick: where => page.choose(where) } },
            { text: qsTr("Change computer"), action: () => page.editing = true,
              panel: { title: qsTr("Change computer"), about: qsTr("Any computer at home that allows SSH sign-in."),
                       facts: page.status.host ? [{ label: qsTr("Computer"), value: page.status.host }, { label: qsTr("Folder"), value: page.status.folder || "—" }] : [] } },
        ]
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
