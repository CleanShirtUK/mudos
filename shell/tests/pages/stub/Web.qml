pragma Singleton
import QtQuick

// The browser's shared cookies (Chromium): not here.
QtObject {
    property var forgot: []
    property int cleared: 0
    function forget(sites) { forgot = forgot.concat(sites) }
    function clear() { cleared++ }
    function address(text) { return "https://example.org/?q=" + text }
    function site(url) { return String(url).replace(/^https?:\/\/|\/.*$/g, "") }
}
