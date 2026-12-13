import QtQuick
import Mudos

// The top level as a desktop: a menu bar, the dock, and one window at a time.
// A space opens from its dock tile as a window, swelling out of the tile; B
// shrinks it back in. Up and down move between the window and the dock; the
// bumpers change the window's space.
FocusScope {
    id: home
    property var shell
    property int open: -1             // the space in the window, -1 for none
    property int last: 0
    readonly property var titles: ["Games", "Library", "Available", "Store", "Friends", "Tools", "System"]
    readonly property var materials: ["metal", "metal", "pinstripe", "pinstripe", "pinstripe", "pinstripe", "pinstripe"]

    function showTab(i) { openSpace(i) }
    function openSpace(i) {
        if (i < 0 || i > 6) return
        spaces.itemAt(i).made = true
        open = i; last = i
        dock.selected = i
        Qt.callLater(focusWindow)
    }
    function focusWindow() {
        if (open < 0 || Ui.pagesOpen > 0) return   // a page was pushed meanwhile: it keeps the controller
        const it = spaces.itemAt(open)
        if (it && it.item) it.item.forceActiveFocus()
    }
    function closeWindow() { if (open >= 0) dock.selected = open; open = -1; dock.forceActiveFocus() }

    AquaMenuBar { id: menuBar; width: parent.width; z: 5; current: home.open >= 0 ? home.titles[home.open] : "" }

    AquaWindow {
        id: win
        title: home.titles[Math.max(0, home.last)]
        material: home.materials[Math.max(0, home.last)]
        active: home.open >= 0 && !dock.activeFocus
        width: parent.width - 160
        height: 790
        // Swells out of the dock tile, shrinks back into it.
        readonly property point tile: dock.iconCenter(Math.max(0, home.last))
        property real t: home.open >= 0 ? 1 : 0
        Behavior on t { NumberAnimation { duration: home.open >= 0 ? 380 : 300; easing.type: home.open >= 0 ? Easing.OutCubic : Easing.InCubic } }
        transformOrigin: Item.TopLeft
        x: tile.x + (80 - tile.x) * t
        y: tile.y + (80 - tile.y) * t
        scale: 0.04 + 0.96 * t
        opacity: Math.min(1, t * 2.5)
        visible: opacity > 0

        Repeater {
            id: spaces
            model: [gamesSpace, librarySpace, availableSpace, storeSpace, friendsSpace, toolsSpace, systemSpace]
            Loader {
                required property var modelData
                required property int index
                property bool made: false
                active: made
                width: win.width - (win.material === "metal" ? 28 : 0)
                height: win.height - win.barHeight - (win.material === "metal" ? 14 : 0)
                visible: home.last === index
                sourceComponent: modelData
                Keys.onPressed: (event) => {
                    if (Buttons.is(event, Buttons.b)) { home.closeWindow(); event.accepted = true }
                    else if (event.key === Buttons.lb) { home.openSpace((home.open + 6) % 7); event.accepted = true }
                    else if (event.key === Buttons.rb) { home.openSpace((home.open + 1) % 7); event.accepted = true }
                    else if (event.key === Qt.Key_Down) { dock.forceActiveFocus(); event.accepted = true }
                }
            }
        }
    }

    AquaDock {
        id: dock
        focus: true
        shell: home.shell
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: 260
        onOpenSpace: (i) => home.openSpace(i)
        onToWindow: home.focusWindow()
        Keys.onPressed: (event) => {
            if (event.key === Buttons.start) { home.openSpace(6); event.accepted = true }
            else if (Buttons.is(event, Buttons.b)) { home.closeWindow(); event.accepted = true }
        }
    }

    Component { id: gamesSpace; AquaCoverFlow { shell: home.shell } }
    Component { id: librarySpace; LibraryTab { shell: home.shell; topInset: 28 } }
    Component { id: availableSpace; AvailableTab { shell: home.shell; topInset: 28 } }
    Component { id: storeSpace; StoreTab { shell: home.shell; topInset: 28 } }
    Component { id: friendsSpace; FriendsTab { shell: home.shell; topInset: 50 } }
    Component { id: toolsSpace; ToolsTab { shell: home.shell; topInset: 50; showTitle: false } }
    Component { id: systemSpace; SystemTab { shell: home.shell; topInset: 50; showTitle: false } }
}
