import QtQuick
import Mudos

// Remote access: SSH into the console from a computer at home, with a key
// sent from a paired phone or computer (the companion page's Remote access
// tab); and "Save logs", one archive for a bug report, in the Logs folder.
SubPage {
    id: page
    title: "Remote access"
    property var status: ({})
    property bool working: false
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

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
        Busy.run("remote", on ? qsTr("Turning remote access on…") : qsTr("Turning remote access off…"), "remote.setEnabled", { enabled: on }, r => {
            page.status = r
            page.shell.toast(on ? "Remote access on" : "Remote access off", "good")
        }, { limit: 60000 })
    }
    function saveLogs() {
        Busy.run("logs", qsTr("Saving logs…"), "remote.exportLogs", {}, r => {
            page.status = r
            page.shell.toast("Logs saved. Download them from the companion page's Files › Logs.", "good")
        }, { limit: 180000 })
    }

    readonly property var pending: page.status.pending || []
    readonly property var keys: page.status.keys || []
    readonly property var logs: page.status.logs || []

    aside: ({
        title: "Remote access",
        about: "For fixing problems: lets a computer at home sign in to the console over SSH, with a key "
             + "you send from it. Nothing else changes, and it stays off until you turn it on. "
             + "Save logs puts the console's logs in one file you can download, with or without SSH.",
        facts: [
            { label: "Status", value: page.status.enabled ? "On" : "Off", tone: page.status.enabled ? "good" : "" },
            { label: "Keys", value: page.keys.length ? String(page.keys.length) : "None yet",
              tone: page.keys.length ? "" : (page.status.enabled ? "warn" : "") },
            { label: "Sign in with", value: page.status.command || "—" },
            { label: "Saved logs", value: page.logs.length ? page.logs[0].name.replace("mudos-logs-", "").replace(".tar.gz", "")
                                                           : "None" },
        ],
        note: qsTr("Turn on Remote access, pair the computer using Files from phone or computer, then request a key in Remote access on its companion page. Compare the fingerprint and approve on this console.") })
    asideMinHeight: 520

    MenuList {
        id: menu
        width: page.listWidth
        rowHeight: 96
        focus: true
        items: [
            { text: page.status.enabled ? "Turn off" : "Turn on",
              danger: !!page.status.enabled, busy: Busy.text("remote"),
              action: () => page.setEnabled(!page.status.enabled) },
            { text: "Add a key from a computer", detail: "Pair it",
              action: () => page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }) },
            { text: "Save logs", detail: page.logs.length ? page.logs.length + " saved" : "", busy: Busy.text("logs"),
              action: () => page.saveLogs() },
        ].concat(page.pending.length ? [{ heading: qsTr("Pending SSH key requests") }] : [])
         .concat(page.pending.map(r => ({
             text: qsTr("Review key from %1").arg(r.deviceName),
             detail: r.fingerprint, action: () => page.shell.reviewRemoteKey(r)
         })))
         .concat(page.keys.length ? [{ heading: "Keys" }] : [])
         .concat(page.keys.map(k => ({
              text: "Remove " + k.name, detail: k.type.replace("ssh-", ""), danger: true,
              busy: Busy.text("remote-key:" + k.id),
              action: () => Busy.run("remote-key:" + k.id, qsTr("Removing %1…").arg(k.name), "remote.removeKey", { keyId: k.id }, r => {
                  page.status = r; page.shell.toast("Key removed", "good")
              }) })))
    }
}
