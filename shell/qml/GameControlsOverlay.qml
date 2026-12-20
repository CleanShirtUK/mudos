import QtQuick
import Mudos

FocusScope {
    id: root
    property var shell
    property string gameTitle
    property bool editing: false
    property bool saving: false
    readonly property var profile: shell.activeGamepadProfile
    readonly property bool blade: Theme.layout === "blades"
    signal closed()

    function focusMenu() { menu.forceActiveFocus() }
    function saveMode(mode) {
        if (saving) return
        saving = true
        Backend.call("gamepad.setGame", {gameId: shell.runningId, mode: mode}, (result, error) => {
            saving = false
            if (error) { shell.toast(error, "bad"); return }
            shell.rememberGameControls(result)
        })
    }

    Keys.onPressed: event => {
        if (!editing && Buttons.is(event, Buttons.b)) {
            event.accepted = true
            closed()
        }
    }
    Rectangle { anchors.fill: parent; color: Theme.scrim }
    PanelSurface {
        id: panel
        anchors.fill: parent
        anchors.margins: root.blade ? 30 : 40
        visible: !root.editing
        bladeForm: "guide"
        bladeLabel: "Controls"
        readonly property int leftInset: root.blade ? 72 : 52
        readonly property int rightInset: root.blade ? 96 : 65
        Text {
            id: title
            x: panel.leftInset; y: 34
            text: "Controls"
            color: root.blade ? "white" : Theme.text
            font.family: Theme.displayFont
            font.pixelSize: Theme.textTitle
        }
        Text {
            x: title.x
            y: title.y + title.height + 4
            text: root.profile ? root.profile.name : ""
            color: root.blade ? "white" : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        MenuList {
            id: menu
            x: title.x; y: 180
            width: Math.min(550, parent.width * 0.31)
            height: parent.height - y - 110
            onBlade: root.blade
            curveRef: root.blade ? panel : null
            items: root.shell.managedLauncherRunning ? [
                {text: qsTr("Launcher keyboard and mouse controls"), enabled: false}
            ] : [
                {text: "Switch mode for this session", action: () => root.shell.cycleGamepadMode()},
                {text: "Use this mode for this game", enabled: !root.saving && !!root.profile,
                 action: () => {
                     if (!root.profile.id.startsWith("game:")) root.saveMode(root.profile.id)
                 }, subtitle: root.profile && root.profile.id.startsWith("game:") ? "Custom mapping already saved" : ""},
                {text: "Edit this game's mapping", enabled: !root.saving, action: () => root.editing = true},
                {text: "Use the recommended mode", enabled: !root.saving, action: () => root.saveMode("default")}
            ]
        }
        ControllerMap {
            anchors { left: menu.right; leftMargin: 45; right: parent.right; rightMargin: panel.rightInset
                      top: parent.top; topMargin: 155; bottom: parent.bottom; bottomMargin: root.blade ? 132 : 100 }
            profile: root.profile
            onBlade: root.blade
        }
        HintBar {
            pill: !root.blade
            anchors { bottom: parent.bottom; bottomMargin: 35; right: parent.right; rightMargin: panel.rightInset }
            hints: [{button: "a", text: "Select"}, {button: "b", text: "Back"}]
        }
    }
    Loader {
        anchors.fill: parent
        active: root.editing
        focus: active
        sourceComponent: GamepadProfileEditor {
            shell: root.shell
            gameId: root.shell.runningId
            gameTitle: root.gameTitle
            initialProfile: root.profile && root.profile.mode === "kbm" ? root.profile
                            : root.shell.gamepadProfiles.find(profile => profile.id === "kbm")
            onSaved: result => root.shell.rememberGameControls(result)
            onClose: () => { root.editing = false; Qt.callLater(root.focusMenu) }
        }
    }
}
