import QtQuick

// Stands in for Qt's, so that a test makes no sound: it counts instead.
QtObject {
    enum Loop { Infinite = 1000 }
    enum Status { Null, Loading, Ready, Error }
    property int status: 2
    property url source
    property int loops: 1
    property real volume: 1
    property int plays: 0
    property bool playing: false
    function play() { plays++; playing = true }
    function stop() { playing = false }
}
