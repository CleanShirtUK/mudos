pragma Singleton
import QtQuick

QtObject {
    property var controllers: []
    property string style: "xbox"
    property bool keyboard: false
    property bool ready: true
    property bool mouseMode: false
    property var profile: ({})
    property var pointerItem: null
    property bool passthrough: false
    signal input()
    function closeKeyboards() {}
    function registerKeyboard(item) {}
    function unregisterKeyboard(item) {}
    function syncKeyboard() {}
    signal rumbled(string id, bool ok)
    function rumble(id, ms) {}
    function tapGame(buttons, ms) { return true }
}
