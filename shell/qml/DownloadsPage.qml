import QtQuick
import Mudos

SubPage {
    id: page
    title: "Downloads"
    // Only what applies: Cancel for a job still going, Clear for finished ones.
    hints: {
        const jobs = Backend.jobs, job = list.rows[list.currentIndex], h = []
        if (job && (job.state === "queued" || job.state === "running")) h.push({ button: "a", text: "Cancel" })
        else if (job && page.retryable(job)) h.push({ button: "a", text: "Try again" })
        if (jobs.some(j => j.state !== "queued" && j.state !== "running")) h.push({ button: "y", text: "Clear finished" })
        h.push({ button: "b", text: "Back" })
        return h
    }

    // A failed or cancelled install can be tried again from here, unless
    // another install of the game is already queued.
    function retryable(job) {
        return job.kind === "install" && (job.state === "failed" || job.state === "cancelled")
               && !Backend.jobs.some(j => j.gameId === job.gameId && (j.state === "queued" || j.state === "running"))
    }

    ListView {
        id: list
        anchors.fill: parent
        focus: true
        // What is downloading, then what waits in the order it will go, then
        // what finished, newest first.
        readonly property var rows: {
            const jobs = Backend.jobs
            return jobs.filter(j => j.state === "running")
                .concat(jobs.filter(j => j.state === "queued"))
                .concat(jobs.filter(j => j.state !== "running" && j.state !== "queued").reverse())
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
            if (Buttons.is(event, Buttons.a) && job && (job.state === "queued" || job.state === "running")) {
                Backend.call("jobs.cancel", { jobId: job.id }); event.accepted = true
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
                        elide: Text.ElideRight
                    }
                    Text {
                        id: status
                        text: modelData.state === "failed" ? "Failed: " + modelData.error
                            : modelData.state === "queued" ? "Waiting"
                            : modelData.state === "running" ? modelData.stage + (modelData.progress >= 0 ? "  " + Math.round(modelData.progress * 100) + "%" : "")
                                                              + (modelData.rate > 0 ? "  ·  " + Format.bytes(modelData.rate) + "/s" : "")
                            : modelData.state === "done" ? (modelData.kind === "uninstall" ? "Removed" : "Installed")
                            : "Cancelled"
                        color: modelData.state === "failed" ? Theme.bad : modelData.state === "done" ? Theme.good : Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        width: Math.min(implicitWidth, 900)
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
                        return [source, size, place === 1 ? "next" : place > 1 ? place + " in line" : ""]
                            .filter(x => x).join("  ·  ")
                    }
                    color: Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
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
}
