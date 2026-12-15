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

    function refresh() {
        Backend.call("bc250.status", {}, (r, e) => { if (!e && r) page.hw = r })
        Backend.call("kyty.status", {}, (r, e) => { if (!e && r) page.kyty = r })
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

    readonly property var cpuSteps: [
        // 3500 MHz is the stock speed; the steps above it undervolt (cooler,
        // less power). Going back to stock finishes at the next restart.
        { label: "Stock (3500 MHz)", freq: 0, scale: 0 },
        { label: "3500 MHz, efficient", freq: 3500, scale: -16 },
        { label: "3500 MHz, performance", freq: 3500, scale: -22 },
    ]
    readonly property var gpuSteps: [1400, 1500, 1600, 1700]
    readonly property var fanOrder: ["quiet", "balanced", "performance"]

    function cycleFan() {
        const cur = (hw.fan && hw.fan.preset) || "balanced"
        const nxt = fanOrder[(fanOrder.indexOf(cur) + 1) % fanOrder.length]
        Backend.call("bc250.setFanPreset", { preset: nxt }, (r, e) => {
            if (e) page.shell.toast(e, "bad")
            else { if (r) page.hw = r; page.shell.toast("Fan: " + nxt.charAt(0).toUpperCase() + nxt.slice(1), "good") }
        })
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
        Backend.call("bc250.setCpuOc", { freqMhz: nxt.freq, scale: nxt.scale, maxTemp: 80 }, (r, e) => {
            if (e) page.shell.toast(e, "bad")
            else {
                if (r) page.hw = r
                page.shell.toast("Processor: " + nxt.label + (nxt.freq === 0 ? ". Finishes at the next restart" : ""), "good")
            }
        })
    }
    function cycleGpu() {
        const cur = (hw.gpu && hw.gpu.maxMhz) || 1600
        const idx = gpuSteps.indexOf(cur)
        const nxt = gpuSteps[(idx + 1) % gpuSteps.length]
        Backend.call("bc250.setGpuCeiling", { maxMhz: nxt, minMhz: 500, throttleC: (hw.gpu && hw.gpu.throttleC) || 83 }, (r, e) => {
            if (e) page.shell.toast(e, "bad")
            else { if (r) page.hw = r; page.shell.toast("Graphics top speed: " + nxt + " MHz", "good") }
        })
    }
    function cycleMemory() {
        const opts = (hw.memory && hw.memory.optionsGb) || [4, 8, 12, 14]
        const cur = (hw.memory && hw.memory.gttGb) || 14
        const nxt = opts[(opts.indexOf(cur) + 1) % opts.length]
        Backend.call("bc250.setMemorySplit", { gttGb: nxt }, (r, e) => {
            if (e) page.shell.toast(e, "bad")
            else { if (r) page.hw = r; page.shell.toast("Graphics memory: " + nxt + " GB. Restart the console to use it", "info") }
        })
    }

    readonly property var tools: hw.tools || {}
    readonly property var items: [
        { text: "Guided tuning",
          detail: hw.guideDone ? "Done" : "Recommended",
          subtitle: "Unlocks graphics cores and finds safe speeds, testing each step",
          action: () => page.shell.push(Qt.resolvedUrl("Bc250GuidePage.qml"), { shell: page.shell }) },
        { text: hw.test && hw.test.running && hw.test.kind === "cu-unlock" ? "Stop the graphics unlock test" : "Unlock more graphics power",
          detail: tools.cuUnlock === false ? "Needs an update" : (hw.cu ? hw.cu.activeCus : 24) + " of 40 cores",
          enabled: tools.cuUnlock !== false || !!(hw.test && hw.test.running),
          subtitle: "Turns on spare graphics cores, testing each step",
          action: () => {
              if (hw.test && hw.test.running) Backend.call("bc250.cancelTest", {})
              else Backend.call("bc250.cuUnlockTest", { durationSec: 15 }, (r, e) => {
                  if (e) page.shell.toast(e, "bad"); else if (r) page.hw = r
              })
          } },
        { text: hw.test && hw.test.running && hw.test.kind === "auto-oc" ? "Stop the speed test" : "Find a safe overclock",
          detail: tools.cpuOc === false && tools.gpuGovernor === false ? "Needs an update"
                  : (hw.cpu ? hw.cpu.freqMhz : 3500) + " / " + (hw.gpu ? hw.gpu.maxMhz : 1600) + " MHz",
          enabled: !(tools.cpuOc === false && tools.gpuGovernor === false) || !!(hw.test && hw.test.running),
          subtitle: "Faster speeds, kept only if stable and cool",
          action: () => {
              if (hw.test && hw.test.running) Backend.call("bc250.cancelTest", {})
              else Backend.call("bc250.autoOcTest", { durationSec: 20 }, (r, e) => {
                  if (e) page.shell.toast(e, "bad"); else if (r) page.hw = r
              })
          } },
        { text: "Fan",
          detail: ((p) => p.charAt(0).toUpperCase() + p.slice(1))(hw.fan && hw.fan.preset ? hw.fan.preset : "balanced"),
          subtitle: "How hard it works as the console warms up",
          action: () => page.cycleFan() },
        { text: "Processor speed",
          detail: tools.cpuOc === false ? "Needs an update" : cpuText(),
          enabled: tools.cpuOc !== false,
          subtitle: "Press A for the next safe speed",
          action: () => page.cycleCpu() },
        { text: "Graphics top speed",
          detail: tools.gpuGovernor === false ? "Needs an update" : (hw.gpu ? hw.gpu.maxMhz : 1600) + " MHz",
          enabled: tools.gpuGovernor !== false,
          subtitle: "How fast graphics may run when a game needs it",
          action: () => page.cycleGpu() },
        { text: "Graphics memory",
          detail: (hw.memory ? hw.memory.gttGb : 14) + " GB" + (hw.memory && hw.memory.rebootRequired ? " · restart to use" : ""),
          subtitle: "Memory games may use for graphics, after a restart",
          action: () => page.cycleMemory() },
        { text: kyty.installed ? "Update the PS5 emulator" : "Install the PS5 emulator",
          detail: kyty.installed ? "Installed" : "Download",
          subtitle: "Kyty. " + (kyty.gamesCount || 0) + (kyty.gamesCount === 1 ? " PS5 game installed" : " PS5 games installed"),
          action: () => Backend.call("kyty.install", {}, (r, e) => {
              page.shell.toast(e ? e : "Downloading the PS5 emulator (see Downloads)…", e ? "bad" : "info")
          }) },
        { text: "Get ready for PS5 games",
          detail: kyty.modprobeOk ? "Applied" : "Recommended",
          subtitle: "Driver settings it needs, used after a restart",
          action: () => Backend.call("kyty.applyFixes", {}, (r, e) => {
              if (e) page.shell.toast(e, "bad")
              else { if (r) page.kyty = r; page.shell.toast("Ready for PS5 games after a restart", "good") }
          }) },
        { text: "Reset to safe settings",
          danger: true,
          subtitle: "Stock graphics cores and speeds, and the Balanced fan",
          action: () => resetConfirm.ask(
              "Reset to safe settings?",
              "Graphics cores, processor and graphics speeds and the fan go back to their safe stock settings.",
              "Reset",
              () => Backend.call("bc250.safeDefaults", {}, (r, e) => {
                  if (e) page.shell.toast(e, "bad")
                  else { if (r) page.hw = r; page.shell.toast("Safe settings restored", "good") }
              }),
              true
          ) },
    ]

    aside: ({
        title: "Right now",
        about: (hw.test && hw.test.running)
               ? (hw.test.stage + (hw.test.summary ? "\n" + hw.test.summary : ""))
               : (hw.test && hw.test.summary)
                 ? hw.test.summary
                 : "Temperatures, power and cooling, as they are this moment.",
        facts: [
            { label: "Processor", value: hw.sensors && hw.sensors.cpuTempC != null ? hw.sensors.cpuTempC + " °C" : "—",
              tone: hw.sensors && hw.sensors.cpuTempC >= 80 ? "warn" : "good" },
            { label: "Power board", value: hw.sensors && hw.sensors.vrmTempC != null ? hw.sensors.vrmTempC + " °C" : "—" },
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
