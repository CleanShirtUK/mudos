import QtQuick
import Mudos

SubPage {
    id: page
    title: "Downloads"
    // Only what applies: Cancel and Pause for a job still going, its order
    // (Menu), Clear for finished ones.
    hints: {
        const jobs = Backend.jobs, job = list.rows[list.currentIndex], h = []
        if (job && page.live(job)) h.push({ button: "a", text: "Cancel" })
        else if (job && page.retryable(job)) h.push({ button: "a", text: "Try again" })
        if (job && page.pausable(job))
            h.push({ button: "x", text: job.state === "paused" ? "Resume"
                                       : job.state === "running" && job.resumable === false ? "Pause (starts over)" : "Pause" })
        if (job && page.orderChoices(job).length) h.push({ button: "start", text: "Order" })
        if (jobs.some(j => !page.live(j))) h.push({ button: "y", text: "Clear finished" })
        h.push({ button: "b", text: "Back" })
        return h
    }

    function live(job) { return job.state === "queued" || job.state === "running" || job.state === "paused" }
    // Installs pause (what arrived is kept); removals and updates don't.
    function pausable(job) { return job.kind === "install" && live(job) }
    function orderChoices(job) {
        const c = []
        const running = Backend.jobs.find(j => j.state === "running" && j.id !== job.id
                                                 && j.gameId.split(":")[0] === job.gameId.split(":")[0])
        if (job.state !== "running" && job.kind === "install")
            c.push({ label: "Download now",
                     // Short: it shares the row with the label.
                     value: !running ? "" : running.resumable === false ? "After the current one"
                                                                        : "Pauses the current one",
                     action: () => page.order("jobs.prioritise", { jobId: job.id },
                                              running && running.resumable === false ? job.title + " is next"
                                                                                     : job.title + " is downloading now") })
        if (job.state === "queued" || job.state === "paused") {
            c.push({ label: "Move to front", action: () => page.order("jobs.move", { jobId: job.id, to: "front" }) })
            c.push({ label: "Move to back", action: () => page.order("jobs.move", { jobId: job.id, to: "back" }) })
        }
        return c
    }
    function order(method, params, said) {
        Backend.call(method, params, (r, err) => {
            if (err) page.shell.toast(err, "bad"); else if (said) page.shell.toast(said, "info")
        })
    }

    // A failed or cancelled install can be tried again from here, unless
    // another install of the game is already queued.
    function retryable(job) {
        return job.kind === "install" && (job.state === "failed" || job.state === "cancelled")
               && !Backend.jobs.some(j => j.gameId === job.gameId && page.live(j))
    }

    ListView {
        id: list
        anchors.fill: parent
        focus: true
        // What is downloading, then what waits in the order it will go
        // (paused ones in their place), then what finished, newest first.
        readonly property var rows: {
            const jobs = Backend.jobs
            return jobs.filter(j => j.state === "running")
                .concat(jobs.filter(j => j.state === "queued" || j.state === "paused"))
                .concat(jobs.filter(j => !page.live(j)).reverse())
        }
        // Progress arrives several times a second. The model is only the row
        // count and each row reads its job from `rows`, so an update refreshes
        // the rows in place instead of resetting the list (which scrolled it
        // and moved the selection: the page jumped). The selection follows its
        // job when the order changes (a queued download starting).
        property string selectedId: ""
        onCurrentIndexChanged: if (rows[currentIndex]) selectedId = rows[currentIndex].id
        onRowsChanged: {
            const keep = selectedId          // a reset moves the selection
            if (model !== rows.length) model = rows.length
            const i = rows.findIndex(j => j.id === keep)
            currentIndex = i >= 0 ? i : Math.max(0, Math.min(currentIndex, rows.length - 1))
        }
        Component.onCompleted: { model = rows.length; currentIndex = 0 }
        spacing: 12
        clip: true
        keyNavigationEnabled: true
        Keys.onPressed: (event) => {
            const job = rows[currentIndex]
            if (Buttons.is(event, Buttons.a) && job && page.live(job)) {
                Backend.call("jobs.cancel", { jobId: job.id }); event.accepted = true
            } else if (Buttons.is(event, Buttons.x) && job && page.pausable(job)) {
                Backend.call(job.state === "paused" ? "jobs.resume" : "jobs.pause", { jobId: job.id })
                event.accepted = true
            } else if (event.key === Buttons.start && job && page.orderChoices(job).length) {
                sheet.title = job.title
                sheet.rows = page.orderChoices(job)
                sheet.show()
                event.accepted = true
            } else if (Buttons.is(event, Buttons.a) && job && page.retryable(job)) {
                Backend.call("library.install", { gameId: job.gameId }, (r, err) => {
                    if (err) page.shell.toast(err, "bad"); else page.shell.toast("Trying " + job.title + " again", "info")
                })
                event.accepted = true
            } else if (event.key === Buttons.y) {
                Backend.call("jobs.clearFinished", {}); event.accepted = true
            }
        }
        delegate: Rectangle {
            required property int index
            readonly property var modelData: list.rows[index] || ({})
            readonly property bool current: ListView.isCurrentItem && list.activeFocus
            width: list.width
            height: 140
            radius: Theme.radius
            color: current ? Theme.surfaceHigh : Theme.surface
            border.width: current ? 3 : 0
            border.color: Theme.accent
            Column {
                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 32 }
                spacing: 12
                Row {
                    width: parent.width
                    Text {
                        width: parent.width - status.width
                        text: modelData.title || ""
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textBody
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                        elide: Text.ElideRight
                    }
                    Text {
                        id: status
                        text: modelData.state === "failed" ? "Failed: " + modelData.error
                            : modelData.state === "queued" ? "Waiting"
                            : modelData.state === "paused" ? "Paused" + (modelData.progress > 0 && modelData.resumable !== false ? "  " + Math.round(modelData.progress * 100) + "%" : "")
                            : modelData.state === "running" ? modelData.stage + (modelData.progress >= 0 ? "  " + Math.round(modelData.progress * 100) + "%" : "")
                                                              + (modelData.rate > 0 ? "  ·  " + Format.bytes(modelData.rate) + "/s" : "")
                            : modelData.state === "done" ? (modelData.kind === "uninstall" ? "Removed" : "Installed")
                            : "Cancelled"
                        color: modelData.state === "failed" ? Theme.bad : modelData.state === "done" ? Theme.good : Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        width: Math.min(implicitWidth, 900)
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                        elide: Text.ElideRight
                    }
                }
                Text {   // where it comes from, how big, and its place in line
                    width: parent.width
                    text: {
                        const j = modelData
                        const source = ({ steam: "Steam", epic: "Epic Games", gog: "GOG", romm: "RomM",
                                          flatpak: "Flathub", ports: "Port" })[(j.gameId || "").split(":")[0]] || ""
                        const size = j.state === "running" && j.downloaded > 0 && j.total > 0
                            ? Format.bytes(j.downloaded) + " of " + Format.bytes(j.total)
                            : j.total > 0 ? Format.bytes(j.total) : ""
                        const queued = Backend.jobs.filter(x => x.state === "queued")
                        const place = j.state === "queued" ? queued.findIndex(x => x.id === j.id) + 1 : 0
                        const kept = (j.state === "paused" || j.state === "queued") && j.downloaded > 0 && j.resumable !== false ? Format.bytes(j.downloaded) + " kept" : ""
                        return [source, size, kept, place === 1 ? "next" : place > 1 ? place + " in line" : ""]
                            .filter(x => x).join("  ·  ")
                    }
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                    elide: Text.ElideRight
                }
                ProgressStrip {
                    width: parent.width
                    height: 8
                    visible: modelData.state === "running"
                    value: modelData.progress
                }
            }
        }
    }
    Column {
        visible: Backend.jobs.length === 0
        anchors.centerIn: parent
        spacing: 12
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Nothing downloading"
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "Games you install show their progress here. Install from a game's page, or from Available."
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
    }

    OptionsSheet { id: sheet; parent: page; anchors.fill: parent; returnFocus: list }
}
