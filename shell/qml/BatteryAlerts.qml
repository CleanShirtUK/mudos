import QtQuick

// When to warn about the console's own battery (a handheld): once at each
// level per discharge. Decides only; Main.qml says it. No Mudos import, so
// shell/tests can run it alone.
QtObject {
    readonly property var levels: [20, 10, 5]   // highest first
    // The lowest level warned about in this discharge (100: none yet).
    property int warned: 100
    // How far above a level the charge must be before it can be warned about
    // again: a little on the charger, far more off it (a reading that wobbles
    // rises a point or two; one that jumps was charged while asleep).
    readonly property int marginCharging: 3
    readonly property int marginJumped: 10

    // Takes a reading (handheld.status's battery). Returns the level to warn
    // about now, or 0.
    function take(battery) {
        if (!battery || !battery.present || !(battery.percent >= 0)) return 0
        const percent = battery.percent
        const status = String(battery.status || "").toLowerCase()
        // On the charger: charging, full, or held short of it. A charger too
        // weak to keep up is connected too, but the battery still runs down.
        const plugged = battery.plugged && status !== "discharging"
        rearm(percent, plugged ? marginCharging : marginJumped)
        if (plugged || status !== "discharging") return 0
        let level = 0
        for (const l of levels) if (percent <= l) level = l   // the lowest reached
        if (!level || level >= warned) return 0
        warned = level
        return level
    }
    function rearm(percent, margin) {
        while (warned < 100 && percent >= warned + margin) {
            const i = levels.indexOf(warned)
            warned = i > 0 ? levels[i - 1] : 100
        }
    }
}
