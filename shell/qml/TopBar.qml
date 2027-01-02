import QtQuick
import QtQuick.Shapes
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
    signal power()                     // opens the Power popup (LB/RB visits the fullscreen Power view)
    signal downloads()
    // How far the download is, beside its icon while there is one.
    readonly property var waiting: Backend.jobs.filter(j => j.state === "running" || j.state === "queued")
    readonly property var job: waiting.find(j => j.state === "running") || waiting[0]
    readonly property string progress: job && job.progress >= 0 ? qsTr("%1%").arg(Format.number(job.progress * 100)) : ""
    height: Theme.barHeight
    readonly property int inset: Theme.hard ? 0 : 20      // its pills clear of the screen's edge, over the categories' own

    readonly property var words: ["installed", "owned", "store", "apps"].map(a => ({ area: a, text: Panes.areaNames[a] }))
    readonly property var icons: [{ area: "search", icon: "search" }, { area: "friends", icon: "people" }, { area: "downloads", icon: "download" }, { area: "settings", icon: "gear" }, { area: "power", icon: "power" }]
    readonly property var places: ["home"].concat(words.map(w => w.area), icons.map(i => i.area))
    property string at: ""
    readonly property string lit: activeFocus ? at : ""
    property bool asked: false         // the power menu is open from here: back to its icon
    onActiveFocusChanged: if (activeFocus && asked) asked = false; else if (activeFocus) at = places.includes(area) ? area : "home"
    // Comes up here, for the page's Up.
    function enter() {
        if (closed || Theme.bladed) return false    // (the blades are the bar)
        Sounds.play("move")
        forceActiveFocus()
        return true
    }
    function go(to) {
        if (to === area) leaving()
        else if (to === "power") { at = to; asked = activeFocus; power() }
        else if (to === "downloads") downloads()
        else opened(to)
    }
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
        readonly property bool loading: area === "downloads" && !!bar.job && !bar.progress
        readonly property real extra: loading ? spinner.width : noted.implicitWidth
        readonly property bool lit: bar.lit === area && area !== ""
        readonly property bool on: bar.area === area
        readonly property color ink: lit ? Theme.selectedText : on ? Theme.text : word ? Theme.textDim : Theme.text
        height: bar.height - Theme.edge
        width: extra ? 84 + extra + 12 : icon ? 84 : label.implicitWidth + 48
        Behavior on width { enabled: spot.area === "downloads"; NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
        ChosenBlock { anchors { fill: parent; margins: Theme.hard ? 0 : 12; leftMargin: Theme.hard ? 0 : 4; rightMargin: Theme.hard ? 0 : 4 } radius: Theme.pill(height); lift: 0; chosen: spot.lit; inUse: spot.on }
        Icon { x: 22; anchors.verticalCenter: parent.verticalCenter; name: spot.icon; size: 40; color: spot.ink }
        Loader {
            id: spinner
            active: spot.loading
            x: 74; anchors.verticalCenter: parent.verticalCenter
            width: 24; height: 24
            sourceComponent: Shape {
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeColor: spot.ink
                    strokeWidth: 3
                    fillColor: "transparent"
                    capStyle: ShapePath.RoundCap
                    PathAngleArc { centerX: 12; centerY: 12; radiusX: 10; radiusY: 10; startAngle: -90; sweepAngle: 270 }
                }
                RotationAnimation on rotation {
                    from: 0; to: 360
                    duration: Motion.ms(900)
                    loops: Animation.Infinite
                    running: spinner.visible
                    paused: running && !Ui.ambient
                }
            }
        }
        Text {
            id: noted
            x: 74; anchors.verticalCenter: parent.verticalCenter
            text: spot.area === "downloads" ? bar.progress : ""
            color: spot.ink
            font.family: Theme.headingFont
            font.pixelSize: Theme.textSmall
            font.weight: Theme.labelWeight
        }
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
            // Hard-edged themes' visible Divide separator gets symmetric 32px compartment
            // padding matching the right edge; Liquid's invisible Divide keeps 22+22=44px.
            readonly property int statusPad: Theme.hard ? 32 : 22
            width: status.width + statusPad + 32
            height: bar.height
            StatusRow { id: status; downloads: false; x: parent.statusPad; spacing: 24; anchors { verticalCenter: parent.verticalCenter; verticalCenterOffset: -1 } }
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
