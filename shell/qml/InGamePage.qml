import QtQuick
import Mudos

// The categories of the hard-edged in-game menu that are its own (Panes.inGame):
// the game and the console, Quick settings, Performance and Controls, for the
// game that is running. `guide` is the menu (TabsGuide).
SubPage {
    id: page
    property string part: "game"
    property var guide
    readonly property var frameGen: guide ? guide.frameGen : null
    title: ({ game: qsTr("This game"), quick: qsTr("Quick settings"), performance: qsTr("Performance"), controls: qsTr("Controls"), power: qsTr("Power") })[part]
    zone: "installed"
    hints: [{ button: "a", text: qsTr("Select") }].concat(menu.lit && menu.lit.key === "volume" ? controls.muteHint : [], [{ button: "b", text: qsTr("Back to game") }])

    ConsoleControls { id: controls; shell: page.shell; Component.onCompleted: if (page.part === "quick" || page.part === "performance") refresh() }
    PowerRows { id: power; shell: page.shell }
    readonly property var job: (Backend.jobs || []).find(j => j.progress >= 0 && !j.done) || null

    // Quitting, restarting and turning off lose what the game has not saved:
    // asked first (GuideMenu).
    readonly property var gameRows: [
        { key: "resume", text: qsTr("Resume"), action: () => shell.resumeGame() },
        Object.assign({ key: "settings", text: qsTr("Game settings") }, guide && guide.settings.items.length && shell.emulatorRows.length
            ? { rows: guide.settings.items, value: "" } : { enabled: false, about: qsTr("Not supported for this game") }),
        { key: "web", text: qsTr("Web browser"), action: () => shell.openBrowser() },
        { key: "quit", text: qsTr("Quit game"), action: () => guide.askQuit() },
    ]
    readonly property var powerRows: power.rows.map(r => r.key === "sleep" ? r : Object.assign({}, r, { action: () => guide.askPower(r.text, r.action) }))

    readonly property var quickRows: [controls.volumeRow, controls.sinkRow].concat(controls.dims ? [controls.brightnessRow] : [], [
        { key: "wifi", text: qsTr("Wi-Fi"), busy: Busy.text("wifi") || Busy.text("wifi-join"), pending: !controls.wifi, enabled: controls.wifi.available !== false,
          value: controls.wifi.available === false ? undefined : !controls.wifi.enabled ? qsTr("Off") : controls.wifi.connected || qsTr("On"),
          rows: [{ key: "wifi-power", text: qsTr("Wi-Fi"), busy: Busy.text("wifi"), panel: Ui.onOff(controls.wifi.enabled, () => controls.toggleWifi()) }]
                .concat(!controls.wifi.enabled ? [] : Array.prototype.slice.call(controls.wifi.networks || []).filter(n => n.saved || n.ssid === controls.wifi.connected).map(n => ({
                    key: "net:" + n.ssid, text: n.ssid, inUse: n.ssid === controls.wifi.connected, hint: qsTr("Connect"), closes: true,
                    action: () => { if (n.ssid !== controls.wifi.connected) controls.connectWifi(n.ssid) } }))) },
        controls.bluetoothRow,
        { key: "downloads", text: qsTr("Downloads"), value: job ? qsTr("%1%").arg(Format.number(Math.round(job.progress * 100))) : qsTr("None"),
          rows: (Backend.jobs || []).map(j => ({ key: "job:" + j.id, text: j.title || shell.gameTitle(j.gameId), tells: true,
                                                 value: j.progress >= 0 ? qsTr("%1%").arg(Format.number(Math.round(j.progress * 100))) : "" })) },
        { key: "streaming", text: qsTr("Streaming"), busy: Busy.text("streaming"), enabled: !!controls.streaming.installed,
          panel: Ui.onOff(controls.streaming.enabled, () => controls.toggleStreaming()) },
    ])

    readonly property var rates: shell.display && shell.display.rates || []
    readonly property var performanceRows: [
        { key: "overlay", text: qsTr("Performance overlay"), busy: Busy.text("overlay"), enabled: !!shell.perfOverlay.installed,
          panel: shell.perfChoice(shell.perfOverlay.game, l => Busy.run("overlay", qsTr("Changing…"), "perfoverlay.setGame", { gameId: shell.runningId, level: l })) },
        Object.assign({ key: "framegen", text: qsTr("Frame generation"), busy: Busy.text("framegen") }, !frameGen || frameGen.reason
            ? { enabled: false, about: frameGen && frameGen.reason ? frameGen.reason : "" }
            : shell.frameGenActive(frameGen)
            ? { panel: { current: frameGen.running.settings.multiplier, options: (frameGen.multipliers || [2, 3, 4]).map(m => ({ value: m, text: qsTr("%1 times").arg(Format.number(m)) })),
                         pick: m => Busy.run("framegen", qsTr("Changing…"), "framegen.set", { multiplier: m }, r => { if (r) guide.frameGen = r }) } }
            : { value: qsTr("Off"), about: qsTr("Requires game restart"), hint: qsTr("Turn on"), action: () => guide.askRestart(() => shell.restartWithFrameGen(frameGen)) }),
    ].concat(controls.handheld.supported ? [controls.powerLimitRow] : [], rates.length > 1 ? [
        { key: "refresh", text: qsTr("Refresh rate"), busy: Busy.text("refresh-rate"),
          panel: { options: rates.map(r => ({ value: r, text: shell.refreshLabel(r) })), current: shell.display.refreshHz || 0, pick: hz => shell.setRefreshRate(hz) } }] : [])

    MenuList {
        id: menu
        focus: true
        Component.onCompleted: if (page.part === "controls" && page.guide) page.guide.controls.list = menu
        Component.onDestruction: if (page.guide && page.guide.controls.list === menu) page.guide.controls.list = null
        width: page.listWidth
        height: parent.height
        items: page.part === "game" ? page.gameRows : page.part === "quick" ? page.quickRows
             : page.part === "performance" ? page.performanceRows : page.part === "power" ? page.powerRows : page.guide && page.guide.controls && page.guide.controls.items || []
    }
}
