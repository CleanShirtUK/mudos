import QtQuick
import Mudos

// The top level as blades: Home, Library, Available, Store, Friends, Tools, System, flipped
// with the bumpers.
FocusScope {
    id: home
    property var shell
    function showTab(i) { blades.flip(i) }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.lb) { blades.flip(blades.current - 1); event.accepted = true }
        else if (event.key === Buttons.rb) { blades.flip(blades.current + 1); event.accepted = true }
        else if (event.key === Buttons.start) { blades.flip(6); event.accepted = true }
    }

    readonly property var colors: (Theme.t.blades || {}).colors || ["#5cb31b", "#1c8fd6", "#f08c12", "#d6383a", "#17a398", "#8b4fcf", "#5f7f99"]

    BladeStack {
        id: blades
        focus: true
        anchors.fill: parent
        headerRight: Component { BladesBrand {} }
        blades: [
            { name: "Home", title: "Recently played", color: home.colors[0], component: homeBlade },
            { name: "Library", title: "Your games", color: home.colors[1], component: libraryBlade },
            { name: "Available", title: "Get games", color: home.colors[2], component: availableBlade },
            { name: "Store", title: "Shop every store", color: home.colors[3], component: storeBlade },
            { name: "Friends", title: "Your friends", color: home.colors[4], component: friendsBlade },
            { name: "Tools", color: home.colors[5], component: toolsBlade },
            { name: "System", color: home.colors[6], component: systemBlade },
        ]
    }
    Row {   // flipping, at the left of the footer
        z: 400
        visible: !blades.sweeping
        opacity: blades.reveal
        x: blades.page.x + 36
        y: blades.page.y + blades.page.height - 10 - blades.footer / 2 - height / 2
        spacing: 12
        ButtonHint { button: "lb" }
        ButtonHint { button: "rb" }
    }
    Component { id: homeBlade; BladesRecent { shell: home.shell } }
    Component { id: libraryBlade; LibraryTab { shell: home.shell; topInset: 0; footer: blades.footer } }
    Component { id: availableBlade; AvailableTab { shell: home.shell; topInset: 0; footer: blades.footer } }
    Component { id: storeBlade; StoreTab { shell: home.shell; topInset: 0; footer: blades.footer } }
    Component { id: friendsBlade; FriendsTab { shell: home.shell; topInset: 10; footer: blades.footer } }
    Component { id: toolsBlade; ToolsTab { shell: home.shell; topInset: 10; showTitle: false; footer: blades.footer } }
    Component { id: systemBlade; SystemTab { shell: home.shell; topInset: 10; showTitle: false; footer: blades.footer } }
}
