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
    // Steam keeps Steam Input layouts per Steam app, so only a Steam game has
    // any (OBS-09): elsewhere the row says why instead of doing nothing.
    readonly property bool steamGame: {
        const game = Backend.games.get(shell.runningId) || {}
        return game.provider === "steam" || /^steam:[0-9]+$/.test(shell.runningId || "")
    }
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
        Backend.call("gamepad.setGame", {gameId: shell.runningId, mode: mode}, (result, error) => {
            saving = false
            if (error) { say(error, true); shell.toast(error, "bad"); return }
            say("")
            shell.rememberGameControls(result)
        })
    }

    function openLayouts() {
        if (loadingLayouts) return
        if (!steamGame) { say(qsTr("Steam Input layouts belong to Steam games, and this game is not one."), true); return }
        loadingLayouts = true
        say(qsTr("Looking for Steam layouts…"))
        Backend.call("gamepad.layouts", {gameId: shell.runningId}, (result, error) => {
            loadingLayouts = false
            if (error) { say(error, true); shell.toast(error, "bad"); return }
            layouts = result
            say(result.communityError || "", false)
            menu.currentIndex = 1
        })
    }
    function applyLayout(layout) {
        if (saving) return
        saving = true
        Backend.call("gamepad.applyLayout", {gameId: shell.runningId, id: layout.id}, (result, error) => {
            saving = false
            if (error) { say(error, true); shell.toast(error, "bad"); return }
            shell.rememberGameControls(result)
            const done = qsTr("Using %1 for this game").arg(result.applied || layout.name)
            say(done)
            shell.toast(done)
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
        if (layouts.communityError) rows.push({text: qsTr("Community search unavailable"), enabled: false,
                                               subtitle: qsTr("Why: below")})
        else if (!layouts.community.length) rows.push({text: qsTr("No community layouts found"), enabled: false})
        return rows
    }

    Keys.onPressed: event => {
        if (!editing && Buttons.is(event, Buttons.b)) {
            event.accepted = true
            if (layouts) { layouts = null; say(""); menu.currentIndex = 0 }
            else closed()
        }
    }
    Rectangle { anchors.fill: parent; color: Theme.scrim }
    PanelSurface {
        id: panel
        // Flush with the screen's top, left and foot like every guide sheet
        // (FB-02); the gap stays only on the right, beside the game.
        anchors.fill: parent
        anchors.rightMargin: root.blade ? 30 : 40
        visible: !root.editing
        bladeForm: "guide"
        bladeLabel: "Controls"
        bladeHeader: 196   // the title and the profile's name, inside the band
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
            x: title.x; y: root.blade ? 220 : 180
            width: Math.min(550, parent.width * 0.31)
            height: noteText.y - y - 16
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
                {text: qsTr("Steam layouts for this game"), enabled: root.steamGame && !root.saving && !root.loadingLayouts,
                 subtitle: !root.steamGame ? qsTr("For Steam games only")
                           : root.loadingLayouts ? qsTr("Looking…") : qsTr("Yours and the Steam Community's"),
                 action: () => root.openLayouts()},
                {text: qsTr("Use the recommended mode"), enabled: !root.saving, action: () => root.saveMode("default")}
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
