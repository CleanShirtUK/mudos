import QtQuick
import Mudos

SubPage {
    id: page
    title: "Controllers"
    hints: [{ button: "a", text: "Select" }, { button: "b", text: "Back" }]

    readonly property var pads: Gamepad.controllers.slice()
        .sort((a, b) => (a.player < 0 ? 99 : a.player) - (b.player < 0 ? 99 : b.player))
    property var profiles: (shell && shell.gamepadProfiles) ? shell.gamepadProfiles : []

    // Face buttons by name or by position (F13).
    property string buttons: "names"
    Component.onCompleted: {
        if (shell) shell.loadGamepadProfiles()
        Backend.call("gamepad.buttons", {}, (r, err) => { if (!err && r) page.buttons = r.mode })
    }
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "gamepad.changed" && params && params.profiles)
                page.profiles = params.profiles
            if (method === "gamepad.buttonsChanged" && params)
                page.buttons = params.mode
        }
    }

    readonly property var allRows: {
        const rows = []
        for (const c of page.pads) {
            rows.push({
                kind: "pad",
                pad: c,
                text: c.name,
                subtitle: c.wired ? "Wired or charging" : (c.battery >= 0 ? "Battery " + c.battery + "%" : "Wireless"),
                detail: c.player >= 0 ? "Player " + (c.player + 1) : "Connected",
                action: () => Gamepad.rumble(300),
            })
        }
        if (page.pads.length === 0) {
            rows.push({
                kind: "empty",
                text: "No controllers connected",
                subtitle: "Put a Bluetooth controller in pairing mode or plug in USB",
                detail: "",
                action: () => {},
            })
        }
        rows.push({
            kind: "buttons",
            text: "Buttons",
            subtitle: page.buttons === "names" ? "A is A, whatever the controller" : "Where the game's console had them",
            detail: page.buttons === "names" ? "Match the names" : "Match the positions",
            action: () => Backend.call("gamepad.setButtons", { mode: page.buttons === "names" ? "positions" : "names" },
                                       (r, err) => { if (err) shell.toast(err, "bad"); else page.buttons = r.mode }),
        })
        rows.push({
            kind: "add",
            text: "+ Add gamepad profile",
            subtitle: "Create a custom keyboard & mouse control scheme",
            detail: "New",
            action: () => shell.push(Qt.resolvedUrl("GamepadProfileEditor.qml"), {
                shell: shell,
                isNew: true,
                onSaved: () => shell.loadGamepadProfiles(),
            }),
        })
        for (const p of page.profiles) {
            const prof = p
            rows.push({
                kind: "profile",
                profile: prof,
                text: prof.name,
                subtitle: prof.builtin
                    ? (prof.description || "Built-in profile")
                    : ("Custom profile · LS " + (prof.leftStick || "wasd").toUpperCase() + ", RS " + (prof.rightStick || "mouse").toUpperCase()),
                detail: prof.builtin ? "Built-in" : "Edit",
                action: () => {
                    if (prof.builtin) {
                        shell.toast(prof.name + " is built-in. Use '+ Add gamepad profile' to customize.", "info")
                    } else {
                        shell.push(Qt.resolvedUrl("GamepadProfileEditor.qml"), {
                            shell: shell,
                            initialProfile: prof,
                            isNew: false,
                            onSaved: () => shell.loadGamepadProfiles(),
                        })
                    }
                },
            })
        }
        return rows
    }

    readonly property var selectedRow: allRows[list.currentIndex] || null
    asideMinHeight: Math.min(list.contentHeight, page.height - 200)
    aside: {
        const r = selectedRow
        if (!r) return null
        if (r.kind === "pad") {
            const pad = r.pad
            return {
                title: pad.name,
                about: pad.player >= 0 ? "Player " + (pad.player + 1) + ": games see it as that player's controller."
                                       : "Connected, but not playing: no player slot is free.",
                facts: [
                    { label: "Player", value: pad.player >= 0 ? String(pad.player + 1) : "None" },
                    { label: "Connection", value: pad.wired ? "Wired or charging" : "Wireless" },
                    { label: "Battery", value: pad.battery >= 0 ? pad.battery + "%" : "Not reported",
                      tone: !pad.wired && pad.battery >= 0 && pad.battery <= 15 ? "bad" : "" },
                ],
                note: "Press A to rumble and identify this controller.",
            }
        }
        if (r.kind === "buttons") {
            return {
                title: "Buttons",
                about: "Match the names: a game's A is your controller's A, whatever the controller. "
                     + "Match the positions: a game's buttons sit where its own console had them, so a "
                     + "Nintendo game's A is the right-hand button (B on an Xbox controller).",
                facts: [{ label: "Now", value: page.buttons === "names" ? "Match the names" : "Match the positions" }],
                note: "Applies to NES, SNES, Game Boy, DS, GameCube, Wii and Switch games from their next start. Press A to switch.",
            }
        }
        if (r.kind === "profile") {
            const p = r.profile
            return {
                title: p.name,
                about: p.description || "Custom keyboard & mouse mapping profile available in the Guide menu and per-game options.",
                facts: [
                    { label: "Type", value: p.mode === "gamepad" ? "Native Gamepad" : "KB/M Emulation" },
                    { label: "Left stick", value: p.mode === "gamepad" ? "Native" : (p.leftStick || "wasd") },
                    { label: "Right stick", value: p.mode === "gamepad" ? "Native" : (p.rightStick || "mouse") },
                ],
                note: p.builtin ? "Built-in profile. Cycle through profiles anytime in the Guide menu."
                                : "Press A to edit bindings or delete this profile.",
            }
        }
        return {
            title: "Gamepad Mode Profiles",
            about: "Choose between native Gamepad, generic KB/M Emulation, or create custom profiles for specific PC games.",
            note: "Assign a default profile per game under Game Details › More › Gamepad mode.",
        }
    }

    MenuList {
        id: list
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        clip: true
        focus: true
        items: page.allRows
    }
}
