#pragma once
#include <GLES3/gl3.h>
#include <QImage>
#include <QColor>
#include <QList>

namespace Crystal {
namespace Cue {
constexpr float called=0, firstLight=.12, alignment=5.25, ignition=6.35, settled=8.;
constexpr float repeat=1.5;
// Keep the first spark and the expanding release at a readable speed.
// This clock continues into idle without restarting the current.
inline float repeatTime(float elapsed) {
    if(elapsed<=0) return elapsed;
    if(elapsed<.15f) return elapsed;
    if(elapsed<.59f) return .15f+(elapsed-.15f)*(ignition-.15f)/.44f;
    if(elapsed<1.12f) return ignition+(elapsed-.59f)*1.28f;
    constexpr float tail=ignition+(1.12f-.59f)*1.28f;
    if(elapsed<repeat) return tail+(elapsed-1.12f)*(settled-tail)/(repeat-1.12f);
    return settled+elapsed-repeat;
}
}
struct State {
    float thinking=0, acting=0, approval=0, failed=0;
    bool overlay=false;
};
// Caller owns the current GLES 3 context and target. The backdrop is an
// opaque texture in screen coordinates, with the first row at the top.
class Lens {
    GLuint program, volume, noise, field, target;
    QSize capacity;
public:
    Lens();
    ~Lens();
    Lens(const Lens&)=delete;
    Lens& operator=(const Lens&)=delete;
    void draw(GLuint backdrop, QSize size, QPoint center, float scale,
              float seconds, QColor primary, QColor secondary, QColor warm,
              const QList<QColor> &facets = {}, State state = {});
};
}
