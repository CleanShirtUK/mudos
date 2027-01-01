import QtQuick
import Mudos

// Short facts, each on a line of its own behind its glyph: a clock for when
// it was played, a disk for its size. Several facts are never run together
// on one line (docs/themes/README.md). `items`: [{ icon, text, tone? }], as
// Format.facts gives them; an entry without text is left out. `room`: the
// height there is (0: any): the facts past it are left out whole, so the
// most telling come first.
Column {
    id: facts
    property var items: []
    property color ink: Theme.text
    property color glyph: Theme.panes ? Theme.textDim : Theme.accentText
    property int size: Theme.textSmall
    property real room: 0
    readonly property int line: Theme.panes ? 32 : Math.round(size * 1.3)
    readonly property int most: room > 0 ? Math.max(0, Math.floor((room + spacing) / (line + spacing))) : 1000
    readonly property var shown: (items || []).filter(x => x && x.text).slice(0, most)
    readonly property int mark: Theme.panes ? 30 : Math.round(size * 1.15)
    visible: shown.length > 0
    spacing: Theme.panes ? 12 : 10
    function toned(tone, plain) {
        return tone === "good" ? Theme.good : tone === "warn" ? Theme.warn : tone === "bad" ? Theme.bad : plain
    }
    Repeater {
        model: facts.shown.length
        Row {
            id: row
            required property int index
            readonly property var fact: facts.shown[index] || ({})
            width: facts.width
            height: facts.line
            spacing: Math.round(facts.size * 0.6)
            Icon {
                anchors.verticalCenter: parent.verticalCenter
                name: row.fact.icon || "info"
                size: facts.mark
                color: facts.toned(row.fact.tone, facts.glyph)
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                width: row.width - facts.mark - row.spacing
                text: row.fact.text || ""
                textFormat: Text.PlainText
                color: facts.toned(row.fact.tone, facts.ink)
                font.family: Theme.font
                font.pixelSize: facts.size
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(facts.size * 0.8)
                elide: Text.ElideRight
            }
        }
    }
}
