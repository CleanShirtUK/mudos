import QtQuick
import Mudos

// The top level: a glass capsule of spaces floating at the top centre, the
// space below it. The bumpers move the lens along the capsule.
FocusScope {
    id: page
    property var shell
    property int tab: 0
    readonly property var tabs: ["Home", "Library", "Available", "Store", "Friends", "Tools", "System"]
    function showTab(i) {
        tab = (i + tabs.length) % tabs.length
        content.children[tab].forceActiveFocus()
        if (tab !== 0) Ui.liquidHero = null
    }
    // Starts on Home without taking the controller: a theme switched from a
    // page leaves that page on top, and it keeps the controller.
    Component.onCompleted: content.children[0].focus = true
    Keys.onPressed: (event) => {
        if (event.key === Buttons.lb) { showTab(tab - 1); event.accepted = true }
        else if (event.key === Buttons.rb) { showTab(tab + 1); event.accepted = true }
        else if (event.key === Buttons.start) { showTab(6); event.accepted = true }
    }
    Rectangle {
        anchors.fill: parent
        visible: page.tab >= 4
        color: Theme.fade(Theme.scrim, 0.38)
    }
    Item {
        id: content
        anchors.fill: parent
        LiquidRecent { anchors.fill: parent; shell: page.shell; visible: page.tab === 0 }
        LibraryTab { anchors.fill: parent; shell: page.shell; topInset: 170; visible: page.tab === 1 }
        AvailableTab { anchors.fill: parent; shell: page.shell; topInset: 170; visible: page.tab === 2 }
        StoreTab { anchors.fill: parent; shell: page.shell; topInset: 170; visible: page.tab === 3 }
        FriendsTab { anchors.fill: parent; shell: page.shell; topInset: 190; visible: page.tab === 4 }
        ToolsTab { anchors.fill: parent; shell: page.shell; topInset: 190; showTitle: false; visible: page.tab === 5 }
        SystemTab { anchors.fill: parent; shell: page.shell; topInset: 190; showTitle: false; visible: page.tab === 6 }
    }
    LiquidTabs {
        // Left-aligned with the page margin so Home/Library/Available tabs line
        // up cleanly above the Group by / source chip bar and shelf headers.
        anchors { top: parent.top; topMargin: 40; left: parent.left; leftMargin: Theme.margin }
        tabs: page.tabs
        current: page.tab
        opacity: Ui.sheetsOpen > 0 ? 0 : 1
    }
    StatusRow { id: status; anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: 70 } }
}
