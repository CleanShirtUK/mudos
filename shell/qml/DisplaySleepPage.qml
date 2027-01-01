import QtQuick
import Mudos

// System › Display & sleep: how long the console waits, without any input,
// before it dims the display, turns it off, and goes to sleep (Main.qml's
// idle handling; system.idleSettings).
SubPage {
    id: page
    title: qsTr("Display and sleep")
    // Hard-edged, in Settings: with the brightness, and a line a row. (Turning
    // off and restarting are the power menu's.)
    property string part: ""
    category: "display"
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
        key: "refresh", quiet: true, text: qsTr("Refresh rate"), enabled: Gamescope.available && Gamescope.refreshRates.length > 0,
        busy: Busy.about("display") === "refreshHz" ? Busy.text("display") : "", panel: page.refreshPanel })
    function sizeText(size) { return size.replace("x", " × ") }
    // (A handheld's own display has the one.)
    readonly property var sizeRow: ({
        key: "resolution", text: qsTr("Resolution"), busy: page.trying && !keep.visible ? qsTr("Changing…") : "", quiet: true,
        value: Gamescope.resolution ? page.sizeText(Gamescope.resolution) : undefined, enabled: Gamescope.resolution !== "",
        panel: Gamescope.resolutions.length < 2 ? { title: qsTr("Resolution"), facts: [{ label: qsTr("Resolution"), value: page.sizeText(Gamescope.resolution) }] }
            : { title: qsTr("Resolution"), current: Gamescope.resolution, pick: size => page.tryResolution(size),
                options: Gamescope.resolutions.map(s => ({ value: s, text: page.sizeText(s) })) } })
    // A display can take one it then can't show: what there was comes back by
    // itself unless the player says they can see this.
    property string trying: ""
    property string before: ""
    property int secondsLeft: 0
    function tryResolution(size) {
        page.before = Gamescope.resolution
        page.trying = size
        Gamescope.setResolution(size)
    }
    function undoResolution() { clock.stop(); page.trying = ""; if (page.before) Gamescope.setResolution(page.before) }
    Connections {
        target: Gamescope
        function onResolutionSet(size, ok) {
            if (!page.trying) { Gamescope.keepResolution(); return }        // (back where it was)
            if (!ok) {
                page.undoResolution()
                page.shell.notice(qsTr("The resolution did not change"), qsTr("This display didn't take %1. It stays as it was.").arg(page.sizeText(size)))
                return
            }
            page.secondsLeft = 15
            clock.restart()
            keep.ask(qsTr("Keep this resolution?"), "", qsTr("Keep"), () => { clock.stop(); page.trying = ""; Gamescope.keepResolution() }, false, qsTr("Go back"))
        }
    }
    Timer { id: clock; interval: 1000; repeat: true; onTriggered: if (--page.secondsLeft <= 0) keep.close() }
    Component.onDestruction: if (page.trying) page.undoResolution()
    ConfirmDialog {
        id: keep
        parent: page
        anchors.fill: parent
        returnFocus: menu
        Binding { target: keep; property: "body"; value: page.secondsLeft === 1 ? qsTr("It goes back to %1 in 1 second.").arg(page.sizeText(page.before)) : qsTr("It goes back to %1 in %2 seconds.").arg(page.sizeText(page.before)).arg(Format.number(page.secondsLeft)) }
        onVisibleChanged: if (!visible) Qt.callLater(() => { if (page.trying) page.undoResolution() })
    }

    function after(minutes) {
        if (!minutes) return qsTr("Never")
        return minutes >= 60 && minutes % 60 === 0
            ? (minutes === 60 ? qsTr("1 hour") : qsTr("%1 hours").arg(Format.number(minutes / 60)))
            : (minutes === 1 ? qsTr("1 minute") : qsTr("%1 minutes").arg(Format.number(minutes)))
    }
    function timeRow(key, text, about) {
        const s = page.settings
        return { key: key, text: text, quiet: true, busy: Busy.about("idle") === key ? Busy.text("idle") : "",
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
            page.sizeRow,
            page.refreshRow,
            page.timeRow("dimMinutes", qsTr("Dim the display"), qsTr("After this long without any input. Any button wakes it.")),
            page.timeRow("offMinutes", qsTr("Turn the display off"), qsTr("After this long without any input. Any button wakes it.")),
            page.settings.canSleep ? page.timeRow("sleepMinutes", qsTr("Sleep after"), qsTr("Suspends the console after this long without any input."))
                : { key: "sleepMinutes", text: qsTr("Sleep after"), enabled: false, value: qsTr("Not on this console") },
        ]) : [
            page.timeRow("dimMinutes", qsTr("Dim the display"), qsTr("After this long without any input. Any button wakes it.")),
            page.timeRow("offMinutes", qsTr("Turn the display off"), qsTr("After this long without any input. Any button wakes it.")),
            page.settings.canSleep ? page.timeRow("sleepMinutes", qsTr("Sleep"), qsTr("Suspends the console after this long without any input."))
                : { text: qsTr("Sleep"), enabled: false, panel: { title: qsTr("Sleep"), note: qsTr("Not on this console") } },
            page.sizeRow,
            page.refreshRow,
        ]
    }
}
