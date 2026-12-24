import QtQuick

// Pause, resume and cancel for a job. Cancelling a download asks first: it
// can throw away hours of it. No Mudos import, so shell/tests can run it
// alone: Main.qml gives it Busy.run.
QtObject {
    property var run: null
    function pause(job) {
        const paused = job.state === "paused"
        run("job:" + job.id, paused ? qsTr("Resuming…") : qsTr("Pausing…"), paused ? "jobs.resume" : "jobs.pause", { jobId: job.id })
    }
    function cancel(dialog, job) {
        const stop = () => run("job:" + job.id, qsTr("Cancelling…"), "jobs.cancel", { jobId: job.id })
        if (job.kind !== "install" && job.kind !== "mod") { stop(); return }
        dialog.ask(qsTr("Cancel this download?"),
                   // Only a game can be paused.
                   (job.kind === "install" ? qsTr("%1 may have to download again from the start. Pause keeps what has already arrived.")
                                           : qsTr("%1 will have to download again from the start.")).arg(job.title),
                   qsTr("Cancel download"), stop, true, qsTr("Keep downloading"))
    }
}
