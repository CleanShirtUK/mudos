import QtQuick
import Mudos

// A shelf's or section's heading: its title, then its subheading underneath
// it (never beside it, where a long one ran off the screen: OBS-12), wrapped
// to the width it is given. Its height follows what it holds, so the shelf
// below starts after it whatever the wording or language.
Item {
    id: heading
    property string title: ""
    property string subtitle: ""
    property color subtitleColor: Theme.textDim
    property int subtitleLines: 2
    implicitHeight: words.height
    implicitWidth: words.implicitWidth
    // On the wallpaper: a soft glow behind it (Halo), never a panel.
    Halo { target: words }
Column {
    id: words
    width: parent.width
    spacing: 4

    Text {
        width: parent.width
        text: heading.title
        color: Theme.text
        font.family: Theme.headingFont
        font.pixelSize: Theme.textLarge
        font.weight: Theme.headingWeight
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
        elide: Text.ElideRight
    }
    Text {
        width: parent.width
        visible: heading.subtitle !== ""
        text: heading.subtitle
        color: heading.subtitleColor
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
        wrapMode: Text.WordWrap
        maximumLineCount: heading.subtitleLines
        elide: Text.ElideRight
    }
}
}
