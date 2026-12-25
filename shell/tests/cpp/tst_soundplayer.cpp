#include "soundplayer.h"

#include <QElapsedTimer>
#include <QFile>
#include <QLocalServer>
#include <QLocalSocket>
#include <QTemporaryDir>
#include <QTest>
#include <memory>
#include <sys/stat.h>

// Sound may never hold the interface up: whatever the sound server or a file
// does, each call returns at once and quitting is quick.
class TestSoundPlayer : public QObject {
    Q_OBJECT
    QTemporaryDir dir;
    QUrl wav(const char *name, int rate = 48000)
    {
        const QByteArray samples(rate / 10 * 2, '\x10');
        QByteArray d;
        const auto n = [&d](quint32 v, int bytes) { for (int i = 0; i < bytes; ++i) d.append(char(v >> (8 * i))); };
        d += "RIFF"; n(36 + samples.size(), 4); d += "WAVEfmt "; n(16, 4); n(1, 2); n(1, 2); n(rate, 4); n(rate * 2, 4); n(2, 2); n(16, 2);
        d += "data"; n(samples.size(), 4); d += samples;
        QFile f(dir.filePath(name));
        if (!f.open(QIODevice::WriteOnly)) qFatal("no test file");
        f.write(d);
        return QUrl::fromLocalFile(f.fileName());
    }
    // The longest any one of many calls took, ms.
    static qint64 longestCall(SoundPlayer &p, const QUrl &u, int times = 300)
    {
        qint64 worst = 0;
        for (int i = 0; i < times; ++i) {
            QElapsedTimer t; t.start();
            p.play(u, 0.5); p.ready(u); p.stop(u);
            worst = std::max(worst, t.elapsed());
            QTest::qSleep(2);
        }
        return worst;
    }
    static qint64 quitting(std::unique_ptr<SoundPlayer> &p) { QElapsedTimer t; t.start(); p.reset(); return t.elapsed(); }

private slots:
    void no_server()
    {
        qputenv("PULSE_SERVER", "unix:" + dir.filePath("nobody").toUtf8());
        auto p = std::make_unique<SoundPlayer>();
        const QUrl u = wav("a.wav");
        p->play(u, 1);               // before anything is loaded
        p->load({u, wav("b.wav", 22050), QUrl::fromLocalFile("/nonexistent.wav")});
        QVERIFY(longestCall(*p, u) < 50);
        QVERIFY(!p->ready(u));
        QVERIFY(quitting(p) < 200);
    }
    // Takes the connection and never says a word.
    void a_server_that_never_answers()
    {
        QLocalServer server;
        const QString path = dir.filePath("mute");
        QVERIFY(server.listen(path));
        qputenv("PULSE_SERVER", "unix:" + path.toUtf8());
        auto p = std::make_unique<SoundPlayer>();
        const QUrl u = wav("a.wav");
        p->load({u});
        QTRY_VERIFY(server.hasPendingConnections());
        auto *first = server.nextPendingConnection();
        QVERIFY(longestCall(*p, u) < 50);
        QVERIFY(!p->ready(u));
        QTRY_COMPARE_WITH_TIMEOUT(first->state(), QLocalSocket::UnconnectedState, 5000);   // given up on
        QTRY_VERIFY_WITH_TIMEOUT(server.hasPendingConnections(), 8000);                    // and tried again
        QVERIFY(quitting(p) < 200);
    }
    // The thread is stuck for good (a pipe nobody writes to stands in for a
    // sound library that never returns).
    void a_stuck_thread()
    {
        const QString pipe = dir.filePath("pipe.wav");
        QCOMPARE(mkfifo(pipe.toUtf8().constData(), 0600), 0);
        auto p = std::make_unique<SoundPlayer>();
        const QUrl u = wav("a.wav");
        p->load({QUrl::fromLocalFile(pipe), u});
        QTest::qWait(100);
        QVERIFY(longestCall(*p, u) < 50);
        QVERIFY(quitting(p) < 500);
    }
    void sounds_off_starts_nothing()
    {
        auto p = std::make_unique<SoundPlayer>();
        p->load({});
        p->play(wav("a.wav"), 1);
        QVERIFY(quitting(p) < 20);
    }
};

QTEST_GUILESS_MAIN(TestSoundPlayer)
#include "tst_soundplayer.moc"
