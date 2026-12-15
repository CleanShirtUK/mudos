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
    property bool full: false
    title: game.title || ""
    subtitle: "About this game"
    hints: (count > 1 ? [{ button: "lb", text: "Previous" }, { button: "rb", text: "Next" }] : [])
           .concat(count ? [{ button: "a", text: full ? "Smaller" : "Full screen" }] : [])
           .concat([{ button: "b", text: "Back" }])
    onBack: function() { if (page.full) { page.full = false; return true } return false }

    function step(d) { if (count) at = (at + d + count) % count }
    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Left || event.key === Buttons.lb) { step(-1); event.accepted = true }
        else if (event.key === Qt.Key_Right || event.key === Buttons.rb) { step(1); event.accepted = true }
        else if (Buttons.is(event, Buttons.a) && count) { full = !full; event.accepted = true }
        else if (event.key === Qt.Key_Down) { text.flick(1); event.accepted = true }
        else if (event.key === Qt.Key_Up) { text.flick(-1); event.accepted = true }
    }
    Component.onCompleted: forceActiveFocus()

    readonly property real gap: 48
    readonly property real shotWidth: count ? Math.round(width * 0.5) : 0

    Flickable {
        id: text
        width: (parent ? parent.width : 0) - (page.count ? page.shotWidth + page.gap : 0)
        height: parent ? parent.height : 0
        contentHeight: body.implicitHeight
        clip: true
        function flick(d) {
            contentY = Math.max(0, Math.min(contentHeight - height, contentY + d * height * 0.6))
        }
        Behavior on contentY { NumberAnimation { duration: Theme.normal; easing.type: Easing.OutCubic } }
        Text {
            id: body
            width: text.width
            text: page.game.description || "No description from its store or IGDB."
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBody
            lineHeight: 1.25
            wrapMode: Text.WordWrap
        }
    }
    Column {
        visible: page.count > 0
        x: text.width + page.gap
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
            text: page.count > 1 ? (page.at + 1) + " of " + page.count : ""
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
            anchors.fill: parent
            source: page.full ? (page.shots[page.at] || "") : ""
            fillMode: Image.PreserveAspectFit
            asynchronous: true
        }
        HintBar {
            z: 2
            anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin }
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
        anchors.fill: parent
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
