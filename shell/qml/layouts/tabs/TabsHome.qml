import QtQuick
import QtQuick.Layouts
import Mudos

// The top-level spaces, switched with the shoulder buttons.
FocusScope {
    id: page
    property var shell
    property int tab: 0
    readonly property var tabs: [qsTr("Home"), qsTr("Library"), qsTr("Ready to install"), qsTr("Store"), qsTr("Friends"), qsTr("System")]

    function showTab(i) {
        if (i !== tab) Sounds.play(i > tab ? "space-right" : "space-left")
        tab = (i + tabs.length) % tabs.length
        content.children[tab].forceActiveFocus()
    }
    // Starts on Home without taking the controller: a theme switched from a
    // page leaves that page on top, and it keeps the controller.
    Component.onCompleted: content.children[0].focus = true

    Keys.onPressed: (event) => {
        if (event.key === Buttons.lb) { showTab(tab - 1); event.accepted = true }
        else if (event.key === Buttons.rb) { showTab(tab + 1); event.accepted = true }
        else if (event.key === Buttons.start) { showTab(5); event.accepted = true }
    }

    // ---- top bar ----------------------------------------------------------
    Item {
        id: bar
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: 132
        z: 10
        // Under an open side sheet it would show through: it steps back.
        opacity: Ui.sheetsOpen > 0 ? 0 : 1
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        Glass {   // the tabs sit in a glass capsule
            anchors { fill: tabRow; leftMargin: -16; rightMargin: -16; topMargin: -12; bottomMargin: -12 }
            radius: Theme.pill(height)
        }
        Row {
            id: tabRow
            anchors { left: parent.left; leftMargin: Theme.margin + 16; verticalCenter: parent.verticalCenter }
            spacing: 48
            // Set smaller as a whole when longer words (a translation) would not fit.
            transformOrigin: Item.Left
            scale: Math.min(1, (tabStatus.x - Theme.margin - 64) / width)
            ButtonHint { button: "lb"; anchors.verticalCenter: parent.verticalCenter }
            Repeater {
                model: page.tabs
                Text {
                    required property string modelData
                    required property int index
                    anchors.verticalCenter: parent.verticalCenter
                    text: modelData
                    color: index === page.tab ? Theme.selectedText : Theme.textDim
                    font.family: Theme.displayFont
                    font.capitalization: Theme.displayCaps
                    font.letterSpacing: Theme.displaySpacing
                    font.pixelSize: Theme.textLarge
                    font.weight: index === page.tab ? Font.Bold : Font.Medium
                    style: index === page.tab ? Text.Raised : Text.Normal
                    styleColor: Theme.emboss
                    Gel {
                        z: -1
                        anchors { fill: parent; leftMargin: -24; rightMargin: -24; topMargin: -8; bottomMargin: -8 }
                        visible: index === page.tab
                    }
                }
            }
            ButtonHint { button: "rb"; anchors.verticalCenter: parent.verticalCenter }
        }
        StatusRow {
            id: tabStatus
            anchors { right: parent.right; rightMargin: Theme.margin; verticalCenter: parent.verticalCenter }
        }
    }

    // ---- content ----------------------------------------------------------
    StackLayout {
        id: content
        anchors.fill: parent
        currentIndex: page.tab
        HomeTab { shell: page.shell }
        LibraryTab { shell: page.shell }
        AvailableTab { shell: page.shell }
        StoreTab { shell: page.shell }
        FriendsTab { shell: page.shell }
        SystemTab { shell: page.shell }
    }
}
