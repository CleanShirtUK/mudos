import QtQuick

// A store's own web page (Chromium): not opened here.
Item {
    property bool active: false
    property bool pointer: false
    property var host: null
    property bool persistSso: false
    property string capture: ""
    property string captureScript: ""
    property string captureCookieDomain: ""
    property var captureCookieNames: []
    property string url: ""
    signal captured(string value)
    signal hostMessage(string frame)
    signal cancelRequested()
}
