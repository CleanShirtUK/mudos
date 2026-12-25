import QtQuick
import Mudos

// The time for a clock on screen: `now`, new as each minute turns and at once
// when the time zone changes (setup).
Timer {
    id: clock
    property date now: new Date()
    function read() {
        now = new Date()
        interval = Format.toNextMinute()
    }
    interval: Format.toNextMinute()
    running: true
    repeat: true
    onTriggered: read()
    property Connections zone: Connections {
        target: Backend
        function onNotification(method, params) {
            if (method !== "system.timezoneChanged") return
            Date.timeZoneUpdated()
            clock.read()
        }
    }
}
