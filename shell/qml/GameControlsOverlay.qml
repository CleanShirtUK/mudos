import QtQuick
import Mudos

FocusScope {
    id: root
    property var shell
    property string gameTitle
    property bool editing: false
    property bool saving: false
    // Steam Input layouts for this game (OBS-09): null shows the main menu.
    property var layouts: null
    property bool loadingLayouts: false
    readonly property var profile: shell.activeGamepadProfile
    readonly property var previewProfile: layouts && menu.selected && menu.selected.layout
                                          && menu.selected.layout.bindings ? menu.selected.layout : profile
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

    function openLayouts() {
        if (loadingLayouts) return
        loadingLayouts = true
        Backend.call("gamepad.layouts", {gameId: shell.runningId}, (result, error) => {
            loadingLayouts = false
            if (error) { shell.toast(error, "bad"); return }
            layouts = result
            menu.currentIndex = 1
        })
    }
    function applyLayout(layout) {
        if (saving) return
        saving = true
        Backend.call("gamepad.applyLayout", {gameId: shell.runningId, id: layout.id}, (result, error) => {
            saving = false
            if (error) { shell.toast(error, "bad"); return }
            shell.rememberGameControls(result)
            shell.toast(qsTr("Using %1 for this game").arg(result.applied || layout.name))
            layouts = null
            menu.currentIndex = 0
        })
    }
    function layoutItems() {
        const rows = [{heading: qsTr("Your Steam layouts")}]
        const row = layout => ({
            text: layout.name, layout: layout, enabled: !saving,
            subtitle: layout.source === "community"
                      ? [layout.author, layout.likes ? qsTr("%1 likes").arg(Format.number(layout.likes)) : ""]
                            .filter(part => !!part).join(" · ")
                      : (layout.mode === "kbm" ? layout.description : qsTr("Controller buttons only")),
            action: () => root.applyLayout(layout)
        })
        for (const layout of layouts.own) rows.push(row(layout))
        if (!layouts.own.length) rows.push({text: qsTr("None saved for this game"), enabled: false})
        rows.push({heading: qsTr("Steam Community")})
        for (const layout of layouts.community) rows.push(row(layout))
        if (layouts.communityError) rows.push({text: layouts.communityError, enabled: false})
        else if (!layouts.community.length) rows.push({text: qsTr("No community layouts found"), enabled: false})
        return rows
    }

    Keys.onPressed: event => {
        if (!editing && Buttons.is(event, Buttons.b)) {
            event.accepted = true
            if (layouts) { layouts = null; menu.currentIndex = 0 }
            else closed()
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
        readonly property int rightInset: root.blade ? bladeRightInset : 65
        Text {
            id: title
            x: panel.leftInset; y: 34
            text: root.layouts ? qsTr("Steam layouts") : qsTr("Controls")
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
            items: root.layouts ? root.layoutItems() : root.shell.managedLauncherRunning ? [
                {text: qsTr("Launcher keyboard and mouse controls"), enabled: false}
            ] : [
                {text: qsTr("Switch mode for this session"), action: () => root.shell.cycleGamepadMode()},
                {text: qsTr("Use this mode for this game"), enabled: !root.saving && !!root.profile,
                 action: () => {
                     if (!root.profile.id.startsWith("game:")) root.saveMode(root.profile.id)
                 }, subtitle: root.profile && root.profile.id.startsWith("game:") ? qsTr("Custom mapping already saved") : ""},
                {text: qsTr("Edit this game's mapping"), enabled: !root.saving, action: () => root.editing = true},
                {text: qsTr("Steam layouts for this game"), enabled: !root.saving && !root.loadingLayouts,
                 subtitle: root.loadingLayouts ? qsTr("Looking…") : qsTr("Yours and the Steam Community's"),
                 action: () => root.openLayouts()},
                {text: qsTr("Use the recommended mode"), enabled: !root.saving, action: () => root.saveMode("default")}
            ]
        }
        ControllerMap {
            anchors { left: menu.right; leftMargin: 45; right: parent.right; rightMargin: panel.rightInset
                      top: parent.top; topMargin: 155; bottom: parent.bottom; bottomMargin: root.blade ? 132 : 100 }
            profile: root.previewProfile
            onBlade: root.blade
        }
        HintBar {   // on Blades, in the foot band's left end, clear of the curved edge
            pill: !root.blade
            anchors { bottom: parent.bottom; bottomMargin: root.blade ? Math.round((panel.bladeFooter - height) / 2) : 35
                      right: root.blade ? undefined : parent.right; rightMargin: panel.rightInset
                      left: root.blade ? parent.left : undefined; leftMargin: panel.leftInset }
            hints: [{button: "a", text: root.layouts ? qsTr("Use") : qsTr("Select")}, {button: "b", text: qsTr("Back")}]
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
