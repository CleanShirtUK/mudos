pragma Singleton
import QtQuick

QtObject {
    property bool available: false
    property string game: ""
    property bool gameInFront: false
    property string resolution: ""
    property var resolutions: []
    signal resolutionSet(string size, bool ok)
    function setResolution(size) {}
    function keepResolution(keep) {}
}
