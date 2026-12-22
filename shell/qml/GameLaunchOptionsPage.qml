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
    title: (gameTitle ? gameTitle + " — " : "") + "Launch options"

    property var opts: ({ proton: "", effectiveProton: null, launchArgs: "", env: ({}), toggles: ({}), installed: [] })
    property var tuning: null
    property string editingField: ""   // "args" | "env"
    property string typed: ""

    readonly property bool isPcGame: !["romm", "emulation", "kyty_ps5"].includes(provider)
    hints: keyboard.visible ? [] : [{ button: "a", text: "Change" }, { button: "b", text: "Back" }]

    property bool tuningLoaded: false
    loading: !loaded || !tuningLoaded   // P8: dots until both first answers arrive
    onRetry: () => refresh()
    function refresh() {
        Backend.call("runners.game", { gameId: page.gameId }, (r, err) => {
            if (page.answered(err || (r ? "" : qsTr("no answer")))) page.opts = r
        })
        Backend.call("tuning.forGame", { gameId: page.gameId }, (r, err) => {
            if (!err) { page.tuning = r || null; page.tuningLoaded = true }
            else if (!page.tuningLoaded) page.loadError = String(err)
        })
    }
    Component.onCompleted: refresh()

    function savePatch(patch, toastMsg) {
        const params = Object.assign({ gameId: page.gameId }, patch)
        Backend.call("runners.setGame", params, (r, err) => {
            if (err) page.shell.toast(err, "bad")
            else {
                page.opts = r
                if (toastMsg) page.shell.toast(toastMsg, "good")
            }
        })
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
            savePatch({ launchArgs: text }, text ? "Launch arguments saved" : "Launch arguments cleared")
        } else if (page.editingField === "env") {
            if (!text) return
            const eq = text.indexOf("=")
            if (eq <= 0) {
                page.shell.toast("Use KEY=VALUE format (e.g. PROTON_ENABLE_WAYLAND=1)", "warn")
                return
            }
            const k = text.slice(0, eq).trim()
            const v = text.slice(eq + 1).trim()
            const env = Object.assign({}, page.opts.env || {})
            env[k] = v
            savePatch({ env: env }, "Added " + k + "=" + v)
        }
    }

    function toggleOption(key, values) {
        const cur = (page.opts.toggles || {})[key]
        let next
        if (values && values.length) {
            const idx = values.indexOf(cur)
            next = values[(idx + 1) % values.length]
        } else {
            next = !cur
        }
        const toggles = Object.assign({}, page.opts.toggles || {})
        if (next === false || next === "" || next === "auto") delete toggles[key]
        else toggles[key] = next
        savePatch({ toggles: toggles })
    }

    asideMinHeight: 540
    aside: {
        const eff = page.opts.effectiveProton
        const facts = []
        if (page.isPcGame)
            facts.push({ label: "Proton", value: page.opts.proton || (eff ? "Default (" + eff.name + ")" : "Automatic") })
        facts.push({ label: "Launch arguments", value: page.opts.launchArgs || "None" })
        const envKeys = Object.keys(page.opts.env || {})
        facts.push({ label: "Settings for the game", value: envKeys.length ? envKeys.length + " set" : "None" })
        if (page.tuning && page.tuning.umuId)
            facts.push({ label: "Community fix", value: (page.tuning.hasFix ? "Used · " : "None yet · ") + page.tuning.umuId,
                         tone: page.tuning.hasFix ? "good" : "" })
        return ({
            title: "How it starts",
            about: "Custom launch arguments support plain flags (e.g. -dx11 --fullscreen) or Steam-style wrappers (MANGOHUD=1 %command% --windowed).",
            facts: facts,
            note: "Changes apply after a restart."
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
                text: "Use the recommended settings",
                subtitle: t.recommended.label,
                detail: "Preset",
                action: () => Backend.call("tuning.applyRecommended", { gameId: page.gameId }, (r, err) => {
                    if (err) page.shell.toast(err, "bad")
                    else { page.refresh(); page.shell.toast("Preset saved. Applies after a restart.", "good") }
                })
            })
        }

        // 2. Proton version selector (F4 — PC/Windows games)
        if (page.isPcGame) {
            const eff = page.opts.effectiveProton
            items.push({
                text: "Proton version",
                subtitle: page.opts.proton ? "Chosen for this game" : "The default" + (eff ? " (" + eff.name + ")" : ""),
                detail: page.opts.proton || "Default",
                action: () => {
                    const choices = [{ value: "", text: "The default", detail: eff ? eff.name : "Automatic" }]
                    for (const r of (page.opts.installed || []))
                        choices.push({ value: r.id, text: r.name, detail: r.source })
                    sheet.title = "Select Proton Version"
                    sheet.rows = [{
                        label: "Proton version",
                        current: page.opts.proton || "",
                        choices: choices,
                        pick: (v) => page.savePatch({ proton: v }, v ? "Proton set to " + v : "Using global default Proton")
                    }, {
                        label: "Get a newer Proton…",
                        action: () => page.shell.push(Qt.resolvedUrl("RunnersPage.qml"), { shell: page.shell })
                    }]
                    sheet.show()
                }
            })
        }

        // 3. Custom Launch Arguments (F4 — ALL games)
        items.push({
            text: "Launch arguments",
            subtitle: page.opts.launchArgs || "For advanced fixes a game's community suggests (e.g. -dx11)",
            detail: page.opts.launchArgs ? "Edit" : "None",
            action: () => page.openOsk("args", page.opts.launchArgs || "")
        })

        // 4. Environment Variables (F4 — ALL games)
        const envObj = page.opts.env || {}
        const envKeys = Object.keys(envObj)
        items.push({
            text: "Add a setting (advanced)",
            subtitle: envKeys.length ? envKeys.map(k => k + "=" + envObj[k]).join("  ·  ") : "An environment variable, as NAME=value, a fix guide may ask for",
            detail: envKeys.length ? String(envKeys.length) : "Add",
            action: () => page.openOsk("env", "")
        })
        for (const k of envKeys) {
            items.push({
                text: k + "=" + envObj[k],
                subtitle: "Press A to remove it",
                detail: "Remove",
                action: () => {
                    const copy = Object.assign({}, page.opts.env || {})
                    delete copy[k]
                    page.savePatch({ env: copy }, "Removed " + k)
                }
            })
        }

        // 5. Common Runner Options (F3)
        if (page.isPcGame) {
            items.push(
                { text: "Wayland window", subtitle: "Can look sharper and run smoother; not every game likes it",
                  detail: toggles.wayland ? "On" : "Off", action: () => page.toggleOption("wayland") },
                { text: "HDR", subtitle: "Brighter highlights on an HDR TV, for games that support it",
                  detail: toggles.hdr ? "On" : "Off", action: () => page.toggleOption("hdr") },
                { text: "Threading", subtitle: "Automatic is best; change it only if the game stutters or hangs",
                  detail: toggles.sync || "Auto", action: () => page.toggleOption("sync", ["auto", "ntsync", "fsync", "esync", "none"]) },
                { text: "Old-games mode", subtitle: "Try it for an older game that shows a black screen or crashes",
                  detail: toggles.wined3d ? "On" : "Off", action: () => page.toggleOption("wined3d") },
                { text: "Game mode", subtitle: "Asks the system to put this game first",
                  detail: toggles.gamemode ? "On" : "Off", action: () => page.toggleOption("gamemode") },
                { text: "Problem log", subtitle: "Writes a detailed log while it plays, for reporting a problem",
                  detail: toggles.protonLog ? "On" : "Off", action: () => page.toggleOption("protonLog") }
            )
        } else if (["romm", "emulation"].includes(page.provider)) {
            items.push(
                { text: "Sharpness", subtitle: "Draws 3D games at a higher resolution: sharper, but harder work",
                  detail: toggles.emuScale || "Auto", action: () => page.toggleOption("emuScale", ["auto", "1x", "2x", "3x", "4x"]) },
                { text: "Graphics mode", subtitle: "Automatic is best; try the other if the picture is wrong",
                  detail: toggles.emuBackend || "Auto", action: () => page.toggleOption("emuBackend", ["auto", "vulkan", "opengl"]) },
                { text: "Widescreen", subtitle: "Fills a modern TV, in games that allow it",
                  detail: toggles.widescreen ? "On" : "Off", action: () => page.toggleOption("widescreen") },
                { text: "Screen look", subtitle: "Make it look like an old TV (CRT) or handheld screen (LCD)",
                  detail: toggles.shader || "Off", action: () => page.toggleOption("shader", ["auto", "crt", "lcd", "sharp"]) }
            )
        }
        return items
    }

    MenuList {
        id: menu
        anchors { top: parent.top; bottom: parent.bottom; left: parent.left }
        width: page.listWidth
        focus: !keyboard.visible
        rowHeight: 88
        highlightRangeMode: ListView.ApplyRange
        preferredHighlightBegin: 0
        preferredHighlightEnd: height - rowHeight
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
