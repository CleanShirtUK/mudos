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
    readonly property var zones: ["home", "installed", "owned", "store", "friends", "settings", "search", "downloads", "power", "apps"]
    readonly property string zone: zones[tab]      // the area it is in, as the bumpers count them (Panes.areas)

    onShellChanged: if (shell) shell.tabsHome = page
    Component.onDestruction: if (shell && shell.tabsHome === page) shell.tabsHome = null

    function moveSound(toZone) {
        const fromPos = Panes.areas.indexOf(zones[tab])
        const toPos = Panes.areas.indexOf(toZone)
        Sounds.play(toPos >= fromPos ? "space-right" : "space-left")
    }
    function showTab(i) {
        const to = Math.max(0, Math.min(zones.length - 1, i))
        if (to !== tab) moveSound(zones[to])
        // An area opens on its first category.
        if (to !== tab && content.children[to].arrive) content.children[to].arrive()
        tab = to
        content.children[tab].forceActiveFocus()
    }
    function openZone(where, passing) {
        if (where === "search") { search(passing); return }
        const i = zones.indexOf(where)
        if (i >= 0) showTab(i)
    }
    // `passing`: by the bumpers, where the keyboard would stop them.
    function search(passing) {
        if (tab !== 6) { moveSound("search"); finder.arrive(); tab = 6 }
        finder.forceActiveFocus()
        if (!passing) finder.openKeyboard()
    }
    function openSettings(key, row) {
        if (tab !== 5) { moveSound("settings"); tab = 5 }
        settings.forceActiveFocus()
        settings.open(key || "", row || "")
    }
    // Starts on Home without taking the controller: a theme switched from a
    // page leaves that page on top, and it keeps the controller.
    Component.onCompleted: {
        content.children[0].focus = true
        if (shell) shell.tabsHome = page
    }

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
        FocusScope {
            id: downloadsTab
            function arrive() { downloadsPage.forceActiveFocus() }
            Text {
                x: Theme.margin; y: 120
                text: qsTr("Downloads")
                textFormat: Text.PlainText
                color: Theme.barText
                font.family: Theme.headingFont
                font.pixelSize: Theme.textLarge
                font.weight: Theme.headingWeight
            }
            Text {
                visible: downloadsPage.detail !== ""
                anchors { right: parent.right; rightMargin: Theme.margin }
                y: 129
                text: downloadsPage.detail
                textFormat: Text.PlainText
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
            }
            DownloadsPage {
                id: downloadsPage
                shell: page.shell
                bare: true
                focus: true
                x: Theme.margin - 24
                y: 204
                width: parent.width - 2 * (Theme.margin - 24)
                height: parent.height - y - Theme.footHeight
            }
            HintBar {
                anchors { right: parent.right; bottom: parent.bottom; rightMargin: rise; bottomMargin: rise }
                hints: downloadsPage.shownHints
            }
        }
        FocusScope {
            id: powerTab
            function arrive() { powerPage.arrive(); powerPage.forceActiveFocus() }
            Text {
                x: Theme.margin; y: 120
                text: qsTr("Power")
                textFormat: Text.PlainText
                color: Theme.barText
                font.family: Theme.headingFont
                font.pixelSize: Theme.textLarge
                font.weight: Theme.headingWeight
            }
            PowerPage {
                id: powerPage
                shell: page.shell
                bare: true
                focus: true
                x: Theme.margin - 24
                y: 204
                width: parent.width - 2 * (Theme.margin - 24)
                height: parent.height - y - Theme.footHeight
            }
            HintBar {
                anchors { right: parent.right; bottom: parent.bottom; rightMargin: rise; bottomMargin: rise }
                hints: powerPage.shownHints
            }
        }
        AppsPage { id: appsTab; shell: page.shell }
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
