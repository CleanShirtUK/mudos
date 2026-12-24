import QtQuick
import QtTest
import Mudos
import "../qml"

// Run by daemon/tests/test_shell_qml.py (qmltestrunner).
TestCase {
    name: "Nudge"
    property var slider: null
    property var said: []
    Component {
        id: maker
        Nudge {
            method: "system.setVolume"; param: "volume"; actual: 50
            onAnswered: (r) => actual = r.volume
            onFailed: (e) => said = said.concat([e])
        }
    }
    function init() { Backend.calls = []; said = []; slider = maker.createObject(this) }
    function cleanup() { slider.destroy() }
    function sent() { return Backend.calls.map(c => c.params.volume).join(" ") }
    function test_moves_at_once() {
        slider.set(55)
        compare(slider.value, 55)
        compare(slider.actual, 50)
    }
    // Fast presses each count, and the daemon hears the first and the last.
    function test_fast_presses() {
        for (let i = 0; i < 4; i++) slider.set(slider.value + 5)
        compare(slider.value, 70)
        compare(sent(), "55")
        Backend.calls[0].answer({ volume: 55 }, null)
        compare(slider.value, 70)
        compare(sent(), "55 70")
        Backend.calls[1].answer({ volume: 70 }, null)
        compare(slider.value, 70)
        compare(slider.wanted, null)
    }
    function test_goes_back_when_it_fails() {
        slider.set(55); slider.set(60)
        Backend.calls[0].answer(null, "no")
        compare(slider.value, 50)
        compare(said, ["no"])
        slider.set(55)
        compare(sent(), "55 55")
    }
    function test_no_answer() {
        slider.patience = 100
        slider.set(55)
        tryCompare(slider, "value", 50, 3000)
        compare(said.length, 1)
        Backend.calls[0].answer({ volume: 99 }, null)      // too late to count
        compare(slider.value, 50)
    }
    // The daemon may settle elsewhere (a limit of the hardware's).
    function test_takes_the_real_level() {
        slider.set(55)
        Backend.calls[0].answer({ volume: 54 }, null)
        compare(slider.value, 54)
    }
}
