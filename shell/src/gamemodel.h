#pragma once

#include <QAbstractListModel>
#include <QCollatorSortKey>
#include <QElapsedTimer>
#include <QJsonArray>
#include <QQmlEngine>
#include <QSet>
#include <QSortFilterProxyModel>
#include <QTimer>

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
        InstalledAtRole, GameRole, SortTitleRole
    };
    explicit GameModel(QObject *parent = nullptr);

    int rowCount(const QModelIndex &parent = {}) const override;
    QVariant data(const QModelIndex &index, int role) const override;
    QHash<int, QByteArray> roleNames() const override;

    void reset(const QJsonArray &games);
    void apply(const QJsonArray &changed, const QJsonArray &removed);
    Q_INVOKABLE QVariantMap get(const QString &id) const;
    // Installed, visible games per source: {"provider:<id>": n, "platform:<id>": n}.
    Q_INVOKABLE QVariantMap installedCounts() const;
    // Visible games not yet installed, per source (same keys): what
    // Available's shelves would list. A source missing here has nothing left.
    Q_INVOKABLE QVariantMap availableCounts() const;

    int revision() const { return m_revision; }

    // What GameFilter sorts by, worked out once per game as it arrives. A
    // sort compares N log N pairs (about 94,000 for 4,000 games), and reading
    // each value from the game's map by name held a chip change ~230 ms.
    struct SortKeys {
        QCollatorSortKey title;   // sortTitle, else title, collated for the locale
        double lastPlayed, addedAt, installedAt, playtime, installSize, downloadSize, year, rating;
    };
    const SortKeys &sortKeys(int row) const { return m_keys.at(row); }

signals:
    void countChanged();
    void gameChanged(const QString &id);
    void revisionChanged();

private:
    QList<QVariantMap> m_games;
    QList<SortKeys> m_keys;   // row for row with m_games
    static SortKeys keysOf(const QVariantMap &game);
    QHash<QString, int> m_index;
    void reindex();
    int m_revision = 0;
    // Bursts of library.changed (a store's catalogue, an artwork pass) bump
    // the revision at most twice a second: every bump re-runs QML bindings
    // across the shelves, and once per batch ran the shell out of memory.
    QTimer m_revisionTimer;
    QElapsedTimer m_sinceRevision;
    void scheduleRevision();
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
    // "title" | "recent" | "added" | "size" | "playtime" | "year" | "rating"
    Q_PROPERTY(QString sort MEMBER m_sort WRITE setSort NOTIFY changed)
    Q_PROPERTY(bool favouritesOnly MEMBER m_favouritesOnly WRITE setFavouritesOnly NOTIFY changed)
    // Hidden games are left out, unless this asks for only them.
    Q_PROPERTY(bool hiddenOnly MEMBER m_hiddenOnly WRITE setHiddenOnly NOTIFY changed)
    Q_PROPERTY(QString genre MEMBER m_genre WRITE setGenre NOTIFY changed)
    // Grouped browsing: "source" | "platform" | "genre" | "series" | "players"
    // | "developer" | "decade"; with groupKey, only that group's games
    // ("other": those in none of the listed groups, see groups()).
    Q_PROPERTY(QString groupBy MEMBER m_groupBy WRITE setGroupBy NOTIFY changed)
    Q_PROPERTY(QString groupKey MEMBER m_groupKey WRITE setGroupKey NOTIFY changed)
    // Words that must all appear in the title (case and accents ignored).
    Q_PROPERTY(QString search MEMBER m_search WRITE setSearch NOTIFY changed)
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
    void setFavouritesOnly(bool v);
    void setHiddenOnly(bool v);
    void setGenre(const QString &v);
    void setSearch(const QString &v);
    void setGroupBy(const QString &v);
    void setGroupKey(const QString &v);
    Q_INVOKABLE QVariantMap get(int row) const;
    // Its games' ids in order: views key their delegates by them (Ui.syncKeys)
    // so a change in the library moves cards rather than rebuilding them.
    Q_INVOKABLE QStringList ids() const;
    // The groups this view's games fall into, ignoring groupKey:
    // [{key, count}] in browsing order, then {key: "other", count} for games
    // in none (with many groups, series and developers with a single game
    // count as none: those are listed last with small: true).
    Q_INVOKABLE QVariantList groups(const QString &by) const;
    // A game's keys for a grouping (several for genres and players).
    static QStringList groupKeys(const QVariantMap &game, const QString &by);
    // Genres of the games this view would show with any genre, most common first.
    Q_INVOKABLE QStringList genres() const;
    // Jumping through a long, title-sorted list: each first letter ("#" for
    // digits and symbols) and the row it starts at.
    Q_INVOKABLE QVariantList letters() const;
    static QString letterOf(const QString &title);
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
    bool m_favouritesOnly = false;
    bool m_hiddenOnly = false;
    QString m_genre;
    QString m_search;
    QStringList m_words;
    QString m_groupBy;
    QString m_groupKey;
    QSet<QString> m_small;   // keys folded into "other" for the current groupBy
    void updateSmall();
    bool accepts(const QVariantMap &game, bool ignoreGenre, bool ignoreGroup = false) const;
    int m_revision = 0;
    bool m_bumpQueued = false;   // one revision/count signal per event-loop pass
    void queueBump();
};
