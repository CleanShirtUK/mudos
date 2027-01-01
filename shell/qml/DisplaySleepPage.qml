import QtQuick
import Mudos

// System › Display & sleep: how long the console waits, without any input,
// before it dims the display, turns it off, and goes to sleep (Main.qml's
// idle handling; system.idleSettings).
SubPage {
    id: page
    title: qsTr("Display and sleep")
    // Hard-edged, two categories of Settings: "display", and "power" with
    // sleeping, restarting and turning off. Elsewhere one page ("").
    property string part: ""
    category: part || "display"
    ConsoleControls { id: controls; shell: page.shell; Component.onCompleted: refresh() }
    hints: [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Back") }]

    property var settings: null
    property var display: page.shell && page.shell.display ? page.shell.display : ({ refreshHz: 0 })
    loading: !loaded
    onRetry: () => refresh()
    function refresh() {
        Backend.call("system.idleSettings", {}, (r, err) => {
            if (page.answered(err || (r ? "" : qsTr("no answer")))) page.settings = r
        })
        Backend.call("system.displaySettings", {}, (r, err) => {
            if (!err && r) page.display = r
        })
    }
    Component.onCompleted: refresh()

    readonly property var refreshPanel: ({
        title: qsTr("Refresh rate"),
        about: qsTr("How many times a second the picture updates. Higher looks smoother."),
        options: [{ value: 0, text: page.shell.refreshLabel(0) }].concat(
            (Gamescope.refreshRates || []).map(hz => ({ value: hz, text: qsTr("%1 Hz").arg(Format.number(hz)) }))),
        current: page.display ? page.display.refreshHz : 0,
        pick: value => page.shell.setRefreshRate(value, r => page.display = r)
    })

    readonly property var refreshRow: ({
        key: "refresh", text: qsTr("Refresh rate"), enabled: Gamescope.available && Gamescope.refreshRates.length > 0,
        busy: Busy.about("display") === "refreshHz" ? Busy.text("display") : "", panel: page.refreshPanel })
    PowerRows { id: power; shell: page.shell }

    function after(minutes) {
        if (!minutes) return qsTr("Never")
        return minutes >= 60 && minutes % 60 === 0
            ? (minutes === 60 ? qsTr("1 hour") : qsTr("%1 hours").arg(Format.number(minutes / 60)))
            : (minutes === 1 ? qsTr("1 minute") : qsTr("%1 minutes").arg(Format.number(minutes)))
    }
    function timeRow(key, text, about) {
        const s = page.settings
        return { key: key, text: text, busy: Busy.about("idle") === key ? Busy.text("idle") : "",
                 panel: { title: text, about: about, current: s[key],
                          options: (s.choices[key] || []).map(m => ({ value: m, text: page.after(m) })),
                          pick: value => Busy.run("idle", qsTr("Changing…"), "system.setIdleSettings", { [key]: value }, r => {
                              page.settings = r
                              page.shell.idle = r
                          }, { about: key }) } }
    }
    aside: menu.selected && menu.selected.panel || ({})

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        focus: true
        items: !page.settings ? [] : page.part === "display" ? [].concat(controls.dims ? [controls.brightnessRow] : [], [
            page.refreshRow,
            page.timeRow("dimMinutes", qsTr("Dim the display"), qsTr("After this long without any input. Any button wakes it.")),
            page.timeRow("offMinutes", qsTr("Turn the display off"), qsTr("After this long without any input. Any button wakes it.")),
        ]) : page.part === "power" ? [
            page.settings.canSleep ? page.timeRow("sleepMinutes", qsTr("Sleep after"), qsTr("Suspends the console after this long without any input."))
                : { key: "sleepMinutes", text: qsTr("Sleep after"), enabled: false, about: qsTr("Not on this console") },
        ].concat(power.rows) : [
            page.timeRow("dimMinutes", qsTr("Dim the display"), qsTr("After this long without any input. Any button wakes it.")),
            page.timeRow("offMinutes", qsTr("Turn the display off"), qsTr("After this long without any input. Any button wakes it.")),
            page.settings.canSleep ? page.timeRow("sleepMinutes", qsTr("Sleep"), qsTr("Suspends the console after this long without any input."))
                : { text: qsTr("Sleep"), enabled: false, panel: { title: qsTr("Sleep"), note: qsTr("Not on this console") } },
            page.refreshRow,
        ]
    }
}
