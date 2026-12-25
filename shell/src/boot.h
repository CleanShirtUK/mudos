#pragma once

#include <QObject>
#include <QVariantList>
#include <QtQml/qqmlregistration.h>

class QQmlEngine;
class QJSEngine;

// Starting up and recovering, without the console service: the shell's boot
// splash asks it whether the network is up, and the recovery menu uses it to
// choose what the next start boots (Limine's one-shot entry), reset the look,
// or reach a text console. It must work when nothing else does, so it talks
// to systemd and the firmware's loader variables directly.
class Boot : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON
    // Why recovery shows at this start: "" (it does not), "requested",
    // "unfinished", "update" or "crashed". MUDOS_RECOVERY, set by the session.
    Q_PROPERTY(QString reason READ reason CONSTANT)
    // Running on its own (mudos-recovery.service): no gamescope, no session.
    Q_PROPERTY(bool standalone READ standalone CONSTANT)
    Q_PROPERTY(bool hasInstaller READ hasInstaller CONSTANT)
    Q_PROPERTY(bool online READ online NOTIFY onlineChanged)
    Q_PROPERTY(QString address READ address NOTIFY onlineChanged)
    // Started from Snapper snapshot N (Limine's Snapshots entries: / is
    // /@/.snapshots/N/snapshot, read-only), else -1. Updates wait then; the
    // snapshot can be made the main system, or the console go back to it.
    Q_PROPERTY(int bootedSnapshot READ bootedSnapshot CONSTANT)
    // True after restoreSnapshot succeeded (exit 5) while post-restore Limine
    // repair or reboot is pending: retries must run repairBootConfig(), never restore again.
    Q_PROPERTY(bool bootRepairNeeded READ bootRepairNeeded NOTIFY bootRepairNeededChanged)
    Q_PROPERTY(QString bootRepairState READ bootRepairState NOTIFY bootRepairNeededChanged)
    Q_PROPERTY(bool trialFallbackError READ trialFallbackError NOTIFY trialFallbackFailed)

public:
    explicit Boot(bool standalone, QObject *parent = nullptr);
    static Boot *create(QQmlEngine *, QJSEngine *);

    QString reason() const { return m_reason; }
    bool standalone() const { return m_standalone; }
    bool hasInstaller() const;
    bool online() const { return m_online; }
    QString address() const;
    int bootedSnapshot() const { return m_bootedSnapshot; }
    bool bootRepairNeeded() const { return m_bootRepairNeeded; }
    QString bootRepairState() const { return m_bootRepairState; }
    bool trialFallbackError() const { return m_trialFallbackError; }

    // What the loader can start: [{ id, title, detail, current }], newest first.
    Q_INVOKABLE QVariantList entries() const;
    static QVariantList entriesOf(const QStringList &ids, const QString &selected);
    static QList<QByteArray> procLines(const QString &path);
    static int snapshotIn(const QList<QByteArray> &mountinfo);
    // The start has finished (home is showing): this boot counts as good.
    Q_INVOKABLE void finished();
    Q_INVOKABLE void startEntry(const QString &id);        // once, then restart
    Q_INVOKABLE void restartToRecovery();
    Q_INVOKABLE void showBootMenuNextTime();
    Q_INVOKABLE void textConsole();
    Q_INVOKABLE void resetAppearance();
    Q_INVOKABLE void restartConsole();                     // the session, afresh
    Q_INVOKABLE void restart();
    // BC-250, after a start with the spare CPU cores failed (reason "cores"):
    // stock everything (6 cores, graphics cores and speeds), or try 8 again.
    Q_INVOKABLE void coresStock();
    Q_INVOKABLE void coresRetry();
    Q_INVOKABLE void resetMudos();        // settings and preferences; setup again (F23)
    Q_INVOKABLE void factoryRestore();    // everything of the player's (F23)
    Q_INVOKABLE void reinstall();         // starts the on-disk installer, or nothing (hasInstaller)
    Q_INVOKABLE void powerOff();
    // Make the snapshot running now the main system for good, then restart
    // (mudos-helper restore-snapshot:N checks N against / again).
    Q_INVOKABLE void restoreSnapshot(int id);
    // Retry only the post-restore Limine default-entry repair (without
    // rerunning limine-snapper-restore). Returns false if refused by guards.
    Q_INVOKABLE bool repairBootConfig();

signals:
    void onlineChanged();
    void bootRepairNeededChanged();
    void resetFailed(const QString &mode, int code);   // "settings", "erase", "reinstall" or "keep" (restoreSnapshot/repairBootConfig)
    void trialFallbackFailed(int code);

private:
    void helper(const QString &action);
    void reset(const QString &mode);
    void ask(const QString &action, const QString &mode);
    void syncBootRepairState();
    void setBootRepairState(const QString &state);
    void updateOnline();

    QString m_reason;
    bool m_standalone = false;
    bool m_online = false;
    bool m_bootRepairNeeded = false;
    QString m_bootRepairState;
    bool m_trialFallbackError = false;
    int m_bootedSnapshot = -1;
};
