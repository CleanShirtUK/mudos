import QtQuick
import QtTest
import "../qml"

// Run by daemon/tests/test_shell_qml.py (qmltestrunner).
TestCase {
    name: "BatteryAlerts"
    Component { id: maker; BatteryAlerts {} }
    // Readings in, warnings out: "+" before a number is on the charger.
    function run(readings) {
        const a = maker.createObject(this), out = []
        for (const r of readings) {
            const plugged = String(r)[0] === "+"
            const level = a.take({ present: true, percent: Math.abs(Number(r)), charging: plugged, plugged: plugged,
                                   status: plugged ? "Charging" : "Discharging" })
            if (level) out.push(level)
        }
        a.destroy()
        return out.join(" ")
    }
    function test_once_per_level() { compare(run([25, 21, 20, 20, 19, 11, 10, 9, 6, 5, 4, 1]), "20 10 5") }
    function test_wobble() { compare(run([20, 21, 20, 22, 20, 19, 10, 11, 10, 12, 10]), "20 10") }
    function test_several_at_once() { compare(run([40, 9]), "10") }
    function test_starts_low() { compare(run([4, 3]), "5") }
    function test_never_charging() { compare(run(["+20", "+10", "+4"]), "") }
    function test_unplugged_low() { compare(run(["+4", 4]), "5") }
    function test_rearms_after_charging() { compare(run([20, 10, "+50", "+80", 30, 20, 10]), "20 10 20 10") }
    // A moment on the charger, or a charge that did not get past the level.
    function test_flapping_cable() { compare(run([10, "+10", 10, "+11", 11, 10]), "10") }
    // From 5 to 15: 10 and 5 can come again, 20 was never left.
    function test_partial_charge() { compare(run([20, 10, 5, "+15", 15, 10, 5]), "20 10 5 10 5") }
    function test_charged_asleep() { compare(run([10, 90, 20]), "10 20") }
    // Held at a level by the charger counts as plugged in: a little charge is enough to warn again.
    function test_held_rearms() {
        const a = maker.createObject(this)
        const at = (percent, plugged, status) => a.take({ present: true, percent: percent, charging: false, plugged: plugged, status: status })
        compare(at(10, false, "Discharging"), 10)
        compare(at(14, true, "Not charging"), 0)
        compare(at(10, false, "Discharging"), 10)
        a.destroy()
    }
    function test_weak_charger_still_warns() {
        const a = maker.createObject(this)
        compare(a.take({ present: true, percent: 9, charging: false, plugged: true, status: "Discharging" }), 10)
        a.destroy()
    }
    function test_not_charging_is_plugged_in() {
        const a = maker.createObject(this)
        compare(a.take({ present: true, percent: 8, charging: false, plugged: true, status: "Not charging" }), 0)
        compare(a.take({ present: true, percent: 8, charging: false, status: "Unknown" }), 0)
        compare(a.take({ present: false, percent: -1 }), 0)
        compare(a.take(null), 0)
        a.destroy()
    }
}
