import QtQuick
import Mudos

// Frame generation (lsfg-vk with Lossless Scaling): extra frames generated
// between the ones a game renders. How it runs is set here; it is turned on
// for each game from its page (never for every game: a game already at the
// screen's refresh rate only loses real frames, and an emulator slows down).
SubPage {
    id: page
    title: "Frame generation"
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
        shell.toast("Frame generation is ready", "good")
    }
    hints: [{ button: "a", text: "Change" }, { button: "b", text: "Back" }]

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

    readonly property var flows: [{ value: 1.0, text: "Best (100%)" }, { value: 0.8, text: "Balanced (80%)" },
                                  { value: 0.6, text: "Fast (60%)" }, { value: 0.4, text: "Fastest (40%)" }]
    function flowText(v) {
        const f = flows.find(x => Math.abs(x.value - v) < 0.01)
        return f ? f.text : Math.round(v * 100) + "%"
    }

    asideMinHeight: 520
    aside: ({
        title: "How it works",
        about: "Lossless Scaling generates frames between the ones a game draws, so motion looks smoother: "
             + "2× turns 30 fps into 60. It adds a little input delay, and works with most games: "
             + "Windows games, most emulators and native versions.",
        note: "Per game: the game's page › More… › Frame generation. While playing, the Guide menu changes the multiplier live." })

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
                text: page.fetching ? "Downloading Lossless Scaling's frame generation build through Steam…"
                    : page.job ? "Installing Lossless Scaling: " + (page.job.stage || "")
                                 + (page.job.progress >= 0 ? "  " + Math.round(page.job.progress * 100) + "%" : "")
                    : !page.status.layer || page.status.losslessInstalled ? (page.status.reason || "")
                    : page.status.losslessOwned ? "Frame generation uses Lossless Scaling from your Steam library. Install it once (it is not shown as a game)."
                    : "Frame generation needs Lossless Scaling, which is not in your Steam library. Buy it on Steam, sign in to Steam here, and it appears."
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
                    rows.push({ text: "Install Lossless Scaling", detail: "From Steam, about 10 MB", busy: Busy.text("lossless"),
                                action: () => Busy.run("lossless", qsTr("Starting the download…"), "framegen.installLossless", {}, () => page.fetching = true) })
                const ready = !st.reason
                rows.push({ text: "Multiplier", busy: Busy.about("framegen") === "multiplier" ? Busy.text("framegen") : "", detail: s.multiplier + "×", enabled: ready,
                            action: () => options.choose({ label: "Multiplier", current: s.multiplier,
                                choices: (st.multipliers || [2, 3, 4]).map(m => ({ value: m, text: m + "×",
                                    detail: m === 2 ? "30 → 60 fps" : m === 3 ? "30 → 90 fps" : "30 → 120 fps" })),
                                pick: (v) => page.set({ multiplier: v }) }) })
                rows.push({ text: "Motion quality", busy: Busy.about("framegen") === "flowScale" ? Busy.text("framegen") : "", detail: page.flowText(s.flowScale), enabled: ready,
                            action: () => options.choose({ label: "Motion quality", current: s.flowScale,
                                choices: page.flows, pick: (v) => page.set({ flowScale: v }) }) })
                rows.push({ text: "Performance mode", busy: Busy.about("framegen") === "performance" ? Busy.text("framegen") : "", detail: s.performance ? "On" : "Off", enabled: ready,
                            action: () => options.choose({ label: "Performance mode", current: s.performance,
                                choices: [{ value: true, text: "On", detail: "Lighter model, recommended here" },
                                          { value: false, text: "Off", detail: "Slightly better quality" }],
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
