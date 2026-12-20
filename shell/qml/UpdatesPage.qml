import QtQuick
import Mudos

// System › Updates. Games, ports, apps and Proton update by themselves when
// no game is running (they appear in Downloads); Mudos updates and system
// package updates are separate, independent choices and each takes a snapshot
// first before asking for a restart when needed.
SubPage {
    id: page
    title: "Updates"
    property var status: ({})
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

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
        : page.release ? qsTr("%1 → %2").arg(page.version(page.status.installed)).arg(page.release.tag)
        : page.version(page.status.installed)
    readonly property string packagesFact: page.running && page.run.scope === "system"
        ? (page.run.progress >= 0 ? qsTr("%1%").arg(Format.number(page.run.progress * 100)) : qsTr("Updating"))
        : page.status.checking ? qsTr("Checking…")
        : page.packagesAvailable
            ? (page.status.packages === 1 ? qsTr("1 package available")
               : qsTr("%1 packages available").arg(Format.number(page.status.packages)))
        : page.status.error ? qsTr("Couldn’t check")
        : page.status.unavailable ? qsTr("Unavailable")
        : page.status.checked ? qsTr("Up to date") : qsTr("Not checked yet")

    function refresh() { Backend.call("updates.status", {}, (r, e) => { if (!e) page.status = r }) }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method !== "updates.changed") return
            const was = page.run.state
            page.status = params
            const now = (params.run || {}).state
            if (was === "running" && now === "done") page.shell.toast(qsTr("Update installed"), "good")
            else if (was === "running" && now === "failed") page.shell.toast(qsTr("The update did not finish. Nothing was lost: try again later."), "bad")
        }
    }

    function call(method, args, done) {
        Backend.call(method, args || {}, (r, e) => {
            if (e) { page.shell.toast(e, "bad"); return }
            if (r) page.status = r
            if (done) done(r)
        })
    }
    function version(v) {
        if (!v) return "—"
        return v.tag || (v.commit ? v.commit.slice(0, 7) : "—")
    }
    function when(t) {
        if (!t) return qsTr("Not yet")
        const mins = Math.round((Date.now() / 1000 - t) / 60)
        return mins < 1 ? qsTr("Just now")
            : mins < 60 ? qsTr("%1 min ago").arg(Format.number(mins))
            : qsTr("%1 h ago").arg(Format.number(Math.round(mins / 60)))
    }

    aside: ({
        title: qsTr("System details"),
        about: page.running
               ? qsTr("The console stays usable while updating. Keep it powered on.")
               : page.status.restart === "reboot" ? qsTr("The update is installed. Restart the console to start using it.")
               : page.status.restart === "session" ? qsTr("The update is installed. Restart the console's screen to start using it (a few seconds).")
               : (page.mudosAvailable || page.packagesAvailable)
                 ? qsTr("Mudos updates and system updates run independently. A snapshot is taken before either installs so you can recover the previous version.")
               : qsTr("Games, ports, apps and Proton update by themselves when nothing is playing; you'll see them in Downloads. Mudos and system updates ask first."),
        facts: [
            { label: qsTr("Mudos"), value: page.mudosFact,
              tone: page.mudosAvailable ? "warn"
                    : (page.status.checked && !page.status.checking && !page.status.unavailable && !page.status.error ? "good" : "") },
            { label: qsTr("System packages"), value: page.packagesFact,
              tone: page.packagesAvailable ? "warn" : page.status.error ? "bad"
                    : (page.status.checked && !page.status.checking && !page.status.unavailable ? "good" : "") },
            { label: qsTr("Last checked"), value: page.status.checking ? qsTr("Checking…") : page.when(page.status.checked) },
        ].concat(page.status.gamesWaiting ? [{ label: qsTr("Games"), value: qsTr("Update after you quit") }] : []),
        note: page.running && page.run.log && page.run.log.length ? page.run.log[page.run.log.length - 1]
              : page.status.error || (page.release && page.release.notes ? page.release.notes.split("\n")[0] : "") })
    asideMinHeight: 560

    MenuList {
        id: menu
        width: page.listWidth
        rowHeight: 96
        focus: true
        items: [].concat(
            page.running ? [{ text: page.runningLabel, detail: page.run.stage || "", enabled: false, action: () => {} }] : [],
            !page.running && page.status.restart
                ? [{ text: qsTr("Restart now"), detail: page.status.restart === "session" ? qsTr("A few seconds") : "",
                     action: () => page.call("updates.restart", { kind: page.status.restart }) }] : [],
            [{ text: qsTr("Update Mudos"),
               detail: page.release ? page.release.tag
                       : (page.status.checked && !page.status.checking ? qsTr("Up to date") : ""),
               subtitle: qsTr("Console shell, services and store tools"),
               enabled: !page.running && page.mudosAvailable && !page.status.playing,
               action: () => page.call("updates.installMudos") },
             { text: qsTr("Update system"),
               detail: page.packagesAvailable
                       ? (page.status.packages === 1 ? qsTr("1 package") : qsTr("%1 packages").arg(Format.number(page.status.packages)))
                       : (page.status.checked && !page.status.checking ? qsTr("Up to date") : ""),
               subtitle: qsTr("Operating system, drivers and system apps"),
               enabled: !page.running && page.packagesAvailable && !page.status.playing,
               action: () => page.call("updates.installSystem") },
             { text: page.status.checking ? qsTr("Checking…") : qsTr("Check for updates"),
               enabled: !page.status.checking && !page.running,
               action: () => page.call("updates.check") }],
            [{ heading: qsTr("Advanced") }],
            [{ text: qsTr("Release channel"), detail: page.dev ? qsTr("Dev") : qsTr("Stable"), enabled: !page.running,
               subtitle: page.dev ? qsTr("Published prereleases and stable releases") : qsTr("Published stable releases"),
               action: () => page.call("updates.setChannel", { channel: page.dev ? "main" : "dev" },
                                       r => page.shell.toast(page.dev ? qsTr("Following pre-releases (Dev): newer, less tested")
                                                                      : qsTr("Following full releases (Stable)"), "info")) }])
    }
}
