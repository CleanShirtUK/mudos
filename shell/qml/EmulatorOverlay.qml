import QtQuick
import Mudos

FocusScope {
    id: root
    property var shell
    property string scope: "game"
    property var rows: shell.emulatorRows
    property var picker: null
    property bool saving: false
    property string message: ""
    property int previousIndex: 0
    readonly property bool needsRestart: rows.some(row => row.pending && row.timing === "restart")
    signal closed()

    function timing(row) {
        if (row.overridden) return qsTr("This game has its own choice.")
        return row.timing === "resume" ? qsTr("Changes when you go back to the game.") : qsTr("Changes when the game restarts.")
    }

    // Hard-edged: rows of the in-game menu, under Game settings (TabsGuide).
    // The emulator has a menu of its own, which the Guide can open.
    readonly property var ownMenu: shell.running && (shell.running.emulatorMenu || []).length
        ? [{ key: "menu", text: qsTr("Emulator menu"), enabled: !saving, about: qsTr("Goes back to the game and opens the emulator's own menu."),
             help: qsTr("Goes back to the game and opens the emulator's own menu."), action: () => shell.openEmulatorMenu() }] : []
    readonly property var items: Theme.panes ? ownMenu.concat(rows.map(row => asides(row))).concat([
        { key: "scope", text: scope === "game" ? qsTr("Set for all games") : qsTr("Set for this game"), enabled: !saving, action: () => change("", scope === "game" ? "system" : "game") },
        { key: "reset", text: scope === "game" ? qsTr("Same as other games") : qsTr("Back to standard settings"), enabled: !saving,
          about: scope === "game" ? qsTr("Forgets what you changed for this game.") : qsTr("For every game on this system, except what you changed for one game."),
          action: () => change("reset", scope) },
    ], needsRestart ? [{ key: "restart", text: qsTr("Restart the game"), about: qsTr("So that your changes are used."), enabled: !saving, action: restart }] : []) : []
    function asides(row) {
        return { key: row.key, text: row.title, enabled: !saving, panel: {
            title: row.title, about: [row.help, timing(row)].filter(x => x).join(" "),
            options: (row.choices || []).map(v => ({ text: choiceLabel(row, v), value: v })), current: row.value,
            pick: v => change(row.key, scope, v) } }
    }
    function choiceLabel(row, value) {
        return row.choiceLabels && row.choiceLabels[value] ? row.choiceLabels[value] : value
    }

    function change(action, nextScope, value) {
        if (saving) return
        const id = shell.runningId
        saving = true
        const params = { gameId: id, scope: nextScope, action: action }
        if (value !== undefined) params.value = value
        Backend.call("library.emulatorSettings", params, (result, error) => {
            saving = false
            if (id !== shell.runningId) return
            if (error) { message = error; return }
            scope = nextScope
            rows = result
            if (scope === "game") shell.emulatorRows = result
            if (picker) closePicker()
            const changed = rows.find(row => row.key === action)
            message = changed ? timing(changed) : action === "reset" ? qsTr("Standard settings are back.") : ""
        })
    }
    property var ask: null           // who asks, where this is not itself on screen
    function restart() {
        (ask || confirm.ask)(qsTr("Restart the game?"), qsTr("Save in the game first: progress you have not saved is lost."),
                    qsTr("Restart"), () => shell.restartGame())
    }
    function choose(row) {
        previousIndex = menu.currentIndex
        picker = row
        message = ""
        Qt.callLater(() => {
            if (picker !== row) return
            menu.forceActiveFocus()
            menu.forceLayout()
            menu.currentIndex = Math.max(0, (row.choices || []).indexOf(row.value))
            menu.positionViewAtIndex(menu.currentIndex, ListView.Contain)
        })
    }
    function closePicker() {
        picker = null
        Qt.callLater(() => {
            if (picker) return
            menu.currentIndex = Math.min(previousIndex, menu.count - 1)
            menu.positionViewAtIndex(menu.currentIndex, ListView.Contain)
        })
    }

    Keys.onPressed: event => {
        if (Buttons.is(event, Buttons.b)) {
            if (!saving) {
                if (picker) closePicker()
                else { shell.refreshEmulatorSettings(); closed() }
            }
            event.accepted = true
        } else if (event.key === Buttons.y && !picker && !saving) {
            root.change("", scope === "game" ? "system" : "game")
            event.accepted = true
        }
    }

    Rectangle { anchors.fill: parent; color: Theme.scrim }
    PanelSurface {
        id: panel
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 24 }
        width: 875
        side: "left"
        readonly property int leftInset: 48
        readonly property int rightInset: 48

        Text {
            id: heading
            anchors { left: parent.left; right: parent.right; top: parent.top
                      leftMargin: panel.leftInset; rightMargin: panel.rightInset; topMargin: 40 }
            text: root.picker ? root.picker.title : root.scope === "game" ? qsTr("Game settings") : qsTr("All games on this system")
            elide: Text.ElideRight
            font.family: Theme.displayFont
            font.pixelSize: Theme.textTitle
            color: Theme.text
        }

        MenuList {
            id: menu
            anchors { left: heading.left; right: parent.right; top: parent.top; bottom: foot.top
                      rightMargin: panel.rightInset
                      topMargin: 135; bottomMargin: 18 }
            focus: true
            rowHeight: Theme.row
            snapMode: ListView.SnapToItem
            items: root.picker
                ? (root.picker.choices || []).map(value => ({
                    text: root.choiceLabel(root.picker, value),
                    detail: root.picker.value === value ? qsTr("Selected") : "",
                    enabled: !root.saving, action: () => root.change(root.picker.key, root.scope, value)
                  }))
                : root.ownMenu.map(r => ({ text: r.text, help: r.help, enabled: r.enabled, action: r.action })).concat(root.rows.map(row => ({
                    text: row.title, detail: root.choiceLabel(row, row.value), help: root.timing(row), about: row.help || "",
                    subtitle: row.pending && !row.overridden && row.activeValue
                              ? qsTr("In use now: %1").arg(root.choiceLabel(row, row.activeValue)) : "",
                    enabled: !root.saving, action: () => root.choose(row)
                  }))).concat([{
                      text: root.scope === "game" ? qsTr("Same as other games") : qsTr("Back to standard settings"),
                      help: root.scope === "game" ? qsTr("Forgets what you changed for this game.")
                                                  : qsTr("For every game on this system, except what you changed for one game."),
                      enabled: !root.saving, action: () => root.change("reset", root.scope)
                  }]).concat(root.needsRestart ? [{
                      text: qsTr("Restart the game"),
                      help: qsTr("So that your changes are used."),
                      enabled: !root.saving, action: root.restart
                  }] : [])
        }

        Item {
            id: foot
            anchors { left: heading.left; right: heading.right; bottom: parent.bottom; bottomMargin: 24 }
            height: 160
            Column {
                width: parent.width
                spacing: 4
                Text {
                    width: parent.width
                    text: root.message || (root.picker ? root.timing(root.picker) : (menu.selected || {}).help) || ""
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    color: Theme.textDim
                }
                Text {
                    width: parent.width
                    visible: !!text
                    text: (root.picker ? root.picker.help : (menu.selected || {}).about) || ""
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    color: Theme.textDim
                }
            }
            HintBar {
                anchors { right: parent.right; bottom: parent.bottom }
                seated: true
                hints: [{button: "a", text: qsTr("Select")}, {button: "b", text: qsTr("Back")}]
                       .concat(root.picker ? [] : [{button: "y", text: root.scope === "game" ? qsTr("Set for all games") : qsTr("Set for this game")}])
            }
        }
    }
    ConfirmDialog { id: confirm; anchors.fill: parent; returnFocus: menu }
}
