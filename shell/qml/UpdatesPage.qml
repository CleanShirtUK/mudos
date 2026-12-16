import QtQuick
import Mudos

// System › Updates. Games, ports, apps and Proton update by themselves when
// no game is running (they appear in Downloads); the system (Mudos, the
// system's packages) waits for "Update now", takes a snapshot first, and
// asks for a restart when it needs one.
SubPage {
    id: page
    title: "Updates"
    property var status: ({})
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    readonly property var run: page.status.run || {}
    readonly property bool running: page.run.state === "running"
    readonly property var release: page.status.release || null
    readonly property bool dev: page.status.channel === "dev"
    readonly property string systemStatus: page.running ? (page.run.progress >= 0 ? Math.round(page.run.progress * 100) + "%" : qsTr("Updating"))
        : page.status.checking ? qsTr("Checking…")
        : page.status.systemAvailable ? page.whatsNew
        : page.status.error ? qsTr("Couldn’t check")
        : page.status.unavailable ? qsTr("Unavailable")
        : page.status.checked ? qsTr("Up to date on this channel") : qsTr("Not checked yet")

    function refresh() { Backend.call("updates.status", {}, (r, e) => { if (!e) page.status = r }) }
    Component.onCompleted: refresh()
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method !== "updates.changed") return
            const was = page.run.state
            page.status = params
            const now = (params.run || {}).state
            if (was === "running" && now === "done") page.shell.toast("Update installed", "good")
            else if (was === "running" && now === "failed") page.shell.toast("The update did not finish. Nothing was lost: try again later.", "bad")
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
        if (!t) return "Not yet"
        const mins = Math.round((Date.now() / 1000 - t) / 60)
        return mins < 1 ? "Just now" : mins < 60 ? mins + " min ago" : Math.round(mins / 60) + " h ago"
    }
    readonly property string whatsNew: {
        const parts = []
        if (page.release) parts.push("Mudos " + page.release.tag)
        if (page.status.packages) parts.push(page.status.packages + (page.status.packages === 1 ? " system package" : " system packages"))
        return parts.join(" and ")
    }

    aside: ({
        title: page.running ? "Updating" : page.status.restart ? "Restart to finish" : "Updates",
        about: page.running
               ? (page.run.stage || "Working") + "… The console stays usable; please don't turn it off."
               : page.status.restart === "reboot" ? "The update is installed. Restart the console to start using it."
               : page.status.restart === "session" ? "The update is installed. Restart the console's screen to start using it (a few seconds)."
               : page.status.systemAvailable ? "New for the system: " + page.whatsNew + ". The console takes a snapshot first, "
                                               + "so the recovery menu can always go back."
               : "Games, ports, apps and Proton update by themselves when nothing is playing; you'll see them in Downloads. "
                 + "The system asks first.",
        facts: [
            { label: "Mudos", value: page.version(page.status.installed) },
            { label: "Channel", value: page.dev ? "Dev (pre-releases)" : "Stable", tone: page.dev ? "warn" : "" },
            { label: "System", value: page.systemStatus,
              tone: page.status.systemAvailable ? "warn" : page.status.error ? "bad"
                    : page.status.checked && !page.status.checking && !page.status.unavailable ? "good" : "" },
            { label: "Last checked", value: page.status.checking ? "Checking…" : page.when(page.status.checked) },
        ].concat(page.status.gamesWaiting ? [{ label: "Games", value: "Update after you quit" }] : []),
        note: page.running && page.run.log && page.run.log.length ? page.run.log[page.run.log.length - 1]
              : page.status.error || (page.release && page.release.notes ? page.release.notes.split("\n")[0] : "") })
    asideMinHeight: 560

    MenuList {
        id: menu
        width: page.listWidth
        rowHeight: 96
        focus: true
        items: [].concat(
            page.running ? [{ text: "Updating…", detail: page.run.stage || "", enabled: false, action: () => {} }] : [],
            !page.running && page.status.restart
                ? [{ text: "Restart now", detail: page.status.restart === "session" ? "A few seconds" : "",
                     action: () => page.call("updates.restart", { kind: page.status.restart }) }] : [],
            !page.running && page.status.systemAvailable
                ? [{ text: "Update now", detail: page.whatsNew,
                     enabled: !page.status.playing,
                     action: () => page.call("updates.installSystem") }] : [],
            [{ text: page.status.checking ? "Checking…" : "Check for updates", enabled: !page.status.checking && !page.running,
               action: () => page.call("updates.check") }],
            [{ heading: "Advanced" }],
            [{ text: "Release channel", detail: page.dev ? "Dev" : "Stable", enabled: !page.running,
               subtitle: page.dev ? qsTr("Published prereleases and stable releases") : qsTr("Published stable releases"),
               action: () => page.call("updates.setChannel", { channel: page.dev ? "main" : "dev" },
                                       r => page.shell.toast(page.dev ? "Following pre-releases (Dev): newer, less tested"
                                                                      : "Following full releases (Stable)", "info")) }])
    }
}
