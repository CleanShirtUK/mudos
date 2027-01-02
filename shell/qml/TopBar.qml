import QtQuick
import Mudos

// The bar across the top of every hard-edged screen, and the same on each: the
// house, Installed, Owned and Store, then search, friends and settings, then
// the status. The area you are in is grey; it never shows a title, a category
// or a trail. Up from the top of the content comes here; left and right go
// along, A opens, Down and B go back (`leaving`). Only while the console is
// busy or not set up yet are the areas hidden (`busyTitle`): the screen's title
// is then there, on the same grey.
FocusScope {
    id: bar
    property string area: ""           // one of Panes.areas
    property string busyTitle: ""
    readonly property bool closed: busyTitle !== ""
    signal opened(string area)
    signal leaving()
    signal power()                     // its last icon: not an area, and never passed by the bumpers
    height: Theme.barHeight
    readonly property int inset: Theme.hard ? 0 : 20      // its pills clear of the screen's edge, over the categories' own

    readonly property var words: ["installed", "owned", "store"].map(a => ({ area: a, text: Panes.areaNames[a] }))
    readonly property var icons: [{ area: "search", icon: "search" }, { area: "friends", icon: "people" }, { area: "settings", icon: "gear" }, { area: "power", icon: "power" }]
    readonly property var places: Panes.areas.concat(["power"])
    property string at: ""
    readonly property string lit: activeFocus ? at : ""
    property bool asked: false         // the power menu is open from here: back to its icon
    onActiveFocusChanged: if (activeFocus && asked) asked = false; else if (activeFocus) at = Panes.areas.includes(area) ? area : "home"
    // Comes up here, for the page's Up.
    function enter() {
        if (closed || Theme.bladed) return false    // (the blades are the bar)
        Sounds.play("move")
        forceActiveFocus()
        return true
    }
    function go(to) { if (to === "power") { at = to; asked = activeFocus; power() } else if (to === area) leaving(); else opened(to) }
    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
            const to = places[places.indexOf(at) + (event.key === Qt.Key_Left ? -1 : 1)]
            if (to !== undefined) { at = to; Sounds.play("move") }
            else if (!event.isAutoRepeat) Sounds.play("edge")
            event.accepted = true
        } else if (event.key === Qt.Key_Up) event.accepted = true
        else if (event.key === Qt.Key_Down || Buttons.is(event, Buttons.b)) { Sounds.play("move"); leaving(); event.accepted = true }
        else if (Buttons.is(event, Buttons.a)) { Sounds.play("confirm"); go(at); event.accepted = true }
    }

    // One place along the bar. Grey: where you are. The accent: what
    // is chosen.
    component Spot: Item {
        id: spot
        property string area: ""
        property string word: ""
        property string icon: ""
        readonly property bool lit: bar.lit === area && area !== ""
        readonly property bool on: bar.area === area
        readonly property color ink: lit ? Theme.selectedText : on ? Theme.text : word ? Theme.textDim : Theme.text
        height: bar.height - Theme.edge
        width: icon ? 84 : label.implicitWidth + 48
        ChosenBlock { anchors { fill: parent; margins: Theme.hard ? 0 : 12; leftMargin: Theme.hard ? 0 : 4; rightMargin: Theme.hard ? 0 : 4 } radius: Theme.pill(height); lift: 0; chosen: spot.lit; inUse: spot.on }
        Icon { anchors.centerIn: parent; name: spot.icon; size: 40; color: spot.ink }
        Text {
            id: label
            visible: !spot.icon
            anchors { left: parent.left; leftMargin: 24; verticalCenter: parent.verticalCenter }
            width: Math.min(implicitWidth, spot.width - 48)
            text: spot.word
            textFormat: Text.PlainText
            color: spot.ink
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
            font.weight: Theme.labelWeight
            elide: Text.ElideRight
        }
        TapHandler { enabled: !bar.closed; onTapped: { Ui.touchMode = true; bar.go(spot.area) } }
    }
    component Divide: Rectangle { opacity: Theme.hard ? 1 : 0; width: Theme.edge; height: bar.height - Theme.edge; color: Theme.text }

    Rectangle { visible: !Theme.bladed; anchors.fill: parent; color: Theme.background }
    Rectangle { visible: !Theme.bladed; anchors.bottom: parent.bottom; width: parent.width; height: Theme.edge; color: Theme.rule }
    Row {
        x: bar.inset
        visible: !bar.closed && !Theme.bladed
        Spot { area: "home"; icon: "home" }
        Divide { }
        Repeater {
            model: bar.words
            Spot { required property var modelData; area: modelData.area; word: modelData.text }
        }
    }
    Spot {
        x: bar.inset
        visible: bar.closed && !Theme.bladed
        area: bar.area
        word: bar.busyTitle
        width: Math.min(implicitWidth, ends.x - 24)
        implicitWidth: titleSize.advanceWidth + 50
        TextMetrics { id: titleSize; text: bar.busyTitle; font.family: Theme.headingFont; font.pixelSize: Theme.textBody; font.weight: Theme.labelWeight }
    }
    Row {
        id: ends
        visible: !Theme.bladed
        anchors.right: parent.right
        Repeater {
            model: bar.closed ? [] : bar.icons
            Spot { required property var modelData; area: modelData.area; icon: modelData.icon }
        }
        Divide { height: bar.height }
        Item {
            width: status.width + 22 + 32
            height: bar.height
            // As far apart, as large and as heavy as the icons before it.
            StatusRow { id: status; x: 22; spacing: 44; anchors { verticalCenter: parent.verticalCenter; verticalCenterOffset: -1 } }
        }
    }
    // Blades: a page with the screen to itself; on a blade, the blade says it.
    StatusRow { visible: Theme.bladed && !Ui.laid(bar.width); ink: Theme.barText; anchors { right: parent.right; rightMargin: 120; bottom: parent.bottom; bottomMargin: 20 } }
    Text {
        visible: Theme.bladed && bar.closed
        x: 144; anchors { bottom: parent.bottom; bottomMargin: 18 }
        text: bar.busyTitle
        textFormat: Text.PlainText
        color: Theme.barText
        style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.4)
        font.family: Theme.headingFont
        font.pixelSize: Theme.textLarge
    }
}
