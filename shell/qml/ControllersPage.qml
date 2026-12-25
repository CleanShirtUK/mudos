import QtQuick
import QtQuick.Controls
import Mudos

SubPage {
    id: page
    title: qsTr("Controllers")
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

    readonly property var pads: Gamepad.controllers.slice()
        .sort((a, b) => (a.player < 0 ? 99 : a.player) - (b.player < 0 ? 99 : b.player))
    property var profiles: (shell && shell.gamepadProfiles) ? shell.gamepadProfiles : []
    // Opens the profile editor: pushed on Home's stack here; the Guide, which
    // shows this page over a game, opens it over itself instead.
    property var openEditor: props => shell.push(Qt.resolvedUrl("GamepadProfileEditor.qml"),
                                                 Object.assign({ shell: shell, onSaved: () => shell.loadGamepadProfiles() }, props))
    property var onClose: () => shell.pop()
    onBack: function() { onClose(); return true }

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

    // Pairing a Bluetooth controller: the console searches, and pairs the
    // first one that asks, while this is on; it stops when the page goes.
    property bool pairing: false
    property string pairingText: ""
    property int search: 0           // an answer to an earlier search is not this one's
    function setPairing(on) {
        if (on === page.pairing) return
        const mine = ++page.search
        page.pairing = on
        page.pairingText = on ? qsTr("Searching…") : ""
        Backend.call("system.bluetoothAutoPair", { active: on, owner: "page" }, (r, err) => {
            if (!on || mine !== page.search || !page.pairing || (!err && r && r.active !== false)) return
            page.stopped(err ? qsTr("Mudos can't search for controllers now. Plug yours in with a cable.") : "")
        })
    }
    function stopped(why) {
        page.pairing = false
        page.pairingText = ""       // it went on saying "Searching…"
        page.shell.toast(why || qsTr("Bluetooth is not working here. Plug the controller in with a cable."), "bad")
    }
    // Under another page nobody sees it searching, or what it found.
    StackView.onDeactivated: setPairing(false)
    Component.onDestruction: setPairing(false)
    Connections {
        target: Backend
        function onConnectedChanged() { if (!Backend.connected && page.pairing) page.stopped(qsTr("Mudos stopped searching. Try again.")) }
        function onNotification(method, params) {
            if (!page.pairing || !params) return
            if (method === "bluetooth.searchStopped") { page.stopped(""); return }
            if (method === "bluetooth.pairing") page.pairingText = qsTr("Connecting to %1…").arg(params.name)
            else if (method === "bluetooth.pairFailed") page.pairingText = qsTr("Couldn't connect, still searching…")
            else if (method === "bluetooth.paired") {
                page.shell.toast(qsTr("%1 is paired").arg(params.name), "good")
                page.setPairing(false)
            }
        }
    }

    // Plain names for what a stick does (as the editor's).
    function stickText(v) {
        return ({ wasd: qsTr("W A S D keys"), mouse: qsTr("Mouse"), arrows: qsTr("Arrow keys"),
                  scroll: qsTr("Mouse wheel"), none: qsTr("Nothing") })[v] || v
    }

    readonly property var allRows: {
        const rows = []
        for (const c of page.pads) {
            rows.push({
                kind: "pad",
                pad: c,
                text: c.name,
                subtitle: c.wired ? qsTr("Wired or charging") : c.battery >= 0 ? qsTr("Battery %1%").arg(Format.number(c.battery)) : qsTr("Wireless"),
                detail: c.player >= 0 ? qsTr("Player %1").arg(Format.number(c.player + 1)) : qsTr("Connected"),
                action: () => Gamepad.rumble(300),
            })
        }
        rows.push({
            kind: "pair",
            text: page.pairing ? qsTr("Stop searching") : qsTr("Pair a controller"),
            detail: page.pairingText,
            action: () => page.setPairing(!page.pairing),
        })
        rows.push({
            kind: "buttons",
            text: qsTr("A and B in Nintendo games"),
            detail: page.buttons === "names" ? qsTr("By letter") : qsTr("By position"),
            busy: Busy.text("buttons"),
            action: () => Busy.run("buttons", qsTr("Changing…"), "gamepad.setButtons", { mode: page.buttons === "names" ? "positions" : "names" },
                                   r => page.buttons = r.mode),
        })
        rows.push({ heading: qsTr("Playing keyboard and mouse games") })
        // Mudos's own plain controller is no set of keys: nothing to see or change.
        for (const p of page.profiles.filter(p => !(p.builtin && p.mode === "gamepad"))) {
            const prof = p
            if (prof.mode === "gamepad") {
                // One of the player's own, from before: the editor makes keyboard
                // and mouse controls only, and would lose what it is.
                rows.push({
                    kind: "plain", profile: prof, text: prof.name, detail: qsTr("Delete"), danger: true,
                    busy: Busy.text("profile:" + prof.id),
                    action: () => confirm.ask(qsTr("Delete %1?").arg(prof.name), qsTr("Games that use it go back to the usual controls."), qsTr("Delete"),
                        () => Busy.run("profile:" + prof.id, qsTr("Deleting…"), "gamepad.deleteProfile", { id: prof.id }, () => page.shell.loadGamepadProfiles())),
                })
                continue
            }
            rows.push({
                kind: "profile",
                profile: prof,
                text: prof.builtin ? qsTr("Keyboard and mouse") : prof.name,
                detail: prof.builtin ? qsTr("Make your own from this") : qsTr("Change"),
                // One that came with Mudos stays as it is: A starts a copy.
                action: () => prof.builtin
                    ? page.openEditor({ initialProfile: Object.assign({}, prof, { id: "", name: qsTr("My controls") }), isNew: true })
                    : page.openEditor({ initialProfile: prof, isNew: false }),
            })
        }
        return rows
    }

    readonly property var selectedRow: allRows[list.currentIndex] || null
    aside: {
        const r = selectedRow
        if (!r) return null
        if (r.kind === "pad") {
            const pad = r.pad
            return {
                title: pad.name,
                about: pad.player >= 0 ? qsTr("Games use this controller for player %1. Press A to make it shake.").arg(Format.number(pad.player + 1))
                                       : qsTr("All player places are taken. Press A to make it shake."),
            }
        }
        if (r.kind === "pair") {
            return {
                title: qsTr("Pair a controller"),
                about: qsTr("For a wireless (Bluetooth) controller. Press A, then turn on pairing on the controller:"),
                facts: [
                    { label: qsTr("Xbox"), value: qsTr("Hold the small button on the top edge") },
                    { label: qsTr("PlayStation"), value: qsTr("Hold Create (or Share) and PS") },
                    { label: qsTr("Switch Pro, 8BitDo"), value: qsTr("Hold the small button on the top edge") },
                ],
            }
        }
        if (r.kind === "buttons") {
            return {
                title: qsTr("A and B in Nintendo games"),
                about: page.buttons === "names"
                    ? qsTr("By letter: when a game says A, press the button marked A on your controller.")
                    : qsTr("By position: buttons sit where they are on a Nintendo controller. When a game says A, press the button on the right."),
                note: qsTr("Used from the next start of a NES, SNES, Game Boy, DS, GameCube, Wii or Switch game."),
            }
        }
        if (r.kind === "plain") return {
            title: r.profile.name,
            about: qsTr("The game sees your controller as a controller, not as a keyboard and mouse. Choose it for a game with the Guide button while you play."),
        }
        if (r.kind === "profile") {
            const p = r.profile
            return {
                title: p.name,
                about: qsTr("For games made for a keyboard and mouse: your controller presses the keys. Choose it for a game with the Guide button while you play."),
                facts: [
                    { label: qsTr("Left stick"), value: page.stickText(p.leftStick || "wasd") },
                    { label: qsTr("Right stick"), value: page.stickText(p.rightStick || "mouse") },
                ],
            }
        }
        return null
    }

    MenuList {
        id: list
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: page.listWidth
        focus: true
        items: page.allRows
    }
    ConfirmDialog { id: confirm; parent: page; anchors.fill: parent; returnFocus: list }
}
