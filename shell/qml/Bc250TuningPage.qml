import QtQuick
import Mudos

// ASRock BC-250 native hardware tuning, automated CU unlock & OC stress tests,
// adaptive fan curve presets, and VRAM/GTT memory split control.
// Visible only on the `bc250` hardware profile.
SubPage {
    id: page
    title: "BC-250 Hardware"
    subtitle: "More graphics power, speeds, cooling and memory: tested safely, and one reset away"
    hints: [
        { button: "a", text: "Change" },
        { button: "b", text: "Back" },
    ]
    asideMinHeight: menu.contentHeight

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
        { label: "Stock (3500 MHz)", freq: 0, scale: 0 },
        { label: "3500 MHz, efficient", freq: 3500, scale: -16 },
        { label: "3500 MHz, performance", freq: 3500, scale: -22 },
    ]
    // The two spare processor cores (bc250.cores*): turned on before the
    // bootloader at every start, on trial until the processor test passes.
    function coresItem() {
        const c = hw.cores || {}
        const running = !!(hw.test && hw.test.running && hw.test.kind === "cores")
        const restart = () => resetConfirm.ask("Restart now?",
            "The spare cores turn on as the console starts. It restarts twice, quickly, before Mudos appears.",
            "Restart", () => Boot.restart(), false)
        if (tools.coreUnlock === false)
            return { text: "Spare processor cores", detail: "Needs an update", enabled: false,
                     subtitle: "Two more processor cores, tested before they are kept" }
        if (running)
            return { text: "Stop the processor test", detail: "8 cores · on trial",
                     subtitle: hw.test.stage || "Testing all 16 threads",
                     action: () => page.stopTest("cores") }
        if (c.state === "refused")
            return { text: "Spare processor cores", detail: "Not available",
                     subtitle: "This board's cores were turned off at the factory in a way that suggests a fault",
                     action: () => page.change("cores", qsTr("Resetting the cores…"), "bc250.coresStock") }
        if (c.state === "fellBack" || c.state === "failed")
            return { text: "Spare processor cores", detail: (c.cpus >= 16 ? 8 : 6) + " of 8 · didn't start",
                     subtitle: c.state === "failed" ? "They could not be turned on" : "The last start with them did not finish",
                     action: () => resetConfirm.ask("Try the spare cores again?",
                         "They turn on at the next start. If it does not finish, the console starts with 6 and shows recovery.",
                         "Try again", () => page.change("cores", qsTr("Getting them ready…"), "bc250.coresRetry", {}, restart), false) }
        if (c.mode === "trial" && c.cpus >= 16)
            return { text: "Test the spare processor cores", detail: "8 cores · on trial",
                     subtitle: "Five minutes on all 16 threads; kept only if every result is right",
                     action: () => page.change("cores", qsTr("Starting the test…"), "bc250.coresTest") }
        if (c.mode === "trial" || c.mode === "on" && c.cpus < 16)
            return { text: "Spare processor cores", detail: "Restart to turn on",
                     subtitle: "They turn on as the console starts", action: restart }
        if (c.mode === "on")
            return { text: "Spare processor cores", detail: "8 of 8 cores",
                     subtitle: "On at every start. Press A to turn them off",
                     action: () => resetConfirm.ask("Turn the spare cores off?",
                         "From the next full power-off the console uses 6 cores.",
                         "Turn off", () => page.change("cores", qsTr("Turning them off…"), "bc250.coresStock")) }
        return { text: "Turn on the spare processor cores", detail: (c.cpus || 12) / 2 + " of 8 cores",
                 subtitle: "Two more processor cores, tested before they are kept",
                 action: () => resetConfirm.ask("Turn on the spare processor cores?",
                     "The BC-250 has 8 processor cores with 2 turned off at the factory. They are turned on at every "
                     + "start, then tested before they are kept. If a start with them fails, turn the console off "
                     + "and on: it starts with 6 and offers a reset to stock.",
                     "Turn on", () => page.change("cores", qsTr("Getting them ready…"), "bc250.coresTrial", {}, restart), false) }
    }
    readonly property var gpuSteps: [1400, 1500, 1600, 1700]
    readonly property var fanOrder: ["quiet", "balanced", "performance"]

    function cycleFan() {
        const cur = (hw.fan && hw.fan.preset) || "balanced"
        const nxt = fanOrder[(fanOrder.indexOf(cur) + 1) % fanOrder.length]
        const name = nxt.charAt(0).toUpperCase() + nxt.slice(1)
        change("fan", qsTr("Changing to %1…").arg(name), "bc250.setFanPreset", { preset: nxt }, () => page.shell.toast("Fan: " + name, "good"))
    }
    function cpuText() {
        if (!hw.cpu || hw.cpu.stock) return "Stock (3500 MHz)"
        const step = cpuSteps.find(s => s.freq === hw.cpu.freqMhz && s.scale === hw.cpu.scale)
        return step ? step.label : hw.cpu.freqMhz + " MHz, undervolt " + hw.cpu.scale
    }
    function cycleCpu() {
        const idx = cpuSteps.findIndex(s => s.freq === 0 ? !!(hw.cpu && hw.cpu.stock)
                                                       : hw.cpu && !hw.cpu.stock && s.scale === hw.cpu.scale)
        const nxt = cpuSteps[(idx + 1) % cpuSteps.length]
        change("cpu", qsTr("Changing to %1…").arg(nxt.label), "bc250.setCpuOc", { freqMhz: nxt.freq, scale: nxt.scale, maxTemp: 80 },
               () => page.shell.toast("Processor: " + nxt.label + (nxt.freq === 0 ? ". Finishes at the next restart" : ""), "good"))
    }
    function cycleGpu() {
        const cur = (hw.gpu && hw.gpu.maxMhz) || 1600
        const idx = gpuSteps.indexOf(cur)
        const nxt = gpuSteps[(idx + 1) % gpuSteps.length]
        change("gpu", qsTr("Changing to %1 MHz…").arg(Format.number(nxt)), "bc250.setGpuCeiling",
               { maxMhz: nxt, minMhz: 500, throttleC: (hw.gpu && hw.gpu.throttleC) || 83 },
               () => page.shell.toast("Graphics top speed: " + nxt + " MHz", "good"))
    }
    function cycleMemory() {
        const opts = (hw.memory && hw.memory.optionsGb) || [4, 8, 12, 14]
        const cur = (hw.memory && hw.memory.gttGb) || 14
        const nxt = opts[(opts.indexOf(cur) + 1) % opts.length]
        change("memory", qsTr("Changing to %1 GB…").arg(Format.number(nxt)), "bc250.setMemorySplit", { gttGb: nxt },
               () => page.shell.toast("Graphics memory: " + nxt + " GB. Restart the console to use it", "info"))
    }

    readonly property var tools: hw.tools || {}
    readonly property var items: [
        { text: "Guided tuning",
          detail: hw.guideDone ? "Done" : "Recommended",
          subtitle: "Unlocks graphics cores and finds safe speeds, testing each step",
          action: () => page.shell.push(Qt.resolvedUrl("Bc250GuidePage.qml"), { shell: page.shell }) },
        { key: "unlock", text: hw.test && hw.test.running && hw.test.kind === "cu-unlock" ? "Stop the graphics unlock test" : "Unlock more graphics power",
          detail: tools.cuUnlock === false ? "Needs an update" : (hw.cu ? hw.cu.activeCus : 24) + " of 40 cores",
          enabled: tools.cuUnlock !== false || !!(hw.test && hw.test.running),
          subtitle: "Turns on spare graphics cores, testing each step",
          action: () => {
              if (hw.test && hw.test.running) page.stopTest("unlock")
              else page.change("unlock", qsTr("Starting the test…"), "bc250.cuUnlockTest", { durationSec: 15 })
          } },
        Object.assign(coresItem(), { key: "cores" }),
        { key: "overclock", text: hw.test && hw.test.running && hw.test.kind === "auto-oc" ? "Stop the speed test" : "Find a safe overclock",
          detail: tools.cpuOc === false && tools.gpuGovernor === false ? "Needs an update"
                  : (hw.cpu ? hw.cpu.freqMhz : 3500) + " / " + (hw.gpu ? hw.gpu.maxMhz : 1600) + " MHz",
          enabled: !(tools.cpuOc === false && tools.gpuGovernor === false) || !!(hw.test && hw.test.running),
          subtitle: "Faster speeds, kept only if stable and cool",
          action: () => {
              if (hw.test && hw.test.running) page.stopTest("overclock")
              else page.change("overclock", qsTr("Starting the test…"), "bc250.autoOcTest", { durationSec: 20 })
          } },
        { key: "fan", text: "Fan",
          detail: ((p) => p.charAt(0).toUpperCase() + p.slice(1))(hw.fan && hw.fan.preset ? hw.fan.preset : "balanced"),
          subtitle: "How hard it works as the console warms up",
          action: () => page.cycleFan() },
        { key: "cpu", text: "Processor speed",
          detail: tools.cpuOc === false ? "Needs an update" : cpuText(),
          enabled: tools.cpuOc !== false,
          subtitle: "Press A for the next safe speed",
          action: () => page.cycleCpu() },
        { key: "gpu", text: "Graphics top speed",
          detail: tools.gpuGovernor === false ? "Needs an update" : (hw.gpu ? hw.gpu.maxMhz : 1600) + " MHz",
          enabled: tools.gpuGovernor !== false,
          subtitle: "How fast graphics may run when a game needs it",
          action: () => page.cycleGpu() },
        { key: "memory", text: "Graphics memory",
          detail: (hw.memory ? hw.memory.gttGb : 14) + " GB" + (hw.memory && hw.memory.rebootRequired ? " · restart to use" : ""),
          subtitle: "Memory games may use for graphics, after a restart",
          action: () => page.cycleMemory() },
        { text: kyty.installed ? "Update the PS5 emulator" : "Install the PS5 emulator",
          detail: kyty.installed ? "Installed" : "Download",
          subtitle: "Kyty. " + (kyty.gamesCount || 0) + (kyty.gamesCount === 1 ? " PS5 game installed" : " PS5 games installed"),
          busy: Busy.text("kyty"),
          action: () => Busy.run("kyty", qsTr("Starting the download…"), "kyty.install", {},
                                 () => page.shell.toast("Downloading the PS5 emulator (see Downloads)…", "info")) },
        { text: "Get ready for PS5 games",
          detail: kyty.modprobeOk ? "Applied" : "Recommended",
          subtitle: "Driver settings it needs, used after a restart",
          busy: Busy.text("kyty-fixes"),
          action: () => Busy.run("kyty-fixes", qsTr("Applying…"), "kyty.applyFixes", {}, r => {
              if (r) page.kyty = r
              page.shell.toast("Ready for PS5 games after a restart", "good")
          }, { limit: 60000 }) },
        { key: "safe", text: "Reset to safe settings",
          danger: true,
          subtitle: "Stock graphics cores and speeds, and the Balanced fan",
          action: () => resetConfirm.ask(
              "Reset to safe settings?",
              "Graphics cores, processor and graphics speeds and the fan go back to their safe stock settings.",
              "Reset",
              () => page.change("safe", qsTr("Resetting…"), "bc250.safeDefaults", {}, () => page.shell.toast("Safe settings restored", "good")),
              true
          ) },
    ].map(i => i.key && Busy.about("bc250") === i.key ? Object.assign(i, { busy: Busy.text("bc250") }) : i)

    aside: ({
        title: "Right now",
        about: (hw.test && hw.test.running)
               ? (hw.test.stage + (hw.test.summary ? "\n" + hw.test.summary : ""))
               : (hw.test && hw.test.summary)
                 ? hw.test.summary
                 : "Temperatures, power and cooling, as they are this moment.",
        facts: [
            { label: qsTr("Processor"), value: hw.sensors && hw.sensors.cpuTempC != null ? Format.temperature(hw.sensors.cpuTempC) : "—",
              tone: hw.sensors && hw.sensors.cpuTempC >= 80 ? "warn" : "good" },
            { label: qsTr("Power board"), value: hw.sensors && hw.sensors.vrmTempC != null ? Format.temperature(hw.sensors.vrmTempC) : "—" },
            { label: "Power draw", value: (hw.sensors && hw.sensors.cpuPowerW != null ? hw.sensors.cpuPowerW + " W" : "—")
                                               + " / " + (hw.sensors && hw.sensors.gpuPowerW != null ? hw.sensors.gpuPowerW + " W" : "—") },
            { label: "Fan", value: (hw.sensors && hw.sensors.fanRpm != null ? hw.sensors.fanRpm + " RPM" : "—")
                                         + (hw.sensors && hw.sensors.fanPwmPct != null ? " (" + hw.sensors.fanPwmPct + "%)" : "") },
            { label: "Graphics cores", value: (hw.cu ? hw.cu.activeCus : 24) + " of 40",
              tone: hw.cu && hw.cu.activeCus >= 36 ? "good" : "" },
            { label: "Graphics memory", value: (hw.memory ? hw.memory.gttGb : 14) + " GB",
              tone: hw.memory && hw.memory.rebootRequired ? "warn" : "" },
            { label: "PS5 emulator", value: kyty.installed ? ("Ready · " + (kyty.gamesCount || 0) + (kyty.gamesCount === 1 ? " game" : " games")) : "Not installed",
              tone: kyty.installed ? "good" : "" },
            { label: "Emulator version", value: kyty.installed && kyty.version ? kyty.version : "—" },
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
        anchors.fill: parent
        returnFocus: menu
    }
}
