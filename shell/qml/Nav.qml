pragma Singleton
import QtQuick
import Mudos

// What a press means as the player moves between the tiers of the menus: the
// areas (Home, Installed, Owned…), an area's categories, and what is in the open
// one. That is the layout's to say, so a view asks here and never which key:
//
//              areas                   into a category   back out of it
//   beside     the bumpers, the bar    A or Right        B or Left
//   tiers      the bumpers, or         A                 B
//              Left and Right
//
// `beside`: the categories stand beside what is in them.
// `tiers`: a category takes the place of the list it was in, so the
// blades themselves are what lies to the left and right. A row that uses Left
// and Right itself (a slider) keeps them.
QtObject {
    id: nav
    readonly property bool tiers: Theme.bladed
    // The areas in the order they are gone through. (A blade each; Search is
    // on Home's.)
    readonly property var areas: tiers ? Panes.areas.filter(a => a !== "search") : Panes.areas
    // The area after one, or before it; "" past the ends. (Downloads has a place
    // on the bar but is no area: it is left for those on either side.)
    function beside(area, by) {
        if (area === "downloads") return by < 0 ? "friends" : "settings"
        const at = areas.indexOf(area)
        return at < 0 ? "" : areas[at + by] || ""
    }
    signal turned(int by)              // to the next area, or the one before (Main)

    function isSide(event) { return event.key === Qt.Key_Left || event.key === Qt.Key_Right }
    function goesIn(event) { return Buttons.is(event, Buttons.a) || !tiers && event.key === Qt.Key_Right }
    function goesOut(event) { return Buttons.is(event, Buttons.b) || !tiers && event.key === Qt.Key_Left }
    // Left or Right, where they turn the areas: done. For a view that would
    // otherwise take them as steps of its own (a grid).
    function sideways(event) {
        if (!tiers || !isSide(event)) return false
        if (!event.isAutoRepeat) turned(event.key === Qt.Key_Left ? -1 : 1)
        event.accepted = true
        return true
    }
    // The same for a grid, `columns` across, beside its categories: Left from
    // its first column goes back to them (`out`).
    function fromGrid(view, columns, event, out) {
        if (sideways(event)) return true
        if (tiers || event.key !== Qt.Key_Left || view.currentIndex % columns > 0) return false
        if (!event.isAutoRepeat) { Sounds.play("back"); out() }
        event.accepted = true
        return true
    }
}
