import QtQuick
import Mudos

// ASRock BC-250 native hardware tuning, automated CU unlock & OC stress tests,
// adaptive fan curve presets, and VRAM/GTT memory split control.
// Visible only on the `bc250` hardware profile.
SubPage {
    id: page
    title: "BC-250 Hardware"
    subtitle: "CU unlock, SMU overclocking, adaptive cooling and unified VRAM allocation"
    hints: [
        { button: "a", text: "Select / Cycle" },
        { button: "b", text: "Back" },
    ]
    asideMinHeight: menu.contentHeight

    property var hw: ({
        sensors: {},
        cu: { mask: "", activeCus: 24, maxCus: 40 },
        cpu: { freqMhz: 3000, scale: -10, maxTemp: 80 },
        gpu: { minMhz: 500, maxMhz: 1600, throttleC: 80 },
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
        function onEvent(method, params) {
            if (method === "bc250.changed" && params) page.hw = params
            else if (method === "bc250.testProgress" && params) {
                const next = Object.assign({}, page.hw)
                next.test = params
                page.hw = next
            }
        }
    }

    readonly property var cpuSteps: [
        { label: "3000 MHz (Stock)", freq: 3000, scale: -10 },
        { label: "3300 MHz (Balanced)", freq: 3300, scale: -16 },
        { label: "3500 MHz (Performance)", freq: 3500, scale: -22 },
    ]
    readonly property var gpuSteps: [1400, 1500, 1600, 1700]
    readonly property var fanOrder: ["quiet", "balanced", "performance"]

    function cycleFan() {
        const cur = (hw.fan && hw.fan.preset) || "balanced"
        const nxt = fanOrder[(fanOrder.indexOf(cur) + 1) % fanOrder.length]
        Backend.call("bc250.setFanPreset", { preset: nxt }, (r, e) => {
            if (e) page.shell.toast(e, "bad")
            else { if (r) page.hw = r; page.shell.toast("Fan preset: " + nxt, "good") }
        })
    }
    function cycleCpu() {
        const cur = (hw.cpu && hw.cpu.freqMhz) || 3000
        const idx = cpuSteps.findIndex(s => s.freq === cur)
        const nxt = cpuSteps[(idx + 1) % cpuSteps.length]
        Backend.call("bc250.setCpuOc", { freqMhz: nxt.freq, scale: nxt.scale, maxTemp: 80 }, (r, e) => {
            if (e) page.shell.toast(e, "bad")
            else { if (r) page.hw = r; page.shell.toast("CPU SMU target: " + nxt.label, "good") }
        })
    }
    function cycleGpu() {
        const cur = (hw.gpu && hw.gpu.maxMhz) || 1600
        const idx = gpuSteps.indexOf(cur)
        const nxt = gpuSteps[(idx + 1) % gpuSteps.length]
        Backend.call("bc250.setGpuCeiling", { maxMhz: nxt, minMhz: 500, throttleC: 80 }, (r, e) => {
            if (e) page.shell.toast(e, "bad")
            else { if (r) page.hw = r; page.shell.toast("GPU governor ceiling: " + nxt + " MHz", "good") }
        })
    }
    function cycleMemory() {
        const opts = (hw.memory && hw.memory.optionsGb) || [4, 8, 12, 14]
        const cur = (hw.memory && hw.memory.gttGb) || 14
        const nxt = opts[(opts.indexOf(cur) + 1) % opts.length]
        Backend.call("bc250.setMemorySplit", { gttGb: nxt }, (r, e) => {
            if (e) page.shell.toast(e, "bad")
            else { if (r) page.hw = r; page.shell.toast("VRAM/GTT set to " + nxt + " GiB — restart to apply", "info") }
        })
    }

    readonly property var items: [
        { text: hw.test && hw.test.running && hw.test.kind === "cu-unlock" ? "Cancel CU Unlock Stress Test" : "Auto-Unlock GPU CUs & Stress Test",
          detail: (hw.cu ? hw.cu.activeCus : 24) + " / 40 CUs",
          subtitle: "Steps up WGP masks with Vulkan + dmesg hang detection and safe rollback",
          action: () => {
              if (hw.test && hw.test.running) Backend.call("bc250.cancelTest", {})
              else Backend.call("bc250.cuUnlockTest", { durationSec: 15 }, (r, e) => {
                  if (e) page.shell.toast(e, "bad"); else if (r) page.hw = r
              })
          } },
        { text: hw.test && hw.test.running && hw.test.kind === "auto-oc" ? "Cancel Auto Overclock Test" : "Auto Overclock & Stress Test",
          detail: (hw.cpu ? hw.cpu.freqMhz : 3000) + " / " + (hw.gpu ? hw.gpu.maxMhz : 1600) + " MHz",
          subtitle: "Validates CPU SMU + GPU governor clocks under thermal & stability guard",
          action: () => {
              if (hw.test && hw.test.running) Backend.call("bc250.cancelTest", {})
              else Backend.call("bc250.autoOcTest", { durationSec: 20 }, (r, e) => {
                  if (e) page.shell.toast(e, "bad"); else if (r) page.hw = r
              })
          } },
        { text: "Fan Curve Preset",
          detail: (hw.fan && hw.fan.preset ? hw.fan.preset : "balanced").toUpperCase(),
          subtitle: "nct6686 adaptive PWM cooling curve (Quiet · Balanced · Performance)",
          action: () => page.cycleFan() },
        { text: "CPU SMU Clock Target",
          detail: (hw.cpu ? hw.cpu.freqMhz : 3000) + " MHz (scale " + (hw.cpu ? hw.cpu.scale : -10) + ")",
          subtitle: "Press A to cycle safe CPU SMU overclock profiles",
          action: () => page.cycleCpu() },
        { text: "GPU Governor Max Clock",
          detail: (hw.gpu ? hw.gpu.minMhz : 500) + "–" + (hw.gpu ? hw.gpu.maxMhz : 1600) + " MHz",
          subtitle: "cyan-skillfish-governor-smu dynamic frequency ceiling",
          action: () => page.cycleGpu() },
        { text: "VRAM / GTT Memory Split",
          detail: (hw.memory ? hw.memory.gttGb : 14) + " GiB" + (hw.memory && hw.memory.rebootRequired ? " (reboot pending)" : ""),
          subtitle: "Configures ttm.pages_limit & Limine boot parameters",
          action: () => page.cycleMemory() },
        { text: kyty.installed ? "Update PS5 Emulator (KytyPS5-Native)" : "Install PS5 Emulator (KytyPS5-Native)",
          detail: kyty.installed ? (kyty.version || "Installed") : "Download",
          subtitle: "MastaG's native BC-250 PS5 emulator · Place PS5 titles in ~/Games/PS5 (" + (kyty.gamesCount || 0) + " found)",
          action: () => Backend.call("kyty.install", {}, (r, e) => {
              page.shell.toast(e ? e : "Downloading KytyPS5-Native (see Downloads)…", e ? "bad" : "info")
          }) },
        { text: "Apply BC-250 PS5 Kernel & GPU Fixes",
          detail: kyty.modprobeOk ? "Applied" : "Recommended",
          subtitle: "Sets amdgpu sched_policy=2, vm_update_mode=0, cwsr_enable=0 & 14 GiB GTT for KytyPS5-Native",
          action: () => Backend.call("kyty.applyFixes", {}, (r, e) => {
              if (e) page.shell.toast(e, "bad")
              else { if (r) page.kyty = r; page.shell.toast("BC-250 PS5 kernel fixes applied — reboot to activate", "good") }
          }) },
        { text: "Reset to Safe Defaults",
          danger: true,
          subtitle: "Restores conservative stock CU mask, clocks, and balanced fan curve",
          action: () => resetConfirm.ask(
              "Reset BC-250 to safe defaults?",
              "Restores stock CU mask, 3000 MHz CPU SMU, 1500 MHz GPU ceiling, and balanced fan curve.",
              "Reset Defaults",
              () => Backend.call("bc250.safeDefaults", {}, (r, e) => {
                  if (e) page.shell.toast(e, "bad")
                  else { if (r) page.hw = r; page.shell.toast("BC-250 safe defaults restored", "good") }
              }),
              true
          ) },
    ]

    aside: ({
        title: "Live BC-250 Telemetry",
        about: (hw.test && hw.test.running)
               ? (hw.test.stage + (hw.test.summary ? "\n" + hw.test.summary : ""))
               : (hw.test && hw.test.summary)
                 ? hw.test.summary
                 : "Real-time Cyan Skillfish APU thermals, VRM power, cooling, and active unlock state.",
        facts: [
            { label: "CPU Temp (Tctl)", value: hw.sensors && hw.sensors.cpuTempC != null ? hw.sensors.cpuTempC + " °C" : "—",
              tone: hw.sensors && hw.sensors.cpuTempC >= 80 ? "warn" : "good" },
            { label: "VRM Temp", value: hw.sensors && hw.sensors.vrmTempC != null ? hw.sensors.vrmTempC + " °C" : "—" },
            { label: "CPU / GPU Power", value: (hw.sensors && hw.sensors.cpuPowerW != null ? hw.sensors.cpuPowerW + " W" : "—")
                                               + " / " + (hw.sensors && hw.sensors.gpuPowerW != null ? hw.sensors.gpuPowerW + " W" : "—") },
            { label: "Fan Speed", value: (hw.sensors && hw.sensors.fanRpm != null ? hw.sensors.fanRpm + " RPM" : "—")
                                         + (hw.sensors && hw.sensors.fanPwmPct != null ? " (" + hw.sensors.fanPwmPct + "%)" : "") },
            { label: "Active GPU CUs", value: (hw.cu ? hw.cu.activeCus : 24) + " / 40 (" + (hw.cu ? hw.cu.mask : "") + ")",
              tone: hw.cu && hw.cu.activeCus >= 36 ? "good" : "" },
            { label: "VRAM / GTT Pool", value: (hw.memory ? hw.memory.gttGb : 14) + " GiB",
              tone: hw.memory && hw.memory.rebootRequired ? "warn" : "" },
            { label: "PS5 Native (Kyty)", value: kyty.installed ? ("Ready · " + (kyty.gamesCount || 0) + " title(s)") : "Not installed",
              tone: kyty.installed ? "good" : "" },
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
