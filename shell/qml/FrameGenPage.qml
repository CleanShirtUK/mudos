import QtQuick
import Mudos

// Frame generation (lsfg-vk with Lossless Scaling): extra frames generated
// between the ones a game renders. How it runs is set here; it is turned on
// for each game from its page (never for every game: a game already at the
// screen's refresh rate only loses real frames, and an emulator slows down).
SubPage {
    id: page
    title: qsTr("Frame generation")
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

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => load()
    function load() { Backend.call("framegen.status", {}, (r, err) => { if (page.answered(err)) page.status = r }) }
    function set(params) {
        Busy.run("framegen", qsTr("Changing…"), "framegen.set", params, r => page.status = r, { about: Object.keys(params)[0] })
    }
    Component.onCompleted: load()
    // Lossless Scaling finishing its download makes the page ready.
    Connections {
        target: Backend
        function onJobsChanged() { if (!page.job) page.load() }
    }

    readonly property var flows: [{ value: 1.0, text: qsTr("Best") }, { value: 0.8, text: qsTr("Balanced") },
                                  { value: 0.6, text: qsTr("Fast") }, { value: 0.4, text: qsTr("Fastest") }]
    function flowText(v) {
        const f = flows.find(x => Math.abs(x.value - v) < 0.01)
        return f ? f.text : qsTr("%1%").arg(Format.number(Math.round(v * 100)))
    }

    aside: ({
        title: qsTr("How it works"),
        about: qsTr("Makes slow games look smoother by drawing extra frames between the real ones. The game reacts to your buttons a little later. It uses Lossless Scaling, which you buy on Steam."),
        note: qsTr("These settings do nothing until you turn it on for a game: open the game's page, then More, Frame generation.") })

    Column {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        spacing: 32

        Rectangle {   // what is still needed, if anything
            visible: !!page.status.reason
            width: page.listWidth
            height: needText.implicitHeight + 40
            radius: Theme.radius
            color: Theme.fade(Theme.warn, 0.2)
            border.color: Theme.warn
            Text {
                id: needText
                anchors { fill: parent; margins: 20 }
                text: page.fetching ? qsTr("Downloading Lossless Scaling from Steam…")
                    : page.job ? (page.job.progress >= 0 ? qsTr("Installing Lossless Scaling: %1%").arg(Format.number(Math.round(page.job.progress * 100)))
                                                              : qsTr("Installing Lossless Scaling…"))
                    : !page.status.layer || page.status.losslessInstalled ? (page.status.reason || "")
                    : page.status.losslessOwned ? qsTr("You have Lossless Scaling in your Steam library. Install it once to use frame generation.")
                    : qsTr("Frame generation needs Lossless Scaling, which is not in your Steam library. Buy it on Steam and sign in to Steam here.")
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
            rowHeight: 88
            items: {
                const st = page.status, s = page.s
                if (!st.settings) return []
                const rows = []
                if (st.reason && st.layer && st.losslessOwned && !st.losslessInstalled && !page.job && !page.fetching)
                    rows.push({ text: qsTr("Install Lossless Scaling"), detail: qsTr("About 10 MB"), busy: Busy.text("lossless"),
                                action: () => Busy.run("lossless", qsTr("Starting the download…"), "framegen.installLossless", {}, () => page.fetching = true) })
                const ready = !st.reason
                rows.push({ text: qsTr("Frames shown"), busy: Busy.about("framegen") === "multiplier" ? Busy.text("framegen") : "", detail: qsTr("%1 times").arg(Format.number(s.multiplier)), enabled: ready,
                            action: () => options.choose({ label: qsTr("Frames shown"), current: s.multiplier,
                                choices: (st.multipliers || [2, 3, 4]).map(m => ({ value: m, text: qsTr("%1 times").arg(Format.number(m)),
                                    subtitle: qsTr("%1 a second look like %2").arg(Format.number(30)).arg(Format.number(30 * m)) })),
                                pick: (v) => page.set({ multiplier: v }) }) })
                rows.push({ text: qsTr("Quality"), busy: Busy.about("framegen") === "flowScale" ? Busy.text("framegen") : "", detail: page.flowText(s.flowScale), enabled: ready,
                            action: () => options.choose({ label: qsTr("Quality"), current: s.flowScale,
                                choices: page.flows, pick: (v) => page.set({ flowScale: v }) }) })
                rows.push({ text: qsTr("Use less graphics power"), busy: Busy.about("framegen") === "performance" ? Busy.text("framegen") : "", detail: s.performance ? qsTr("On") : qsTr("Off"), enabled: ready,
                            action: () => options.choose({ label: qsTr("Use less graphics power"), current: s.performance,
                                choices: [{ value: true, text: qsTr("On"), subtitle: qsTr("Best for this console") },
                                          { value: false, text: qsTr("Off"), subtitle: qsTr("Looks slightly better") }],
                                pick: (v) => page.set({ performance: v }) }) })
                return rows
            }
        }
    }

    OptionsSheet {
        id: options
        parent: page          // over the whole page, not just its body
        anchors.fill: parent
        returnFocus: menu
    }
}
