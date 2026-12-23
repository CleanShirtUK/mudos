#pragma once

#include <QFileSystemWatcher>
#include <QObject>
#include <QQmlEngine>
#include <QStringList>
#include <QUrl>
#include <QVariantMap>

// The console's look, as data. A theme is a folder with a theme.json (and any
// images or fonts it names). Themes are found in, later winning:
//
//   built in            :/qt/qml/Mudos/themes/<id>      (aqua-glass, the default)
//   system              /usr/share/mudos/themes/<id>
//   the player's own    ~/.local/share/mudos/themes/<id> (watched: new ones appear live)
//
// A theme only states what it changes. Its values are laid over the default
// theme's, and a value of the wrong kind (a word where a number belongs, a
// colour that is not one) is dropped with a warning, so no theme can leave a
// controller-only console unusable. Theme.qml turns `tokens` into properties.
class Themes : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON
    // [{id, name, author, description, builtin}]
    Q_PROPERTY(QVariantList available READ available NOTIFY availableChanged)
    Q_PROPERTY(QString current READ current WRITE setCurrent NOTIFY changed)
    Q_PROPERTY(QVariantMap tokens READ tokens NOTIFY changed)
    // What was wrong with the current theme, for the Appearance page.
    Q_PROPERTY(QStringList problems READ problems NOTIFY changed)

public:
    static inline const QString schemaBaseId = QStringLiteral("aqua-glass");
    static inline const QString defaultId = QStringLiteral("liquid");

    explicit Themes(QObject *parent = nullptr);

    QVariantList available() const { return m_available; }
    QString current() const { return m_current; }
    void setCurrent(const QString &id);
    QVariantMap tokens() const { return m_tokens; }
    QStringList problems() const { return m_problems; }

    // A file of the current theme (backdrop image, ...) as a URL; empty if it
    // does not exist or would leave the theme's folder.
    Q_INVOKABLE QUrl asset(const QString &path) const;
    // The same, or the base theme's file when the theme has none (sounds:
    // a theme ships only the ones it replaces).
    Q_INVOKABLE QUrl assetOrBase(const QString &path) const;
    Q_INVOKABLE void rescan();

    // Lay `over` on `base`, keeping base's kinds; exposed for tests.
    static QVariantMap merge(const QVariantMap &base, const QVariantMap &over, const QString &at,
                             QStringList &problems);

signals:
    void availableChanged();
    void changed();

private:
    QStringList searchDirs() const;
    QString dirOf(const QString &id) const;
    QVariantMap read(const QString &dir, QStringList &problems) const;
    void load();
    void watch();

    QVariantList m_available;
    QHash<QString, QString> m_dirs;     // id -> folder
    QString m_current;
    QString m_dir;                      // current theme's folder
    QVariantMap m_tokens;
    QStringList m_problems;
    QFileSystemWatcher m_watcher;
};
