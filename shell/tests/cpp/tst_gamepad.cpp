// Controller presses as the shell's pages get them (src/gamepad.cpp), without a controller.
#include "gamepad.h"

#include <QQuickItem>
#include <QQuickWindow>
#include <QtTest>

class Window : public QQuickWindow {
public:
    int downs = 0;
protected:
    void keyPressEvent(QKeyEvent *e) override { if (e->key() == Qt::Key_Down) ++downs; }
};

class TestGamepad : public QObject {
    Q_OBJECT
    static constexpr int kStickDown = 1003;    // gamepad.cpp's own number for it
    static void button(Gamepad &pad, int b, bool down) {
        QMetaObject::invokeMethod(&pad, "onButton", Q_ARG(int, b), Q_ARG(bool, down), Q_ARG(QString, QStringLiteral("xbox")));
    }
private slots:
    // The stick held down as a page with a pointer opens (a web sign-in): the
    // stick is the pointer's from then on, and its release is not a key's.
    void heldAsAPointerPageOpens() {
        Window window;
        window.resize(400, 300);
        window.show();
        QVERIFY(QTest::qWaitForWindowExposed(&window));
        QQuickItem page(window.contentItem());
        page.setSize({400, 300});
        Gamepad pad(nullptr);
        pad.setTarget(&window);
        button(pad, kStickDown, true);
        QTRY_VERIFY(window.downs > 3);         // it repeats while held
        pad.setPointerItem(&page);
        button(pad, kStickDown, false);
        QTest::qWait(150);
        const int then = window.downs;
        QTest::qWait(400);
        QCOMPARE(window.downs, then);          // let go: nothing more
        pad.setPointerItem(nullptr);
    }
};

QTEST_MAIN(TestGamepad)
#include "tst_gamepad.moc"
