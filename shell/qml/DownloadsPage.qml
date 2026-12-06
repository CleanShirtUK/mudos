import QtQuick
import Mudos

SubPage {
    id: page
    title: "Downloads"
    // Only what applies: Cancel for a job still going, Clear for finished ones.
    hints: {
        const jobs = Backend.jobs, job = list.model[list.currentIndex], h = []
        if (job && (job.state === "queued" || job.state === "running")) h.push({ button: "a", text: "Cancel" })
        if (jobs.some(j => j.state !== "queued" && j.state !== "running")) h.push({ button: "y", text: "Clear finished" })
        h.push({ button: "b", text: "Back" })
        return h
    }

    ListView {
        id: list
        anchors.fill: parent
        focus: true
        model: Backend.jobs.slice().reverse()
        spacing: 12
        clip: true
        keyNavigationEnabled: true
        Keys.onPressed: (event) => {
            const job = model[currentIndex]
            if (Buttons.is(event, Buttons.a) && job && (job.state === "queued" || job.state === "running")) {
                Backend.call("jobs.cancel", { jobId: job.id }); event.accepted = true
            } else if (event.key === Buttons.y) {
                Backend.call("jobs.clearFinished", {}); event.accepted = true
            }
        }
        delegate: Rectangle {
            required property var modelData
            readonly property bool current: ListView.isCurrentItem && list.activeFocus
            width: list.width
            height: 120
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
                        text: modelData.title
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
                ProgressStrip {
                    width: parent.width
                    height: 8
                    visible: modelData.state === "running"
                    value: modelData.progress
                }
            }
        }
    }
    Text {
        visible: Backend.jobs.length === 0
        anchors.centerIn: parent
        text: "Nothing downloading"
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textBody
    }
}
