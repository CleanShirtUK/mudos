import QtQuick
import QtTest
import "../qml"

// Run by daemon/tests/test_shell_qml.py (qmltestrunner).
TestCase {
    name: "RowKeeper"
    Component { id: maker; RowKeeper {} }
    readonly property var nets: ["Alpha", "Home", "Zed"].map(n => ({ key: n, text: n }))
    function test_follows_its_row() {
        const k = maker.createObject(this)
        k.chose(nets[1])
        compare(k.follow([{ key: "Aa", text: "Aa" }].concat(nets), 1), 2)
        verify(!k.tooSoon())            // the same network: A works at once
        k.destroy()
    }
    function test_its_row_is_gone() {
        const k = maker.createObject(this)
        k.chose(nets[1])
        compare(k.follow([nets[0], nets[2]], 1), 1)
        verify(k.tooSoon())             // another network came under the finger
        k.chose(nets[2])                // the player moved: theirs now
        verify(!k.tooSoon())
        k.destroy()
    }
    function test_install_becomes_something_else() {
        const k = maker.createObject(this, { settle: 200 })
        k.chose({ text: "Install" })
        compare(k.follow([{ text: "Install", busy: "Starting…" }], 0), 0)
        verify(!k.tooSoon())
        k.follow([{ text: "Pause download" }], 0)
        verify(k.tooSoon())
        wait(250)
        verify(!k.tooSoon())
        k.destroy()
    }
    // Everywhere else a switch can be pressed as fast as the player likes.
    function test_other_menus_never_wait() {
        const k = maker.createObject(this)
        k.chose({ text: "Turn on" })
        k.follow([{ text: "Turn off" }], 0)
        verify(!k.tooSoon())
        k.destroy()
    }
}
