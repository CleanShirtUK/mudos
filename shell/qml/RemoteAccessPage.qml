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

    function refresh() { Backend.call("remote.status", {}, (r, e) => { if (!e) page.status = r }) }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "remote.changed") page.status = params
            else if (method === "remote.keyAdded") page.shell.toast("SSH key added: " + params.name, "good")
        }
    }

    function setEnabled(on) {
        page.working = true
        Backend.call("remote.setEnabled", { enabled: on }, (r, e) => {
            page.working = false
            if (e) { page.shell.toast(e, "bad"); return }
            page.status = r
            page.shell.toast(on ? "Remote access on" : "Remote access off", "good")
        })
    }
    function saveLogs() {
        page.working = true
        Backend.call("remote.exportLogs", {}, (r, e) => {
            page.working = false
            if (e) { page.shell.toast(e, "bad"); return }
            page.status = r
            page.shell.toast("Logs saved. Download them from the companion page's Files › Logs.", "good")
        })
    }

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
        note: "To add a key: Files from your phone › pair the computer, open the page there, "
            + "then Remote access › paste the contents of its ~/.ssh/id_ed25519.pub." })
    asideMinHeight: 520

    MenuList {
        id: menu
        width: page.listWidth
        rowHeight: 96
        focus: true
        items: [
            { text: page.working ? "Working…" : page.status.enabled ? "Turn off" : "Turn on",
              danger: !!page.status.enabled, enabled: !page.working,
              action: () => page.setEnabled(!page.status.enabled) },
            { text: "Add a key from a computer", detail: "Pair it",
              action: () => page.shell.push(Qt.resolvedUrl("CompanionPage.qml"), { shell: page.shell }) },
            { text: "Save logs", detail: page.logs.length ? page.logs.length + " saved" : "", enabled: !page.working,
              action: () => page.saveLogs() },
        ].concat(page.keys.length ? [{ heading: "Keys" }] : [])
         .concat(page.keys.map(k => ({
              text: "Remove " + k.name, detail: k.type.replace("ssh-", ""), danger: true,
              action: () => Backend.call("remote.removeKey", { keyId: k.id }, (r, e) => {
                  if (e) page.shell.toast(e, "bad"); else { page.status = r; page.shell.toast("Key removed", "good") }
              }) })))
    }
}
