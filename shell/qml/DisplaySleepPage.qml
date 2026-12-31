import QtQuick
import Mudos

// System › Display & sleep: how long the console waits, without any input,
// before it dims the display, turns it off, and goes to sleep (Main.qml's
// idle handling; system.idleSettings).
SubPage {
    id: page
    title: qsTr("Display & sleep")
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

    function refreshLabel(hz) {
        if (hz > 0) return qsTr("%1 Hz").arg(Format.number(hz))
        return Gamescope.refreshRate > 0
            ? qsTr("Auto (%1 Hz)").arg(Format.number(Gamescope.refreshRate))
            : qsTr("Auto")
    }
    function chooseRefresh() {
        const label = qsTr("Refresh rate")
        const choices = [{ value: 0, text: page.refreshLabel(0) }].concat(
            (Gamescope.refreshRates || []).map(hz => ({ value: hz, text: qsTr("%1 Hz").arg(Format.number(hz)) }))
        )
        picker.title = label
        picker.choose({
            label: label,
            current: page.display ? page.display.refreshHz : 0,
            choices: choices,
            pick: value => {
                Busy.run("display", qsTr("Changing…"), "system.setDisplaySettings", { refreshHz: value }, r => {
                    page.display = r
                    if (page.shell) {
                        page.shell.display = r
                        page.shell.applyDisplay(r)
                    }
                }, { about: "refreshHz" })
            }
        })
    }

    function after(minutes) {
        if (!minutes) return qsTr("Never")
        return minutes >= 60 && minutes % 60 === 0
            ? (minutes === 60 ? qsTr("After 1 hour") : qsTr("After %1 hours").arg(Format.number(minutes / 60)))
            : (minutes === 1 ? qsTr("After 1 minute") : qsTr("After %1 minutes").arg(Format.number(minutes)))
    }
    function choose(key, label) {
        const s = page.settings
        picker.title = label
        picker.choose({
            label: label,
            current: s[key],
            choices: (s.choices[key] || []).map(m => ({ value: m, text: page.after(m) })),
            pick: value => {
                const params = {}
                params[key] = value
                Busy.run("idle", qsTr("Changing…"), "system.setIdleSettings", params, r => {
                    page.settings = r
                    page.shell.idle = r
                }, { about: key })
            }
        })
    }

    aside: ({
        title: qsTr("Display & sleep"),
        about: qsTr("Set the display refresh rate, and how long the console waits without input before it dims the display, turns it off, then sleeps. Any button wakes it; the press that wakes the display does nothing else."),
        note: page.settings && !page.settings.canSleep
              ? qsTr("This console cannot sleep: the display still dims and turns off.")
              : qsTr("It never sleeps during a game or while a game downloads: the display still dims and turns off."),
    })

    MenuList {
        id: menu
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        focus: true
        items: !page.settings ? [] : [
            { text: qsTr("Refresh rate"),
              enabled: Gamescope.available && Gamescope.refreshRates.length > 0,
              detail: !Gamescope.available ? qsTr("Not available") : page.refreshLabel(page.display ? page.display.refreshHz : 0),
              busy: Busy.about("display") === "refreshHz" ? Busy.text("display") : "",
              action: () => page.chooseRefresh() },
            { text: qsTr("Dim the display"), detail: page.after(page.settings.dimMinutes),
              busy: Busy.about("idle") === "dimMinutes" ? Busy.text("idle") : "",
              action: () => page.choose("dimMinutes", qsTr("Dim the display")) },
            { text: qsTr("Turn the display off"), detail: page.after(page.settings.offMinutes),
              busy: Busy.about("idle") === "offMinutes" ? Busy.text("idle") : "",
              action: () => page.choose("offMinutes", qsTr("Turn the display off")) },
            { text: qsTr("Sleep"), enabled: page.settings.canSleep,
              detail: page.settings.canSleep ? page.after(page.settings.sleepMinutes) : qsTr("Not on this console"),
              busy: Busy.about("idle") === "sleepMinutes" ? Busy.text("idle") : "",
              action: () => page.choose("sleepMinutes", qsTr("Sleep")) },
        ]
    }

    OptionsSheet { id: picker; parent: page; anchors.fill: parent; returnFocus: menu }
}
