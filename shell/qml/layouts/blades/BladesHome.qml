import QtQuick
import Mudos

// The top level as blades, turned with left and right or the bumpers: Home,
// Installed, Owned, Store, Friends and Settings, each in a colour. On a blade
// is its list of categories with what is in the open one beside them; A goes
// into it, on the same blade, and B comes back (Nav.tiers). A game's page and
// the like are laid on the open blade too (Ui.openBlade); only setup and web
// pages slide the blades off both sides. Search, from Y on Home or
// the line at its foot, is on Home's blade.
FocusScope {
    id: home
    property var shell
    property int tab: 0                // 0 to 5, and 6: Search
    property int from: 0               // the blade Search was opened from
    readonly property var zones: ["home", "installed", "owned", "store", "friends", "settings", "home"]
    readonly property string zone: zones[tab]
    readonly property var here: hosts.itemAt(tab) ? hosts.itemAt(tab).item : null
    readonly property bool away: Ui.pagesOpen > 0 && Ui.covered
    readonly property var colors: Theme.t.blades.colors
    readonly property var currentBlade: blades.blades[blades.current]

    function showTab(i) {
        const to = Math.max(0, Math.min(5, i))
        if (to !== tab) {
            Sounds.play(to > blades.current ? "space-right" : "space-left")
            turn(to)
        }
        if (here) here.forceActiveFocus()
    }
    function turn(to) {
        const back = tab === 6 && to === from
        hosts.make(to)
        tab = to
        // An area opens on its first category; back from Search, where it was.
        if (here && !back) { if (here.arrive) here.arrive(); if (here.toList) here.toList() }
        if (to < 6) blades.flip(to)
    }
    function search(passing) {
        if (tab !== 6) { Sounds.play("space-right"); from = tab; hosts.make(6); tab = 6; here.arrive() }
        here.forceActiveFocus()
        if (!passing) Qt.callLater(here.openKeyboard)
    }
    function openSettings(key, row) {
        if (tab !== 5) { Sounds.play("space-right"); turn(5) }
        here.forceActiveFocus()
        here.open(key || "", row || "")
    }
    Component.onCompleted: { hosts.itemAt(0).focus = true; Theme.blade = Qt.binding(() => blades.colour); Ui.openBlade = Qt.binding(() => blades.page) }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.start) { showTab(5); event.accepted = true }
        else if (Buttons.is(event, Buttons.b) && tab !== 0) { Sounds.play("back"); showTab(tab === 6 ? from : 0); event.accepted = true }
        else if (event.key === Buttons.y && tab === 0) { search(false); event.accepted = true }
    }

    BladeStack {
        id: blades
        anchors.fill: parent
        away: home.away
        blades: [
            { name: qsTr("Home"), color: home.colors[0] },
            { name: qsTr("Installed"), color: home.colors[1] },
            { name: qsTr("Owned"), color: home.colors[2] },
            { name: qsTr("Store"), color: home.colors[3] },
            { name: qsTr("Friends"), color: home.colors[4] },
            { name: qsTr("Settings"), color: home.colors[5] },
        ]
    }

    // What is on the open blade: gone at once as anything moves, and faded in
    // when it has landed. (By opacity: hidden, it would lose the controller.)
    readonly property bool settled: blades.still && Ui.pagesOpen === 0
    onSettledChanged: { shown.stop(); if (settled) shown.start(); else reveal = 0 }
    property real reveal: 1
    NumberAnimation { id: shown; target: home; property: "reveal"; from: 0; to: 1; duration: Motion.ms(90) }

    StatusRow {   // the time, on the open blade: under a sheet, and there with a page
        ink: Theme.barText
        opacity: blades.still && !home.away ? 1 : 0
        x: blades.page.x + blades.page.width - 60 - width
        y: Theme.barHeight - 20 - height
    }
    FocusScope {   // with its sheets and questions (Ui.whole): none of it there under a page
        id: face
        readonly property bool wholeScreen: true
        anchors.fill: parent
        focus: true
        visible: Ui.pagesOpen === 0 || home.reveal > 0
        Repeater {
            id: hosts
            // Made the first time it is opened, and kept.
            property var made: ({ 0: true })
            function make(i) { if (!made[i]) { made[i] = true; madeChanged() } }
            model: [recent, installed, owned, store, friends, settings, finder]
            Loader {
                required property var modelData
                required property int index
                active: !!hosts.made[index]
                x: blades.page.x
                width: blades.page.width
                height: home.height
                opacity: index === home.tab ? home.reveal : 0
                visible: index === home.tab
                focus: index === home.tab
                onLoaded: item.focus = true
                sourceComponent: modelData
            }
        }
    }
    Component { id: recent; BladesRecent { shell: home.shell; onSearching: home.search(false) } }
    Component { id: installed; LibraryTab { shell: home.shell } }
    Component { id: owned; AvailableTab { shell: home.shell } }
    Component { id: store; StoreTab { shell: home.shell } }
    Component {
        id: friends
        PagesView {
            shell: home.shell
            title: qsTr("Friends")
            pages: Panes.friends(home.shell && home.shell.social ? home.shell.social.networks : [])
            function arrive() { at = "" }
        }
    }
    Component { id: settings; SettingsView { shell: home.shell; function arrive() { at = "network" } } }
    Component { id: finder; SearchView { shell: home.shell; onEmptied: home.showTab(home.from) } }
}
