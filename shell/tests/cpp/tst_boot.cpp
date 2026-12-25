// Resets asked of the root helper (src/boot.cpp), with a systemctl of its own:
// a refusal must come back, or the player sees a button that does nothing.
#include "boot.h"

#include <QFile>
#include <QSignalSpy>
#include <QTemporaryDir>
#include <QtTest>

class TestBoot : public QObject {
    Q_OBJECT
    QTemporaryDir dir;
    // Writes what it is asked, then ends as the unit would.
    void systemctl(int unitExit) {
        QFile f(dir.path() + "/systemctl");
        QVERIFY(f.open(QIODevice::WriteOnly | QIODevice::Truncate));
        f.write(QStringLiteral("#!/bin/sh\necho \"$@\" >> %1/asked\n"
                               "[ \"$1\" = show ] && { echo %2; exit 0; }\n"
                               "[ \"$1\" = start ] && [ %2 != 0 ] && exit 1\nexit 0\n")
                    .arg(dir.path()).arg(unitExit).toUtf8());
        f.close();
        f.setPermissions(QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
        QFile::remove(dir.path() + "/asked");
    }
    QString asked() {
        QFile f(dir.path() + "/asked");
        return f.open(QIODevice::ReadOnly) ? QString::fromUtf8(f.readAll()) : QString();
    }
private slots:
    void initTestCase() {
        qunsetenv("MUDOS_READONLY");
        qputenv("PATH", (dir.path() + ":/usr/bin:/bin").toUtf8());
    }

    void aRefusalComesBack() {
        systemctl(3);
        Boot boot(true);
        QSignalSpy failed(&boot, &Boot::resetFailed);
        boot.reinstall();
        QVERIFY(failed.wait(5000));
        QCOMPARE(failed.first(), (QList<QVariant>{"reinstall", 3}));
        QVERIFY(asked().contains("reinstall.service"));
    }

    // "factory" starts the installer (or refuses) where one was ever kept.
    void eraseEverythingAsksForErase() {
        systemctl(0);
        Boot boot(true);
        QSignalSpy failed(&boot, &Boot::resetFailed);
        boot.factoryRestore();
        QTRY_VERIFY(asked().contains("erase.service"));
        QVERIFY(!asked().contains("factory"));
        QTest::qWait(300);
        QCOMPARE(failed.size(), 0);
    }
};

QTEST_GUILESS_MAIN(TestBoot)
#include "tst_boot.moc"
