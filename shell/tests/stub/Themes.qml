pragma Singleton
import QtQuick

// Stands in for the shell's Themes: the files the theme and the base have.
QtObject {
    property var own: []
    property var base: []
    signal changed()
    function asset(path) { return own.includes(path) ? "file:///own/" + path : "" }
    function assetOrBase(path) { return asset(path) || (base.includes(path) ? "file:///base/" + path : "") }
}
