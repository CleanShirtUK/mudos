import QtQuick
import QtTest
import "../qml"

// Run by daemon/tests/test_shell_qml.py (qmltestrunner).
TestCase {
    name: "DownloadActions"
    property var sent: []
    property var asked: null
    readonly property var job: ({ id: "j1", kind: "install", state: "running", title: "Star Ferry" })
    QtObject {
        id: dialog
        function ask(title, body, confirmText, onConfirm, danger, cancelText) {
            asked = { title: title, body: body, yes: onConfirm, danger: danger, keep: cancelText }
        }
    }
    DownloadActions { id: actions; run: (key, text, method, params) => { sent = sent.concat([method + " " + params.jobId]) } }
    function init() { sent = []; asked = null }
    function test_cancel_asks_first() {
        actions.cancel(dialog, job)
        compare(sent, [])
        verify(asked.body.startsWith("Star Ferry"))
        compare(asked.danger, true)     // "Keep downloading" is the one selected
        compare(asked.keep, "Keep downloading")
        asked.yes()
        compare(sent, ["jobs.cancel j1"])
    }
    function test_cancel_asks_while_paused_or_waiting() {
        for (const state of ["paused", "queued"]) {
            init()
            actions.cancel(dialog, Object.assign({}, job, { state: state }))
            verify(asked)
            compare(sent, [])
        }
    }
    function test_a_mod_asks_too() {
        actions.cancel(dialog, Object.assign({}, job, { kind: "mod" }))
        compare(sent, [])
        verify(asked.body.indexOf("Pause") < 0)     // it can't be paused
        asked.yes()
        compare(sent, ["jobs.cancel j1"])
    }
    // Nothing downloaded is lost by stopping these.
    function test_other_jobs_cancel_at_once() {
        actions.cancel(dialog, Object.assign({}, job, { kind: "uninstall" }))
        compare(asked, null)
        compare(sent, ["jobs.cancel j1"])
    }
    function test_pause_and_resume() {
        actions.pause(job)
        actions.pause(Object.assign({}, job, { state: "paused" }))
        compare(sent, ["jobs.pause j1", "jobs.resume j1"])
        compare(asked, null)
    }
}
