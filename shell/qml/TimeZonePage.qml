import QtQuick
import Mudos

// Time zone (B23): the regions, then the places in one, each with its offset
// now. From setup (onChosen carries setup on) and System › Time zone.
SubPage {
    id: page
    title: qsTr("Time zone")
    property var info: ({ zones: [] })
    property string region: ""
    property var onChosen: null
    hints: [{ button: "a", text: qsTr("Select") }, { button: "b", text: qsTr("Back") }]

    loading: !loaded
    onRetry: refresh
    function refresh() {
        Backend.call("system.timezone", {}, (r, e) => {
            if (!page.answered(e || (r ? "" : qsTr("no answer")))) return
            page.info = r
            // From System: on the zone in use, B goes back to the regions.
            if (!page.onChosen && !page.region && page.current) page.openRegion(page.current.region)
        })
    }
    Component.onCompleted: refresh()
    readonly property var zones: info.zones || []
    readonly property var regions: zones.map(z => z.region).filter((r, i, all) => all.indexOf(r) === i)
    function zone(id) { return zones.find(z => z.id === id) || null }
    readonly property var current: zone(info.zone || "")
    readonly property var suggested: info.suggested && info.suggested !== info.zone ? zone(info.suggested) : null
    function label(z) { return z ? (z.region === "Other" ? z.city : z.city + ", " + regionName(z.region)) : "" }

    // The zone list's own names for the oceans are adjectives ("Indian").
    function regionName(r) {
        return r === "Indian" ? qsTr("Indian Ocean") : r === "Atlantic" ? qsTr("Atlantic Ocean")
             : r === "Pacific" ? qsTr("Pacific Ocean") : r === "Arctic" ? qsTr("Arctic Ocean") : r
    }

    onBack: function() {
        if (!page.region) return false
        const was = page.region
        page.region = ""
        Qt.callLater(() => list.currentIndex = page.regions.indexOf(was) + (page.suggested ? 1 : 0))
        return true
    }

    function openRegion(name) {
        page.region = name
        const at = page.zones.filter(z => z.region === name).findIndex(z => z.id === page.info.zone)
        Qt.callLater(() => list.currentIndex = Math.max(0, at))
    }

    function choose(id) {
        Busy.run("timezone", qsTr("Setting the time zone…"), "system.setTimezone", { zone: id }, () => {
            page.shell.toast(qsTr("Time zone set: %1").arg(page.label(page.zone(id))), "good")
            const next = page.onChosen
            page.shell.pop(page)
            if (next) next(id)
        }, { about: id })
    }

    aside: ({
        title: page.current ? page.label(page.current) : qsTr("Not set"),
        about: qsTr("Sets the clock on Home, in saves and in games. Pick the place nearest you."),
        facts: page.current ? [{ label: qsTr("Difference from UTC"), value: page.current.offset }] : [] })

    MenuList {
        id: list
        width: page.listWidth
        height: parent.height
        focus: true
        items: page.region
            ? page.zones.filter(z => z.region === page.region).map(z => ({
                  text: z.city, detail: z.id === page.info.zone ? z.offset + "  ✓" : z.offset,
                  busy: Busy.about("timezone") === z.id ? Busy.text("timezone") : "",
                  action: () => page.choose(z.id) }))
            : (page.suggested ? [{ text: qsTr("Use %1").arg(page.suggested.city), detail: qsTr("Suggested"), busy: Busy.text("timezone"),
                                   action: () => page.choose(page.suggested.id) }] : [])
              .concat(page.regions.map(r => ({
                  text: page.regionName(r), detail: page.current && page.current.region === r ? page.current.city : "",
                  action: () => page.openRegion(r) })))
    }
}
