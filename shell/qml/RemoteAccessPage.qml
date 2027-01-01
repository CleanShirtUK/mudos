import QtQuick
import Mudos

// Remote access: SSH into the console from a computer at home, with a key
// sent from a paired phone or computer (the companion page's Remote access
// tab); and "Save logs", one archive for a bug report, in the Logs folder.
SubPage {
    id: page
    title: qsTr("Remote access (SSH)")
    category: "remote"
    property var status: ({})
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() { Backend.call("remote.status", {}, (r, e) => { if (page.answered(e)) page.status = r }) }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "remote.changed") page.status = params
        }
    }

    function setEnabled(on) {
        if (!on) {
            Busy.run("remote", qsTr("Turning remote access off…"), "remote.setEnabled", { enabled: false }, r => {
                page.status = r
                page.shell.toast(qsTr("Remote access is off"), "good")
            }, { limit: 60000 })
            return
        }
        Backend.call("remote.prepareEnable", {}, (prep, prepErr) => {
            if (prepErr || !prep || !prep.confirmToken) {
                page.shell.notice(qsTr("Could not turn remote access on"), String(prepErr || qsTr("Confirmation failed.")))
                return
            }
            confirm.ask(
                qsTr("Turn on remote access?"),
                qsTr("Computers on your home network that you approve here will be able to control this console with SSH."),
                qsTr("Turn on"),
                () => Busy.run("remote", qsTr("Turning remote access on…"), "remote.setEnabled", { enabled: true, confirmToken: prep.confirmToken }, r => {
                    page.status = r
                    page.shell.toast(qsTr("Remote access is on"), "good")
                }, { limit: 60000 })
            )
        })
    }
    function saveLogs() {
        Busy.run("logs", qsTr("Saving logs…"), "remote.exportLogs", {}, r => {
            page.status = r
            page.shell.toast(qsTr("Logs saved. Get them from a phone or computer, under Files, Logs."), "good")
        }, { limit: 180000 })
    }

    readonly property var pending: page.status.pending || []
    readonly property var keys: page.status.keys || []
    readonly property var adminKeys: page.status.adminKeys || []
    readonly property bool adminConfigured: !!page.status.adminConfigured
    readonly property var logs: page.status.logs || []

    function lockAdmin() {
        confirm.ask(
            qsTr("Turn off admin password?"),
            qsTr("sudo and su - admin will stop accepting the admin password until you set a new one."),
            qsTr("Turn off"),
            () => Busy.run("admin-lock", qsTr("Turning off admin password…"), "remote.lockAdmin", {}, r => {
                page.status = r
                page.shell.toast(qsTr("Admin password is off"), "good")
            }), true)
    }

    readonly property var fingerprint: k => ({
        title: k.name, about: Theme.panes ? qsTr("Fingerprint: %1").arg(k.id || "—") : "", facts: [{ label: qsTr("Account"), value: k.account || "mudos" }, { label: qsTr("Fingerprint"), value: k.id || "—" }] })
    readonly property var addRow: ({ text: qsTr("Add a computer"),
          panel: { title: qsTr("Add a computer"), facts: page.status.enabled ? [
              { label: qsTr("Console user"), value: page.status.command || "—" },
              { label: qsTr("Administrator"), value: page.status.adminCommand || "—" }] : [] },
          action: Theme.panes && page.status.enabled ? undefined : () => page.shell.openCompanion() })
    aside: menu.selected && menu.selected.panel || ({})

    MenuList {
        id: menu
        width: page.listWidth
        height: Theme.panes ? parent.height : implicitHeight
        focus: true
        items: [
            { text: qsTr("Remote access (SSH)"), busy: Busy.text("remote"),
              panel: Object.assign({ title: qsTr("Remote access (SSH)"), note: page.status.keysError ? String(page.status.keysError) : "",
                                     about: qsTr("Lets approved computers control this console by typed commands. Leave it off if unsure.") },
                                   Ui.onOff(page.status.enabled, on => page.setEnabled(on))) },
            { text: qsTr("Turn off admin password"), enabled: page.adminConfigured, busy: Busy.text("admin-lock"),
              panel: { title: qsTr("Turn off admin password"), about: qsTr("Stops admin commands by password. Set a new one from Companion."),
                       facts: [{ label: qsTr("Admin password"), value: page.adminConfigured ? qsTr("Set") : qsTr("Off") }] },
              action: () => page.lockAdmin() },
            { text: qsTr("Save system logs"), busy: Busy.text("logs"),
              panel: { title: qsTr("Save system logs"), about: qsTr("For support. Find them in Companion, Files, Logs."),
                       facts: page.logs.length ? [{ label: qsTr("Saved"), value: Format.number(page.logs.length) }] : [] },
              action: () => page.saveLogs() },
        ].concat(Theme.panes ? [] : [page.addRow])
         .concat(page.pending.length ? [{ heading: qsTr("Waiting for you") }] : [])
         .concat(page.pending.map(r => ({
             text: r.kind === "adminPassword" ? qsTr("Admin password (%1)").arg(r.deviceName)
                 : r.account === "admin" ? qsTr("%1 (admin)").arg(r.deviceName)
                 : r.deviceName,
             action: () => page.shell.reviewRemoteKey(r)
         })))
         .concat(page.keys.length || Theme.panes ? [{ heading: qsTr("Computers allowed to connect") }] : [])
         .concat(page.keys.map(k => ({
              text: k.name, value: qsTr("Allowed"), about: qsTr("Fingerprint: %1").arg(k.id || "—"), panel: page.fingerprint(k),
              busy: Busy.text("remote-key:" + k.id),
              action: () => confirm.ask(qsTr("Remove %1?").arg(k.name),
                  qsTr("That computer can no longer sign in as mudos. Its key's fingerprint: %1").arg(k.id), qsTr("Remove"),
                  () => Busy.run("remote-key:" + k.id, qsTr("Removing %1…").arg(k.name), "remote.removeKey", { keyId: k.id, account: "mudos" }, r => {
                  page.status = r; page.shell.toast(qsTr("%1 removed").arg(k.name), "good")
              }), true) })))
         .concat(Theme.panes ? [page.addRow] : [])
         .concat(page.adminKeys.length ? [{ heading: qsTr("Computers with admin access") }] : [])
         .concat(page.adminKeys.map(k => ({
              text: k.name, value: qsTr("Allowed"), about: qsTr("Fingerprint: %1").arg(k.id || "—"), panel: page.fingerprint(k),
              busy: Busy.text("remote-key:admin:" + k.id),
              action: () => confirm.ask(qsTr("Remove %1?").arg(k.name),
                  qsTr("That computer can no longer sign in as admin. Its key's fingerprint: %1").arg(k.id), qsTr("Remove"),
                  () => Busy.run("remote-key:admin:" + k.id, qsTr("Removing %1…").arg(k.name), "remote.removeKey", { keyId: k.id, account: "admin" }, r => {
                  page.status = r; page.shell.toast(qsTr("%1 removed").arg(k.name), "good")
              }), true) })))
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
