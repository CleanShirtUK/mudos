import QtQuick
import QtTest
import Mudos
import MudosTested

// Run by daemon/tests/test_shell_qml.py (qmltestrunner).
TestCase {
    name: "Sounds"
    function init() {
        Themes.own = []
        Themes.base = ["move-1", "move-2", "move-3", "confirm", "launch", "launch-short", "guide-open", "boot-wait"]
            .map(n => "sounds/" + n + ".wav")
        Motion.reduced = false; Gamescope.gameInFront = false
        Sounds.playedAt = ({}); Sounds.turn = null
        SoundPlayer.connected = true
        Sounds.begin()
        Themes.changed()
    }
    function files(id) { return (Sounds.effects[id] || []).map(e => e.toString().replace("file:///", "").replace("sounds/", "")).join(" ") }
    function plays(id) { return (Sounds.effects[id] || []).reduce((n, e) => n + (SoundPlayer.played[e.toString()] || 0), 0) }
    function playing(id) { return Sounds.effects[id].some(e => SoundPlayer.playing.includes(e.toString())) }

    function test_the_base_has_the_defaults() {
        compare(files("move"), "base/move-1.wav base/move-2.wav base/move-3.wav")
        compare(files("back"), "")
        Sounds.play("back")          // no file: nothing, and no error
    }
    // One file in place of three variants, or a sound with no short version:
    // the base's others must not come through.
    function test_a_theme_replaces_the_whole_sound() {
        Themes.own = ["sounds/move.wav", "sounds/launch.wav"]
        Themes.changed()
        compare(files("move"), "own/move.wav")
        compare(files("launch"), "own/launch.wav")
        compare(files("launch-short"), "")
        compare(files("confirm"), "base/confirm.wav")
    }
    // Held, a direction repeats every 70 ms: not every step is heard.
    function test_held_direction() {
        for (let i = 0; i < 20; i++) { Sounds.play("move"); wait(20) }
        verify(plays("move") >= 2 && plays("move") <= 5, plays("move"))
        wait(1); Sounds.play("confirm"); wait(1); Sounds.play("confirm")
        compare(plays("confirm"), 2)
    }
    function test_never_the_same_variant_twice() {
        let before = null
        for (let i = 0; i < 30; i++) {
            Sounds.playedAt = ({}); wait(1); Sounds.play("move")
            verify(Sounds.last.toString() !== before)
            before = Sounds.last.toString()
        }
    }
    function test_over_a_game() {
        Gamescope.gameInFront = true
        Sounds.play("confirm"); Sounds.play("guide-open")
        compare(plays("confirm"), 0)
        compare(plays("guide-open"), 1)
    }
    function test_reduced_motion_plays_the_short_one() {
        Motion.reduced = true
        Sounds.play("launch"); wait(1); Sounds.play("confirm")
        compare([plays("launch"), plays("launch-short"), plays("confirm")], [0, 1, 1])
    }
    // Off costs nothing, and on again needs no restart.
    function test_off_loads_nothing() {
        Sounds.enabled = false
        compare(Object.keys(Sounds.effects).length, 0)
        compare(SoundPlayer.files.length, 0)
        Sounds.play("launch")
        Sounds.enabled = true
        verify(SoundPlayer.ready(Sounds.effects["launch"][0]))
    }
    // One press, one sound: the bigger of the two, whichever came first.
    function test_one_press_one_sound() {
        Sounds.play("confirm"); Sounds.play("guide-open")
        verify(!playing("confirm"))
        verify(playing("guide-open"))
        wait(1)
        Sounds.play("launch"); Sounds.play("confirm"); Sounds.play("guide-open")
        compare([plays("launch"), plays("confirm"), plays("guide-open")], [1, 1, 1])
    }
    ListView {   // no key behaviour of its own here: the test moves it
        id: view
        model: 9
        currentIndex: 3
    }
    function test_a_view_sounds_only_what_a_press_does() {
        view.forceActiveFocus()
        view.currentIndex = 5; wait(1)
        compare(plays("move"), 0)                 // moved by itself
        Sounds.step(view, { key: Qt.Key_Down, isAutoRepeat: false }); view.currentIndex = 6; wait(1)
        compare(plays("move"), 1)
        Sounds.step(view, { key: Qt.Key_F13, isAutoRepeat: false }); view.currentIndex = 7; wait(1)
        compare(plays("move"), 1)                 // not a direction
    }
    // Sleep and power off wait for their sound, and never for one that is not there.
    function test_power_waits_only_for_a_sound() {
        compare(Sounds.lead("power-off", 750), 0)      // no file
        compare(Sounds.lead("launch", 750), 750)
        SoundPlayer.connected = false                  // no sound server
        compare(Sounds.lead("launch", 750), 0)
        SoundPlayer.connected = true
        Sounds.level = 0
        compare(Sounds.lead("launch", 750), 0)
        Sounds.level = 0.6
    }
    function test_the_wait_goes_round_until_stopped() {
        Sounds.play("boot-wait")
        verify(playing("boot-wait"))
        compare(SoundPlayer.looping.length, 1)
        Sounds.stop("boot-wait")
        verify(!playing("boot-wait"))
        wait(1); Sounds.play("confirm")
        compare(SoundPlayer.looping.length, 1)
    }
}
