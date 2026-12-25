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

    void writeSelected(const QString &efiDir, const QString &id) {
        QVERIFY(QDir().mkpath(efiDir));
        QFile f(efiDir + "/LoaderEntrySelected-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f");
        QVERIFY(f.open(QIODevice::WriteOnly | QIODevice::Truncate));
        QByteArray data(4, '\0');
        data[0] = 6;
        const QString withNull = id + QChar(0);
        data.append(reinterpret_cast<const char *>(withNull.utf16()), withNull.size() * 2);
        f.write(data);
        f.close();
    }

    // Continuing from the fallback kernel after a failed trial accepts only the
    // intended fallback; a third kernel must not confirm the trial. A previously
    // rejected build that boots cleanly invokes trial-ok to clear its record.
    void finishedAcceptsFallbackOrTrial() {
        const QString trial = dir.path() + "/update-trial";
        const QString fallback = trial + "-fallback";
        const QString rejected = dir.path() + "/rejected-kernel";
        const QString efiDir = dir.path() + "/efi";
        QFile f(trial);
        QVERIFY(f.open(QIODevice::WriteOnly | QIODevice::Truncate));
        f.write("Arch-Linux.linux-cachyos\n");
        f.close();
        QFile fb(fallback);
        QVERIFY(fb.open(QIODevice::WriteOnly | QIODevice::Truncate));
        fb.write("Arch-Linux.linux-cachyos-lts\n");
        fb.close();
        QFile::remove(rejected);

        qputenv("MUDOS_UPDATE_TRIAL", trial.toUtf8());
        qputenv("MUDOS_REJECTED_KERNEL", rejected.toUtf8());
        qputenv("MUDOS_EFIVARS_DIR", efiDir.toUtf8());
        qputenv("XDG_STATE_HOME", (dir.path() + "/state").toUtf8());
        qunsetenv("MUDOS_PREVIEW_SNAPSHOT");

        // Trial fallback refusal is surfaced via trialFallbackFailed and trialFallbackError.
        systemctl(1);
        writeSelected(efiDir, "Arch-Linux.linux-cachyos-lts");
        qputenv("MUDOS_RECOVERY", "update");
        Boot failedFallbackBoot(false);
        QVERIFY(!failedFallbackBoot.trialFallbackError());
        QSignalSpy fbFailed(&failedFallbackBoot, &Boot::trialFallbackFailed);
        failedFallbackBoot.finished();
        QVERIFY(fbFailed.wait(5000));
        QCOMPARE(fbFailed.first(), (QList<QVariant>{1}));
        QVERIFY(failedFallbackBoot.trialFallbackError());
        QVERIFY(asked().contains("trial\\x2dfallback\\x2dok.service"));

        // Delta #2: reject A1, install A2 as fallback for B1, fail B1, boot A2.
        // Older rejection for A's loader ID must NOT preempt trial-fallback-ok.
        {
            QFile fB(trial);
            QVERIFY(fB.open(QIODevice::WriteOnly | QIODevice::Truncate));
            fB.write("Arch-Linux.linux-cachyos-lts\n");
            fB.close();
            QFile fbA(fallback);
            QVERIFY(fbA.open(QIODevice::WriteOnly | QIODevice::Truncate));
            fbA.write("Arch-Linux.linux-cachyos\n");
            fbA.close();
            QFile rejA1(rejected);
            QVERIFY(rejA1.open(QIODevice::WriteOnly | QIODevice::Truncate));
            rejA1.write("Arch-Linux.linux-cachyos\t6.13.4-1\n");
            rejA1.close();
            systemctl(0);
            writeSelected(efiDir, "Arch-Linux.linux-cachyos");
            qputenv("MUDOS_RECOVERY", "update");
            Boot fallbackWithOldRej(false);
            fallbackWithOldRej.finished();
            QTRY_VERIFY(asked().contains("trial\\x2dfallback\\x2dok.service"));
            QVERIFY(!asked().contains("trial\\x2dok.service"));
            // Restore trial/fallback fixtures for remaining assertions.
            QVERIFY(fB.open(QIODevice::WriteOnly | QIODevice::Truncate));
            fB.write("Arch-Linux.linux-cachyos\n");
            fB.close();
            QVERIFY(fbA.open(QIODevice::WriteOnly | QIODevice::Truncate));
            fbA.write("Arch-Linux.linux-cachyos-lts\n");
            fbA.close();
            QFile::remove(rejected);
        }

        // Intended fallback selected during update recovery -> trial-fallback-ok.
        systemctl(0);
        writeSelected(efiDir, "Arch-Linux.linux-cachyos-lts");
        qputenv("MUDOS_RECOVERY", "update");
        Boot fallbackBoot(false);
        fallbackBoot.finished();
        QTRY_VERIFY(asked().contains("trial\\x2dfallback\\x2dok.service"));

        // Third working kernel during update recovery -> helper must NOT be called.
        systemctl(0);
        writeSelected(efiDir, "Arch-Linux.linux-cachyos-zen");
        Boot thirdBoot(false);
        thirdBoot.finished();
        QTest::qWait(200);
        QVERIFY(!asked().contains("trial\\x2dfallback\\x2dok.service"));
        QVERIFY(!asked().contains("trial\\x2dok.service"));

        // Missing fallback marker -> helper must NOT accept fallback.
        QFile::remove(fallback);
        systemctl(0);
        writeSelected(efiDir, "Arch-Linux.linux-cachyos-lts");
        Boot missingFbBoot(false);
        missingFbBoot.finished();
        QTest::qWait(200);
        QVERIFY(!asked().contains("trial\\x2dfallback\\x2dok.service"));

        // Trial kernel selected -> trial-ok.
        systemctl(0);
        writeSelected(efiDir, "Arch-Linux.linux-cachyos");
        qunsetenv("MUDOS_RECOVERY");
        Boot trialBoot(false);
        trialBoot.finished();
        QTRY_VERIFY(asked().contains("trial\\x2dok.service"));

        // Previously rejected kernel booting cleanly with no active trial -> trial-ok.
        QFile::remove(trial);
        QFile rej(rejected);
        QVERIFY(rej.open(QIODevice::WriteOnly | QIODevice::Truncate));
        rej.write("Arch-Linux.linux-cachyos\t6.13.4-1\n");
        rej.close();
        systemctl(0);
        writeSelected(efiDir, "Arch-Linux.linux-cachyos");
        Boot clearedBoot(false);
        clearedBoot.finished();
        QTRY_VERIFY(asked().contains("trial\\x2dok.service"));

        QFile::remove(rejected);
        qunsetenv("MUDOS_UPDATE_TRIAL");
        qunsetenv("MUDOS_REJECTED_KERNEL");
        qunsetenv("MUDOS_EFIVARS_DIR");
        qunsetenv("XDG_STATE_HOME");
    }

    // Post-restore boot-config failure (exit 5) blocks rerunning full restore
    // and exposes a repair-only retry action.
    void bootRepairOnlyRetriesConfig() {
        const QString marker = dir.path() + "/boot-repair-pending";
        QFile::remove(marker);
        qputenv("MUDOS_BOOT_REPAIR_MARKER", marker.toUtf8());
        qputenv("MUDOS_READONLY", "1");
        qputenv("MUDOS_PREVIEW_SNAPSHOT", "12");
        Boot boot(true);
        qunsetenv("MUDOS_READONLY");
        QVERIFY(!boot.bootRepairNeeded());

        systemctl(5);
        QSignalSpy failed(&boot, &Boot::resetFailed);
        QSignalSpy repair(&boot, &Boot::bootRepairNeededChanged);
        boot.restoreSnapshot(12);
        QVERIFY(failed.wait(5000));
        QCOMPARE(failed.first(), (QList<QVariant>{"keep", 5}));
        QVERIFY(boot.bootRepairNeeded());
        QCOMPARE(boot.bootRepairState(), QStringLiteral("repair-pending"));
        QCOMPARE(repair.size(), 1);
        QVERIFY(asked().contains("restore\\x2dsnapshot:12.service"));

        // Retrying restoreSnapshot must NOT re-invoke restore-snapshot:12.
        systemctl(0);
        failed.clear();
        boot.restoreSnapshot(12);
        QCOMPARE(failed.size(), 1);
        QCOMPARE(failed.first(), (QList<QVariant>{"keep", 5}));
        QVERIFY(!asked().contains("restore\\x2dsnapshot:12.service"));

        // Retrying boot-config repair requires a matching repair-pending/reboot-pending marker.
        QFile mk(marker);
        QVERIFY(mk.open(QIODevice::WriteOnly | QIODevice::Truncate));
        mk.write("state=repair-pending\nsnapshot=12\n");
        mk.close();
        boot.repairBootConfig();
        QTRY_VERIFY(asked().contains("repair\\x2dboot\\x2dconfig.service"));
        QVERIFY(!asked().contains("restore\\x2dsnapshot:12.service"));
        qunsetenv("MUDOS_PREVIEW_SNAPSHOT");
        qunsetenv("MUDOS_BOOT_REPAIR_MARKER");
        QFile::remove(marker);
    }

    // restore-in-progress, missing snapshot, and invalid state must refuse repairBootConfig.
    void bootRepairRejectsInProgressOrInvalidMarker() {
        const QString marker = dir.path() + "/boot-repair-pending";
        qputenv("MUDOS_BOOT_REPAIR_MARKER", marker.toUtf8());
        // restore-in-progress, missing snapshot, mismatched snapshot, and invalid state must
        // refuse repairBootConfig (returning false) and report invalid state for bad markers.
        for (const auto &tc : {
                 std::pair<QByteArray, QString>("state=restore-in-progress\nsnapshot=12\n", QStringLiteral("restore-in-progress")),
                 std::pair<QByteArray, QString>("state=repair-pending\n", QStringLiteral("invalid")),
                 std::pair<QByteArray, QString>("state=bogus\nsnapshot=12\n", QStringLiteral("invalid")),
                 std::pair<QByteArray, QString>("state=repair-pending\nsnapshot=99\n", QStringLiteral("invalid")),
                 std::pair<QByteArray, QString>("state=reboot-pending\nsnapshot=99\n", QStringLiteral("invalid")),
             }) {
            QFile m(marker);
            QVERIFY(m.open(QIODevice::WriteOnly | QIODevice::Truncate));
            m.write(tc.first);
            m.close();
            systemctl(0);
            qputenv("MUDOS_READONLY", "1");
            qputenv("MUDOS_PREVIEW_SNAPSHOT", "12");
            Boot boot(true);
            qunsetenv("MUDOS_READONLY");
            QVERIFY(boot.bootRepairNeeded());
            QCOMPARE(boot.bootRepairState(), tc.second);
            QVERIFY(!boot.repairBootConfig());
            QTest::qWait(150);
            QVERIFY(!asked().contains("repair\\x2dboot\\x2dconfig.service"));
        }
        qunsetenv("MUDOS_PREVIEW_SNAPSHOT");
        qunsetenv("MUDOS_BOOT_REPAIR_MARKER");
        QFile::remove(marker);
    }

    // Shell restart after exit 5 reads the root-owned marker, keeps restore blocked,
    // and routes straight to repair-boot-config.
    void bootRepairPersistsAcrossShellRestart() {
        const QString marker = dir.path() + "/boot-repair-pending";
        QFile m(marker);
        QVERIFY(m.open(QIODevice::WriteOnly | QIODevice::Truncate));
        m.write("state=repair-pending\nsnapshot=12\n");
        m.close();

        qputenv("MUDOS_BOOT_REPAIR_MARKER", marker.toUtf8());
        qputenv("MUDOS_READONLY", "1");
        qputenv("MUDOS_PREVIEW_SNAPSHOT", "12");
        Boot restarted(true);
        qunsetenv("MUDOS_READONLY");

        QVERIFY(restarted.bootRepairNeeded());
        QCOMPARE(restarted.bootRepairState(), QStringLiteral("repair-pending"));

        systemctl(0);
        QSignalSpy failed(&restarted, &Boot::resetFailed);
        restarted.restoreSnapshot(12);
        QCOMPARE(failed.size(), 1);
        QCOMPARE(failed.first(), (QList<QVariant>{"keep", 5}));
        QVERIFY(!asked().contains("restore\\x2dsnapshot:12.service"));

        restarted.repairBootConfig();
        QTRY_VERIFY(asked().contains("repair\\x2dboot\\x2dconfig.service"));

        // reboot-pending state is also preserved across restart.
        QVERIFY(m.open(QIODevice::WriteOnly | QIODevice::Truncate));
        m.write("state=reboot-pending\nsnapshot=12\n");
        m.close();
        qputenv("MUDOS_READONLY", "1");
        Boot rebootPending(true);
        qunsetenv("MUDOS_READONLY");
        QVERIFY(rebootPending.bootRepairNeeded());
        QCOMPARE(rebootPending.bootRepairState(), QStringLiteral("reboot-pending"));

        qunsetenv("MUDOS_PREVIEW_SNAPSHOT");
        qunsetenv("MUDOS_BOOT_REPAIR_MARKER");
        QFile::remove(marker);
    }
};

QTEST_GUILESS_MAIN(TestBoot)
#include "tst_boot.moc"
