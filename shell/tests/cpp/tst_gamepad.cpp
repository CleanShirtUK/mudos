// Controller presses as the shell's pages get them (src/gamepad.cpp), without a controller.
#include "gamepad.h"

#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLocalServer>
#include <QLocalSocket>
#include <QQuickItem>
#include <QQuickWindow>
#include <QSignalSpy>
#include <QTemporaryDir>
#include <QtTest>

class Window : public QQuickWindow {
public:
    int downs = 0;
    QList<int> keys;
protected:
    void keyPressEvent(QKeyEvent *e) override {
        if (e->key() == Qt::Key_Down) ++downs;
        keys << e->key();
        QQuickWindow::keyPressEvent(e);
    }
};

// An item that takes every key it is given.
class Taker : public QQuickItem {
public:
    using QQuickItem::QQuickItem;
    QList<int> keys;
    bool text = false;      // a text field
    QVariant inputMethodQuery(Qt::InputMethodQuery q) const override { return q == Qt::ImEnabled ? text : QVariant(); }
protected:
    void keyPressEvent(QKeyEvent *e) override { keys << e->key(); e->accept(); }
};

// A stand-in for the input engine (mudos-inputd's shell socket).
class Engine : public QObject {
public:
    QLocalServer server;
    QLocalSocket *shell = nullptr;
    explicit Engine(const QString &path) {
        connect(&server, &QLocalServer::newConnection, this, [this] { shell = server.nextPendingConnection(); });
        server.listen(path);
    }
    void send(const QJsonObject &o) {
        shell->write(QJsonDocument(o).toJson(QJsonDocument::Compact) + '\n');
        shell->flush();
    }
    void pads(const QList<int> &ids) {
        QJsonArray list;
        for (int id : ids) list << QJsonObject{{"id", id}, {"name", "Pad"}, {"style", "xbox"}};
        send({{"t", "pads"}, {"pads", list}});
    }
    void axis(int id, const char *a, int v) { send({{"t", "a"}, {"id", id}, {"a", a}, {"v", v}}); }
    void guide(int id, bool down) { send({{"t", "b"}, {"id", id}, {"b", "guide"}, {"v", down ? 1 : 0}}); }
    void quit() { server.close(); shell->disconnectFromServer(); }
};

class TestGamepad : public QObject {
    Q_OBJECT
    static constexpr int SDL_BUTTON_SOUTH = 0;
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

    // A dialog over a web sign-in has the controller: neither the page's own
    // handling of the buttons nor its pointer acts behind it.
    void aDialogOverAWebPage() {
        Window window;
        window.resize(400, 300);
        window.show();
        QVERIFY(QTest::qWaitForWindowExposed(&window));
        QQuickItem page(window.contentItem()), dialog(window.contentItem());
        for (QQuickItem *scope : {&page, &dialog}) {
            scope->setFlag(QQuickItem::ItemIsFocusScope);
            scope->setSize({400, 300});
        }
        Taker web(&page), buttons(&page), keyboard(&page), question(&dialog);
        web.setSize({400, 300});
        keyboard.setVisible(false);
        Gamepad pad(nullptr);
        pad.setTarget(&window);
        pad.registerKeyboard(&keyboard);
        web.forceActiveFocus();
        pad.setInterceptor(&buttons);
        pad.setPointerItem(&web);
        button(pad, 1, true); button(pad, 1, false);              // B
        QCOMPARE(buttons.keys, QList<int>{Gamepad::KeyB});
        button(pad, kStickDown, true); button(pad, kStickDown, false);   // the pointer's
        QCOMPARE(web.keys.size(), 0);

        question.forceActiveFocus();
        button(pad, 1, true); button(pad, 1, false);
        button(pad, kStickDown, true); button(pad, kStickDown, false);
        QCOMPARE(buttons.keys.size(), 1);
        QCOMPARE(question.keys, (QList<int>{Gamepad::KeyB, Qt::Key_Down}));
        QSignalSpy clicked(&pad, &Gamepad::touchpadClicked);
        QMetaObject::invokeMethod(&pad, "onTouchpad", Q_ARG(int, 0), Q_ARG(int, 1), Q_ARG(float, 0), Q_ARG(float, 0));
        QCOMPARE(clicked.count(), 0);
        keyboard.setVisible(true);                                // opened late, by the page's own answer
        button(pad, 0, true); button(pad, 0, false);
        QCOMPARE(keyboard.keys.size(), 0);
        keyboard.setVisible(false);

        web.forceActiveFocus();                                   // answered: the page has it back
        button(pad, 1, true); button(pad, 1, false);
        QCOMPARE(buttons.keys.size(), 2);
        pad.setPointerItem(nullptr);
        pad.setInterceptor(nullptr);
        pad.unregisterKeyboard(&keyboard);
    }

    // A controller, or the whole input engine, gone with a stick and Guide
    // held: the pointer stops, and nobody pressed Guide.
    // A real keyboard drives the shell: letters are the pad's buttons, but not
    // in a text field or with Ctrl, and the pad takes the hints back.
    void aRealKeyboard() {
        Gamepad pad(nullptr);
        struct Filter : QObject {
            Gamepad *pad;
            bool eventFilter(QObject *o, QEvent *e) override { return pad->deskInput(o, e); }
        } filter;
        filter.pad = &pad;
        qApp->installEventFilter(&filter);
        Window window;
        window.resize(200, 200);
        auto *page = new Taker(window.contentItem());
        window.show();
        QVERIFY(QTest::qWaitForWindowExposed(&window));
        pad.setTarget(&window);
        page->forceActiveFocus();
        QSignalSpy guide(&pad, &Gamepad::guidePressed);
        QVERIFY(!pad.keyboard());
        for (int k : {Qt::Key_X, Qt::Key_Q, Qt::Key_PageDown, Qt::Key_K, Qt::Key_Down}) QTest::keyClick(&window, Qt::Key(k));
        QVERIFY(pad.keyboard());
        QTest::keyClick(&window, Qt::Key_X, Qt::ControlModifier);
        QTest::keyClick(&window, Qt::Key_Home);
        QCOMPARE(guide.count(), 1);
        const QList<int> wanted{Gamepad::KeyX, Gamepad::KeyLB, Gamepad::KeyRB, Qt::Key_K, Qt::Key_Down, Qt::Key_Control, Qt::Key_X};
        QCOMPARE(page->keys, wanted);
        page->keys.clear();
        page->setFlag(QQuickItem::ItemAcceptsInputMethod);
        page->text = true;
        QTest::keyClick(&window, Qt::Key_X);
        QCOMPARE(page->keys, QList<int>{Qt::Key_X});
        button(pad, SDL_BUTTON_SOUTH, true);
        button(pad, SDL_BUTTON_SOUTH, false);
        QVERIFY(!pad.keyboard());
        QVERIFY(!pad.tapGame({"select"}));      // no engine
        qApp->removeEventFilter(&filter);
    }

    void goneWhileHeld_data() {
        QTest::addColumn<bool>("engineGoes");
        QTest::newRow("the controller") << false;
        QTest::newRow("the input engine") << true;
    }
    void goneWhileHeld() {
        QFETCH(bool, engineGoes);
        QTemporaryDir dir;
        Engine engine(dir.path() + "/in");
        qputenv("MUDOS_INPUT_SOCKET", (dir.path() + "/in").toUtf8());
        qunsetenv("MUDOS_NO_GAMEPAD");
        Window window;
        window.resize(4000, 3000);
        window.show();
        QVERIFY(QTest::qWaitForWindowExposed(&window));
        QQuickItem page(window.contentItem());
        page.setSize({400000, 3000});                             // room to go on moving
        Gamepad pad(nullptr);
        qputenv("MUDOS_NO_GAMEPAD", "1");
        pad.setTarget(&window);
        QTRY_VERIFY(engine.shell);
        engine.pads({1, 2});
        QTRY_COMPARE(pad.controllers().size(), 2);
        pad.setPointerItem(&page);
        const double start = pad.pointerPos().x();
        engine.axis(1, "leftx", 32767);
        QTRY_VERIFY(pad.pointerPos().x() > start + 20);
        QVERIFY(pad.tapGame({"select", "start"}));          // (the engine plays it in the game)
        QByteArray told;
        QTRY_VERIFY((told += engine.shell->readAll()).contains("\"t\":\"tap\""));
        QSignalSpy guide(&pad, &Gamepad::guidePressed), held(&pad, &Gamepad::guideHeld);
        engine.guide(1, true);
        QTest::qWait(100);
        if (engineGoes) engine.quit(); else engine.pads({2});
        QTRY_VERIFY(pad.controllers().size() < 2);
        QTest::qWait(100);
        const double then = pad.pointerPos().x();
        QTest::qWait(900);
        QCOMPARE(pad.pointerPos().x(), then);
        QCOMPARE(guide.count(), 0);
        QCOMPARE(held.count(), 0);
        if (!engineGoes) {                                        // the other one still works
            engine.guide(2, true);
            engine.guide(2, false);
            QTRY_COMPARE(guide.count(), 1);
        }
        pad.setPointerItem(nullptr);
    }
};

QTEST_MAIN(TestGamepad)
#include "tst_gamepad.moc"
