import QtQuick
import QtCore
import Mudos

// BC-250 Hardware › Guided tuning (also offered once in first-start setup,
// skipped with one press). Four steps: what happens; the graphics cores
// (unlocked step by step, each tested under load); the speeds (processor and
// graphics, each tested under load); the result. Every step keeps only what
// passed. If the console hangs during a test, it starts on the last good
// settings (bc250-trial-check) and the first step says so.
SubPage {
    id: page
    title: "Guided tuning"
    property var hw: ({ tools: {}, test: {}, cu: {}, cpu: {}, gpu: {}, sensors: {} })
    property int step: 0               // 0 intro, 1 cores, 2 speeds, 3 result
    property bool fromSetup: false
    property bool started: false       // this step's test was started from here
    readonly property var tools: page.hw.tools || {}
    readonly property var test: page.hw.test || {}
    readonly property bool canCores: !!page.tools.cuUnlock && !!page.tools.gpuStress
    readonly property bool canSpeeds: (!!page.tools.cpuOc || !!page.tools.gpuGovernor) && (!!page.tools.gpuStress || !!page.tools.cpuStress)
    readonly property bool testing: !!page.test.running
    readonly property bool stepDone: page.started && !page.testing && page.test.passed !== undefined && page.test.passed !== null
    // Seconds each step stresses the console for: long enough to show heat
    // and hangs, short enough to sit through.
    readonly property int coreSeconds: 60
    readonly property int speedSeconds: 90

    Settings { id: seen; category: "bc250"; property real guideStartedAt: 0 }
    readonly property bool rolledBack: !!page.hw.rollback && (page.hw.rollback.rolledBackAt || 0) > seen.guideStartedAt - 1
                                       && seen.guideStartedAt > 0

    hints: page.testing ? [{ button: "b", text: "Stop the test" }]
                        : [{ button: "a", text: "Select" }, { button: "b", text: page.step === 0 ? "Back" : "Skip" }]

    function refresh() { Backend.call("bc250.status", {}, (r, e) => { if (!e && r) page.hw = r }) }
    Component.onCompleted: refresh()
    Timer { interval: 2000; running: page.visible && page.testing; repeat: true; onTriggered: page.refresh() }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "bc250.changed" && params) page.hw = params
            else if (method === "bc250.testProgress" && params) page.hw = Object.assign({}, page.hw, { test: params })
        }
    }

    onBack: function() {
        if (page.testing) { Backend.call("bc250.cancelTest", {}, (r, e) => { if (!e && r) page.hw = r }); return true }
        if (page.step === 0) return false
        page.next()
        return true
    }

    function next() {
        page.started = false
        if (page.step >= 3) { page.finish(); return }
        page.step++
    }
    function finish() {
        Backend.call("bc250.guideDone", { done: true }, () => {})
        page.shell.pop(page)
    }
    function run(kind) {
        seen.guideStartedAt = Date.now() / 1000
        const method = kind === "cores" ? "bc250.cuUnlockTest" : "bc250.autoOcTest"
        Backend.call(method, { durationSec: kind === "cores" ? page.coreSeconds : page.speedSeconds }, (r, e) => {
            if (e) { page.shell.toast(e, "bad"); return }
            if (r) page.hw = r
            page.started = true     // now: the last test's result is not this one's
        })
    }

    readonly property var steps: [
        { title: "Make the most of your BC-250",
          about: "The BC-250 ships with some of its graphics cores switched off and its speeds held back. "
               + "This finds how much more yours can safely do, in two short tests of about "
               + Math.round((4 * page.coreSeconds + 3 * page.speedSeconds) / 60) + " minutes in all. "
               + "The fan gets loud while they run. Only settings that pass are kept, "
               + "and if the console hangs it restarts on the last good settings by itself.",
          facts: [
              { label: "Graphics cores", value: (page.hw.cu.activeCus || 24) + " of 40" },
              { label: "Processor", value: (page.hw.cpu.freqMhz || 3500) + " MHz" + (page.hw.cpu.stock ? " (stock)" : "") },
              { label: "Graphics top speed", value: (page.hw.gpu.maxMhz || 1500) + " MHz" },
          ],
          note: page.rolledBack ? "Last time the console hung during a test and went back to safe settings on its own."
                : !page.canCores && !page.canSpeeds ? "This console doesn't have the BC-250 tuning tools yet; an update will bring them."
                : "You can stop either test with B. BC-250 Hardware has this anytime." },
        { title: "Graphics cores",
          about: !page.canCores ? "Unlocking cores needs the BC-250 unlock tool, which this console doesn't have yet. "
                                  + "An update will bring it; this step is skipped for now."
               : page.testing ? (page.test.stage || "Testing…")
               : page.stepDone ? (page.test.summary || page.test.stage || "")
               : "First a stability check at stock (24 cores), so a later failure is the unlock's and not the "
                 + "board's. Then turns spare graphics cores on in steps (32, 36, then all 40), running each under "
                 + "full load for a minute while watching temperature and the graphics driver.",
          facts: [
              { label: "Cores", value: (page.hw.cu.activeCus || 24) + " of 40", tone: (page.hw.cu.activeCus || 24) > 24 ? "good" : "" },
              { label: "Processor temperature", value: page.hw.sensors.cpuTempC != null ? page.hw.sensors.cpuTempC + " °C" : "—",
                tone: page.hw.sensors.cpuTempC >= 80 ? "warn" : "" },
              { label: "Fan", value: page.hw.sensors.fanRpm != null ? page.hw.sensors.fanRpm + " RPM" : "—" },
          ] },
        { title: "Speeds",
          about: !page.canSpeeds ? "Overclocking needs the BC-250 speed tools, which this console doesn't have yet. "
                                   + "An update will bring them; this step is skipped for now."
               : page.testing ? (page.test.stage || "Testing…")
               : page.stepDone ? (page.test.summary || page.test.stage || "")
               : "Raises the processor and graphics speeds in three steps, running each under full load "
                 + "for a minute and a half. A step that runs too hot or trips the driver goes back to the one before.",
          facts: [
              { label: "Processor", value: (page.hw.cpu.freqMhz || 3500) + " MHz" + (page.hw.cpu.stock ? " (stock)" : "") },
              { label: "Graphics top speed", value: (page.hw.gpu.maxMhz || 1500) + " MHz" },
              { label: "Processor temperature", value: page.hw.sensors.cpuTempC != null ? page.hw.sensors.cpuTempC + " °C" : "—",
                tone: page.hw.sensors.cpuTempC >= 80 ? "warn" : "" },
          ] },
        { title: "All set",
          about: "These settings are kept, and used from every start. BC-250 Hardware changes any of them, "
               + "runs this again, or resets to safe settings.",
          facts: [
              { label: "Graphics cores", value: (page.hw.cu.activeCus || 24) + " of 40", tone: "good" },
              { label: "Processor", value: (page.hw.cpu.freqMhz || 3500) + " MHz" + (page.hw.cpu.stock ? " (stock)" : ""), tone: "good" },
              { label: "Graphics top speed", value: (page.hw.gpu.maxMhz || 1500) + " MHz", tone: "good" },
          ] },
    ]

    aside: ({ title: page.steps[page.step].title, about: page.steps[page.step].about,
              facts: page.steps[page.step].facts, note: page.steps[page.step].note || "" })
    asideMinHeight: 560

    Text {
        id: stepLabel
        text: "Step " + (page.step + 1) + " of 4"
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        font.weight: Font.DemiBold
    }

    MenuList {
        id: menu
        anchors { top: stepLabel.bottom; topMargin: 24 }
        width: page.listWidth
        rowHeight: 96
        focus: true
        items: page.testing
            ? [{ text: "Stop the test", detail: page.test.progress >= 0 ? Math.round(page.test.progress * 100) + "%" : "",
                 danger: true, action: () => Backend.call("bc250.cancelTest", {}, (r, e) => { if (!e && r) page.hw = r }) }]
            : page.step === 0
            ? (page.canCores || page.canSpeeds
                ? [{ text: "Start", action: () => page.next() },
                   { text: page.fromSetup ? "Skip for now" : "Not now", detail: "Optional", action: () => page.shell.pop(page) }]
                : [{ text: page.fromSetup ? "Continue" : "Back", action: () => page.shell.pop(page) }])
            : page.step === 1
            ? (page.canCores && !page.stepDone
                ? [{ text: "Test the graphics cores", action: () => page.run("cores") }, { text: "Skip", action: () => page.next() }]
                : [{ text: "Next", action: () => page.next() }])
            : page.step === 2
            ? (page.canSpeeds && !page.stepDone
                ? [{ text: "Test the speeds", action: () => page.run("speeds") }, { text: "Skip", action: () => page.next() }]
                : [{ text: "Next", action: () => page.next() }])
            : [{ text: "Done", action: () => page.finish() }]
    }
}
