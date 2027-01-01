import QtQuick
import QtQuick.Effects
import Mudos

// The name of an entry: grey, and white with a soft light round it as it is
// chosen (`lit`, 0 to 1). One size throughout.
Text {
    id: words
    property real lit: 0
    property real dim: 0.47
    textFormat: Text.PlainText
    color: Theme.text
    opacity: dim + (1 - dim) * lit
    font.family: Theme.font
    font.pixelSize: Theme.textBody
    font.weight: Font.Medium
    elide: Text.ElideRight
    layer.enabled: lit > 0.02
    layer.effect: MultiEffect {
        autoPaddingEnabled: true
        shadowEnabled: true
        shadowColor: "#ffffff"
        shadowBlur: 0.42
        shadowHorizontalOffset: 0
        shadowVerticalOffset: 0
        shadowOpacity: 0.9 * words.lit
    }
}
