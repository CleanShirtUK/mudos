import QtQuick

// Pause, resume and cancel for a job. What throws away what has arrived asks
// first: cancelling a download, and pausing one that can't go on where it
// stopped (GOG's, some RomM servers': `resumable` false). No Mudos import, so
// shell/tests can run it alone: Main.qml gives it Busy.run.
QtObject {
    property var run: null
    function pause(dialog, job) {
        const paused = job.state === "paused"
        const go = () => run("job:" + job.id, paused ? qsTr("Resuming…") : qsTr("Pausing…"), paused ? "jobs.resume" : "jobs.pause", { jobId: job.id })
        if (job.state !== "running" || job.resumable !== false) { go(); return }
        dialog.ask(qsTr("Pause this download?"),
                   qsTr("%1 can't continue where it stopped. After a pause it downloads again from the start.").arg(job.title),
                   qsTr("Pause and lose it"), go, true, qsTr("Keep downloading"))
    }
    function cancel(dialog, job) {
        const stop = () => run("job:" + job.id, qsTr("Cancelling…"), "jobs.cancel", { jobId: job.id })
        if (job.kind === "move") {
            dialog.ask(qsTr("Cancel this move?"),
                       qsTr("%1 stays where it is and the partial copy is removed.").arg(job.title),
                       qsTr("Cancel move"), stop, true, qsTr("Keep moving"))
            return
        }
        if (job.kind !== "install" && job.kind !== "mod") { stop(); return }
        const again = job.kind === "install" && job.resumable !== false
        const running = job.state === "running"
        dialog.ask(qsTr("Cancel this download?"),
                   (again ? qsTr("%1 may have to download again from the start.")
                          : qsTr("%1 will have to download again from the start.")).arg(job.title)
                   // Only where it is true: a mod can't be paused, and GOG's start over.
                   + (again && running ? " " + qsTr("Pause keeps what has already arrived.") : ""),
                   qsTr("Cancel download"), stop, true, running ? qsTr("Keep downloading") : qsTr("Keep it"))
    }
}
