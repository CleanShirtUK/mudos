import QtQuick
import Mudos

// Liquid: the chosen row of a plain list, as one lens that slides from row to
// row on the list's Backing (as Friends and System's menu). The list sets
// highlightFollowsCurrentItem off, and its rows draw no box of their own:
// see DownloadsPage and AchievementsPage.
FlowLens {
    property Item view: null
    target: view ? view.currentItem : null
    live: !!view && view.activeFocus && !!target
    z: 0
    slab: Theme.glassy
    tint: slab ? Theme.accent : Theme.fade(Theme.accent, 0.5)
    radius: Theme.radius
    opacity: live && (!target || target.opacity > 0.5) ? 1 : 0
}
