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
    signal closed()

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
            message = action ? "Applies the next time the game starts." : ""
        })
    }
    function choose(row) {
        previousIndex = menu.currentIndex
        picker = row
        message = ""
        Qt.callLater(() => {
            if (picker !== row) return
            menu.currentIndex = Math.max(0, (row.choices || []).indexOf(row.value))
            menu.positionViewAtIndex(menu.currentIndex, ListView.Contain)
            menu.forceActiveFocus()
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
        bladeFooter: 151
        readonly property int leftInset: root.blade ? 72 : 48
        readonly property int rightInset: root.blade ? 92 : 48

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
            anchors { left: heading.left; right: heading.right; top: parent.top; bottom: foot.top
                      topMargin: root.blade ? 151 : 135; bottomMargin: 18 }
            focus: true
            onBlade: root.blade
            rowHeight: 70
            snapMode: ListView.SnapToItem
            items: root.picker
                ? (root.picker.choices || []).map(value => ({
                    text: value, detail: root.picker.value === value ? "Current" : "",
                    enabled: !root.saving, action: () => root.change(root.picker.key, root.scope, value)
                  }))
                : root.rows.map(row => ({
                    text: row.title, detail: row.value, help: row.help,
                    enabled: !root.saving, action: () => root.choose(row)
                  })).concat([{
                      text: root.scope === "game" ? "Use system defaults" : "Restore Mudos defaults",
                      help: root.scope === "game" ? "Remove this game's changes and use the system settings."
                                                  : "Reset the default choices for games on this system.",
                      enabled: !root.saving, action: () => root.change("reset", root.scope)
                  }])
        }

        Item {
            id: foot
            anchors { left: heading.left; right: heading.right; bottom: parent.bottom; bottomMargin: 24 }
            height: 113
            Text {
                width: parent.width
                text: root.message || (root.picker ? root.picker.help : menu.selected && menu.selected.help) || ""
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                color: root.blade ? "white" : Theme.textDim
            }
            HintBar {
                anchors { right: parent.right; bottom: parent.bottom }
                pill: !root.blade
                hints: [{button: "a", text: "Select"}, {button: "b", text: "Back"}]
                       .concat(root.picker ? [] : [{button: "y", text: root.scope === "game" ? "System defaults" : "This game"}])
            }
        }
    }
}
