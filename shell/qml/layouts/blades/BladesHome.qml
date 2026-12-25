import QtQuick
import Mudos

// The top level as blades: Home, Library, Ready to install, Store, Friends, System (with Tools), flipped
// with the bumpers.
FocusScope {
    id: home
    property var shell
    function showTab(i) { blades.flip(i) }

    Keys.onPressed: (event) => {
        if (event.key === Buttons.lb) { blades.flip(blades.current - 1); event.accepted = true }
        else if (event.key === Buttons.rb) { blades.flip(blades.current + 1); event.accepted = true }
        else if (event.key === Buttons.start) { blades.flip(5); event.accepted = true }
    }

    readonly property var colors: (Theme.t.blades || {}).colors || ["#5cb31b", "#1c8fd6", "#f08c12", "#d6383a", "#17a398", "#8b4fcf", "#5f7f99"]
    readonly property var currentBlade: {
        const b = blades.blades[blades.current]
        return b ? { name: b.name, color: b.color } : null
    }

    BladeStack {
        id: blades
        focus: true
        anchors.fill: parent
        headerRight: Component { BladesBrand {} }
        blades: [
            { name: qsTr("Home"), color: home.colors[0], component: homeBlade },
            { name: qsTr("Library"), color: home.colors[1], component: libraryBlade },
            { name: qsTr("Ready to install"), color: home.colors[2], component: availableBlade },
            { name: qsTr("Store"), color: home.colors[3], component: storeBlade },
            { name: qsTr("Friends"), color: home.colors[4], component: friendsBlade },
            { name: qsTr("System"), color: home.colors[6], component: systemBlade },
        ]
    }
    Row {   // flipping, at the left of the footer
        z: 400
        visible: !blades.sweeping && Ui.modals.length === 0
        opacity: blades.reveal
        x: blades.page.x + 36
        y: blades.page.y + blades.page.height - 10 - blades.footer / 2 - height / 2
        spacing: 12
        ButtonHint { button: "lb" }
        ButtonHint { button: "rb"; text: qsTr("Change tab") }
    }
    Component { id: homeBlade; BladesRecent { shell: home.shell } }
    Component { id: libraryBlade; LibraryTab { shell: home.shell; topInset: 0; footer: blades.footer } }
    Component { id: availableBlade; AvailableTab { shell: home.shell; topInset: 0; footer: blades.footer } }
    Component { id: storeBlade; StoreTab { shell: home.shell; topInset: 0; footer: blades.footer } }
    Component { id: friendsBlade; FriendsTab { shell: home.shell; topInset: 10; footer: blades.footer } }
    Component { id: systemBlade; SystemTab { shell: home.shell; topInset: 10; showTitle: false; footer: blades.footer } }
}
