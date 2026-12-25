pragma Singleton
import QtQuick

// Stands in for the shell's Backend: a test answers each call itself, whenever it likes.
QtObject {
    property bool connected: true
    property var games: null
    property var running: null
    property var jobs: []
    property var providers: []
    property string providersError: ""
    signal notification(string method, var params)
    property var calls: []
    function call(method, params, callback) { calls.push({ method: method, params: params || {}, answer: callback || (() => {}) }) }
    function asked(method) { return calls.filter(c => c.method === method) }
    function retryProviders() {}
    function previewValue(name) { return "" }
}
