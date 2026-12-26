// The test's hands inside a real Dolphin (dolphin.sh): press keys in its file list and write down what happened.
#include <KOverlayIconPlugin>
#include <QAbstractScrollArea>
#include <QApplication>
#include <QDockWidget>
#include <QFile>
#include <QGraphicsScene>
#include <QGraphicsView>
#include <QTest>
#include <QTimer>
#include <unistd.h>
class DolphinView : public QWidget
{
public:
    bool selectionMode() const;
};
class Driver : public KOverlayIconPlugin
{
    Q_OBJECT
    Q_PLUGIN_METADATA(IID "dev.hyprbro.peek.driver")
public:
    Driver()
    {
        static bool once = false;
        if (once)
            return;
        once = true;
        QTimer::singleShot(1500, qApp, [] { run(); });
    }
    QStringList getOverlays(const QUrl &) override { return {}; }
    static QWidget *list()
    {
        for (QWidget *w : QApplication::allWidgets())
            if (w->inherits("KItemListContainer") && w->isVisible() && w->parentWidget() && w->parentWidget()->inherits("DolphinView"))
                return w;
        return nullptr;
    }
    static void run()
    {
        if (QWidget *l = list())
            l->window()->activateWindow(), QTest::qWait(200);
        QFile out(qEnvironmentVariable("PEEK_LOG"));
        (void)out.open(QIODevice::Append);
        const auto steps = qEnvironmentVariable("PEEK_STEPS").split(QLatin1Char(' '), Qt::SkipEmptyParts);
        for (const QString &s : steps) {
            fprintf(stderr, "step %s\n", qPrintable(s));
            QWidget *l = list();
            if (!l) {
                out.write("no list\n");
                break;
            }
            if (s.startsWith(QLatin1String("wait")))
                QTest::qWait(s.mid(4).toInt());
            else if (s.startsWith(QLatin1String("type:")))
                QTest::keyClicks(l, s.mid(5), Qt::NoModifier, 5);
            else if (s == QLatin1String("size"))
                l->window()->resize(1100, 720), QTest::qWait(300);
            else if (s == QLatin1String("bare")) {
                const auto docks = l->window()->findChildren<QDockWidget *>();
                for (QDockWidget *d : docks)
                    d->setVisible(d->objectName() == QLatin1String("placesDock"));
                // off screen the list doesn't hear of the colors the rest of the window has
                QPalette p = qApp->palette();
                p.setColor(QPalette::Text, p.color(QPalette::WindowText));
                const auto areas = l->window()->findChildren<QGraphicsView *>();
                for (QGraphicsView *v : areas)
                    if (v->scene())
                        v->scene()->setPalette(p);
                QTest::qWait(300);
            } else if (s.startsWith(QLatin1String("grab:")))
                l->window()->grab().save(s.mid(5));
            else if (s == QLatin1String("mode")) {
                const bool on = static_cast<DolphinView *>(l->parentWidget())->selectionMode();
                out.write(on ? "selection mode on\n" : "selection mode off\n");
            } else {
                static const QHash<QString, int> keys{{QStringLiteral("space"), Qt::Key_Space}, {QStringLiteral("right"), Qt::Key_Right},
                    {QStringLiteral("down"), Qt::Key_Down}, {QStringLiteral("home"), Qt::Key_Home}, {QStringLiteral("esc"), Qt::Key_Escape},
                    {QStringLiteral("shiftright"), Qt::Key_Right}, {QStringLiteral("shiftdown"), Qt::Key_Down}};
                l->setFocus();
                QTest::keyClick(l, Qt::Key(keys.value(s)), s.startsWith(QLatin1String("shift")) ? Qt::ShiftModifier : Qt::NoModifier);
            }
            out.flush();
        }
        out.write("done\n");
        out.close();
        QTimer::singleShot(0, qApp, [] { _exit(0); });
    }
};
#include "driver.moc"
