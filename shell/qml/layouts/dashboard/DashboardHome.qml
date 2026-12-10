import QtQuick
import Mudos

// The top level as a dashboard: the glowing core on the left, a column of
// capsule buttons beside it. A opens a space full screen under a silver
// header; B comes back to the buttons. In a space the bumpers move between
// spaces as everywhere else.
FocusScope {
    id: home
    property var shell
    property int section: -1          // the open space, -1 for the buttons
    property int chosen: 0

    function showTab(i) { if (i > 0 && sections.itemAt(i)) { chosen = i; open(i) } else { section = -1; chosen = 0; menu.forceActiveFocus() } }
    function open(i) {
        sections.itemAt(i).made = true
        section = i
        Qt.callLater(() => { const it = sections.itemAt(i); if (it && it.item) it.item.forceActiveFocus() })
    }
    function close() { chosen = section; section = -1; menu.forceActiveFocus() }

    GameFilter { id: recent; installedOnly: true; sort: "recent" }
    readonly property var lastGame: { recent.revision; return recent.count ? recent.get(0) : null }

    readonly property var entries: [
        { name: "Play", detail: home.lastGame ? home.lastGame.title : "", tab: 0 },
        { name: "Library", detail: "", tab: 1 },
        { name: "Available", detail: "", tab: 2 },
        { name: "Store", detail: "", tab: 3 },
        { name: "Friends", detail: home.shell && home.shell.social.unread ? home.shell.social.unread + " new"
                                 : home.shell && home.shell.friendsOnline ? home.shell.friendsOnline + " online" : "", tab: 4 },
        { name: "Tools", detail: "", tab: 5 },
        { name: "System", detail: "", tab: 6 },
    ]

    // ---- the buttons ---------------------------------------------------------
    Item {
        id: dash
        anchors.fill: parent
        opacity: home.section < 0 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.normal } }

        DashboardOrb {
            x: parent.width * 0.24 - width / 2
            y: parent.height * 0.52 - height / 2
            game: home.chosen === 0 ? home.lastGame : null
        }
        Text {
            x: 96; y: 80
            text: "Mudos"
            color: "#d8e1ea"
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: 6
            font.pixelSize: Theme.textTitle
            font.weight: Font.Bold
        }
        StatusRow { anchors { right: parent.right; rightMargin: Theme.margin; top: parent.top; topMargin: 90 } }

        FocusScope {
            id: menu
            focus: true
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_Up) { home.chosen = Math.max(0, home.chosen - 1); event.accepted = true }
                else if (event.key === Qt.Key_Down) { home.chosen = Math.min(home.entries.length - 1, home.chosen + 1); event.accepted = true }
                else if (Buttons.is(event, Buttons.a)) { home.open(home.chosen); event.accepted = true }
                else if (event.key === Buttons.start) { home.open(6); event.accepted = true }
            }
        }
        Repeater {
            model: home.entries
            DashboardPod {
                required property var modelData
                required property int index
                // Along a gentle arc around the core.
                readonly property real d: index - (home.entries.length - 1) / 2
                x: 900 - Math.abs(d) * Math.abs(d) * 18
                y: 540 - height / 2 + d * 112
                text: modelData.name
                detail: modelData.detail
                chosen: home.chosen === index && menu.activeFocus
            }
        }
        HintBar {
            anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
            hints: [{ button: "a", text: "Open" }]
        }
    }

    // ---- an open space -------------------------------------------------------
    Rectangle {   // the conduits stay, dimmed, behind what the space shows
        anchors.fill: parent
        color: Qt.rgba(0.01, 0.02, 0.04, 0.62)
        opacity: home.section >= 0 ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Theme.normal } }
    }
    Repeater {
        id: sections
        model: [homeTab, libraryTab, availableTab, storeTab, friendsTab, toolsTab, systemTab]
        Loader {
            required property var modelData
            required property int index
            anchors.fill: parent
            property bool made: false
            active: made
            visible: home.section === index
            opacity: visible ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.normal } }
            sourceComponent: modelData
            Keys.onPressed: (event) => {
                if (Buttons.is(event, Buttons.b)) { home.close(); event.accepted = true }
                else if (event.key === Buttons.lb) { home.open((home.section + 6) % 7); event.accepted = true }
                else if (event.key === Buttons.rb) { home.open((home.section + 1) % 7); event.accepted = true }
            }
        }
    }
    DashboardHeader {
        visible: home.section >= 0
        title: home.section >= 0 ? home.entries[home.section].name : ""
    }
    Component { id: homeTab; HomeTab { shell: home.shell; topInset: 170 } }
    Component { id: libraryTab; LibraryTab { shell: home.shell; topInset: 170 } }
    Component { id: availableTab; AvailableTab { shell: home.shell; topInset: 170 } }
    Component { id: storeTab; StoreTab { shell: home.shell; topInset: 170 } }
    Component { id: friendsTab; FriendsTab { shell: home.shell; topInset: 190 } }
    Component { id: toolsTab; ToolsTab { shell: home.shell; topInset: 200; showTitle: false } }
    Component { id: systemTab; SystemTab { shell: home.shell; topInset: 200; showTitle: false } }
}
