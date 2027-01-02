import QtQuick
import QtQuick.Layouts
import Mudos

// The top level: the areas of the main bar. Up from the top of one reaches the
// bar; B goes back to Home.
FocusScope {
    id: page
    property var shell
    property int tab: 0
    readonly property bool wholeScreen: true
    readonly property var here: content.children[tab] || null
    readonly property var zones: ["home", "installed", "owned", "store", "friends", "settings", "search"]
    readonly property string zone: zones[tab]      // the area it is in, as the bumpers count them (Panes.areas)

    function showTab(i) {
        const to = Math.max(0, Math.min(5, i))
        if (to !== tab) Sounds.play(to > tab ? "space-right" : "space-left")
        // An area opens on its first category.
        if (to !== tab && content.children[to].arrive) content.children[to].arrive()
        tab = to
        content.children[tab].forceActiveFocus()
    }
    // `passing`: by the bumpers, where the keyboard would stop them.
    function search(passing) {
        if (tab !== 6) { Sounds.play(tab < 4 ? "space-right" : "space-left"); finder.arrive(); tab = 6 }
        finder.forceActiveFocus()
        if (!passing) finder.openKeyboard()
    }
    function openSettings(key, row) {
        if (tab !== 5) { Sounds.play("space-right"); tab = 5 }
        settings.forceActiveFocus()
        settings.open(key || "", row || "")
    }
    // Starts on Home without taking the controller: a theme switched from a
    // page leaves that page on top, and it keeps the controller.
    Component.onCompleted: content.children[0].focus = true

    Keys.onPressed: (event) => {
        if (event.key === Buttons.start) { showTab(5); event.accepted = true }
        else if (event.key === Qt.Key_Up && !event.isAutoRepeat) { bar.enter(); event.accepted = true }
        else if (Buttons.is(event, Buttons.b) && tab !== 0) { Sounds.play("back"); showTab(0); event.accepted = true }
    }

    StackLayout {
        id: content
        anchors.fill: parent
        currentIndex: page.tab
        BlockHome { shell: page.shell }
        LibraryTab { shell: page.shell }
        AvailableTab { shell: page.shell }
        StoreTab { shell: page.shell }
        PagesView {
            id: friends
            shell: page.shell
            title: qsTr("Friends")
            pages: Panes.friends(page.shell && page.shell.social ? page.shell.social.networks : [])
            function arrive() { at = ""; toList() }
        }
        SettingsView {
            id: settings
            shell: page.shell
            function arrive() { at = "network"; toList() }
        }
        SearchView { id: finder; shell: page.shell }
    }
    TopBar {
        id: bar
        width: parent.width
        area: page.zone
        onLeaving: page.here.forceActiveFocus()
        onOpened: where => page.shell.openArea(where)
        onPower: page.shell.openPowerMenu()
        onDownloads: page.shell.openDownloads()
    }
}
