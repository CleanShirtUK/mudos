#include "regional.h"

#include <QDir>
#include <QLocale>
#include <QMap>
#include <QSettings>
#include <QSet>
#include <algorithm>

namespace {
const auto formatKey = QStringLiteral("regional/format");
const auto languageKey = QStringLiteral("regional/language");
const auto english = QStringLiteral("en");

struct Formats {
    QMap<QString, QVariantList> groups;
    QSet<QString> ids;
};

const Formats &availableFormats()
{
    static const auto available = [] {
        Formats result;
        const auto locales = QLocale::matchingLocales(QLocale::AnyLanguage, QLocale::AnyScript, QLocale::AnyTerritory);
        for (const auto &locale : locales) {
            const auto id = locale.name();
            if (locale.language() == QLocale::C || locale.territory() == QLocale::AnyTerritory
                || result.ids.contains(id))
                continue;
            result.ids.insert(id);
            result.groups[QLocale::languageToString(locale.language())].append(QVariantMap{
                {"id", id}, {"name", QLocale::territoryToString(locale.territory())},
            });
        }
        for (auto &group : result.groups)
            std::sort(group.begin(), group.end(), [](const QVariant &a, const QVariant &b) {
                return a.toMap().value("name").toString() < b.toMap().value("name").toString();
            });
        return result;
    }();
    return available;
}

QVariantList installedLanguages()
{
    QVariantList languages{QVariantMap{{"id", english}, {"name", QStringLiteral("English")}}};
    const QDir dir(QStringLiteral(":/qt/qml/Mudos/i18n"));
    for (const auto &file : dir.entryList({QStringLiteral("qml_*.qm")}, QDir::Files)) {
        auto id = file.mid(4, file.size() - 7);
        const QLocale locale(id);
        if (locale.language() == QLocale::C)
            continue;
        id.replace('_', '-');
        if (id == english)
            continue;
        auto name = locale.nativeLanguageName();
        if (id.contains('-') && !locale.nativeTerritoryName().isEmpty())
            name += QStringLiteral(" (%1)").arg(locale.nativeTerritoryName());
        languages.append(QVariantMap{{"id", id}, {"name", name}});
    }
    return languages;
}

bool hasLanguage(const QVariantList &languages, const QString &id)
{
    return std::any_of(languages.cbegin(), languages.cend(), [&id](const QVariant &entry) {
        return entry.toMap().value("id").toString() == id;
    });
}

bool savePreference(const QString &key, const QString &value)
{
    QSettings settings;
    settings.setValue(key, value);
    settings.sync();
    return settings.status() == QSettings::NoError;
}
} // namespace

Regional::Regional(QObject *parent)
    : QObject(parent),
      m_format(QSettings().value(formatKey).toString()),
      m_language(savedLanguage()),
      m_languages(installedLanguages())
{
    if (!availableFormats().ids.contains(m_format))
        m_format.clear();
}

QString Regional::format() const
{
    return m_format.isEmpty() ? systemFormat() : m_format;
}

QString Regional::systemFormat() const { return QLocale::system().name(); }

QString Regional::formatLabel() const
{
    const QLocale locale = m_format.isEmpty() ? QLocale::system() : QLocale(m_format);
    return QStringLiteral("%1 (%2)").arg(QLocale::languageToString(locale.language()),
                                        QLocale::territoryToString(locale.territory()));
}

QStringList Regional::groups() const
{
    return availableFormats().groups.keys();
}

QVariantList Regional::formats(const QString &group) const
{
    return availableFormats().groups.value(group);
}

bool Regional::setFormat(const QString &id)
{
    if (!id.isEmpty() && !availableFormats().ids.contains(id))
        return false;
    if (m_format != id) {
        if (!savePreference(formatKey, id))
            return false;
        m_format = id;
        emit formatChanged();
    }
    return true;
}

bool Regional::setLanguage(const QString &id)
{
    if (!hasLanguage(m_languages, id))
        return false;
    if (m_language != id) {
        if (!savePreference(languageKey, id))
            return false;
        m_language = id;
        if (auto *engine = qmlEngine(this))
            engine->setUiLanguage(id);
        emit languageChanged();
    }
    return true;
}

QString Regional::savedLanguage()
{
    const QString id = QSettings().value(languageKey, english).toString();
    return hasLanguage(installedLanguages(), id) ? id : english;
}
