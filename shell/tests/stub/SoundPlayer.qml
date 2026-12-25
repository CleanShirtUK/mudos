pragma Singleton
import QtQuick

// Stands in for the shell's (src/soundplayer.cpp): it counts, and makes no sound.
QtObject {
    property var files: []
    property var played: ({})     // file -> times
    property var playing: []
    property var looping: []
    property bool connected: true
    function load(list) { files = list.map(String); played = {}; playing = []; looping = [] }
    function play(file, volume, loop) {
        const f = String(file); played[f] = (played[f] || 0) + 1
        playing = playing.concat(f); if (loop) looping = looping.concat(f)
    }
    function stop(file) { playing = playing.filter(f => f !== String(file)) }
    function ready(file) { return connected && files.includes(String(file)) }
}
