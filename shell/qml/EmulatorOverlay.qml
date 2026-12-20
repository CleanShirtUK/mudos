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
    readonly property bool blade: Theme.layout === "blades"
    readonly property bool needsRestart: rows.some(row => row.pending && row.timing === "restart")
    signal closed()

    function timing(row) {
        if (row.overridden) return "This game has its own choice."
        return row.timing === "resume" ? "Applies when you resume." : "Applies after a restart."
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
            message = changed ? timing(changed) : action === "reset" ? "Defaults restored." : ""
        })
    }
    function restart() {
        confirm.ask("Restart game?", "Save your progress before restarting. Unsaved progress will be lost.",
                    "Restart game", () => shell.restartGame())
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
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: root.blade ? 0 : 24 }
        width: root.blade ? Math.round(parent.width * 0.46) : 875
        bladeForm: "guide"
        bladeLabel: "Game settings"
        bladeFooter: 168
        readonly property int leftInset: root.blade ? 72 : 48
        readonly property int rightInset: root.blade ? bladeRightInset : 48

        Text {
            id: heading
            anchors { left: parent.left; right: parent.right; top: parent.top
                      leftMargin: panel.leftInset; rightMargin: panel.rightInset; topMargin: 40 }
            text: root.picker ? root.picker.title : root.scope === "game" ? "Game settings" : "System defaults"
            elide: Text.ElideRight
            font.family: Theme.displayFont
            font.pixelSize: Theme.textTitle
            color: root.blade ? "white" : Theme.text
        }

        MenuList {
            id: menu
            anchors { left: heading.left; right: parent.right; top: parent.top; bottom: foot.top
                      rightMargin: root.blade ? panel.spineGap + panel.spineStrip : panel.rightInset
                      topMargin: root.blade ? 151 : 135; bottomMargin: 18 }
            focus: true
            onBlade: root.blade
            curveRef: root.blade ? panel : null
            rowHeight: 70
            snapMode: ListView.SnapToItem
            items: root.picker
                ? (root.picker.choices || []).map(value => ({
                    text: root.choiceLabel(root.picker, value),
                    detail: root.picker.value === value ? "Selected" : "",
                    enabled: !root.saving, action: () => root.change(root.picker.key, root.scope, value)
                  }))
                : root.rows.map(row => ({
                    text: row.title, detail: root.choiceLabel(row, row.value), help: root.timing(row),
                    subtitle: row.pending && !row.overridden && row.activeValue
                              ? "In use · " + root.choiceLabel(row, row.activeValue) : "",
                    enabled: !root.saving, action: () => root.choose(row)
                  })).concat([{
                      text: root.scope === "game" ? "Use system defaults" : "Restore Mudos defaults",
                      help: root.scope === "game" ? "Remove this game's changes and use the system settings."
                                                  : "Reset the default choices for games on this system.",
                      enabled: !root.saving, action: () => root.change("reset", root.scope)
                  }]).concat(root.needsRestart ? [{
                      text: "Restart game",
                      help: "Restart to use the saved settings.",
                      enabled: !root.saving, action: root.restart
                  }] : [])
        }

        Item {
            id: foot
            anchors { left: heading.left; right: heading.right; bottom: parent.bottom; bottomMargin: 24 }
            height: 130
            Column {
                width: parent.width
                spacing: 4
                Text {
                    width: parent.width
                    text: root.message || (root.picker ? root.timing(root.picker) : (menu.selected || {}).help) || ""
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    color: root.blade ? "white" : Theme.textDim
                }
                Text {
                    width: parent.width
                    visible: !!root.picker && !!text
                    text: root.picker ? root.picker.help || "" : ""
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    color: root.blade ? "white" : Theme.textDim
                }
            }
            HintBar {
                anchors { right: parent.right; bottom: parent.bottom }
                pill: !root.blade
                hints: [{button: "a", text: "Select"}, {button: "b", text: "Back"}]
                       .concat(root.picker ? [] : [{button: "y", text: root.scope === "game" ? "System defaults" : "This game"}])
            }
        }
    }
    ConfirmDialog { id: confirm; anchors.fill: parent; returnFocus: menu }
}
