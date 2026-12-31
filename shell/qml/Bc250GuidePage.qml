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
    title: qsTr("Guided tuning")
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
    readonly property int minutes: Math.round(((page.canCpuCores ? 300 : 0) + (page.canGraphics ? 540 : 0)
                                               + (page.canSpeeds ? 270 : 0)) / 60) + 2

    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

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
                page.shell.toast(qsTr("Restarting to turn on the spare processor cores…"), "info")
                if (page.fromSetup) Backend.call("system.finishOnboarding", {}, () => restartTimer.start())
                else restartTimer.start()
            } else {
                page.shell.pop(page)       // the test screen has it from here
            }
        })
    }
    Timer { id: restartTimer; interval: 2500; onTriggered: Boot.restart() }

    readonly property var parts: [].concat(
        page.canCpuCores ? [{ label: qsTr("Spare processor cores"), value: qsTr("5 min") }] : [],
        page.canGraphics ? [{ label: qsTr("Graphics cores"), value: qsTr("Up to 9 min") }] : [],
        page.canSpeeds ? [{ label: qsTr("Faster speeds"), value: qsTr("5 min") }] : [])

    aside: ({
        title: qsTr("Get more from your BC-250"),
        about: qsTr("The BC-250 comes with parts of its processor and graphics turned off. This tests how much more yours can do, and keeps only what passes. It takes about %1 minutes and the fan gets loud. You can't play meanwhile, but you can stop it with B.").arg(Format.number(page.minutes))
             + (page.needsRestart ? " " + qsTr("The console restarts once first, then carries on by itself.") : ""),
        facts: page.parts,
        note: !page.canCpuCores && !page.canGraphics && !page.canSpeeds
              ? qsTr("This console does not have the tuning tools yet. An update brings them.") : ""
    })

    MenuList {
        id: menu
        width: page.listWidth
        rowHeight: 96
        focus: true
        items: page.canCpuCores || page.canGraphics || page.canSpeeds
            ? [{ text: page.needsRestart ? qsTr("Restart and begin") : qsTr("Start"), busy: page.starting ? qsTr("Starting…") : "", action: () => page.start() },
               { text: page.fromSetup ? qsTr("Skip for now") : qsTr("Not now"), action: () => page.shell.pop(page) }]
            : [{ text: page.fromSetup ? qsTr("Continue") : qsTr("Back"), action: () => page.shell.pop(page) }]
    }
}
