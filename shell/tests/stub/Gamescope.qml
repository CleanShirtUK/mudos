pragma Singleton
import QtQuick

QtObject {
    property bool available: false
    property bool gameInFront: false
    property int refreshRate: 0
    property var refreshRates: []
    function setRefreshRate(hz) {}
}
