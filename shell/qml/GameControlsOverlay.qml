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
    function save(what, method, params) {
        if (saving) return
        saving = true
        savingMode = what
        Backend.call(method, Object.assign({ gameId: shell.runningId }, params), (result, error) => {
            saving = false
            if (error) { say(error, true); shell.toast(error, "bad"); return }
            say("")
            shell.rememberGameControls(result)
        })
    }
    function saveMode(mode) { save(mode, "gamepad.setGame", { mode: mode }) }
    function saveType() { save("type", "gamepad.setGameType", { type: type }) }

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
            keepsType: true
            onSaved: result => root.shell.rememberGameControls(result)
        }
    }
    function placed(name, item) { return inPlace.item ? Object.assign({}, inPlace.item[name]) : item }
    readonly property string type: profile && profile.mode === "kbm" ? "kbm" : "gamepad"
    readonly property string savedType: shell.gameControls && shell.gameControls.profile ? shell.gameControls.profile.mode : type
    // What the game is played with now is what there is to remap.
    readonly property var items: shell.managedLauncherRunning ? [
        row(qsTr("Launcher keyboard and mouse controls"), qsTr("A store's own app is open: the controller works its pointer and keys."), { enabled: false })
    ] : [
        type === "kbm" ? placed("keysRow", row(qsTr("Remap keyboard and mouse"), "", { enabled: !saving, action: () => { page = "kbm"; editing = true } }))
                       : placed("remapRow", row(qsTr("Remap gamepad"), "", { enabled: !saving, action: () => { page = "remap"; editing = true } })),
        row(qsTr("Input type"), "", Theme.panes ? {} : { detail: shell.inputTypeName(type), action: () => shell.cycleGamepadMode() }, !Theme.panes ? {} : {
            options: ["gamepad", "kbm"].map(t => ({ text: shell.inputTypeName(t), value: t })), current: type, pick: t => shell.useInputType(t) }),
        row(qsTr("Set as default for this game"), "",
            { enabled: !saving && type !== savedType, value: "", busy: saving && savingMode === "type" ? qsTr("Saving…") : "", action: () => saveType() }),
    ].concat(shell.gameControls && shell.gameControls.saved ? [
        row(qsTr("Restore game default"), "", { enabled: !saving, busy: saving && savingMode === "default" ? qsTr("Saving…") : "", action: () => askRestore() })
    ] : [], [
        placed("extrasRow", row(qsTr("Gyro, trackpads and paddles"), "",
            { enabled: !saving && hasExtras, detail: hasExtras ? "" : qsTr("Unavailable"), action: () => { page = "layout"; editing = true } })),
        placed("steamRow", row(qsTr("Steam Input layouts"), "",
            { enabled: !saving && steamGame, detail: steamGame ? "" : qsTr("Unavailable"), action: () => { page = "steam"; editing = true } })),
        row(qsTr("Controllers"), "",
            { enabled: !saving, value: qsTr("%1 connected").arg(Format.number(Gamepad.controllers.length)), action: () => { page = "controllers"; editing = true } })
    ])
    property var ask: null             // the in-game menu's own question (TabsGuide); otherwise `question`
    function askRestore() {
        (ask || question.ask)(qsTr("Restore this game's default?"),
            qsTr("The input type goes back to the game's default. Buttons and keys you remapped for this game are removed."),
            qsTr("Restore default"), () => saveMode("default"))
    }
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
            keepsType: true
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
            keepsType: true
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
    ConfirmDialog { id: question; anchors.fill: parent; returnFocus: menu }
}
