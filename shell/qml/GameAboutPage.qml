import QtQuick
import Mudos

// A game in full (F22): its whole description, and its screenshots to
// browse. Up and down scroll the text, left and right (or LB/RB) change
// the screenshot, A shows it on the whole screen.
SubPage {
    id: page
    property var game: ({})
    property var shots: []
    property string trailer: ""
    readonly property bool movie: !!trailer && at === shots.length
    readonly property int count: shots.length + (trailer ? 1 : 0)
    property int at: 0
    zone: "installed"
    property bool full: false
    title: game.title || ""
    subtitle: "About this game"
    hints: (count > 1 ? Theme.panes ? [{ button: "lr", text: qsTr("Next") }] : [{ button: "lb", text: "Previous" }, { button: "rb", text: "Next" }] : [])
           .concat(count ? [{ button: "a", text: full ? "Smaller" : "Full screen" }] : [])
           .concat([{ button: "b", text: "Back" }])
    onBack: function() { if (page.full) { page.full = false; return true } return false }

    function step(d) { if (count) at = (at + d + count) % count }
    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Left || !Theme.panes && event.key === Buttons.lb) { step(-1); event.accepted = true }
        else if (event.key === Qt.Key_Right || !Theme.panes && event.key === Buttons.rb) { step(1); event.accepted = true }
        else if (Buttons.is(event, Buttons.a) && count) { full = !full; event.accepted = true }
        else if (event.key === Qt.Key_Down) { text.flick(1); event.accepted = true }
        else if (event.key === Qt.Key_Up) { text.flick(-1); event.accepted = true }
    }
    Component.onCompleted: forceActiveFocus()

    readonly property real gap: 48
    readonly property bool hasDescription: !!(game.description || "").trim()
    readonly property real shotWidth: count ? Math.min(Math.round(area.height * 16 / 9) - 80,
        hasDescription ? Math.round(area.width * 0.5) : area.width) : 0

    // Its panel's edges are the page's, its words inside them.
    readonly property int pad: Theme.boxed ? Theme.inset : 0
    Backing { quiet: true; target: textBox; padding: page.pad; targetHeight: textCut.height }
    Item {
        id: textBox
        visible: page.hasDescription || !page.count
        x: page.pad
        y: page.pad
        width: (page.count ? Math.max(0, parent.width - page.shotWidth - page.gap) : Math.min(parent.width, 1180)) - 2 * page.pad
        height: parent.height - 2 * page.pad
    // Cut only between lines, never through one (docs/themes/README.md,
    // "Never clip"): it scrolls a whole line at a time and shows down to the
    // last line that fits.
    Item {
        id: textCut
        width: parent.width
        height: Ui.cutAt(text.stops, text.contentY, textBox.height)
        clip: true
    Flickable {
        id: text
        width: parent.width
        height: textBox.height
        contentHeight: body.implicitHeight
        readonly property var stops: Ui.lineStops(body)
        function flick(d) { contentY = Ui.scrollStop(stops, contentY, d * height * 0.6, height) }
        onMovementEnded: contentY = Ui.scrollStop(stops, contentY - 1, 1, height)
        Text {
            id: body
            width: text.width
            text: page.game.description || qsTr("No description or media available for this game.")
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            lineHeight: 1.25
            wrapMode: Text.WordWrap
        }
    }
    }
    }
    Column {
        visible: page.count > 0
        x: page.hasDescription ? textBox.width + 2 * page.pad + page.gap : Math.max(0, (parent.width - width) / 2)
        width: page.shotWidth
        spacing: 16
        Rectangle {
            id: preview
            width: parent.width
            height: Math.round(width * 9 / 16)
            radius: Theme.radius
            color: Theme.fade(Theme.background, 0.6)
            clip: true
            Image {
                anchors.fill: parent
                source: page.shots[page.at] || ""
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                cache: true
            }
        }
        Text {
            text: page.count > 1 ? qsTr("%1 of %2").arg(Format.number(page.at + 1)).arg(Format.number(page.count)) : ""
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
    }
    // A: the screenshot on the whole screen.
    Rectangle {
        id: cinema
        visible: page.full
        parent: page
        anchors.fill: parent
        z: 50
        color: "black"
        Image {
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: cinemaHints.top; bottomMargin: 16 }
            source: page.full ? (page.shots[page.at] || "") : ""
            fillMode: Image.PreserveAspectFit
            asynchronous: true
        }
        HintBar {
            id: cinemaHints
            z: 2
            areas: false
            anchors { right: parent.right; bottom: parent.bottom; margins: full ? 0 : Theme.margin }
            hints: page.hints
        }
    }
    BusyDots {
        parent: page.full ? cinema : preview
        anchors.centerIn: parent
        visible: video.active && !page.clip
    }
    property string clip: ""
    property bool loadingClip: false
    Loader {
        id: video
        parent: page.full ? cinema : preview
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: page.full ? cinemaHints.top : parent.bottom
                  bottomMargin: page.full ? 16 : 0 }
        active: page.movie && page.visible
        source: active ? Qt.resolvedUrl("Trailer.qml") : ""
        onLoaded: {
            if (page.clip) { item.source = page.clip; return }
            if (page.loadingClip) return
            page.loadingClip = true
            Backend.call("store.trailer", {gameId: page.game.id}, (url, err) => {
                page.loadingClip = false
                if (err || !url) { page.dropTrailer(); return }
                page.clip = url
                if (video.item) video.item.source = url
            })
        }
        onStatusChanged: if (status === Loader.Error) page.dropTrailer()
        Connections {
            target: video.item
            function onErrorOccurred(error, errorString) { page.dropTrailer() }
        }
    }
    function dropTrailer() {
        trailer = ""
        at = 0
        full = false
        shell.toast("Trailer unavailable")
    }
}
