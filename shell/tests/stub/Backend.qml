pragma Singleton
import QtQuick

// Stands in for the shell's Backend: a test answers each call itself.
QtObject {
    property var calls: []
    function call(method, params, callback) { calls = calls.concat([{ method: method, params: params, answer: callback }]) }
}
