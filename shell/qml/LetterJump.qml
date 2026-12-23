import QtQuick
import Mudos

// Jump through a long list by first letter: left/right picks, A jumps, B closes.
// letters: [{letter, row}] from GameFilter.letters().
FocusScope {
    id: strip
    property var letters: []
    property var returnFocus: null
    property int index: 0
    signal jump(int row)
    visible: false
    height: 112

    function show(currentRow) {
        index = 0
        for (let i = 0; i < letters.length; i++)
            if (letters[i].row <= currentRow) index = i
        visible = true
        forceActiveFocus()
    }
    function hide() { visible = false; if (returnFocus) returnFocus.forceActiveFocus() }

    Keys.onPressed: (event) => {
        if (event.key === Qt.Key_Left) { index = Math.max(0, index - 1); jump(letters[index].row); Sounds.play("letter-jump") }
        else if (event.key === Qt.Key_Right) { index = Math.min(letters.length - 1, index + 1); jump(letters[index].row); Sounds.play("letter-jump") }
        else if (Buttons.is(event, Buttons.a) || Buttons.is(event, Buttons.b) || event.key === Buttons.select) hide()
        else return
        event.accepted = true
    }

    Glass {
        solid: true
        anchors.fill: parent
        ListView {
            id: row
            anchors { fill: parent; margins: 16 }
            orientation: ListView.Horizontal
            spacing: 6
            interactive: false
            model: strip.letters
            currentIndex: strip.index
            highlightRangeMode: ListView.ApplyRange
            preferredHighlightBegin: width / 2 - 40
            preferredHighlightEnd: width / 2 + 40
            highlightMoveDuration: Theme.fast
            delegate: Rectangle {
                required property var modelData
                required property int index
                readonly property bool on: index === strip.index
                width: 72
                height: row.height
                radius: Theme.radius
                color: "transparent"
                Gel { anchors.fill: parent; radius: Theme.radius; visible: parent.on }
                Text {
                    anchors.centerIn: parent
                    text: modelData.letter
                    color: parent.on ? Theme.selectedText : Theme.textDim
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.Bold
                }
            }
        }
    }
}
