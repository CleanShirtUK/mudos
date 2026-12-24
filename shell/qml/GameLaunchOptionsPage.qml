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
            if (page.answered(err || (r ? "" : qsTr("no answer")))) page.opts = r
        })
        refreshTuning()
    }
    function refreshTuning() {
        Backend.call("tuning.forGame", { gameId: page.gameId }, (r, err) => {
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

    function toggleOption(key, values) {
        const cur = (page.opts.toggles || {})[key]
        let next
        if (values && values.length) {
            // Nothing saved, or a choice that is not offered, stands at the first.
            const idx = Math.max(0, values.indexOf(cur))
            next = values[(idx + 1) % values.length]
        } else {
            next = !cur
        }
        const toggles = Object.assign({}, page.opts.toggles || {})
        if (next === false || next === "" || next === "auto") delete toggles[key]
        else toggles[key] = next
        savePatch({ toggles: toggles }, "", key)
    }

    asideMinHeight: 540
    aside: {
        const eff = page.opts.effectiveProton
        const facts = []
        if (page.isPcGame)
            facts.push({ label: qsTr("Proton"), value: page.opts.proton || (eff ? eff.name : qsTr("Automatic")) })
        facts.push({ label: qsTr("Launch arguments"), value: page.opts.launchArgs || qsTr("None") })
        const envKeys = Object.keys(page.opts.env || {})
        facts.push({ label: qsTr("Extra settings"), value: envKeys.length ? envKeys.join(", ") : qsTr("None") })
        // Where "Runs well" on the game's page comes from.
        const compat = (Backend.games.get(page.gameId) || {}).compat
        if (compat && compat.upstream) facts.push({ label: qsTr("How others rate it"), value: compat.upstream })
        if (page.tuning && page.tuning.umuId)
            facts.push({ label: qsTr("Known fix for this game"), value: page.tuning.hasFix ? qsTr("Used") : qsTr("None"),
                         tone: page.tuning.hasFix ? "good" : "" })
        return ({
            title: page.gameTitle,
            about: page.isPcGame ? qsTr("Most games need nothing here. If this one won't start, try another Proton version first. Proton is what runs Windows games on this console.")
                                 : qsTr("Most games need nothing here."),
            facts: facts,
            note: qsTr("A change counts from the next time you start the game.")
                  + (page.tuning && page.tuning.summary ? "\n" + page.tuning.summary : "")
        })
    }

    readonly property var menuItems: {
        const items = []
        const toggles = page.opts.toggles || {}
        const t = page.tuning

        // 1. Recommended community preset (F3)
        if (t && t.recommended && t.recommended.label) {
            items.push({
                key: "recommended", text: qsTr("Use the recommended settings"),
                subtitle: t.recommended.label,
                detail: "",
                action: () => Busy.run("launch-options", qsTr("Saving…"), "tuning.applyRecommended", { gameId: page.gameId }, () => {
                    page.refresh(); page.shell.toast(qsTr("Saved for the next time you start it."), "good")
                }, { about: "recommended" })
            })
        }

        // 2. Proton version selector (F4 — PC/Windows games)
        if (page.isPcGame) {
            const eff = page.opts.effectiveProton
            items.push({
                key: "proton", text: qsTr("Proton version"),
                subtitle: qsTr("If it won't start, try another"),
                detail: page.opts.proton || (eff ? eff.name : qsTr("Automatic")),
                action: () => {
                    const choices = [{ value: "", text: qsTr("Chosen by Mudos"), detail: eff ? eff.name : qsTr("Automatic") }]
                    for (const r of (page.opts.installed || []))
                        choices.push({ value: r.id, text: r.name, detail: r.source })
                    sheet.title = qsTr("Proton version")
                    sheet.rows = [{
                        label: qsTr("Proton version"),
                        value: page.opts.proton || (eff ? eff.name : qsTr("Automatic")),
                        current: page.opts.proton || "",
                        choices: choices,
                        pick: (v) => page.savePatch({ proton: v }, qsTr("Saved for the next time you start it."))
                    }, {
                        label: qsTr("Get another version…"),
                        action: () => page.shell.push(Qt.resolvedUrl("RunnersPage.qml"), { shell: page.shell })
                    }]
                    sheet.show()
                }
            })
        }

        // 3. Custom Launch Arguments (F4 — ALL games)
        items.push({
            key: "launchArgs", text: qsTr("Launch arguments"),
            subtitle: page.opts.launchArgs || qsTr("Words a fix guide asks you to add, such as -dx11"),
            detail: page.opts.launchArgs ? qsTr("Edit") : qsTr("None"),
            action: () => page.openOsk("args", page.opts.launchArgs || "")
        })

        // 4. Environment Variables (F4 — ALL games)
        const envObj = page.opts.env || {}
        const envKeys = Object.keys(envObj)
        items.push({
            key: "env", text: qsTr("Add an extra setting"),
            subtitle: qsTr("NAME=value, when a fix guide asks for it"),
            detail: qsTr("Add"),
            action: () => page.openOsk("env", "")
        })
        for (const k of envKeys) {
            items.push({
                text: k + "=" + envObj[k],
                key: "env:" + k, subtitle: "",
                detail: qsTr("Remove"),
                action: () => {
                    const copy = Object.assign({}, page.opts.env || {})
                    delete copy[k]
                    page.savePatch({ env: copy }, qsTr("Removed %1").arg(k), "env:" + k)
                }
            })
        }

        // 5. Common Runner Options (F3)
        if (page.isPcGame) {
            // Only what works on this console with this Proton (B42).
            const syncChoices = (t && t.sync && t.sync.choices) || ["auto"]
            const syncNames = { auto: qsTr("Auto"), none: qsTr("Off") }
            const syncSaved = toggles.sync || "auto"
            const syncWorks = syncChoices.includes(syncSaved)
            items.push(
                { key: "wayland", text: qsTr("Wayland window"), subtitle: qsTr("Can look sharper and run smoother; not every game likes it"),
                  detail: toggles.wayland ? qsTr("On") : qsTr("Off"), action: () => page.toggleOption("wayland") },
                { key: "hdr", text: qsTr("HDR"), subtitle: qsTr("Brighter highlights on an HDR TV, for games that support it"),
                  detail: toggles.hdr ? qsTr("On") : qsTr("Off"), action: () => page.toggleOption("hdr") },
                { key: "sync", text: qsTr("Processor sharing"),
                  subtitle: syncWorks ? qsTr("For stutters or freezes. Auto suits nearly every game")
                                      : qsTr("%1 is saved but doesn't work here. Using Auto").arg(syncSaved),
                  detail: syncWorks ? (syncNames[syncSaved] || syncSaved) : syncNames.auto,
                  action: () => page.toggleOption("sync", syncChoices) },
                { key: "wined3d", text: qsTr("Old-games mode"), subtitle: qsTr("Try it for an older game that shows a black screen or crashes"),
                  detail: toggles.wined3d ? qsTr("On") : qsTr("Off"), action: () => page.toggleOption("wined3d") },
                { key: "gamemode", text: qsTr("Game mode"), subtitle: qsTr("Asks the system to put this game first"),
                  detail: toggles.gamemode ? qsTr("On") : qsTr("Off"), action: () => page.toggleOption("gamemode") },
                { key: "protonLog", text: qsTr("Problem log"), subtitle: qsTr("Writes a detailed log while it plays, for reporting a problem"),
                  detail: toggles.protonLog ? qsTr("On") : qsTr("Off"), action: () => page.toggleOption("protonLog") }
            )
        } else if (["romm", "emulation"].includes(page.provider)) {
            items.push(
                { key: "emuScale", text: qsTr("Sharpness"), subtitle: qsTr("Draws 3D games at a higher resolution: sharper, but harder work"),
                  detail: toggles.emuScale || "Auto", action: () => page.toggleOption("emuScale", ["auto", "1x", "2x", "3x", "4x"]) },
                { key: "emuBackend", text: qsTr("Graphics mode"), subtitle: qsTr("Automatic is best; try the other if the picture is wrong"),
                  detail: toggles.emuBackend || "Auto", action: () => page.toggleOption("emuBackend", ["auto", "vulkan", "opengl"]) },
                { key: "widescreen", text: qsTr("Widescreen"), subtitle: qsTr("Fills a modern TV, in games that allow it"),
                  detail: toggles.widescreen ? qsTr("On") : qsTr("Off"), action: () => page.toggleOption("widescreen") },
                { key: "shader", text: qsTr("Screen look"), subtitle: qsTr("Make it look like an old TV (CRT) or handheld screen (LCD)"),
                  detail: toggles.shader || "Off", action: () => page.toggleOption("shader", ["auto", "crt", "lcd", "sharp"]) }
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
        rowHeight: 88
        items: page.menuItems
    }

    // On-Screen Keyboard overlay for Launch Args / Env Vars
    Rectangle {
        visible: keyboard.visible
        z: 10
        anchors.fill: parent
        color: Theme.fade(Theme.scrim, 0.85)
    }
    Rectangle {
        visible: keyboard.visible
        z: 11
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 }
        width: Math.min(parent.width - 80, 1100)
        height: 84
        radius: Theme.pill(84)
        color: Theme.background
        border.color: Theme.accent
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

    OptionsSheet { id: sheet; parent: page; anchors.fill: parent; returnFocus: menu }
}
