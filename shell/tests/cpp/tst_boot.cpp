// Resets asked of the root helper (src/boot.cpp), with a systemctl of its own:
// a refusal must come back, or the player sees a button that does nothing.
#include "boot.h"

#include <QDir>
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

    // Recovery came back once more after "The normal start", and a kernel
    // trial went on, though that start was a good one.
    void anotherStartChosenLeavesNothingUnfinished() {
        systemctl(0);
        qputenv("XDG_STATE_HOME", (dir.path() + "/state").toUtf8());
        QVERIFY(QDir().mkpath(dir.path() + "/state/mudos"));
        const QString pending = dir.path() + "/state/mudos/boot-pending";
        QFile f(pending);
        QVERIFY(f.open(QIODevice::WriteOnly));
        f.close();
        Boot boot(true);
        boot.startEntry("Arch-Linux.linux-cachyos");
        QTRY_VERIFY(asked().contains("boot:"));
        QVERIFY(!QFile::exists(pending));
        qunsetenv("XDG_STATE_HOME");
    }

    static QStringList rows(const QStringList &ids, const QString &selected) {
        QStringList out;
        for (const QVariant &row : Boot::entriesOf(ids, selected)) {
            const QVariantMap e = row.toMap();
            out << e["title"].toString() + " | " + e["detail"].toString() + " | " + e["id"].toString() + (e["current"].toBool() ? " *" : "");
        }
        return out;
    }
    // What Limine reports on a console Mudos installed (PC, handheld).
    void earlierVersionsOfANewInstall() {
        const QStringList ids{"Arch-Linux.linux-cachyos", "Arch-Linux.linux-cachyos-lts",
                              "Arch-Linux.Snapshots.2-----2026-12-25-05-22-55.linux-cachyos-lts", "Arch-Linux.Snapshots.2-----2026-12-25-05-22-55.linux-cachyos",
                              "Arch-Linux.Snapshots.10-----2026-12-26-18-01-02.linux-cachyos-lts", "Arch-Linux.Snapshots.1-----2026-12-25-05-21-50.linux-cachyos",
                              "Arch-Linux.Snapshots.1-----2026-12-25-05-21-50.linux-cachyos-lts", "EFI-fallback", "Windows.linux"};
        const QStringList want{"Standard kernel | The normal start | Arch-Linux.linux-cachyos",
                               "Long-term kernel | The same system with CachyOS's long-term kernel | Arch-Linux.linux-cachyos-lts",
                               "As it was on 26 December at 18:01 | Snapshot 10, read-only: for rescue | Arch-Linux.Snapshots.10-----2026-12-26-18-01-02.linux-cachyos-lts",
                               "As it was on 25 December at 05:22 | Snapshot 2, read-only: for rescue | Arch-Linux.Snapshots.2-----2026-12-25-05-22-55.linux-cachyos",
                               "As it was on 25 December at 05:21 | Snapshot 1, read-only: for rescue | Arch-Linux.Snapshots.1-----2026-12-25-05-21-50.linux-cachyos"};
        QCOMPARE(rows(ids, {}), want);
        QStringList now = want;
        now[0] += " *";
        QCOMPARE(rows(ids, "Arch-Linux.linux-cachyos"), now);
        now = want;
        now[4] += " *";
        QCOMPARE(rows(ids, ids[5]), now);          // started from a snapshot
    }
    void theBc250KeepsItsList() {
        const QStringList ids{"CachyOS.linux-cachyos", "CachyOS.linux-cachyos-bc250", "CachyOS.linux-cachyos-lts",
                              "CachyOS.Snapshots.7-----2026-12-20-10-00-00.linux-cachyos", "CachyOS.Snapshots.7-----2026-12-20-10-00-00.linux-cachyos-bc250",
                              "CachyOS.Snapshots.6-----2026-12-19-09-30-00.linux-cachyos", "CachyOS.Snapshots.5-----2026-12-18-08-15-00.linux-cachyos-bc250"};
        QCOMPARE(rows(ids, "CachyOS.linux-cachyos-bc250"),
                 (QStringList{"Standard kernel | The same system with CachyOS's standard kernel | CachyOS.linux-cachyos",
                              "BC250 kernel | The normal start | CachyOS.linux-cachyos-bc250 *",
                              "Long-term kernel | The same system with CachyOS's long-term kernel | CachyOS.linux-cachyos-lts",
                              "As it was on 20 December at 10:00 | Snapshot 7, read-only: for rescue | CachyOS.Snapshots.7-----2026-12-20-10-00-00.linux-cachyos-bc250",
                              "As it was on 18 December at 08:15 | Snapshot 5, read-only: for rescue | CachyOS.Snapshots.5-----2026-12-18-08-15-00.linux-cachyos-bc250"}));
    }

    // /proc says 0 bytes: a loop on atEnd() never read a line.
    void theSnapshotThatRuns() {
        QVERIFY(Boot::procLines("/proc/self/mountinfo").size() > 1);
        QCOMPARE(Boot::snapshotIn({"22 42 0:21 / /proc rw shared:5 - proc proc rw",
                                   "42 1 0:36 /@/.snapshots/1/snapshot / rw,noatime shared:1 - btrfs /dev/mudostest0 rw,subvol=/@/.snapshots/1/snapshot"}), 1);
        QCOMPARE(Boot::snapshotIn({"42 1 0:36 /@ / rw,noatime shared:1 - btrfs /dev/mudostest0 rw,subvol=/@"}), -1);
    }
    // Keeping it takes the helper, and its refusal is told like a reset's.
    void aVersionThatCouldNotBeKept() {
        qputenv("MUDOS_READONLY", "1");
        qputenv("MUDOS_PREVIEW_SNAPSHOT", "12");
        Boot boot(true);
        qunsetenv("MUDOS_READONLY");
        systemctl(1);
        QSignalSpy failed(&boot, &Boot::resetFailed);
        boot.restoreSnapshot(12);
        QVERIFY(failed.wait(5000));
        QCOMPARE(failed.first(), (QList<QVariant>{"keep", 1}));
        QVERIFY(asked().contains("restore\\x2dsnapshot:12.service"));
    }

    // Continuing from the fallback kernel after a failed trial accepts the
    // fallback instead of leaving update-trial set to loop back to Recovery.
    void finishedAcceptsFallbackOrTrial() {
        const QString trial = dir.path() + "/update-trial";
        QFile f(trial);
        QVERIFY(f.open(QIODevice::WriteOnly));
        f.write("Arch-Linux.linux-cachyos\n");
        f.close();
        qputenv("MUDOS_UPDATE_TRIAL", trial.toUtf8());
        qputenv("XDG_STATE_HOME", (dir.path() + "/state").toUtf8());
        qunsetenv("MUDOS_PREVIEW_SNAPSHOT");

        systemctl(0);
        qputenv("MUDOS_RECOVERY", "update");
        Boot fallbackBoot(false);
        fallbackBoot.finished();
        QTRY_VERIFY(asked().contains("trial\\x2dfallback\\x2dok.service"));

        systemctl(0);
        qunsetenv("MUDOS_RECOVERY");
        Boot trialBoot(false);
        trialBoot.finished();
        QTRY_VERIFY(asked().contains("trial\\x2dok.service"));

        qunsetenv("MUDOS_UPDATE_TRIAL");
        qunsetenv("XDG_STATE_HOME");
    }
};

QTEST_GUILESS_MAIN(TestBoot)
#include "tst_boot.moc"
