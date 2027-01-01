import QtQuick
import Mudos

// Guided tuning of a BC-250 (bc250.guideStart): what it can test on this board,
// how long it takes, and starting it. Its first part, the spare processor
// cores, turns them on at a start: the console restarts once, and the guide
// carries on from there by itself (Bc250TestScreen shows it all).
Item {
    id: guide
    visible: false
    property var shell
    property var hw: ({})
    property bool fromSetup: false
    property bool starting: false
    signal handedOver()                // the test screen has it from here
    readonly property var tools: hw.tools || {}
    readonly property var cores: hw.cores || {}
    readonly property bool canCpuCores: !!tools.coreUnlock && !!tools.cpuStress && cores.state !== "refused" && cores.mode !== "on"
    readonly property bool canGraphics: !!tools.cuUnlock && !!tools.gpuStress
    readonly property bool canSpeeds: (!!tools.cpuOc || !!tools.gpuGovernor) && (!!tools.gpuStress || !!tools.cpuStress)
    readonly property bool canTune: canCpuCores || canGraphics || canSpeeds
    readonly property bool needsRestart: canCpuCores && (cores.cpus || 12) < 16
    readonly property int minutes: Math.round(((canCpuCores ? 300 : 0) + (canGraphics ? 540 : 0) + (canSpeeds ? 270 : 0)) / 60) + 2
    readonly property string startText: needsRestart ? qsTr("Restart and begin") : qsTr("Start")

    function start() {
        if (starting) return
        starting = true
        Backend.call("bc250.guideStart", {}, (r, e) => {
            guide.starting = false
            if (e) { guide.shell.toast(e, "bad"); return }
            if (r && r.restart) {
                // The spare cores turn on as the console starts; the guide
                // carries on there. This page stays until the restart (the
                // timer does it). From first setup, setup is finished first
                // (the library is built after the guide, by the test screen).
                guide.starting = true       // no second press before the restart
                guide.shell.toast(qsTr("Restarting to turn on the 2 extra processor cores…"), "info")
                if (guide.fromSetup) Backend.call("system.finishOnboarding", {}, () => restartTimer.start())
                else restartTimer.start()
            } else guide.handedOver()
        })
    }
    Timer { id: restartTimer; interval: 2500; onTriggered: Boot.restart() }
}
