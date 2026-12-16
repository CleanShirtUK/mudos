#pragma once

#include <QObject>
#include <QQmlEngine>
#include <QStringList>
#include <QVariantList>

class Regional : public QObject {
    Q_OBJECT
    QML_ELEMENT
    QML_SINGLETON
    Q_PROPERTY(QString format READ format NOTIFY formatChanged)
    Q_PROPERTY(QString formatId READ formatId NOTIFY formatChanged)
    Q_PROPERTY(QString formatLabel READ formatLabel NOTIFY formatChanged)
    Q_PROPERTY(QString systemFormat READ systemFormat CONSTANT)
    Q_PROPERTY(QString language READ language NOTIFY languageChanged)
    Q_PROPERTY(QVariantList languages READ languages CONSTANT)
    Q_PROPERTY(QStringList groups READ groups CONSTANT)

public:
    explicit Regional(QObject *parent = nullptr);
    QString format() const;
    QString formatId() const { return m_format; }
    QString formatLabel() const;
    QString systemFormat() const;
    QString language() const { return m_language; }
    QVariantList languages() const { return m_languages; }
    QStringList groups() const;

    Q_INVOKABLE QVariantList formats(const QString &group) const;
    Q_INVOKABLE bool setFormat(const QString &id);
    Q_INVOKABLE bool setLanguage(const QString &id);
    static QString savedLanguage();

signals:
    void formatChanged();
    void languageChanged();

private:
    QString m_format;
    QString m_language;
    QVariantList m_languages;
};
