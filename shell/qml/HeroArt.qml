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
        if ((second ? two : one).url !== art.url) (second ? one : two).url = art.url
        settle()
    }
    // The one that has the picture wanted, once it is here. Said outright, never
    // as "the other one": a picture kept in memory is ready at once, and both
    // ways here (show, and its status) are then taken.
    function settle() {
        const has = it => it.url === art.url && it.status === Image.Ready
        if (!art.url || has(second ? two : one)) return
        if (has(one)) second = false
        else if (has(two)) second = true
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
            if (status === Image.Ready) art.settle()
            if (status === Image.Error) { Ui.markArtMissing(url); art.failures++ }
        }
    }
    Hero { id: one; shown: !art.second }
    Hero { id: two; shown: art.second }
}
