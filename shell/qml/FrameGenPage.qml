import QtQuick
import Mudos

// Frame generation (lsfg-vk with Lossless Scaling): extra frames generated
// between the ones a game renders. Console-wide defaults here; each game can
// be set on or off from its page, and changed live from the Guide menu.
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

    function load() { Backend.call("framegen.status", {}, (r, err) => { if (!err) page.status = r }) }
    function set(params) {
        Backend.call("framegen.set", params, (r, err) => {
            if (err) page.shell.toast(err, "bad")
            else page.status = r
        })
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

    Column {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        spacing: 32

        Text {
            width: 1200
            text: "Lossless Scaling generates frames between the ones a game draws, so motion looks smoother: "
                + "2× turns 30 fps into 60. It adds a little input delay, and works with games that render "
                + "through Vulkan (Windows games under Proton, most emulators and native ports)."
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            wrapMode: Text.WordWrap
            lineHeight: 1.15
        }

        Rectangle {   // what is still needed, if anything
            visible: !!page.status.reason
            width: 1200
            height: needText.implicitHeight + 40
            radius: Theme.radius
            color: Theme.fade(Theme.warn, 0.2)
            border.color: Theme.warn
            Text {
                id: needText
                anchors { fill: parent; margins: 20 }
                text: page.fetching ? "Downloading Lossless Scaling's frame generation build through Steam…"
                    : page.job ? "Installing Lossless Scaling: " + page.job.stage
                                 + (page.job.progress >= 0 ? "  " + Math.round(page.job.progress * 100) + "%" : "")
                    : !page.status.layer || page.status.losslessInstalled ? page.status.reason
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
            width: Theme.listWidth
            rowHeight: 88
            items: {
                const st = page.status, s = page.s
                if (!st.settings) return []
                const rows = []
                if (st.reason && st.layer && st.losslessOwned && !st.losslessInstalled && !page.job && !page.fetching)
                    rows.push({ text: "Install Lossless Scaling", detail: "From Steam, about 10 MB",
                                action: () => Backend.call("framegen.installLossless", {}, (r, err) => {
                                    if (err) page.shell.toast(err, "bad")
                                    else page.fetching = true
                                }) })
                const ready = !st.reason
                rows.push({ text: "For every game", detail: s.enabled ? "On" : "Off", enabled: ready,
                            action: () => options.choose({ label: "For every game", current: s.enabled,
                                choices: [{ value: false, text: "Off", detail: "Turn it on per game instead" },
                                          { value: true, text: "On", detail: "Games can still opt out" }],
                                pick: (v) => page.set({ enabled: v }) }) })
                rows.push({ text: "Multiplier", detail: s.multiplier + "×", enabled: ready,
                            action: () => options.choose({ label: "Multiplier", current: s.multiplier,
                                choices: (st.multipliers || [2, 3, 4]).map(m => ({ value: m, text: m + "×",
                                    detail: m === 2 ? "30 → 60 fps" : m === 3 ? "30 → 90 fps" : "30 → 120 fps" })),
                                pick: (v) => page.set({ multiplier: v }) }) })
                rows.push({ text: "Motion quality", detail: page.flowText(s.flowScale), enabled: ready,
                            action: () => options.choose({ label: "Motion quality", current: s.flowScale,
                                choices: page.flows, pick: (v) => page.set({ flowScale: v }) }) })
                rows.push({ text: "Performance mode", detail: s.performance ? "On" : "Off", enabled: ready,
                            action: () => options.choose({ label: "Performance mode", current: s.performance,
                                choices: [{ value: true, text: "On", detail: "Lighter model, recommended here" },
                                          { value: false, text: "Off", detail: "Slightly better quality" }],
                                pick: (v) => page.set({ performance: v }) }) })
                return rows
            }
        }

        Text {
            width: 1200
            text: "Per game: the game's page › More… › Frame generation. While playing, the Guide menu changes the multiplier live."
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            wrapMode: Text.WordWrap
        }
    }

    OptionsSheet {
        id: options
        parent: page          // over the whole page, not just its body
        anchors.fill: parent
        returnFocus: menu
    }
}
