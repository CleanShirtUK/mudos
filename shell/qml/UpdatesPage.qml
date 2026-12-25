import QtQuick
import Mudos

// System › Updates. Games, ports, apps and Proton update by themselves when
// no game is running (they appear in Downloads); Mudos updates and system
// package updates are separate, independent choices and each takes a snapshot
// first before asking for a restart when needed.
SubPage {
    id: page
    title: qsTr("Updates")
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
    readonly property string mudosFact: page.running && page.run.scope === "mudos"
        ? (page.run.progress >= 0 ? qsTr("%1%").arg(Format.number(page.run.progress * 100)) : qsTr("Updating"))
        : page.release ? qsTr("%1 is ready").arg(page.release.tag)
        : page.version(page.status.installed)
    readonly property string packagesFact: page.running && page.run.scope === "system"
        ? (page.run.progress >= 0 ? qsTr("%1%").arg(Format.number(page.run.progress * 100)) : qsTr("Updating"))
        : page.status.checking ? qsTr("Checking…")
        : page.packagesAvailable
            ? (page.status.packages === 1 ? qsTr("1 update")
               : qsTr("%1 updates").arg(Format.number(page.status.packages)))
        : page.status.error ? qsTr("Couldn’t check")
        : page.status.unavailable ? qsTr("Unavailable")
        : page.status.checked ? qsTr("Up to date") : qsTr("Not checked yet")

    // Beside the two rows when there is nothing to install: never "Up to date"
    // unless a check said so.
    readonly property string nothingNew: page.status.checking ? "" : page.status.error ? qsTr("Couldn’t check")
        : page.status.unavailable ? qsTr("Unavailable") : page.status.checked ? qsTr("Up to date") : ""

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() { Backend.call("updates.status", {}, (r, e) => { if (page.answered(e)) page.status = r }) }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method !== "updates.changed") return
            const was = page.run.state
            page.status = params
            const now = (params.run || {}).state
            if (was === "running" && now === "done") page.shell.toast(qsTr("Update installed"), "good")
            else if (was === "running" && now === "failed") page.shell.toast(qsTr("The update did not finish. Try again later."), "bad")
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

    aside: ({
        title: page.inSnapshot
               ? (page.bootRepairNeeded
                  ? (page.bootRepairState === "reboot-pending" ? qsTr("Restart needed")
                     : page.bootRepairState === "restore-in-progress" ? qsTr("Keeping this version…")
                     : page.bootRepairState === "invalid" ? qsTr("Restore status unavailable")
                     : qsTr("Boot menu update needed"))
                  : qsTr("Earlier version running"))
               : qsTr("Updates"),
        about: page.inSnapshot
               ? (page.bootRepairNeeded
                  ? (page.bootRepairState === "reboot-pending"
                     ? qsTr("The earlier version was restored and the boot menu was updated, but the console could not restart. Do not restore it again; restart to finish.")
                     : page.bootRepairState === "restore-in-progress"
                     ? qsTr("A restore of this earlier version is already in progress. Do not restore it again.")
                     : page.bootRepairState === "invalid"
                     ? qsTr("A restore of this earlier version may have started, but its status could not be read. Do not restore it again.")
                     : qsTr("The earlier version was restored, so do not restore it again. Only the boot menu update failed. Retry updating the boot menu."))
                  : qsTr("Mudos keeps copies of the system from before updates, and the console started from one of them. Updates wait until you keep this version or go back to the latest one."))
               : page.running
               ? qsTr("The console stays usable while updating. Keep it powered on.")
               : page.status.restart === "reboot" ? qsTr("The update is installed. Restart the console to start using it.")
               : page.status.restart === "session" ? qsTr("The update is installed. Restart the console's screen to start using it (a few seconds).")
               : (page.mudosAvailable || page.packagesAvailable)
                 ? qsTr("Where it can, Mudos keeps the version you have now, to go back to from the recovery menu.")
               : qsTr("Games and apps update by themselves when nothing is playing. Mudos and the system wait for you."),
        facts: (page.inSnapshot ? [{ label: qsTr("Earlier version"), value: Format.number(page.snapshot) }] : []).concat([
            { label: qsTr("Mudos"), value: page.mudosFact },
            { label: qsTr("System"), value: page.packagesFact,
              tone: page.status.error && !page.packagesAvailable ? "bad" : "" },
            { label: qsTr("Last checked"), value: page.status.checking ? qsTr("Checking…") : page.when(page.status.checked) },
        ]).concat(page.status.gamesWaiting ? [{ label: qsTr("Games"), value: qsTr("Update after you quit") }] : []),
        note: page.inSnapshot ? "" : page.running && page.run.log && page.run.log.length ? page.run.log[page.run.log.length - 1]
              : page.status.error || page.status.lastResult || (page.release && page.release.notes ? page.release.notes.split("\n")[0] : "") })

    MenuList {
        id: menu
        width: page.listWidth
        rowHeight: 96
        focus: true
        items: page.inSnapshot ? (page.bootRepairNeeded ? ((page.bootRepairState === "restore-in-progress" || page.bootRepairState === "invalid") ? [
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
            page.running ? [{ text: page.runningLabel, detail: page.run.stage || "", enabled: false, action: () => {} }] : [],
            !page.running && page.status.restart
                ? [{ text: qsTr("Restart now"), detail: page.status.restart === "session" ? qsTr("A few seconds") : "",
                     busy: Busy.text("updates.restart"),
                     action: () => page.call("updates.restart", qsTr("Restarting…"), { kind: page.status.restart }) }] : [],
            [{ text: qsTr("Update Mudos"),
               detail: page.release ? page.release.tag
                       : page.nothingNew,
               subtitle: page.mudosAvailable && page.status.playing ? qsTr("Quit the game first") : "",
               enabled: !page.running && page.mudosAvailable && !page.status.playing,
               busy: Busy.text("updates.installMudos"),
               action: () => page.call("updates.installMudos", qsTr("Starting the update…")) },
             { text: qsTr("Update system"),
               detail: page.packagesAvailable
                       ? (page.status.packages === 1 ? qsTr("1 update") : qsTr("%1 updates").arg(Format.number(page.status.packages)))
                       : page.nothingNew,
               subtitle: page.packagesAvailable && page.status.playing ? qsTr("Quit the game first") : qsTr("Drivers and the software under Mudos"),
               enabled: !page.running && page.packagesAvailable && !page.status.playing,
               busy: Busy.text("updates.installSystem"),
               action: () => page.call("updates.installSystem", qsTr("Starting the update…")) },
             { text: qsTr("Check for updates"),
               busy: page.status.checking ? qsTr("Checking…") : Busy.text("updates.check"),
               enabled: !page.running,
               action: () => page.call("updates.check", qsTr("Checking…")) }],
            [{ text: qsTr("Get early versions"), detail: page.dev ? qsTr("On") : qsTr("Off"), enabled: !page.running,
               subtitle: qsTr("New features sooner, with more faults"),
               busy: Busy.text("updates.setChannel"),
               action: () => page.call("updates.setChannel", qsTr("Changing…"), { channel: page.dev ? "main" : "dev" },
                                       r => page.shell.toast(page.dev ? qsTr("You now get early versions of Mudos")
                                                                      : qsTr("You now get finished versions of Mudos only"), "info")) }])
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: menu }
}
