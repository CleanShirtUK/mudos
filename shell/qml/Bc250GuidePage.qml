import QtQuick
import Mudos

// BC-250 Hardware › Guided tuning (also offered once in first-start setup,
// skipped with one press). What it does, then Start: the daemon runs it all
// (bc250.guideStart) and the test screen (Bc250TestScreen) shows it, results
// included. Its first part, the spare processor cores, turns them on at a
// start: the console restarts once, and the guide carries on from there by
// itself. Every part keeps only what passed; if the console hangs during a
// test it starts on the last good settings (bc250-trial-check, and for the
// processor cores mudos-coreunlock.efi's recovery).
SubPage {
    id: page
    title: "Guided tuning"
    property var hw: ({ tools: {}, test: {}, cu: {}, cpu: {}, gpu: {}, sensors: {}, cores: {} })
    property bool fromSetup: false
    property bool starting: false
    readonly property var tools: page.hw.tools || {}
    readonly property var cores: page.hw.cores || {}
    readonly property bool canCpuCores: !!page.tools.coreUnlock && !!page.tools.cpuStress
                                        && page.cores.state !== "refused" && page.cores.mode !== "on"
    readonly property bool canGraphics: !!page.tools.cuUnlock && !!page.tools.gpuStress
    readonly property bool canSpeeds: (!!page.tools.cpuOc || !!page.tools.gpuGovernor) && (!!page.tools.gpuStress || !!page.tools.cpuStress)
    readonly property bool needsRestart: page.canCpuCores && (page.cores.cpus || 12) < 16
    readonly property int minutes: Math.round(((page.canCpuCores ? 300 : 0) + (page.canGraphics ? 240 : 0)
                                               + (page.canSpeeds ? 270 : 0)) / 60) + 2

    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    loading: !loaded   // P8: dots until the daemon first answers
    onRetry: () => refresh()
    function refresh() { Backend.call("bc250.status", {}, (r, e) => { if (page.answered(e || (r ? "" : qsTr("no answer")))) page.hw = r }) }
    Component.onCompleted: refresh()

    function start() {
        if (page.starting) return
        page.starting = true
        Backend.call("bc250.guideStart", {}, (r, e) => {
            page.starting = false
            if (e) { page.shell.toast(e, "bad"); return }
            if (r && r.restart) {
                // The spare cores turn on as the console starts; the guide
                // carries on there. This page stays until the restart (its
                // timer does it). From first setup, setup is finished first
                // (the library is built after the guide, by the test screen).
                page.starting = true       // no second press before the restart
                page.shell.toast("Restarting to turn on the spare processor cores…", "info")
                if (page.fromSetup) Backend.call("system.finishOnboarding", {}, () => restartTimer.start())
                else restartTimer.start()
            } else {
                page.shell.pop(page)       // the test screen has it from here
            }
        })
    }
    Timer { id: restartTimer; interval: 2500; onTriggered: Boot.restart() }

    readonly property var parts: [].concat(
        page.canCpuCores ? [{ label: "1 · Spare processor cores", value: (page.cores.cpus || 12) / 2 + " of 8, 5 min" }] : [],
        page.canGraphics ? [{ label: (page.canCpuCores ? "2" : "1") + " · Graphics cores", value: (page.hw.cu.activeCus || 24) + " of 40, 4 min" }] : [],
        page.canSpeeds ? [{ label: (page.canCpuCores ? "3" : page.canGraphics ? "2" : "1") + " · Speeds",
                           value: (page.hw.cpu.freqMhz || 3500) + " / " + (page.hw.gpu.maxMhz || 1500) + " MHz, 5 min" }] : [])

    aside: ({
        title: "Make the most of your BC-250",
        about: "The BC-250 ships with processor and graphics cores switched off and its speeds held back. "
             + "This finds how much more yours can safely do, testing each step under full load: about "
             + page.minutes + " minutes, with the fan loud while it runs. Only what passes is kept. "
             + (page.needsRestart ? "It starts by restarting the console once, to turn the spare processor cores on, "
                                    + "and carries on by itself when the console is back." : ""),
        facts: page.parts,
        note: !page.canCpuCores && !page.canGraphics && !page.canSpeeds
              ? "This console doesn't have the BC-250 tuning tools yet; an update will bring them."
              : "Press B during a test to stop it. BC-250 Hardware has this anytime."
    })
    asideMinHeight: 560

    MenuList {
        id: menu
        width: page.listWidth
        rowHeight: 96
        focus: true
        items: page.canCpuCores || page.canGraphics || page.canSpeeds
            ? [{ text: page.needsRestart ? "Start (restarts the console)" : "Start", busy: page.starting ? qsTr("Starting…") : "", action: () => page.start() },
               { text: page.fromSetup ? "Skip for now" : "Not now", detail: "Optional", action: () => page.shell.pop(page) }]
            : [{ text: page.fromSetup ? "Continue" : "Back", action: () => page.shell.pop(page) }]
    }
}
