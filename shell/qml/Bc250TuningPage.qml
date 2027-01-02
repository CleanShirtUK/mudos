import QtQuick
import Mudos

// ASRock BC-250 native hardware tuning, automated CU unlock & OC stress tests,
// adaptive fan curve presets, and VRAM/GTT memory split control.
// Visible only on the `bc250` hardware profile.
SubPage {
    id: page
    title: qsTr("BC-250 hardware")
    category: "bc250"
    Bc250Guide { id: guide; shell: page.shell; hw: page.hw }
    // Hard-edged: the list says what A does on each row, if anything (SubPage).
    hints: (Theme.panes || menu.selected && menu.selected.action && menu.selected.enabled !== false
            ? [{ button: "a", text: !Theme.panes && menu.selected.opens ? qsTr("Open") : qsTr("Select") }] : []).concat([{ button: "b", text: qsTr("Back") }])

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
    readonly property bool testing: !!(hw.test && hw.test.running)
    function testingOf(kind) { return testing && hw.test.kind === kind }
    // 3500 MHz is the stock speed; the others run it on less voltage (cooler,
    // less power). Going back to standard finishes at the next restart.
    readonly property var cpuSteps: [
        { text: qsTr("Standard"), freq: 0, scale: 0 },
        { text: qsTr("Efficient (%1)").arg(Format.number(-16)), freq: 3500, scale: -16 },
        { text: qsTr("Performance (%1)").arg(Format.number(-22)), freq: 3500, scale: -22 },
    ]
    readonly property var gpuSteps: {
        const now = (hw.gpu && hw.gpu.maxMhz) || 1600
        return [1000, 1200, 1400, 1500, 1600, 1700, 1850, 2000, 2200].concat([now]).filter((v, i, all) => all.indexOf(v) === i).sort((a, b) => a - b)
    }
    function megahertz(n) { return qsTr("%1 MHz").arg(Format.number(n)) }
    // A row: what it is, how it stands, and what it can be, beside the list.
    // `state`: a word or two on how it stands; `off`: why it can't be used.
    function row(text, about, more, state, panel) {
        const r = Object.assign({ text: text }, more || {})
        const facts = (state ? [{ label: qsTr("Status"), value: state }] : []).concat(panel && panel.facts || [])
        r.panel = Object.assign({ title: text, about: about }, panel || {}, { facts: facts })
        return r
    }
    readonly property string needsUpdate: qsTr("Needs an update")
    function lastTest(kind) { return hw.test && hw.test.kind === kind ? (hw.test.running ? hw.test.stage : hw.test.summary) || "" : "" }

    // The two extra processor cores (bc250.cores*): turned on before the
    // bootloader at every start, on trial until the processor test passes.
    function coresItem() {
        const c = hw.cores || {}
        const count = qsTr("%1 of 8 in use").arg(Format.number((c.cpus || 12) / 2))
        const restart = () => resetConfirm.ask(qsTr("Restart now?"),
            qsTr("The extra cores turn on as the console starts. It restarts twice, quickly."),
            qsTr("Restart"), () => Boot.restart(), false)
        const on = qsTr("Turn on the 2 extra processor cores"), off = qsTr("Turn off the 2 extra processor cores")
        if (tools.coreUnlock === false)
            return row(on, "", { enabled: false }, needsUpdate)
        if (testingOf("cores"))
            return row(qsTr("Stop the processor test"), hw.test.stage || "", { action: () => page.stopTest("cores") }, qsTr("Testing 8 cores"))
        if (c.state === "refused")
            return row(on, qsTr("Turned off at the factory, probably because of a fault."),
                       { action: () => page.change("cores", qsTr("Resetting the cores…"), "bc250.coresStock") }, qsTr("Not available"))
        if (c.state === "fellBack" || c.state === "failed")
            return row(on, c.state === "failed" ? qsTr("They could not be turned on last time.") : qsTr("The console did not start with them last time."),
                       { action: () => resetConfirm.ask(qsTr("Try the extra cores again?"),
                         qsTr("They turn on at the next start. If that fails, the console starts without them and shows the repair menu."),
                         qsTr("Try again"), () => page.change("cores", qsTr("Getting them ready…"), "bc250.coresRetry", {}, restart), false) }, count)
        if (c.mode === "trial" && c.cpus >= 16)
            return row(qsTr("Test the 2 extra processor cores"), qsTr("Takes 5 minutes. Kept only if they pass."),
                       { action: () => page.change("cores", qsTr("Starting the test…"), "bc250.coresTest") }, count)
        if (c.mode === "trial" || c.mode === "on" && c.cpus < 16)
            return row(on, qsTr("Restart the console to turn them on."), { action: restart }, count)
        if (c.mode === "on")
            return row(off, qsTr("Try this if the console crashes or runs hot."),
                       { action: () => resetConfirm.ask(qsTr("Turn the extra cores off?"),
                         qsTr("The console uses 6 cores after it has been turned fully off and on."),
                         qsTr("Turn off"), () => page.change("cores", qsTr("Turning them off…"), "bc250.coresStock")) }, count)
        return row(on, qsTr("2 of the 8 were turned off at the factory. Restarts the console."),
                   { action: () => resetConfirm.ask(qsTr("Turn on the 2 extra processor cores?"),
                     qsTr("After the restart, test them here. If the console does not start, turn it off and on: it then starts with 6."),
                     qsTr("Turn on"), () => page.change("cores", qsTr("Getting them ready…"), "bc250.coresTrial", {}, restart), false) }, count)
    }

    function fanName(p) { return p === "quiet" ? qsTr("Quiet") : p === "performance" ? qsTr("Performance") : qsTr("Balanced") }
    function setFan(preset) { change("fan", qsTr("Changing…"), "bc250.setFanPreset", { preset: preset }) }
    readonly property int cpuStep: cpuSteps.findIndex(s => s.freq === 0 ? !!(hw.cpu && hw.cpu.stock)
                                                                   : hw.cpu && !hw.cpu.stock && s.scale === hw.cpu.scale)
    function setCpu(index) {
        const s = cpuSteps[index]
        change("cpu", qsTr("Changing…"), "bc250.setCpuOc", { freqMhz: s.freq, scale: s.scale, maxTemp: 80 },
               () => { if (s.freq === 0) page.shell.toast(qsTr("Standard from the next restart"), "good") })
    }
    function setGpu(mhz) {
        change("gpu", qsTr("Changing…"), "bc250.setGpuCeiling", { maxMhz: mhz, minMhz: 500, throttleC: (hw.gpu && hw.gpu.throttleC) || 83 })
    }
    function setMemory(gb) { change("memory", qsTr("Changing…"), "bc250.setMemorySplit", { gttGb: gb }) }

    readonly property var tools: hw.tools || {}
    readonly property var readings: {
        const s = hw.sensors || {}, gone = qsTr("Not available")
        return [
            { label: qsTr("Processor"), value: s.cpuTempC != null ? Format.temperature(s.cpuTempC) : gone, tone: s.cpuTempC >= 80 ? "warn" : "" },
            { label: qsTr("Power circuits"), value: s.vrmTempC != null ? Format.temperature(s.vrmTempC) : gone },
            { label: qsTr("Processor power"), value: s.cpuPowerW != null ? qsTr("%1 W").arg(Format.number(s.cpuPowerW)) : gone },
            { label: qsTr("Graphics power"), value: s.gpuPowerW != null ? qsTr("%1 W").arg(Format.number(s.gpuPowerW)) : gone },
            { label: qsTr("Fan"), value: s.fanRpm != null ? qsTr("%1 rpm").arg(Format.number(s.fanRpm)) : gone },
        ]
    }
    readonly property var items: [
        row(qsTr("Guided tuning"), qsTr("Tests extra cores and faster speeds, and keeps what passes."),
            { opens: true, action: () => page.shell.push(Qt.resolvedUrl("Bc250GuidePage.qml"), { shell: page.shell }) },
            hw.guideDone ? qsTr("Done") : qsTr("Not done yet")),
        row(testingOf("cu-unlock") ? qsTr("Stop the graphics test") : qsTr("Unlock graphics cores automatically"),
            qsTr("Tests each spare pair of cores and keeps the ones that pass."),
            { key: "unlock", enabled: tools.cuUnlock !== false && (!testing || testingOf("cu-unlock")),
              action: () => testing ? page.stopTest("unlock")
                                    : page.change("unlock", qsTr("Starting the test…"), "bc250.cuUnlockTest", { durationSec: 15 }) },
            tools.cuUnlock === false ? needsUpdate : qsTr("%1 of 40 in use").arg(Format.number(hw.cu ? hw.cu.activeCus : 24)),
            { note: lastTest("cu-unlock") }),
        row(qsTr("Choose graphics cores yourself"), qsTr("Turn pairs of cores on or off. Only cores that pass a test are used."),
            { opens: true, enabled: tools.cuUnlock !== false && !testing,
              action: () => page.shell.push(Qt.resolvedUrl("Bc250CoresPage.qml"), { shell: page.shell }) },
            tools.cuUnlock === false ? needsUpdate : ""),
        Object.assign(coresItem(), { key: "cores" }),
        row(testingOf("auto-oc") ? qsTr("Stop the speed test") : qsTr("Tune speeds automatically"),
            qsTr("Tests graphics speed and processor voltage. Keeps what is stable."),
            { key: "overclock", enabled: !(tools.cpuOc === false && tools.gpuGovernor === false) && (!testing || testingOf("auto-oc")),
              action: () => testing ? page.stopTest("overclock")
                                    : page.change("overclock", qsTr("Starting the test…"), "bc250.autoOcTest", { durationSec: 20 }) },
            tools.cpuOc === false && tools.gpuGovernor === false ? needsUpdate : "", { note: lastTest("auto-oc") }),
        row(qsTr("Fan profile"), qsTr("Quieter, or cooler and louder."), { key: "fan" }, "",
            { options: ["quiet", "balanced", "performance"].map(p => ({ text: fanName(p), value: p })),
              current: (hw.fan && hw.fan.preset) || "balanced", pick: setFan }),
        row(qsTr("Processor undervolt"), qsTr("Less voltage means less heat. The speed stays the same."), { key: "cpu", enabled: tools.cpuOc !== false },
            tools.cpuOc === false ? needsUpdate : "",
            tools.cpuOc === false ? {} : { options: cpuSteps.map((s, i) => ({ text: s.text, value: i })), current: cpuStep, pick: setCpu }),
        row(qsTr("Graphics speed limit"), qsTr("The fastest the graphics may run."), { key: "gpu", enabled: tools.gpuGovernor !== false },
            tools.gpuGovernor === false ? needsUpdate : "",
            tools.gpuGovernor === false ? {} : { options: gpuSteps.map(m => ({ text: megahertz(m), value: m })),
                                                 current: (hw.gpu && hw.gpu.maxMhz) || 1600, pick: setGpu }),
        row(qsTr("Temperatures and power"), "", {}, "", { facts: readings }),
        row(qsTr("Graphics memory"), qsTr("The most memory the graphics can use. Games and the system share the rest."), { key: "memory" }, "",
            { options: ((hw.memory && hw.memory.optionsGb) || [4, 8, 12, 14]).map(g => ({ text: qsTr("%1 GB").arg(Format.number(g)), value: g })),
              current: (hw.memory && hw.memory.gttGb) || 14, pick: setMemory,
              note: hw.memory && hw.memory.rebootRequired ? qsTr("Restart the console to use it.") : "" }),
        row(kyty.installed ? qsTr("Update the PS5 emulator") : qsTr("Install the PS5 emulator"), "",
            { busy: Busy.text("kyty"), action: () => Busy.run("kyty", qsTr("Starting the download…"), "kyty.install", {},
                                                 () => page.shell.toast(qsTr("Downloading the PS5 emulator…"), "info")) },
            kyty.installed ? kyty.version || qsTr("Installed") : qsTr("Not installed"),
            { facts: kyty.gamesCount ? [{ label: qsTr("Games"), value: Format.number(kyty.gamesCount) }] : [] }),
        row(qsTr("Get ready for PS5 games"), qsTr("The PS5 emulator needs this. Restart the console afterwards."),
            { busy: Busy.text("kyty-fixes"), action: () => Busy.run("kyty-fixes", qsTr("Applying…"), "kyty.applyFixes", {}, r => {
                if (r) page.kyty = r
                page.shell.toast(qsTr("Ready for PS5 games after a restart"), "good")
            }, { limit: 60000 }) }, kyty.modprobeOk ? qsTr("Done") : qsTr("Not done yet")),
        row(qsTr("Experimental hibernate"),
            qsTr("Hibernate only (never sleep). Saves are flushed first, a hang needs a power cut by hand, and a failed wake turns it off automatically."),
            { key: "hibernate" },
            (hw.hibernate && hw.hibernate.enabled) ? qsTr("On") : qsTr("Off"),
            Ui.onOff(!!(hw.hibernate && hw.hibernate.enabled), v => page.change("hibernate", v ? qsTr("Enabling hibernate…") : qsTr("Disabling hibernate…"), "bc250.setHibernate", { enabled: v }))),
        row(qsTr("Wake with USB controller"),
            qsTr("Lets wired controllers and 2.4 GHz USB receivers on the blue USB 3.0 ports wake the console from hibernate. Bluetooth controllers cannot wake the BC-250."),
            { key: "usbWake" },
            (hw.hibernate && hw.hibernate.usbWake) ? qsTr("On") : qsTr("Off"),
            Ui.onOff(!!(hw.hibernate && hw.hibernate.usbWake), v => page.change("usbWake", qsTr("Updating USB wake…"), "bc250.setHibernateUsbWake", { enabled: v }))),
    ].concat(hw.hibernate && hw.hibernate.biosBackedUp ? [
        row(qsTr("Restore BIOS setting"), qsTr("Puts back the BIOS setting saved before hibernate was enabled."),
            { key: "biosRestore", action: () => page.change("biosRestore", qsTr("Restoring BIOS…"), "bc250.restoreHibernateBios", {}, () => page.shell.toast(qsTr("BIOS setting restored"), "good")) }),
    ] : [], [
        row(qsTr("Reset to safe settings"), qsTr("Puts the graphics cores, speeds and fan back to normal."),
            { key: "safe", danger: true, action: () => resetConfirm.ask(
              qsTr("Reset to safe settings?"),
              qsTr("The graphics cores, the graphics speed and the fan go back to normal now, the processor the next time the console starts. The extra processor cores and the graphics memory stay as they are."),
              qsTr("Reset"),
              () => page.change("safe", qsTr("Resetting…"), "bc250.safeDefaults", {}, () => page.shell.toast(qsTr("Safe settings restored"), "good")),
              true) }),
    ]).map(i => i.key && Busy.about("bc250") === i.key ? Object.assign(i, { busy: Busy.text("bc250") }) : i)

    // Hard-edged: each row's own choices and readings under it, guided tuning
    // and the cores among them.
    Component {
        id: coresBody
        Bc250CoresPage { shell: page.shell; bare: true; height: 590 }
    }
    readonly property var flatRows: items.map(i => {
        const p = i.panel || {}, state = p.facts && p.facts[0] && p.facts[0].label === qsTr("Status") ? p.facts[0].value : ""
        const r = Object.assign({}, i, { value: state || (i.enabled === false ? undefined : p.options ? undefined : ""), about: p.about || p.note || "" })
        if (i.text === qsTr("Temperatures and power")) return Object.assign(r, { value: "" })
        r.panel = Object.assign({}, p, { facts: [] })
        if (i.text === qsTr("Guided tuning")) return Object.assign(r, { key: "guide", action: undefined, busy: guide.starting ? qsTr("Starting…") : "",
            panel: { facts: guide.canTune ? [
                { label: qsTr("Takes"), value: qsTr("About %1 minutes. You can't play meanwhile.").arg(Format.number(guide.minutes)) },
                { label: qsTr("Noise"), value: qsTr("The fan gets loud") },
                { label: qsTr("To stop"), value: qsTr("Press %1 at any time").arg(Buttons.label("b")) },
            ].concat(guide.needsRestart ? [{ label: qsTr("The console restarts once first, then carries on by itself.") }] : [])
                : [{ label: qsTr("This console does not have the tuning tools yet. An update brings them.") }] },
            rows: guide.canTune ? [{ key: "start", text: guide.startText, action: () => guide.start() }, { key: "later", text: qsTr("Not now"), closes: true, action: () => {} }] : [] })
        if (i.text === qsTr("Choose graphics cores yourself")) return Object.assign(r, { key: "choose", action: undefined, body: coresBody })
        return Object.assign({ key: i.text }, r)
    })
    aside: menu.selected ? menu.selected.panel : ({ title: "" })

    MenuList {
        id: menu
        focus: !resetConfirm.visible
        width: page.listWidth
        height: parent.height
        items: Theme.panes ? page.flatRows : page.items
    }

    ConfirmDialog {
        id: resetConfirm
        parent: page
        anchors.fill: parent
        returnFocus: menu
    }
}
