import QtQuick
import QtTest
import Mudos
import MudosTested   // apart: Busy itself imports Mudos

// Run by daemon/tests/test_shell_qml.py (qmltestrunner).
TestCase {
    name: "Busy"
    property var said: []
    property int worked: 0
    Connections { target: Busy; function onMessage(text, kind) { said = said.concat([kind + ": " + text]) } }
    function init() { Backend.calls = []; Busy.active = {}; said = []; worked = 0 }
    function done() { worked++ }
    function test_busy_until_the_answer() {
        verify(Busy.run("wifi", "Turning Wi-Fi off…", "m", {}, done))
        compare(Busy.text("wifi"), "Turning Wi-Fi off…")
        compare(worked, 0)
        Backend.calls[0].answer({}, null)
        verify(!Busy.on("wifi"))
        compare(worked, 1)
        compare(said.length, 0)
    }
    function test_second_press_does_nothing() {
        Busy.run("wifi", "…", "m", {}, done)
        verify(!Busy.run("wifi", "…", "m", {}, done))
        compare(Backend.calls.length, 1)
        verify(Busy.run("bluetooth", "…", "m", {}, done))    // another action is free
    }
    function test_error_is_said() {
        Busy.run("wifi", "…", "m", {}, done)
        Backend.calls[0].answer(null, "Lost connection to the console service")
        verify(!Busy.on("wifi"))
        compare(worked, 0)
        compare(said, ["bad: Lost connection to the console service"])
    }
    function test_error_taken() {
        let got = ""
        Busy.run("wifi", "…", "m", {}, done, { failed: e => got = e })
        Backend.calls[0].answer(null, "no")
        compare(got, "no")
        compare(said.length, 0)
    }
    function test_timeout_frees_and_says_so() {
        Busy.run("wifi", "…", "m", {}, done, { limit: 100 })
        tryCompare(Busy, "active", {}, 3000)
        compare(said.length, 1)
        verify(said[0].startsWith("warn"))
    }
    // Install: what happened is asked first, and it stays busy meanwhile.
    function test_timeout_asks_first() {
        let finish = null
        Busy.run("install:1", "…", "m", {}, done, { limit: 100, recheck: f => finish = f })
        tryVerify(() => finish !== null, 3000)
        verify(Busy.on("install:1"))
        verify(!Busy.run("install:1", "…", "m", {}, done))
        finish(true)
        verify(!Busy.on("install:1"))
        compare(said.length, 0)
    }
    // Not even that is answered: still busy, said once.
    function test_timeout_no_answer_at_all() {
        let finish = null
        Busy.recheckPatience = 100
        Busy.run("install:1", "…", "m", {}, done, { limit: 100, recheck: f => finish = f })
        tryVerify(() => said.length === 1, 4000)
        wait(1200)
        compare(said.length, 1)
        verify(Busy.on("install:1"))
        finish(false)
        verify(!Busy.on("install:1"))
        Busy.recheckPatience = 10000
    }
    function test_timeout_nothing_happened() {
        Busy.run("install:1", "…", "m", {}, done, { limit: 100, recheck: f => f(false) })
        tryCompare(Busy, "active", {}, 3000)
        compare(said.length, 1)
    }
    // A late answer to the first press does not free, or speak for, the second.
    function test_late_answer() {
        Busy.run("wifi", "first", "m", {}, done, { limit: 100 })
        tryCompare(Busy, "active", {}, 3000)
        Busy.run("wifi", "second", "m", {}, done)
        Backend.calls[0].answer({}, null)
        compare(Busy.text("wifi"), "second")
        compare(worked, 0)
        Backend.calls[1].answer({}, null)
        compare(worked, 1)
    }
    function test_gather() {
        let out = null
        Busy.gather([["a", {}], ["b", {}]], r => out = r)
        Backend.calls[1].answer("two", null)
        compare(out, null)
        Backend.calls[0].answer(null, "no")
        compare(out, [null, "two"])
    }
}
