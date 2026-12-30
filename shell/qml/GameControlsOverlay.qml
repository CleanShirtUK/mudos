import QtQuick
import Mudos

FocusScope {
    id: root
    property var shell
    property string gameTitle
    property bool editing: false
    // Which page is open over the sheet: "remap" (buttons, triggers, sticks),
    // "layout" (gyro, trackpads, paddles), "kbm" (keyboard and mouse),
    // "steam" (Steam layouts), "controllers".
    property string page: ""
    readonly property bool hasExtras: Gamepad.controllers.some(p => p.gyro || (p.touchpads || 0) > 0 || (p.paddles || 0) > 0)
    property bool saving: false
    property string savingMode: ""      // which of its rows is being saved
    readonly property var profile: shell.activeGamepadProfile
    readonly property bool blade: Theme.layout === "blades"
    // What the last action came to, on the sheet itself: a toast alone can be
    // missed, and the Guide is where the player is looking.
    property string note: ""
    property bool noteBad: false
    function say(text, bad) { note = text || ""; noteBad = !!bad }
    signal closed()

    function focusMenu() { menu.forceActiveFocus() }
    function saveMode(mode) {
        if (saving) return
        saving = true
        savingMode = mode
        Backend.call("gamepad.setGame", {gameId: shell.runningId, mode: mode}, (result, error) => {
            saving = false
            if (error) { say(error, true); shell.toast(error, "bad"); return }
            say("")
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
        // Flush with the screen's top, left and foot like every guide sheet
        // (FB-02); the gap stays only on the right, beside the game. Liquid's
        // sheets float (SideSheet): the same gap all round.
        readonly property bool floats: Theme.surfaceStyle.material === "liquid"
        anchors.fill: parent
        anchors.margins: floats ? 24 : 0
        anchors.rightMargin: floats ? 24 : root.blade ? 30 : 40
        visible: !root.editing
        bladeForm: "guide"
        bladeLabel: "Controls"
        bladeHeader: 196   // the title and the profile's name, inside the band
        readonly property int leftInset: root.blade ? 72 : 52
        readonly property int rightInset: root.blade ? bladeRightInset : 65
        Text {
            id: title
            x: panel.leftInset; y: 34
            text: qsTr("Controls")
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
            x: title.x; y: root.blade ? 220 : 180
            width: Math.min(550, parent.width * 0.31)
            height: noteText.y - y - 16
            onBlade: root.blade
            curveRef: root.blade ? panel : null
            items: root.shell.managedLauncherRunning ? [
                {text: qsTr("Launcher keyboard and mouse controls"), enabled: false}
            ] : [
                {text: qsTr("Remap gamepad"), subtitle: qsTr("Buttons, triggers and sticks"),
                 enabled: !root.saving,
                 action: () => { root.page = "remap"; root.editing = true }},
                {text: qsTr("Switch controller type"), subtitle: qsTr("Until you close the game"), action: () => root.shell.cycleGamepadMode()},
                {text: qsTr("Use this mode for this game"), enabled: !root.saving && !!root.profile,
                 busy: root.saving && root.savingMode !== "default" ? qsTr("Saving…") : "",
                 action: () => {
                     if (!root.profile.id.startsWith("game:")) root.saveMode(root.profile.id)
                 }, subtitle: root.profile && root.profile.id.startsWith("game:") ? qsTr("Custom mapping already saved") : ""},
                {text: qsTr("Gyro, trackpads and paddles"),
                 enabled: !root.saving && root.hasExtras,
                 subtitle: root.hasExtras ? qsTr("Motion aim, touchpads and back buttons") : qsTr("Not supported by this controller"),
                 action: () => { root.page = "layout"; root.editing = true }},
                {text: qsTr("Shared controls"), enabled: !root.saving && root.shell.runningId.startsWith("steam:"),
                 subtitle: root.shell.runningId.startsWith("steam:") ? qsTr("Made by other Steam players") : qsTr("For Steam games"),
                 action: () => { root.page = "steam"; root.editing = true }},
                {text: qsTr("Edit keyboard and mouse mapping"), enabled: !root.saving,
                 action: () => { root.page = "kbm"; root.editing = true }},
                {text: qsTr("Use the recommended mode"), enabled: !root.saving,
                 busy: root.saving && root.savingMode === "default" ? qsTr("Saving…") : "", action: () => root.saveMode("default")},
                {text: qsTr("Controllers"), subtitle: qsTr("Button names, profiles and players"),
                 enabled: !root.saving, action: () => { root.page = "controllers"; root.editing = true }}
            ]
        }
        Text {   // what the last action came to (an error stays until the next one)
            id: noteText
            x: menu.x
            width: menu.width
            y: parent.height - (root.blade ? panel.bladeFooter : 100) - Math.max(height, 1) - 22
            visible: text !== ""
            text: root.note
            wrapMode: Text.WordWrap
            maximumLineCount: 4
            elide: Text.ElideRight
            color: root.noteBad ? (root.blade ? "#86291e" : Theme.bad) : (root.blade ? "#1a2024" : Theme.text)
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
        }
        ControllerMap {
            anchors { left: menu.right; leftMargin: 40; right: parent.right; rightMargin: panel.rightInset
                      top: parent.top; topMargin: root.blade ? 220 : 155
                      bottom: parent.bottom; bottomMargin: root.blade ? panel.bladeFooter + 24 : 100 }
            profile: root.profile
            onBlade: root.blade
        }
        HintBar {   // on Blades, in the foot band's left end, clear of the curved edge
            pill: !root.blade
            anchors { bottom: parent.bottom; bottomMargin: root.blade ? Math.round((panel.bladeFooter - height) / 2) : 35
                      right: root.blade ? undefined : parent.right; rightMargin: panel.rightInset
                      left: root.blade ? parent.left : undefined; leftMargin: panel.leftInset }
            hints: [{button: "a", text: qsTr("Select")}, {button: "b", text: qsTr("Back")}]
        }
    }
    Loader {
        anchors.fill: parent
        active: root.editing
        focus: active
        sourceComponent: (root.page === "layout" || root.page === "remap") ? layoutEditor : root.page === "steam" ? steamLayouts
                       : root.page === "controllers" ? controllers : kbmEditor
    }
    Component {
        id: kbmEditor
        GamepadProfileEditor {
            shell: root.shell
            gameId: root.shell.runningId
            gameTitle: root.gameTitle
            initialProfile: root.profile && root.profile.mode === "kbm" ? root.profile
                            : root.shell.gamepadProfiles.find(profile => profile.id === "kbm")
            onSaved: result => root.shell.rememberGameControls(result)
            onClose: () => { root.editing = false; Qt.callLater(root.focusMenu) }
        }
    }
    Component {
        id: layoutEditor
        GameLayoutEditor {
            shell: root.shell
            gameId: root.shell.runningId
            gameTitle: root.gameTitle
            initialProfile: root.profile
            section: root.page === "remap" ? "buttons" : "extras"
            onSaved: result => root.shell.rememberGameControls(result)
            onClose: () => { root.editing = false; Qt.callLater(root.focusMenu) }
        }
    }
    Component {
        id: steamLayouts
        GameLayoutsPage {
            shell: root.shell
            gameId: root.shell.runningId
            gameTitle: root.gameTitle
            onSaved: result => root.shell.rememberGameControls(result)
            onClose: () => { root.editing = false; Qt.callLater(root.focusMenu) }
        }
    }
    Component {   // System › Controllers, over the game; its profile editor opens over it
        id: controllers
        FocusScope {
            id: controllersScope
            focus: true
            property var editorProps: null
            ControllersPage {
                anchors.fill: parent
                visible: !controllersScope.editorProps
                focus: !controllersScope.editorProps
                shell: root.shell
                openEditor: props => { controllersScope.editorProps = props }
                onClose: () => { root.editing = false; Qt.callLater(root.focusMenu) }
            }
            Loader {
                anchors.fill: parent
                active: !!controllersScope.editorProps
                focus: active
                sourceComponent: GamepadProfileEditor {
                    shell: root.shell
                    readonly property var props: controllersScope.editorProps || ({})
                    isNew: !!props.isNew
                    initialProfile: props.initialProfile || null
                    onSaved: () => root.shell.loadGamepadProfiles()
                    onClose: () => { controllersScope.editorProps = null }
                }
            }
        }
    }
}
