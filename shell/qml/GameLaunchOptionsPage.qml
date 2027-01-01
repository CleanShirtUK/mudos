import QtQuick
import Mudos

// Per-game Launch Options, Proton Version Selector, Custom Arguments,
// Environment Variables, and (when tuning DB is present) Community Tuning
// Presets & Common Runner Toggles. Works for EVERY game across all providers.
SubPage {
    id: page
    property string gameId: ""
    property string gameTitle: ""
    property string provider: ""
    property string platform: ""
    title: qsTr("Launch options")
    zone: "installed"

    property var opts: ({ proton: "", effectiveProton: null, launchArgs: "", env: ({}), toggles: ({}), installed: [] })
    property var tuning: null
    property string editingField: ""   // "args" | "env"
    property string typed: ""

    readonly property bool isPcGame: !["romm", "emulation", "kyty_ps5"].includes(provider)
    hints: keyboard.visible ? [] : [{ button: "a", text: qsTr("Change") }, { button: "b", text: qsTr("Back") }]

    property bool tuningLoaded: false
    loading: !loaded || !tuningLoaded   // P8: dots until both first answers arrive
    onRetry: () => refresh()
    function refresh() {
        Backend.call("runners.game", { gameId: page.gameId }, (r, err) => {
            if (page && page.answered(err || (r ? "" : qsTr("no answer")))) page.opts = r
        })
        refreshTuning()
    }
    function refreshTuning() {
        Backend.call("tuning.forGame", { gameId: page.gameId }, (r, err) => {
            if (!page) return
            if (!err) { page.tuning = r || null; page.tuningLoaded = true }
            else if (!page.tuningLoaded) page.loadError = String(err)
        })
    }
    Component.onCompleted: refresh()

    // about: the row that changes, by its key below.
    function savePatch(patch, toastMsg, about) {
        Busy.run("launch-options", qsTr("Saving…"), "runners.setGame", Object.assign({ gameId: page.gameId }, patch), r => {
            page.opts = r
            if ("proton" in patch) page.refreshTuning()     // what it can do depends on it
            if (toastMsg) page.shell.toast(toastMsg, "good")
        }, { about: about || Object.keys(patch)[0] })
    }

    function openOsk(field, initial) {
        page.editingField = field
        page.typed = initial || ""
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }

    function commitOsk() {
        const text = page.typed.trim()
        keyboard.visible = false
        menu.forceActiveFocus()
        if (page.editingField === "args") {
            savePatch({ launchArgs: text }, text ? qsTr("Launch arguments saved") : qsTr("Launch arguments cleared"))
        } else if (page.editingField === "env") {
            if (!text) return
            const eq = text.indexOf("=")
            if (eq <= 0) {
                page.shell.toast(qsTr("Write it as NAME=value, for example PROTON_ENABLE_WAYLAND=1"), "warn")
                return
            }
            const k = text.slice(0, eq).trim()
            const v = text.slice(eq + 1).trim()
            const env = Object.assign({}, page.opts.env || {})
            env[k] = v
            savePatch({ env: env }, qsTr("Added %1").arg(k))
        }
    }

    // What it does by itself ("auto", or `byDefault` for a switch) is not saved.
    function setToggle(key, value, byDefault) {
        const toggles = Object.assign({}, page.opts.toggles || {})
        if (value === "auto" || value === !!byDefault) delete toggles[key]
        else toggles[key] = value
        savePatch({ toggles: toggles }, "", key)
    }
    // A row that is on or off: what it is called, and what it is for.
    function onOffRow(key, text, about, on, byDefault) {
        return { key: key, text: text, panel: Object.assign({ title: text, about: about }, Ui.onOff(on, v => page.setToggle(key, v, byDefault))) }
    }

    aside: menu.selected && menu.selected.panel || ({})
    readonly property var menuItems: {
        const items = []
        const toggles = page.opts.toggles || {}
        const t = page.tuning

        // Recommended community preset (F3)
        if (t && t.recommended && t.recommended.label) {
            items.push({
                key: "recommended", text: qsTr("Use the recommended settings"),
                panel: { title: qsTr("Use the recommended settings"), about: t.recommended.label },
                action: () => Busy.run("launch-options", qsTr("Saving…"), "tuning.applyRecommended", { gameId: page.gameId }, () => {
                    page.refresh(); page.shell.toast(qsTr("Saved for the next time you start it."), "good")
                }, { about: "recommended" })
            })
        }
        if (page.isPcGame) {
            // The one the console uses is saved as no choice: the game follows it.
            const eff = page.opts.effectiveProton
            const standard = page.opts.defaultProton || ""
            items.push({
                key: "proton", text: qsTr("Proton version"),
                panel: { title: qsTr("Proton version"), about: qsTr("Proton runs Windows games. Try another version if this game won't start."),
                         options: (page.opts.installed || []).map(x => ({ text: x.name, value: x.id })),
                         current: page.opts.proton || (eff ? eff.id : standard),
                         pick: v => page.savePatch({ proton: v === standard ? "" : v }, qsTr("Saved for the next time you start it.")) }
            })
        }
        items.push({
            key: "launchArgs", text: qsTr("Launch arguments"), value: page.opts.launchArgs || qsTr("None"), hint: qsTr("Change"),
            panel: { title: qsTr("Launch arguments"), about: qsTr("Arguments such as -dx11, or a wrapper with %command%."),
                     facts: page.opts.launchArgs && !Theme.panes ? [{ label: qsTr("In use"), value: page.opts.launchArgs }] : [] },
            action: () => page.openOsk("args", page.opts.launchArgs || "")
        })
        const env = page.opts.env || {}, names = Object.keys(env)
        items.push({
            key: "env", text: qsTr("Environment variables"), value: names.length ? Format.number(names.length) : qsTr("None"),
            panel: { title: qsTr("Environment variables"), about: qsTr("NAME=value, one at a time. Add a name again to change it."),
                     options: !names.length ? [] : [{ text: qsTr("Add"), action: () => page.openOsk("env", "") }].concat(names.map(k => ({
                         text: qsTr("Remove %1").arg(k + "=" + env[k]), action: () => {
                             const copy = Object.assign({}, page.opts.env || {})
                             delete copy[k]
                             page.savePatch({ env: copy }, qsTr("Removed %1").arg(k), "env")
                         } }))) },
            action: () => page.openOsk("env", "")
        })
        if (page.isPcGame) {
            // Only what works on this console with this Proton (B42).
            const sync = (t && t.sync && t.sync.choices) || ["auto"]
            const hdr = page.onOffRow("hdr", qsTr("HDR"), qsTr("Lets supported games use HDR. Needs an HDR display."), toggles.hdr)
            if (!Gamescope.hdrSupported) { hdr.enabled = false; hdr.panel.note = qsTr("This display doesn't support HDR.") }
            // On by itself, but not on a handheld, where it costs battery.
            const gameModeByDefault = (page.opts.toggleDefaults || {}).gamemode !== false
            items.push(
                page.onOffRow("wayland", qsTr("Proton Wayland driver"), qsTr("Skips the older X11 layer. Some games won't start with it."), toggles.wayland),
                hdr,
                { key: "sync", text: qsTr("Wine sync method"),
                  panel: { title: qsTr("Wine sync method"), about: qsTr("Try another if the game stutters or freezes. Auto suits nearly every game."),
                           options: sync.map(v => ({ value: v, text: v === "auto" ? qsTr("Auto") : v === "none" ? qsTr("Off") : v })),
                           current: sync.includes(toggles.sync) ? toggles.sync : "auto", pick: v => page.setToggle("sync", v) } },
                page.onOffRow("wined3d", qsTr("Use WineD3D (OpenGL)"), qsTr("For older games with a black screen or crashes. Usually slower."), toggles.wined3d),
                page.onOffRow("gamemode", qsTr("Feral GameMode"),
                              gameModeByDefault ? qsTr("Gives the game priority over background tasks. Turn it off only to track down a problem.")
                                                : qsTr("Gives the game priority over background tasks. Uses more battery."),
                              toggles.gamemode === undefined ? gameModeByDefault : toggles.gamemode, gameModeByDefault),
                page.onOffRow("protonLog", qsTr("Proton log"), qsTr("Writes a detailed log while you play. Find it in Companion, Files, Home."), toggles.protonLog)
            )
        }
        const at = Busy.about("launch-options")
        return items.map(i => at && i.key === at ? Object.assign(i, { busy: Busy.text("launch-options") }) : i)
    }

    MenuList {
        id: menu
        anchors { top: parent.top; bottom: parent.bottom; left: parent.left }
        width: page.listWidth
        focus: !keyboard.visible
        items: page.menuItems
    }

    Whole {
        dims: keyboard.visible
        Rectangle {
            visible: keyboard.visible
            z: 11
            anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 }
            width: Math.min(parent.width - 80, 1100)
            height: 84
            radius: Theme.pill(84)
            color: Theme.background
            border.color: Theme.hard ? Theme.text : Theme.accent
            border.width: 2
            Text {
                anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
                verticalAlignment: Text.AlignVCenter
                text: page.typed ? page.typed + "▏"
                     : (page.editingField === "env" ? "KEY=VALUE (e.g. PROTON_ENABLE_WAYLAND=1)" : "e.g. --fullscreen or gamemoderun %command% -dx11")
                color: page.typed ? Theme.text : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                elide: Text.ElideLeft
            }
        }
        OnScreenKeyboard {
            id: keyboard
            visible: false
            z: 11
            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 24 }
            onTyped: (t) => page.typed = page.typed + t
            onBackspace: page.typed = page.typed.slice(0, -1)
            onEnter: page.commitOsk()
            onClosed: { keyboard.visible = false; menu.forceActiveFocus() }
        }
    }
}
