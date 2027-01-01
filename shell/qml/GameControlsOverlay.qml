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

    readonly property bool custom: !!profile && profile.id.startsWith("game:")
    readonly property bool steamGame: shell.runningId.startsWith("steam:")
    // (Hard-edged they are rows of the in-game menu: TabsGuide, whose list is
    // `list`; what they change opens under them.)
    property var list: null
    Loader {
        id: inPlace
        active: Theme.panes && !!root.list && root.shell.runningId !== "" && !root.shell.managedLauncherRunning
        sourceComponent: ControlRows {
            shell: root.shell
            gameId: root.shell.runningId
            gameTitle: root.gameTitle
            profile: root.profile
            list: root.list
            onSaved: result => root.shell.rememberGameControls(result)
        }
    }
    function placed(name, item) { return inPlace.item ? Object.assign({}, inPlace.item[name], name === "remapRow" ? { about: item.panel.about } : {}) : item }
    readonly property var items: shell.managedLauncherRunning ? [
        row(qsTr("Launcher keyboard and mouse controls"), qsTr("A store's own app is open: the controller works its pointer and keys."), { enabled: false })
    ] : [
        placed("remapRow", row(qsTr("Remap gamepad"), qsTr("Change what the buttons, triggers and sticks do."),
            { enabled: !saving, action: () => { page = "remap"; editing = true } })),
        row(qsTr("Controller type for now"), qsTr("What the game sees until you quit: a gamepad, or a keyboard and mouse."),
            Theme.panes ? {} : { action: () => shell.cycleGamepadMode() }, !Theme.panes ? {} : {
            options: shell.gamepadCycleList().map(p => ({ text: p.name, value: p.id })),
            current: shell.activeGamepadProfileId, pick: id => shell.useGamepadProfile(id) }),
        row(qsTr("Keep this controller type"), qsTr("Saves the controller type you're using now for this game."),
            { enabled: !saving && !!profile && !custom, busy: saving && savingMode !== "default" ? qsTr("Saving…") : "",
              action: () => saveMode(profile.id) }, custom ? { note: qsTr("This game has its own mapping, and it is saved.") } : {}),
        row(qsTr("Use the recommended type"), qsTr("Goes back to the controller type we suggest for this game."),
            { enabled: !saving, busy: saving && savingMode === "default" ? qsTr("Saving…") : "", action: () => saveMode("default") }),
        placed("keysRow", row(qsTr("Edit this game's key mapping"), qsTr("Choose which key or click each button sends in this game."),
            { enabled: !saving, action: () => { page = "kbm"; editing = true } })),
        placed("extrasRow", row(qsTr("Gyro, trackpads and paddles"), qsTr("Motion aim, trackpad actions and back buttons."),
            { enabled: !saving && hasExtras, action: () => { page = "layout"; editing = true } },
            hasExtras ? {} : { note: qsTr("This controller has none of these.") })),
        placed("steamRow", row(qsTr("Steam Input layouts"), qsTr("Use a layout made by you or other Steam players."),
            { enabled: !saving && steamGame, action: () => { page = "steam"; editing = true } },
            steamGame ? {} : { note: qsTr("Only for Steam games.") })),
        row(qsTr("Controllers"), qsTr("Button names, profiles and players."),
            { enabled: !saving, value: qsTr("%1 connected").arg(Format.number(Gamepad.controllers.length)), action: () => { page = "controllers"; editing = true } })
    ]
    function row(text, about, more, panel) {
        return Object.assign({ text: text, panel: Object.assign({ title: text, about: about }, panel || {}) }, more)
    }
    readonly property var aside: menu.selected && menu.selected.panel || ({})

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
        // sheets float (PanelSurface): the same gap all round.
        readonly property bool floats: Theme.surfaceStyle.material === "liquid"
        side: "left"
        anchors.fill: parent
        anchors.margins: floats ? 24 : 0
        anchors.rightMargin: floats ? 24 : flush ? 0 : 40
        visible: !root.editing
        readonly property int leftInset: 52
        readonly property int rightInset: 65
        Text {
            id: title
            x: panel.leftInset; y: 34
            text: qsTr("Controls")
            color: Theme.text
            font.family: Theme.displayFont
            font.pixelSize: Theme.textTitle
        }
        Text {
            x: title.x
            y: title.y + title.height + 4
            text: root.profile ? root.profile.name : ""
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textBody
        }
        MenuList {
            id: menu
            x: title.x; y: 180
            width: Math.min(550, parent.width * 0.31)
            height: noteText.y - 16 - y
            items: root.items
        }
        Text {   // what the last action came to (an error stays until the next one)
            id: noteText
            x: menu.x
            width: menu.width
            y: parent.height - 100 - Math.max(height, 1) - 22
            visible: text !== ""
            text: root.note
            wrapMode: Text.WordWrap
            maximumLineCount: 4
            elide: Text.ElideRight
            color: root.noteBad ? Theme.bad : Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
        }
        Text {   // what the chosen row is for, over the map
            id: aboutText
            anchors { left: menu.right; leftMargin: 40; right: parent.right; rightMargin: panel.rightInset
                      top: parent.top; topMargin: 110 }
            text: [root.aside.about || "", root.aside.note || ""].filter(x => x).join(" ")
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
            horizontalAlignment: Text.AlignHCenter
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        ControllerMap {
            anchors { left: menu.right; leftMargin: 40; right: parent.right; rightMargin: panel.rightInset
                      top: aboutText.bottom; topMargin: 24
                      bottom: parent.bottom; bottomMargin: 100 }
            profile: root.profile
        }
        HintBar {   // on Blades, in the foot band's left end, clear of the curved edge
            seated: true
            anchors { bottom: parent.bottom; bottomMargin: 35
                      right: parent.right; rightMargin: panel.rightInset
                      }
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
