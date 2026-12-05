#pragma once

#include <QAbstractListModel>
#include <QJsonArray>
#include <QQmlEngine>
#include <QSortFilterProxyModel>

// Every game across providers, kept in sync by daemon notifications.
class GameModel : public QAbstractListModel {
    Q_OBJECT
    QML_ELEMENT
    QML_UNCREATABLE("provided by Backend.games")
    Q_PROPERTY(int count READ rowCount NOTIFY countChanged)
    Q_PROPERTY(int revision READ revision NOTIFY revisionChanged)

public:
    enum Role {
        IdRole = Qt::UserRole + 1, ProviderRole, TitleRole, PlatformRole, InstalledRole,
        InstallSizeRole, DownloadSizeRole, ArtRole, LastPlayedRole, PlaytimeRole, AddedAtRole,
        GameRole
    };
    using QAbstractListModel::QAbstractListModel;

    int rowCount(const QModelIndex &parent = {}) const override;
    QVariant data(const QModelIndex &index, int role) const override;
    QHash<int, QByteArray> roleNames() const override;

    void reset(const QJsonArray &games);
    void apply(const QJsonArray &changed, const QJsonArray &removed);
    Q_INVOKABLE QVariantMap get(const QString &id) const;

    int revision() const { return m_revision; }

signals:
    void countChanged();
    void gameChanged(const QString &id);
    void revisionChanged();

private:
    QList<QVariantMap> m_games;
    QHash<QString, int> m_index;
    void reindex();
    int m_revision = 0;
};

// A filtered, sorted view of the games for one shelf or grid.
class GameFilter : public QSortFilterProxyModel {
    Q_OBJECT
    QML_ELEMENT
    Q_PROPERTY(QString provider READ provider WRITE setProvider NOTIFY changed)
    // An emulated system (e.g. "psx"): games for it from every provider.
    Q_PROPERTY(QString platform READ platform WRITE setPlatform NOTIFY changed)
    Q_PROPERTY(bool installedOnly MEMBER m_installedOnly WRITE setInstalledOnly NOTIFY changed)
    Q_PROPERTY(bool playedOnly MEMBER m_playedOnly WRITE setPlayedOnly NOTIFY changed)
    Q_PROPERTY(bool notInstalledOnly MEMBER m_notInstalledOnly WRITE setNotInstalledOnly NOTIFY changed)
    Q_PROPERTY(QString sort MEMBER m_sort WRITE setSort NOTIFY changed)  // "title" | "recent"
    Q_PROPERTY(int count READ rowCount NOTIFY countChanged)
    // Bumps on any change, so bindings that call get() re-evaluate.
    Q_PROPERTY(int revision READ revision NOTIFY revisionChanged)

public:
    explicit GameFilter(QObject *parent = nullptr);

    QString provider() const { return m_provider; }
    void setProvider(const QString &p);
    QString platform() const { return m_platform; }
    void setPlatform(const QString &p);
    void setInstalledOnly(bool v);
    void setPlayedOnly(bool v);
    void setNotInstalledOnly(bool v);
    void setSort(const QString &v);
    Q_INVOKABLE QVariantMap get(int row) const;
    int revision() const { return m_revision; }

signals:
    void changed();
    void countChanged();
    void revisionChanged();

protected:
    bool filterAcceptsRow(int row, const QModelIndex &parent) const override;
    bool lessThan(const QModelIndex &l, const QModelIndex &r) const override;

private:
    void refilter();
    QString m_provider;
    QString m_platform;
    bool m_installedOnly = false;
    bool m_playedOnly = false;
    bool m_notInstalledOnly = false;
    QString m_sort = QStringLiteral("title");
    int m_revision = 0;
};
