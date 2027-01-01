import QtQuick
import Mudos

// Remote access: SSH into the console from a computer at home, with a key
// sent from a paired phone or computer (the companion page's Remote access
// tab); and "Save logs", one archive for a bug report, in the Logs folder.
SubPage {
    id: page
    title: Theme.panes ? qsTr("Remote access and companion") : qsTr("Remote access (SSH)")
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

    // Hard-edged: pairing a phone or computer is here too, its code on the page,
    // and one list of everything that is allowed in.
    Loader {
        id: link
        active: Theme.panes
        sourceComponent: CompanionLink { shell: page.shell; confirm: confirm; shown: page.visible }
    }
    Component.onDestruction: if (Theme.panes) Backend.call("companion.stopPairing", {})
    readonly property var pairing: link.item ? link.item.status : ({})
    readonly property var pairingRow: ({
        heading: qsTr("Pair a phone or computer"), panel: { qr: page.pairing.pairUrl || "" }, facts: [
            { label: qsTr("Scan the code with a phone. On a computer, open the address in a browser and type the pairing code. Use the same network.") },
            { label: qsTr("Address"), value: page.pairing.url || "—" },
            { label: qsTr("Pairing code"), value: page.pairing.pairPin || (page.pairing.running === false ? qsTr("The file service is not running.") : "—") },
            { label: qsTr("Code changes in"), value: page.pairing.pairUrl && link.item ? link.item.timeLeft : "—" }] })
    // What an SSH key opens, and taking it back: all of them one after another.
    function keyRights(id) { return (page.keys.some(k => k.id === id) ? ["mudos"] : []).concat(page.adminKeys.some(k => k.id === id) ? ["admin"] : []) }
    function endAccess(name, ids) {
        const all = ids.reduce((out, id) => out.concat(page.keyRights(id).map(account => ({ keyId: id, account: account }))), [])
        const admin = all.some(a => a.account === "admin")
        confirm.ask(qsTr("End remote access for %1?").arg(name),
            admin ? qsTr("It can no longer sign in with SSH, as mudos or as admin.") : qsTr("It can no longer sign in with SSH."), qsTr("End remote access"), () => {
            const next = () => {
                const a = all.shift()
                if (!a) { page.shell.toast(qsTr("Remote access ended for %1").arg(name), "good"); return }
                Busy.run("remote-key:" + ids[0], qsTr("Ending remote access…"), "remote.removeKey", a, r => { page.status = r; next() })
            }
            next()
        }, true)
    }
    function rightsText(files, ids) {
        const has = ids.reduce((out, id) => out.concat(page.keyRights(id)), [])
        return (files ? [qsTr("Files")] : []).concat(has.length ? [qsTr("SSH")] : [], has.includes("admin") ? [qsTr("Admin")] : []).join(", ")
    }
    readonly property var deviceRows: {
        const rows = [], known = []
        for (const d of link.item ? link.item.devices : []) {
            const ids = Array.prototype.slice.call(d.sshKeys || []).map(k => k.id).filter((id, i, all) => all.indexOf(id) === i)
            known.push(...ids)
            rows.push({ key: "device:" + d.id, text: d.name, value: page.rightsText(true, ids),
                busy: Busy.text("companion-device:" + d.id) || (ids.length ? Busy.text("remote-key:" + ids[0]) : ""),
                panel: { facts: [{ label: qsTr("Last used"), value: d.lastSeen ? Format.ago(d.lastSeen) : qsTr("Not yet") }, { label: qsTr("Paired"), value: Format.ago(d.added) }]
                    .concat(d.sshKeysError ? [{ label: qsTr("Remote access"), value: d.sshKeysError, tone: "bad" }] : [], ids.map(id => ({ label: qsTr("SSH key"), value: id }))) },
                rows: (ids.length ? [{ key: "ssh", text: qsTr("End remote access"), action: () => page.endAccess(d.name, ids) }] : [])
                    .concat([{ key: "remove", text: qsTr("Remove this device"), action: () => link.item.remove(d) }]) })
        }
        // Keys that came some other way, or whose device has gone.
        for (const k of page.keys.concat(page.adminKeys)) {
            if (known.includes(k.id)) continue
            known.push(k.id)
            rows.push({ key: "key:" + k.id, text: k.name, value: page.rightsText(false, [k.id]), busy: Busy.text("remote-key:" + k.id),
                panel: { facts: [{ label: qsTr("SSH key"), value: k.id }] },
                rows: [{ key: "ssh", text: qsTr("End remote access"), action: () => page.endAccess(k.name, [k.id]) }] })
        }
        return rows
    }
    readonly property var flatRows: [page.pairingRow,
        { key: "ssh", text: qsTr("Remote access (SSH)"), busy: Busy.text("remote"), quiet: !page.status.keysError, about: page.status.keysError ? String(page.status.keysError) : "",
          panel: Ui.onOff(page.status.enabled, on => page.setEnabled(on)) },
        { key: "add", text: qsTr("Add a computer"), enabled: !!page.status.enabled, value: page.status.enabled ? "" : qsTr("Turn on remote access first"),
          panel: { facts: [{ label: qsTr("Pair it above, then send its key from the Remote access tab in its browser. After that, sign in with:") },
                           { label: qsTr("Console user"), value: page.status.command || "—" }, { label: qsTr("Administrator"), value: page.status.adminCommand || "—" }] } },
        { key: "admin", text: qsTr("Turn off admin password"), enabled: page.adminConfigured, value: page.adminConfigured ? "" : qsTr("Off"), busy: Busy.text("admin-lock"), action: () => page.lockAdmin() },
        { key: "logs", text: qsTr("Save system logs"), busy: Busy.text("logs"), value: page.logs.length ? qsTr("%1 saved").arg(Format.number(page.logs.length)) : "", action: () => page.saveLogs() },
    ].concat(page.pending.length ? [{ heading: qsTr("Waiting for you") }] : [], page.pendingRows,
             page.deviceRows.length ? [{ heading: qsTr("Devices") }] : [], page.deviceRows)
    readonly property var pendingRows: page.pending.map(r => ({
        text: r.kind === "adminPassword" ? qsTr("Admin password (%1)").arg(r.deviceName)
            : r.account === "admin" ? qsTr("%1 (admin)").arg(r.deviceName)
            : r.deviceName,
        action: () => page.shell.reviewRemoteKey(r)
    }))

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
        title: k.name, facts: [{ label: qsTr("Account"), value: k.account || "mudos" }, { label: qsTr("Fingerprint"), value: k.id || "—" }] })
    readonly property var addRow: ({ text: qsTr("Add a computer"),
          panel: { title: qsTr("Add a computer"), facts: page.status.enabled ? [
              { label: qsTr("Console user"), value: page.status.command || "—" },
              { label: qsTr("Administrator"), value: page.status.adminCommand || "—" }] : [] },
          action: () => page.shell.openCompanion() })
    aside: menu.selected && menu.selected.panel || ({})

    MenuList {
        id: menu
        width: page.listWidth
        height: Theme.panes ? parent.height : implicitHeight
        focus: true

        items: Theme.panes ? page.flatRows : [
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
        ].concat([page.addRow])
         .concat(page.pending.length ? [{ heading: qsTr("Waiting for you") }] : [])
         .concat(page.pendingRows)
         .concat(page.keys.length ? [{ heading: qsTr("Computers allowed to connect") }] : [])
         .concat(page.keys.map(k => ({
              text: k.name, value: qsTr("Allowed"), about: qsTr("Fingerprint: %1").arg(k.id || "—"), panel: page.fingerprint(k),
              busy: Busy.text("remote-key:" + k.id),
              action: () => confirm.ask(qsTr("Remove %1?").arg(k.name),
                  qsTr("That computer can no longer sign in as mudos. Its key's fingerprint: %1").arg(k.id), qsTr("Remove"),
                  () => Busy.run("remote-key:" + k.id, qsTr("Removing %1…").arg(k.name), "remote.removeKey", { keyId: k.id, account: "mudos" }, r => {
                  page.status = r; page.shell.toast(qsTr("%1 removed").arg(k.name), "good")
              }), true) })))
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
