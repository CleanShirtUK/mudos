import QtQuick
import Mudos

// A game's wide art filling its place: a new picture fades in over the old one
// once it is here. Art not known to fail first (Ui.missingArt), as GameArt.
Item {
    id: art
    property var pictures: ({})
    clip: true
    property int failures: 0
    readonly property string url: {
        failures
        const a = pictures
        return a ? [a.hero, a.landscape, a.cover].find(u => u && !Ui.artMissing(u)) || "" : ""
    }
    property bool second: false
    function show() {
        if (!art.url) return
        const next = second ? one : two, now = second ? two : one
        if (now.url === art.url) return
        next.url = art.url
        if (next.status === Image.Ready) second = !second
    }
    Timer { id: calm; interval: 180; onTriggered: art.show() }
    onUrlChanged: calm.restart()
    Component.onCompleted: show()
    component Hero: Image {
        property string url: ""
        property bool shown: false
        anchors.fill: parent
        source: !url ? "" : /^https?:/.test(url) ? "image://art/" + encodeURIComponent(url) : url
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        sourceSize: Qt.size(1920, 1080)
        z: shown ? 1 : 0
        opacity: shown && art.url ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
        onStatusChanged: {
            if (status === Image.Ready && url === art.url && !shown) art.second = !art.second
            if (status === Image.Error) { Ui.markArtMissing(url); art.failures++ }
        }
    }
    Hero { id: one; shown: !art.second }
    Hero { id: two; shown: art.second }
}
