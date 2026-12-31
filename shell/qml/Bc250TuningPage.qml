import QtQuick
import Mudos

// ASRock BC-250 native hardware tuning, automated CU unlock & OC stress tests,
// adaptive fan curve presets, and VRAM/GTT memory split control.
// Visible only on the `bc250` hardware profile.
SubPage {
    id: page
    title: qsTr("BC-250 hardware")
    hints: [
        { button: "a", text: qsTr("Change") },
        { button: "b", text: qsTr("Back") },
    ]

    property var hw: ({
        sensors: {},
        cu: { mask: "", activeCus: 24, maxCus: 40 },
        cpu: { freqMhz: 3500, scale: 0, maxTemp: 80, stock: true },
        gpu: { minMhz: 500, maxMhz: 1600, throttleC: 83 },
        fan: { preset: "balanced", presets: [] },
        memory: { gttGb: 14, optionsGb: [4, 8, 12, 14], rebootRequired: false },
        test: { running: false, stage: "", progress: 0, passed: null, summary: "" },
    })

    property var kyty: ({ installed: false, version: "", modprobeOk: false, gttGb: 14, gamesCount: 0, gamesDir: "", warnings: [] })

    property bool kytyLoaded: false
    loading: !loaded || !kytyLoaded   // P8: dots until both first answers arrive
    onRetry: () => refresh()
    function refresh() {
        Backend.call("bc250.status", {}, (r, e) => { if (page.answered(e || (r ? "" : qsTr("no answer")))) page.hw = r })
        Backend.call("kyty.status", {}, (r, e) => {
            if (!e && r) { page.kyty = r; page.kytyLoaded = true }
            else if (!page.kytyLoaded) page.loadError = String(e || qsTr("no answer"))
        })
    }
    Component.onCompleted: refresh()

    Timer {
        interval: 2500
        running: page.visible && Backend.connected
        repeat: true
        onTriggered: page.refresh()
    }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "bc250.changed" && params) page.hw = params
            else if (method === "bc250.testProgress" && params) {
                const next = Object.assign({}, page.hw)
                next.test = params
                page.hw = next
            }
        }
    }

    // One change at a time; the row it came from (key) says what it is doing.
    function change(key, text, method, params, done) {
        Busy.run("bc250", text, method, params || {}, r => { if (r) page.hw = r; if (done) done(r) }, { about: key, limit: 120000 })
    }
    function stopTest(key) { change(key, qsTr("Stopping the test…"), "bc250.cancelTest") }
    readonly property var cpuSteps: [
        // 3500 MHz is the stock speed; the steps above it undervolt (cooler,
        // less power). Going back to stock finishes at the next restart.
        { label: qsTr("Standard (%1 MHz)").arg(Format.number(3500)), freq: 0, scale: 0 },
        { label: qsTr("%1 MHz, efficient").arg(Format.number(3500)), freq: 3500, scale: -16 },
        { label: qsTr("%1 MHz, performance").arg(Format.number(3500)), freq: 3500, scale: -22 },
    ]
    // The two spare processor cores (bc250.cores*): turned on before the
    // bootloader at every start, on trial until the processor test passes.
    function coresItem() {
        const c = hw.cores || {}
        const running = !!(hw.test && hw.test.running && hw.test.kind === "cores")
        const restart = () => resetConfirm.ask(qsTr("Restart now?"),
            qsTr("The spare cores turn on as the console starts. It restarts twice, quickly."),
            qsTr("Restart"), () => Boot.restart(), false)
        if (tools.coreUnlock === false)
            return { text: qsTr("Spare processor cores"), detail: qsTr("Needs an update"), enabled: false }
        if (running)
            return { text: qsTr("Stop the processor test"), detail: qsTr("Testing 8 cores"),
                     subtitle: hw.test.stage || "",
                     action: () => page.stopTest("cores") }
        if (c.state === "refused")
            return { text: qsTr("Spare processor cores"), detail: qsTr("Not available"),
                     subtitle: qsTr("Turned off at the factory, probably because of a fault"),
                     action: () => page.change("cores", qsTr("Resetting the cores…"), "bc250.coresStock") }
        if (c.state === "fellBack" || c.state === "failed")
            return { text: qsTr("Spare processor cores"), detail: qsTr("%1 of 8 in use").arg(Format.number(c.cpus >= 16 ? 8 : 6)),
                     subtitle: c.state === "failed" ? qsTr("They could not be turned on") : qsTr("The console did not start with them"),
                     action: () => resetConfirm.ask(qsTr("Try the spare cores again?"),
                         qsTr("They turn on at the next start. If that fails, the console starts without them and shows the repair menu."),
                         qsTr("Try again"), () => page.change("cores", qsTr("Getting them ready…"), "bc250.coresRetry", {}, restart), false) }
        if (c.mode === "trial" && c.cpus >= 16)
            return { text: qsTr("Test the spare processor cores"), detail: qsTr("8 of 8 cores"),
                     subtitle: qsTr("Takes 5 minutes. Kept only if they pass"),
                     action: () => page.change("cores", qsTr("Starting the test…"), "bc250.coresTest") }
        if (c.mode === "trial" || c.mode === "on" && c.cpus < 16)
            return { text: qsTr("Spare processor cores"), detail: qsTr("Restart to turn on"), action: restart }
        if (c.mode === "on")
            return { text: qsTr("Turn off the spare processor cores"), detail: qsTr("8 of 8 cores"),
                     action: () => resetConfirm.ask(qsTr("Turn the spare cores off?"),
                         qsTr("The console uses 6 cores after it has been turned off and on."),
                         qsTr("Turn off"), () => page.change("cores", qsTr("Turning them off…"), "bc250.coresStock")) }
        return { text: qsTr("Turn on the spare processor cores"), detail: qsTr("%1 of 8 cores").arg(Format.number((c.cpus || 12) / 2)),
                 subtitle: qsTr("Restarts the console"),
                 action: () => resetConfirm.ask(qsTr("Turn on the spare processor cores?"),
                     qsTr("The BC-250 has 8 processor cores, and 2 were turned off at the factory. After the restart, test them here. If the console does not start, turn it off and on: it then starts with 6."),
                     qsTr("Turn on"), () => page.change("cores", qsTr("Getting them ready…"), "bc250.coresTrial", {}, restart), false) }
    }
    readonly property var gpuSteps: [1400, 1500, 1600, 1700]
    readonly property var fanOrder: ["quiet", "balanced", "performance"]

    function fanName(p) { return p === "quiet" ? qsTr("Quiet") : p === "performance" ? qsTr("Performance") : qsTr("Balanced") }
    function cycleFan() {
        const cur = (hw.fan && hw.fan.preset) || "balanced"
        const nxt = fanOrder[(fanOrder.indexOf(cur) + 1) % fanOrder.length]
        const name = fanName(nxt)
        change("fan", qsTr("Changing to %1…").arg(name), "bc250.setFanPreset", { preset: nxt }, () => page.shell.toast(qsTr("Fan: %1").arg(name), "good"))
    }
    function cpuText() {
        if (!hw.cpu || hw.cpu.stock) return cpuSteps[0].label
        const step = cpuSteps.find(s => s.freq === hw.cpu.freqMhz && s.scale === hw.cpu.scale)
        return step ? step.label : qsTr("%1 MHz").arg(Format.number(hw.cpu.freqMhz))
    }
    function cycleCpu() {
        const idx = cpuSteps.findIndex(s => s.freq === 0 ? !!(hw.cpu && hw.cpu.stock)
                                                       : hw.cpu && !hw.cpu.stock && s.scale === hw.cpu.scale)
        const nxt = cpuSteps[(idx + 1) % cpuSteps.length]
        change("cpu", qsTr("Changing to %1…").arg(nxt.label), "bc250.setCpuOc", { freqMhz: nxt.freq, scale: nxt.scale, maxTemp: 80 },
               () => page.shell.toast(nxt.freq === 0 ? qsTr("Processor: %1 from the next restart").arg(nxt.label) : qsTr("Processor: %1").arg(nxt.label), "good"))
    }
    function cycleGpu() {
        const cur = (hw.gpu && hw.gpu.maxMhz) || 1600
        const idx = gpuSteps.indexOf(cur)
        const nxt = gpuSteps[(idx + 1) % gpuSteps.length]
        change("gpu", qsTr("Changing to %1 MHz…").arg(Format.number(nxt)), "bc250.setGpuCeiling",
               { maxMhz: nxt, minMhz: 500, throttleC: (hw.gpu && hw.gpu.throttleC) || 83 },
               () => page.shell.toast(qsTr("Graphics top speed: %1 MHz").arg(Format.number(nxt)), "good"))
    }
    function cycleMemory() {
        const opts = (hw.memory && hw.memory.optionsGb) || [4, 8, 12, 14]
        const cur = (hw.memory && hw.memory.gttGb) || 14
        const nxt = opts[(opts.indexOf(cur) + 1) % opts.length]
        change("memory", qsTr("Changing to %1 GB…").arg(Format.number(nxt)), "bc250.setMemorySplit", { gttGb: nxt },
               () => page.shell.toast(qsTr("Graphics memory: %1 GB. Restart the console to use it").arg(Format.number(nxt)), "info"))
    }

    readonly property var tools: hw.tools || {}
    readonly property var items: [
        { text: qsTr("Guided tuning"),
          detail: hw.guideDone ? qsTr("Done") : qsTr("Recommended"),
          subtitle: qsTr("Tests everything below for you"),
          action: () => page.shell.push(Qt.resolvedUrl("Bc250GuidePage.qml"), { shell: page.shell }) },
        { key: "unlock", text: hw.test && hw.test.running && hw.test.kind === "cu-unlock" ? qsTr("Stop the graphics test") : qsTr("Unlock spare graphics cores"),
          detail: tools.cuUnlock === false ? qsTr("Needs an update") : qsTr("%1 of 40 cores").arg(Format.number(hw.cu ? hw.cu.activeCus : 24)),
          enabled: tools.cuUnlock !== false || !!(hw.test && hw.test.running),
          subtitle: qsTr("Kept only if they pass a test"),
          action: () => {
              if (hw.test && hw.test.running) page.stopTest("unlock")
              else page.change("unlock", qsTr("Starting the test…"), "bc250.cuUnlockTest", { durationSec: 15 })
          } },
        { text: qsTr("Choose graphics cores"),
          enabled: tools.cuUnlock !== false && !(hw.test && hw.test.running),
          subtitle: qsTr("Turn each pair on or off yourself"),
          action: () => page.shell.push(Qt.resolvedUrl("Bc250CoresPage.qml"), { shell: page.shell }) },
        Object.assign(coresItem(), { key: "cores" }),
        { key: "overclock", text: hw.test && hw.test.running && hw.test.kind === "auto-oc" ? qsTr("Stop the speed test") : qsTr("Find faster speeds"),
          detail: tools.cpuOc === false && tools.gpuGovernor === false ? qsTr("Needs an update") : "",
          enabled: !(tools.cpuOc === false && tools.gpuGovernor === false) || !!(hw.test && hw.test.running),
          subtitle: qsTr("Kept only if they pass a test"),
          action: () => {
              if (hw.test && hw.test.running) page.stopTest("overclock")
              else page.change("overclock", qsTr("Starting the test…"), "bc250.autoOcTest", { durationSec: 20 })
          } },
        { key: "fan", text: qsTr("Fan"),
          detail: fanName(hw.fan && hw.fan.preset ? hw.fan.preset : "balanced"),
          action: () => page.cycleFan() },
        { key: "cpu", text: qsTr("Processor speed"),
          detail: tools.cpuOc === false ? qsTr("Needs an update") : cpuText(),
          enabled: tools.cpuOc !== false,
          action: () => page.cycleCpu() },
        { key: "gpu", text: qsTr("Graphics top speed"),
          detail: tools.gpuGovernor === false ? qsTr("Needs an update") : qsTr("%1 MHz").arg(Format.number(hw.gpu ? hw.gpu.maxMhz : 1600)),
          enabled: tools.gpuGovernor !== false,
          action: () => page.cycleGpu() },
        { key: "memory", text: qsTr("Graphics memory"),
          detail: qsTr("%1 GB").arg(Format.number(hw.memory ? hw.memory.gttGb : 14)),
          subtitle: hw.memory && hw.memory.rebootRequired ? qsTr("Restart the console to use it") : "",
          action: () => page.cycleMemory() },
        { text: kyty.installed ? qsTr("Update the PS5 emulator") : qsTr("Install the PS5 emulator"),
          busy: Busy.text("kyty"),
          action: () => Busy.run("kyty", qsTr("Starting the download…"), "kyty.install", {},
                                 () => page.shell.toast(qsTr("Downloading the PS5 emulator…"), "info")) },
        { text: qsTr("Get ready for PS5 games"),
          detail: kyty.modprobeOk ? qsTr("Done") : "",
          subtitle: kyty.modprobeOk ? "" : qsTr("The emulator needs it. Restart afterwards"),
          busy: Busy.text("kyty-fixes"),
          action: () => Busy.run("kyty-fixes", qsTr("Applying…"), "kyty.applyFixes", {}, r => {
              if (r) page.kyty = r
              page.shell.toast(qsTr("Ready for PS5 games after a restart"), "good")
          }, { limit: 60000 }) },
        { key: "safe", text: qsTr("Reset to safe settings"),
          danger: true,
          subtitle: qsTr("Cores, speeds and fan"),
          action: () => resetConfirm.ask(
              qsTr("Reset to safe settings?"),
              qsTr("The graphics cores, the graphics speed and the fan go back to normal now, the processor speed the next time the console starts. The spare processor cores and the graphics memory stay as they are."),
              qsTr("Reset"),
              () => page.change("safe", qsTr("Resetting…"), "bc250.safeDefaults", {}, () => page.shell.toast(qsTr("Safe settings restored"), "good")),
              true
          ) },
    ].map(i => i.key && Busy.about("bc250") === i.key ? Object.assign(i, { busy: Busy.text("bc250") }) : i)

    aside: ({
        title: qsTr("Right now"),
        about: (hw.test && hw.test.running)
               ? (hw.test.stage + (hw.test.summary ? "\n" + hw.test.summary : ""))
               : (hw.test && hw.test.summary)
                 ? hw.test.summary
                 : "",
        facts: [
            { label: qsTr("Processor"), value: hw.sensors && hw.sensors.cpuTempC != null ? Format.temperature(hw.sensors.cpuTempC) : "—",
              tone: hw.sensors && hw.sensors.cpuTempC >= 80 ? "warn" : "" },
            { label: qsTr("Power circuits"), value: hw.sensors && hw.sensors.vrmTempC != null ? Format.temperature(hw.sensors.vrmTempC) : "—" },
            { label: qsTr("Processor power"), value: hw.sensors && hw.sensors.cpuPowerW != null ? qsTr("%1 W").arg(Format.number(hw.sensors.cpuPowerW)) : "—" },
            { label: qsTr("Graphics power"), value: hw.sensors && hw.sensors.gpuPowerW != null ? qsTr("%1 W").arg(Format.number(hw.sensors.gpuPowerW)) : "—" },
            { label: qsTr("Fan"), value: hw.sensors && hw.sensors.fanRpm != null ? qsTr("%1 rpm").arg(Format.number(hw.sensors.fanRpm)) : "—" },
            { label: qsTr("PS5 emulator"), value: kyty.installed ? (kyty.version || qsTr("Installed")) : qsTr("Not installed") },
            { label: qsTr("PS5 games"), value: Format.number(kyty.gamesCount || 0) },
        ],
    })

    MenuList {
        id: menu
        focus: !resetConfirm.visible
        width: page.listWidth
        height: parent.height
        rowHeight: 92
        items: page.items
    }

    ConfirmDialog {
        id: resetConfirm
        parent: page
        anchors.fill: parent
        returnFocus: menu
    }
}
