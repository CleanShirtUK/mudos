import QtQuick
import Mudos

// Frame generation (lsfg-vk with Lossless Scaling): extra frames generated
// between the ones a game renders. How it runs is set here; it is turned on
// for each game from its page (never for every game: a game already at the
// screen's refresh rate only loses real frames, and an emulator slows down).
SubPage {
    id: page
    title: qsTr("Frame generation")
    // Hard-edged, two categories of Settings: "performance", the overlay and the
    // power limit, and "framegen". Elsewhere a page of frame generation ("").
    property string part: ""
    readonly property bool all: part !== ""
    category: part || "framegen"
    property var overlay: ({ level: 0, levels: [] })
    ConsoleControls { id: controls; shell: page.shell; Component.onCompleted: if (page.all) refresh() }
    readonly property var flatRows: page.part === "framegen" ? menu.rows.map(r => Object.assign({ quiet: r.enabled !== false }, r, r.enabled === false ? { about: page.need } : {})) : [
        { key: "overlay", quiet: true, text: qsTr("Performance overlay"), busy: Busy.text("overlay-default"),
          panel: { about: qsTr("For all games, unless a game has its own choice."), current: page.overlay.level,
                   options: [0, 1, 2, 3, 4].map(l => ({ value: l, text: page.shell.perfLevelName(l) })),
                   pick: l => Busy.run("overlay-default", qsTr("Changing to %1…").arg(page.shell.perfLevelName(l)), "perfoverlay.set", { level: l, liveOnly: false }, r => {
                       if (!r) return
                       page.overlay = r
                       page.shell.perfOverlay = r
                   }) } },
    ].concat(controls.handheld.supported ? [controls.powerLimitRow] : [])
    readonly property string need: page.fetching ? qsTr("Downloading Lossless Scaling from Steam…")
        : page.job ? (page.job.progress >= 0 ? qsTr("Installing Lossless Scaling: %1%").arg(Format.number(Math.round(page.job.progress * 100)))
                                                  : qsTr("Installing Lossless Scaling…"))
        : !page.status.layer || page.status.losslessInstalled ? (page.status.reason || "")
        : page.status.losslessOwned ? qsTr("You have Lossless Scaling in your Steam library. Install it once to use frame generation.")
        : qsTr("Frame generation needs Lossless Scaling, which is not in your Steam library. Buy it on Steam and sign in to Steam here.")
    property var status: ({})
    readonly property var s: status.settings || {}
    readonly property var job: shell.jobFor(status.losslessId || "")
    // Valve's client fetching the "lsfg-vk" build out of sight: no job, so
    // the page checks until lsfg-vk.dll is there (a minute or so).
    property bool fetching: false
    Timer {
        interval: 3000
        repeat: true
        running: page.fetching
        onTriggered: page.load()
    }
    onStatusChanged: if (fetching && status.losslessInstalled) {
        fetching = false
        shell.toast(qsTr("Frame generation is ready"), "good")
    }
    hints: [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Back") }]

    loading: !loaded && page.part !== "performance"   // P8: dots until the daemon first answers
    onRetry: () => load()
    function load() { Backend.call("framegen.status", {}, (r, err) => { if (page.answered(err)) page.status = r }) }
    function set(params) {
        Busy.run("framegen", qsTr("Changing…"), "framegen.set", params, r => page.status = r, { about: Object.keys(params)[0] })
    }
    Component.onCompleted: { load(); if (all) Backend.call("perfoverlay.status", {}, (r, err) => { if (!err && r) page.overlay = r }) }
    // Lossless Scaling finishing its download makes the page ready.
    Connections {
        target: Backend
        function onJobsChanged() { if (!page.job) page.load() }
    }

    readonly property var flows: [{ value: 1.0, text: qsTr("Best") }, { value: 0.8, text: qsTr("Balanced") },
                                  { value: 0.6, text: qsTr("Fast") }, { value: 0.4, text: qsTr("Fastest") }]
    readonly property string everyGame: qsTr("Changes every game that uses it. To turn it on, open a game, then More..., Frame generation.")
    aside: menu.selected && menu.selected.panel ? menu.selected.panel : ({ title: qsTr("Frame generation"), note: everyGame })

    Column {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        spacing: 32

        Rectangle {   // what is still needed, if anything
            visible: !!page.status.reason && !page.all
            width: page.listWidth
            height: needText.implicitHeight + 40
            radius: Theme.radius
            color: Theme.fade(Theme.warn, 0.2)
            border.color: Theme.warn
            Text {
                id: needText
                anchors { fill: parent; margins: 20 }
                text: page.need
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                wrapMode: Text.WordWrap
            }
        }

        MenuList {
            id: menu
            focus: true
            width: page.listWidth
            height: page.all ? page.area.height : implicitHeight
            items: page.all ? page.flatRows : rows
            readonly property var rows: {
                const st = page.status, s = page.s
                if (!st.settings) return []
                const rows = []
                if (st.reason && st.layer && st.losslessOwned && !st.losslessInstalled && !page.job && !page.fetching)
                    rows.push({ text: qsTr("Install Lossless Scaling"), about: page.need, busy: Busy.text("lossless"),
                                action: () => Busy.run("lossless", qsTr("Starting the download…"), "framegen.installLossless", {}, () => page.fetching = true) })
                const ready = !st.reason
                const row = (key, text, about, choices, current) => rows.push({
                    key: key, text: text, enabled: ready, busy: Busy.about("framegen") === key ? Busy.text("framegen") : "",
                    panel: { title: text, about: about, options: choices, current: current, note: page.everyGame,
                             pick: v => page.set({ [key]: v }) } })
                row("multiplier", qsTr("Frame rate multiplier"),
                    qsTr("2 times makes 30 FPS look like 60. More looks smoother, but the game reacts to your buttons a little later."),
                    (st.multipliers || [2, 3, 4]).map(m => ({ value: m, text: qsTr("%1 times").arg(Format.number(m)) })), s.multiplier)
                const near = page.flows.find(f => Math.abs(f.value - s.flowScale) < 0.01)
                row("flowScale", qsTr("Flow quality"), qsTr("How carefully the extra frames are made. Lower uses less power."),
                    page.flows, near ? near.value : s.flowScale)
                const light = Ui.onOff(s.performance)
                row("performance", qsTr("Performance mode"), qsTr("Makes the extra frames with less graphics power."), light.options, light.current)
                rows[rows.length - 1].panel.toggle = true
                return rows
            }
        }
    }

}
