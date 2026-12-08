import QtQuick
import Mudos

// The top level as blades: Home, Library, Available, Tools, System, flipped
// with the bumpers. Above them the console's name and the time.
FocusScope {
    id: home
    property var shell
    function showTab(i) { blades.flip(i) }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.lb) { blades.flip(blades.current - 1); event.accepted = true }
        else if (event.key === Buttons.rb) { blades.flip(blades.current + 1); event.accepted = true }
        else if (event.key === Buttons.start) { blades.flip(4); event.accepted = true }
    }

    readonly property var colors: (Theme.t.blades || {}).colors || ["#6cae2a", "#1d97c4", "#ee8f17", "#8657cc", "#7f8a96"]

    Text {
        x: 90; y: 44
        text: "Mudos"
        color: Theme.t.blades ? Theme.t.blades.ink : "#2a3138"
        font.family: Theme.displayFont
        font.pixelSize: Theme.textTitle
        font.weight: Font.Bold
    }
    BladesClock { anchors { right: parent.right; rightMargin: 90; top: parent.top; topMargin: 52 } }
    Row {
        anchors { right: parent.right; rightMargin: 90; bottom: parent.bottom; bottomMargin: 26 }
        spacing: 16
        ButtonHint { button: "lb" }
        ButtonHint { button: "rb" }
    }

    BladeStack {
        id: blades
        focus: true
        x: 48; y: 130
        width: parent.width - 96
        height: parent.height - 130 - 90
        blades: [
            { name: "Home", color: home.colors[0], component: homeBlade },
            { name: "Library", color: home.colors[1], component: libraryBlade },
            { name: "Available", color: home.colors[2], component: availableBlade },
            { name: "Tools", color: home.colors[3], component: toolsBlade },
            { name: "System", color: home.colors[4], component: systemBlade },
        ]
    }
    Component { id: homeBlade; BladesRecent { shell: home.shell } }
    Component { id: libraryBlade; LibraryTab { shell: home.shell; topInset: 100 } }
    Component { id: availableBlade; AvailableTab { shell: home.shell; topInset: 100 } }
    Component { id: toolsBlade; ToolsTab { shell: home.shell; topInset: 130; showTitle: false } }
    Component { id: systemBlade; SystemTab { shell: home.shell; topInset: 130; showTitle: false } }
}
