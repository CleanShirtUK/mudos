import QtQuick
import Mudos

// System › Updates. Games, ports, apps and Proton update by themselves when
// no game is running (they appear in Downloads); Mudos updates and system
// package updates are separate, independent choices and each takes a snapshot
// first before asking for a restart when needed.
SubPage {
    id: page
    title: qsTr("Updates")
    category: "updates"
    detail: page.loaded && !page.inSnapshot ? (page.status.checking ? qsTr("Checking…") : page.status.checked ? qsTr("Checked %1").arg(page.when(page.status.checked).toLowerCase()) : qsTr("Not checked yet")) : ""
    property var status: ({})
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

    // Started from a Snapper snapshot (the boot menu's Snapshots, or
    // Recovery › Start an earlier version): updates wait, and the page offers
    // to keep that snapshot for good or to go back to the main system. The
    // daemon says which; the shell knows too when the daemon has not answered.
    readonly property int snapshot: page.status.snapshot !== undefined && page.status.snapshot !== null
                                    ? page.status.snapshot : Boot.bootedSnapshot
    readonly property bool inSnapshot: page.snapshot >= 0
    readonly property bool bootRepairNeeded: Boolean(page.status.bootRepairNeeded || Boot.bootRepairNeeded)
    readonly property string bootRepairState: page.status.bootRepairState || Boot.bootRepairState || ""
    property bool restoring: false
    function restoreSnapshot() {
        confirm.ask(qsTr("Keep earlier version %1?").arg(Format.number(page.snapshot)),
                    qsTr("The version running now replaces the one the console normally starts, and the console restarts. Your games, saves and settings are not touched."),
                    qsTr("Keep and restart"), () => {
                        page.restoring = true
                        Backend.call("updates.restoreSnapshot", { id: page.snapshot }, (r, e) => {
                            page.restoring = false
                            if (e) {
                                page.shell.toast(e, "bad")
                                page.refresh()
                            }
                        })
                    })
    }
    function repairBootConfig() {
        page.restoring = true
        Backend.call("updates.repairBootConfig", {}, (r, e) => {
            page.restoring = false
            if (e) {
                page.shell.toast(e, "bad")
                page.refresh()
            }
        })
    }
    function returnToMain() {
        confirm.ask(qsTr("Go back to the latest version?"),
                    qsTr("The console restarts. Earlier version %1 stays available from the recovery menu.").arg(Format.number(page.snapshot)),
                    qsTr("Restart"), () => Busy.run("updates.returnToMain", qsTr("Restarting…"), "updates.returnToMain", {}, null, { limit: 120000 }), false)
    }

    readonly property var run: page.status.run || {}
    readonly property bool running: page.run.state === "running"
    readonly property var release: page.status.release || null
    readonly property bool dev: page.status.channel === "dev"
    readonly property bool mudosAvailable: Boolean(page.status.mudosAvailable || page.release)
    readonly property bool packagesAvailable: Boolean(page.status.packagesAvailable || page.status.packages)
    readonly property string runningLabel: page.run.scope === "mudos" ? qsTr("Updating Mudos…")
        : page.run.scope === "system" ? qsTr("Updating system…")
        : qsTr("Updating…")

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() { Backend.call("updates.status", {}, (r, e) => { if (page.answered(e)) page.status = r }) }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method !== "updates.changed") return
            page.status = params
        }
    }

    function call(method, text, args, done) {
        Busy.run(method, text, method, args || {}, r => {
            if (r) page.status = r
            if (done) done(r)
        }, { limit: 120000 })
    }
    function version(v) { return Format.release(v) || "—" }
    function when(t) {
        if (!t) return qsTr("Not yet")
        const mins = Math.round((Date.now() / 1000 - t) / 60)
        return mins < 1 ? qsTr("Just now")
            : mins < 60 ? qsTr("%1 min ago").arg(Format.number(mins))
            : qsTr("%1 h ago").arg(Format.number(Math.round(mins / 60)))
    }

    readonly property bool upToDate: !page.status.checking && !page.status.error && !page.status.unavailable && !!page.status.checked
    function updatePanel(title, about, available, upToDate, facts) {
        return { title: title,
                 about: page.running ? qsTr("The console is updating and will restart automatically when finished.")
                      : !available && page.upToDate && !Theme.panes ? upToDate : about,   // hard-edged: the row's value says so
                 facts: facts.concat([{ label: qsTr("Last checked"), value: page.status.checking ? qsTr("Checking…") : page.when(page.status.checked) }]),
                 note: page.running ? (page.run.log && page.run.log.length ? page.run.log[page.run.log.length - 1] : "")
                     : available && page.status.playing ? qsTr("Quit the game first")
                     : page.status.error || page.status.lastResult || "" }
    }
    // (Hard-edged: what is the matter, at the foot of the list.)
    readonly property var snapshotPanel: page.inSnapshot ? page.aside : null
    aside: !page.inSnapshot ? (menu.selected && menu.selected.panel || ({})) : ({
        title: page.bootRepairNeeded
                  ? (page.bootRepairState === "reboot-pending" ? qsTr("Restart needed")
                     : page.bootRepairState === "restore-in-progress" ? qsTr("Keeping this version…")
                     : page.bootRepairState === "invalid" ? qsTr("Restore status unavailable")
                     : qsTr("Boot menu update needed"))
                  : qsTr("Earlier version running"),
        about: page.bootRepairNeeded
                  ? (page.bootRepairState === "reboot-pending"
                     ? qsTr("The earlier version was restored and the boot menu was updated, but the console could not restart. Do not restore it again; restart to finish.")
                     : page.bootRepairState === "restore-in-progress"
                     ? qsTr("A restore of this earlier version is already in progress. Do not restore it again.")
                     : page.bootRepairState === "invalid"
                     ? qsTr("A restore of this earlier version may have started, but its status could not be read. Do not restore it again.")
                     : qsTr("The earlier version was restored, so do not restore it again. Only the boot menu update failed. Retry updating the boot menu."))
                  : qsTr("Mudos keeps copies of the system from before updates, and the console started from one of them. Updates wait until you keep this version or go back to the latest one."),
        facts: [{ label: qsTr("Earlier version"), value: Format.number(page.snapshot) },
                { label: qsTr("Version"), value: page.version(page.status.installed) }] })

    readonly property var flatRows: {
        if (page.inSnapshot) return menu.rows.concat([{ heading: page.snapshotPanel.title, facts: [{ label: page.snapshotPanel.about }].concat(page.snapshotPanel.facts) }])
        return menu.rows.map(r => {
            const t = r.text, p = r.panel || {}, blocked = page.status.playing ? qsTr("Quit the game first") : ""
            if (t === qsTr("Update Mudos")) return Object.assign({}, r, { key: "mudos", about: p.note && page.mudosAvailable ? p.note : p.about,
                value: page.release ? qsTr("%1 is ready").arg(page.release.tag) : page.mudosAvailable ? qsTr("Update available") : page.status.error ? qsTr("Couldn’t check") : page.upToDate ? qsTr("Up to date") : qsTr("Not checked yet") })
            if (t === qsTr("Update system")) return Object.assign({}, r, { key: "system", about: page.packagesAvailable && blocked ? blocked : p.about,
                value: page.packagesAvailable ? (page.status.packages === 1 ? qsTr("1 update") : qsTr("%1 updates").arg(Format.number(page.status.packages || 0))) : page.status.error ? qsTr("Couldn’t check") : page.upToDate ? qsTr("Up to date") : qsTr("Not checked yet") })
            if (t === qsTr("Check for updates")) return Object.assign({}, r, { key: "check", value: "", about: "" })
            return r
        }).concat(!page.running && !page.status.checking && (page.status.error || page.status.lastResult)
            ? [{ heading: page.status.error ? qsTr("The last check didn't work") : qsTr("Last time"), facts: [{ label: page.status.error || page.status.lastResult }] }] : [])
    }
    MenuList {
        id: menu
        width: page.listWidth
        focus: true
        height: parent.height
        items: Theme.panes ? page.flatRows : rows
        readonly property var rows: page.inSnapshot ? (page.bootRepairNeeded ? ((page.bootRepairState === "restore-in-progress" || page.bootRepairState === "invalid") ? [
            { text: page.bootRepairState === "invalid" ? qsTr("Restore status unavailable") : qsTr("Keeping this version…"),
              busy: page.bootRepairState === "restore-in-progress" ? qsTr("Working…") : "",
              subtitle: page.bootRepairState === "invalid"
                        ? qsTr("A restore may have started; do not restore it again")
                        : qsTr("A restore is already in progress; do not restore it again"),
              enabled: false,
              action: () => {} },
        ] : [
            { text: qsTr("Update boot menu and restart"), busy: page.restoring ? qsTr("Working…") : "",
              subtitle: page.status.playing ? qsTr("Quit the game first")
                        : (page.bootRepairState === "reboot-pending"
                           ? qsTr("The earlier version is restored and the boot menu is updated; restart to finish")
                           : qsTr("The earlier version is already restored; do not restore it again")),
              enabled: !page.restoring && !page.status.playing,
              action: () => page.repairBootConfig() },
        ]) : [
            { text: qsTr("Keep this version"), busy: page.restoring ? qsTr("Working…") : "",
              subtitle: page.status.playing ? qsTr("Quit the game first") : qsTr("Restarts the console"),
              enabled: !page.restoring && !page.status.playing,
              action: () => page.restoreSnapshot() },
            { text: qsTr("Go back to the latest version"), busy: Busy.text("updates.returnToMain"),
              subtitle: qsTr("Restarts the console"),
              enabled: !page.restoring,
              action: () => page.returnToMain() },
        ]) : [].concat(
            page.running ? [{ text: page.runningLabel, busy: page.run.stage || qsTr("Working…"), enabled: false,
                              panel: page.updatePanel(page.runningLabel, "", true, "", page.run.progress >= 0
                                  ? [{ label: qsTr("Progress"), value: qsTr("%1%").arg(Format.number(page.run.progress * 100)) }] : []) }] : [],
            !page.running && page.status.restart
                ? [{ text: qsTr("Restart now"), busy: Busy.text("updates.restart"),
                     panel: { title: qsTr("Restart now"),
                              about: page.status.restart === "session" ? qsTr("The update is installed. Restart the console's screen to start using it (a few seconds).")
                                                                       : qsTr("The update is installed. Restart the console to start using it.") },
                     action: () => page.shell.beginUpdateRestart(page.status.restart) }] : [],
            [{ text: qsTr("Update Mudos"),
               enabled: !page.running && page.mudosAvailable && !page.status.playing,
               busy: Busy.text("updates.installMudos"),
               panel: page.updatePanel(qsTr("Update Mudos"), qsTr("Updates Mudos and its store tools."), page.mudosAvailable, qsTr("Mudos is up to date."),
                                       [{ label: qsTr("Version"), value: page.version(page.status.installed) }]
                                       .concat(page.release ? [{ label: qsTr("New version"), value: page.release.tag }] : [])),
               action: () => page.call("updates.installMudos", qsTr("Starting the update…"), {}, () => page.shell.beginUpdate("mudos")) },
             { text: qsTr("Update system"),
               enabled: !page.running && page.packagesAvailable && !page.status.playing,
               busy: Busy.text("updates.installSystem"),
               panel: page.updatePanel(qsTr("Update system"), qsTr("Updates drivers, emulators and system software."), page.packagesAvailable, qsTr("The system is up to date."),
                                       page.packagesAvailable ? [{ label: qsTr("Ready"), value: page.status.packages === 1 ? qsTr("1 update") : qsTr("%1 updates").arg(Format.number(page.status.packages)) }] : []),
               action: () => page.call("updates.installSystem", qsTr("Starting the update…"), {}, () => page.shell.beginUpdate("system")) },
             { text: qsTr("Check for updates"),
               busy: page.status.checking ? qsTr("Checking…") : Busy.text("updates.check"),
               enabled: !page.running,
               panel: { title: qsTr("Check for updates"),
                        facts: [{ label: qsTr("Last checked"), value: page.status.checking ? qsTr("Checking…") : page.when(page.status.checked) }],
                        note: page.status.error || page.status.lastResult || "" },
               action: () => page.call("updates.check", qsTr("Checking…")) },
             { text: qsTr("Mudos beta updates"), enabled: !page.running, busy: Busy.text("updates.setChannel"),
               panel: Object.assign({ title: qsTr("Mudos beta updates"), about: qsTr("Turning this on switches Mudos to the dev channel. Updates may break existing features. We don't recommend it for everyday use.") },
                   Ui.onOff(page.dev, on => page.call("updates.setChannel", qsTr("Changing…"), { channel: on ? "dev" : "main" },
                       r => page.shell.toast(on ? qsTr("You now get beta versions of Mudos") : qsTr("You now get finished versions of Mudos only"), "info")))) }])
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
