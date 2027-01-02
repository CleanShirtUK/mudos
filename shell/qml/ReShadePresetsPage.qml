import QtQuick
import Mudos

// Per-game ReShade preset browser: lists installed presets and searches
// public GameBanana / GitHub repositories for downloadable ReShade filters.
SubPage {
    id: page
    title: qsTr("ReShade filters")
    property string gameId: ""
    property string gameTitle: ""
    property var installed: []
    property string activeId: ""
    property var results: []
    property bool searching: false
    property string searchError: ""
    property string query: ""
    property string typed: ""
    signal changed()

    hints: [{ button: "a", text: qsTr("Select") }, { button: "x", text: qsTr("Search") }, { button: "b", text: qsTr("Back") }]

    Keys.onPressed: (event) => {
        if (kb.visible) return
        if (event.key === Buttons.x) {
            page.handleKey("x")
            event.accepted = true
        }
    }

    onGameIdChanged: if (gameId) {
        page.loadInstalled()
        page.runSearch(page.query)
    }

    function openSearch() {
        page.typed = page.query
        kb.visible = true
        kb.forceActiveFocus()
    }

    function loadInstalled() {
        Backend.call("framegen.gamePresets", { gameId: page.gameId }, (r, err) => {
            if (page.answered(err) && r) {
                page.installed = r.presets || []
                page.activeId = r.active || ""
            }
        })
    }

    function runSearch(text) {
        page.query = text || ""
        page.searching = true
        page.searchError = ""
        Backend.call("framegen.searchPresets", { gameId: page.gameId, query: page.query }, (r, err) => {
            page.searching = false
            if (err) {
                page.searchError = String(err)
                return
            }
            page.results = (r && r.presets) || []
        })
    }

    function installFile(preset, file) {
        Busy.run("reshade:" + preset.id, qsTr("Installing…"), "framegen.installPreset", {
            gameId: page.gameId,
            presetId: preset.id,
            fileUrl: file.url,
            fileName: file.name,
            name: preset.name,
            source: preset.source || "gamebanana"
        }, r => {
            const applied = (r && r.applied) ? r.applied.length : 0
            const skipped = (r && r.skipped) ? r.skipped.length : 0
            const msg = skipped > 0
                ? qsTr("Applied %1 (%2 effects, %3 skipped)").arg(preset.name).arg(Format.number(applied)).arg(Format.number(skipped))
                : qsTr("Applied %1 (%2 effects)").arg(preset.name).arg(Format.number(applied))
            page.shell.toast(msg, "good")
            page.loadInstalled()
            page.changed()
        })
    }

    function setActive(presetId) {
        Busy.run("reshade-active", qsTr("Updating…"), "framegen.setGamePreset", {
            gameId: page.gameId, presetId: presetId
        }, r => {
            if (!r) return
            page.installed = r.presets || []
            page.activeId = r.active || ""
            page.changed()
        })
    }

    function removePreset(presetId) {
        Busy.run("reshade-rm:" + presetId, qsTr("Removing…"), "framegen.removePreset", {
            gameId: page.gameId, presetId: presetId
        }, r => {
            if (!r) return
            page.installed = r.presets || []
            page.activeId = r.active || ""
            page.shell.toast(qsTr("Preset removed"), "info")
            page.changed()
        })
    }

    function handleKey(button) {
        if (button === "x") {
            page.openSearch()
            return true
        }
        return false
    }

    Component.onCompleted: {
        if (page.gameId) {
            page.loadInstalled()
            page.runSearch("")
        }
    }

    aside: menu.selected && menu.selected.panel ? menu.selected.panel : ({
        title: qsTr("ReShade filters"),
        about: page.gameTitle ? qsTr("Public ReShade presets for %1, run through MAKO Shaders (vkBasalt).").arg(page.gameTitle) : qsTr("Public ReShade presets run through MAKO Shaders (vkBasalt)."),
        note: page.searching ? qsTr("Searching GameBanana and GitHub…") : page.searchError || qsTr("Press X to search by name.")
    })

    MenuList {
        id: menu
        focus: !kb.visible
        width: page.listWidth
        height: page.area.height
        items: {
            const rows = []
            if (page.activeId) {
                rows.push({
                    key: "clear",
                    text: qsTr("Turn off active preset"),
                    value: qsTr("Off"),
                    action: () => page.setActive("")
                })
            }
            for (let i = 0; i < page.installed.length; i++) {
                const p = page.installed[i]
                const isOn = p.id === page.activeId
                rows.push({
                    key: "inst:" + p.id,
                    text: p.name || p.id,
                    inUse: isOn,
                    value: isOn ? qsTr("✓ On") : qsTr("Saved"),
                    detail: isOn ? qsTr("On") : qsTr("Saved"),
                    busy: Busy.text("reshade-rm:" + p.id) || (isOn ? Busy.text("reshade-active") : ""),
                    panel: {
                        title: p.name || p.id,
                        about: p.source ? qsTr("Source: %1").arg(p.source) : "",
                        options: [
                            { value: "use", text: isOn ? qsTr("Disable preset") : qsTr("Use preset") },
                            { value: "remove", text: qsTr("Remove preset") }
                        ],
                        current: "",
                        pick: v => {
                            if (v === "use") page.setActive(isOn ? "" : p.id)
                            else if (v === "remove") page.removePreset(p.id)
                        }
                    }
                })
            }
            rows.push({
                key: "search",
                text: page.query ? qsTr("Search: %1").arg(page.query) : qsTr("Search presets…"),
                value: page.searching ? qsTr("Searching…") : qsTr("%1 found").arg(Format.number(page.results.length)),
                action: () => page.openSearch()
            })
            for (let j = 0; j < page.results.length; j++) {
                const r = page.results[j]
                const files = r.files || []
                if (!files.length) continue
                rows.push({
                    key: "res:" + r.id,
                    text: r.name || r.id,
                    value: r.source || "",
                    busy: Busy.text("reshade:" + r.id),
                    panel: {
                        title: r.name || r.id,
                        about: (r.author ? qsTr("By %1. ").arg(r.author) : "") + (r.summary || ""),
                        options: files.map((f, idx) => ({ value: idx, text: f.name })),
                        current: "",
                        pick: idx => {
                            const f = files[idx]
                            if (f) page.installFile(r, f)
                        }
                    }
                })
            }
            return rows
        }
    }
    Rectangle {
        visible: kb.visible
        anchors.fill: parent
        z: 50
        color: Theme.scrim
    }
    Rectangle {
        visible: kb.visible
        z: 55
        anchors { horizontalCenter: parent.horizontalCenter; bottom: kb.top; bottomMargin: 24 - kb.height * (1 - kb.scale) }
        width: Math.min(parent.width - 120, 1100)
        height: 84
        radius: Theme.pill(84)
        color: Theme.background
        border.color: Theme.hard ? Theme.text : Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: page.typed ? page.typed + "▏" : qsTr("Search ReShade presets")
            color: page.typed ? Theme.text : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            elide: Text.ElideLeft
        }
    }
    OnScreenKeyboard {
        id: kb
        visible: false
        z: 60
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 40 }
        scale: Math.min(1, page.width / width)
        transformOrigin: Item.Bottom
        function close() { visible = false; menu.forceActiveFocus() }
        onTyped: (text) => page.typed = page.typed + text
        onBackspace: page.typed = page.typed.slice(0, -1)
        onEnter: { close(); page.runSearch(page.typed) }
        onClosed: close()
    }
}
