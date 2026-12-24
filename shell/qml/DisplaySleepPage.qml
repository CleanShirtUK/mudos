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
    loading: !loaded
    onRetry: () => refresh()
    function refresh() {
        Backend.call("system.idleSettings", {}, (r, err) => {
            if (page.answered(err || (r ? "" : qsTr("no answer")))) page.settings = r
        })
    }
    Component.onCompleted: refresh()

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
        about: qsTr("With nothing pressed, touched or typed for a while, the console dims the display, then turns it off, then sleeps. Any button wakes it; the press that wakes the display does nothing else."),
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
