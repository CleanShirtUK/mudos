import QtQuick
import Mudos

// Text that fades over when it changes (Liquid, Full motion): the clock's
// minutes, a button hint's label. Otherwise it simply changes.
Item {
    id: roll
    property string text: ""
    property alias font: now.font
    property alias color: now.color
    property alias style: now.style
    property alias styleColor: now.styleColor
    readonly property bool rolls: Theme.surfaceStyle.material === "liquid" && Motion.full
    implicitWidth: now.implicitWidth
    implicitHeight: now.implicitHeight
    width: implicitWidth
    height: implicitHeight

    property real p: 1
    onTextChanged: {
        if (!rolls || !now.text) { now.text = text; return }
        was.text = now.text
        now.text = text
        rolling.restart()
    }
    Component.onCompleted: now.text = text
    NumberAnimation on p { id: rolling; running: false; from: 0; to: 1; duration: Motion.moveTime; easing.type: Motion.curve }

    Text {
        id: was
        visible: roll.p < 1
        font: now.font
        color: now.color
        style: now.style
        styleColor: now.styleColor
        opacity: 1 - roll.p
    }
    Text {
        id: now
        opacity: roll.p
    }
}
