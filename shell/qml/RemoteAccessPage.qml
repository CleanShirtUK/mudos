import QtQuick
import Mudos

// Remote access: SSH into the console from a computer at home, with a key
// sent from a paired phone or computer (the companion page's Remote access
// tab); and "Save logs", one archive for a bug report, in the Logs folder.
SubPage {
    id: page
    title: qsTr("Remote access")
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
    readonly property var logs: page.status.logs || []

    aside: ({
        title: menu.selected && menu.selected.key ? menu.selected.key.name : qsTr("Remote access"),
        about: menu.selected && menu.selected.key
             ? qsTr("This computer can sign in to the console while remote access is on. Its key's fingerprint: %1").arg(menu.selected.key.id || "—")
             : qsTr("For support and developers. Leave it off if unsure. A computer at home can control the console with typed commands (SSH), once you have let it in here. Saving the logs works without it."),
        facts: page.status.enabled && page.keys.length ? [
            { label: qsTr("Type this on the computer"), value: page.status.command || "—" },
        ] : [],
        note: page.status.keysError ? String(page.status.keysError) : page.keys.length ? "" : qsTr("To let a computer in: choose Add a computer, open the address shown there on that computer, and send its key from Remote access. Then approve it here.") })

    MenuList {
        id: menu
        width: page.listWidth
        rowHeight: 96
        focus: true
        items: [
            { text: qsTr("Remote access"), detail: page.status.enabled ? qsTr("On") : qsTr("Off"), busy: Busy.text("remote"),
              action: () => page.setEnabled(!page.status.enabled) },
            { text: qsTr("Add a computer"),
              action: () => page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }) },
            { text: qsTr("Save logs"), detail: page.logs.length ? qsTr("%1 saved").arg(Format.number(page.logs.length)) : "", busy: Busy.text("logs"),
              action: () => page.saveLogs() },
        ].concat(page.pending.length ? [{ heading: qsTr("Waiting for you") }] : [])
         .concat(page.pending.map(r => ({
             text: r.deviceName, detail: qsTr("Review"), action: () => page.shell.reviewRemoteKey(r)
         })))
         .concat(page.keys.length ? [{ heading: qsTr("Computers allowed in") }] : [])
         .concat(page.keys.map(k => ({
              text: k.name, detail: qsTr("Remove"), key: k,
              busy: Busy.text("remote-key:" + k.id),
              action: () => confirm.ask(qsTr("Remove %1?").arg(k.name),
                  qsTr("That computer can no longer sign in to the console. Its key's fingerprint: %1").arg(k.id), qsTr("Remove"),
                  () => Busy.run("remote-key:" + k.id, qsTr("Removing %1…").arg(k.name), "remote.removeKey", { keyId: k.id }, r => {
                  page.status = r; page.shell.toast(qsTr("%1 removed").arg(k.name), "good")
              }), true) })))
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
