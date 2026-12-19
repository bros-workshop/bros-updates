#pragma once

#include "world-map.hpp"

#include <GLES3/gl32.h>
#include <GLES2/gl2ext.h>
#include <array>
#include <cstring>
#include <string>
#include <type_traits>
#include <utility>

namespace bruddy {
constexpr int patchSide = 64;
using Patch = std::array<uint8_t, patchSide * patchSide>;


// A quiet flat-topped control in the bottom 192 logical pixels. Only the
// supported contact and the occluding rectangle leave this reduction pass.
struct Shelf {
    double x, y, width, height;
    bool operator==(const Shelf&) const = default;

    bool near(const std::optional<Point>& p, double guard) const {
        return p && p->x >= x-guard && p->x <= x+width+guard &&
               p->y >= y-guard && p->y <= y+height+guard;
    }
};

inline std::optional<Shelf> shelfBelow(const Patch& patch, double width, double height, double actor) {
    if (height < 192 || width < 4*actor || width > 2048)
        return {};
    const double dx = width/patchSide;
    auto at = [&](int x, int y) { return int(patch[y*patchSide+x]); };
    const int pad = int(std::ceil(actor*.75/dx));
    const int head = int(std::ceil(actor*1.42/3));
    for (int y = head+1; y < patchSide-11; ++y) {
        for (int x = 1; x < patchSide-2*pad; ++x) {
            const int bg = at(x,y-1), fill = at(x,y);
            if (std::abs(fill-bg) < 13) continue;
            int stop = x+1;
            while (stop < patchSide && std::abs(at(stop,y)-fill) <= 4 && std::abs(at(stop,y-1)-bg) <= 4)
                ++stop;
            if (stop-x < std::max(9, 2*pad+2) || stop == patchSide) continue;
            // Match the opposite lip and both outside faces. Rounded corners
            // may start several samples in from their straighter sides.
            for (int bottom = y+10; bottom < patchSide-1; ++bottom) {
                int matches = 0;
                for (int i = x; i < stop; ++i)
                    matches += std::abs(at(i,bottom-1)-fill) <= 4 && std::abs(at(i,bottom)-bg) <= 4;
                if (matches*5 < (stop-x)*4) continue;
                const int mid = (bottom+y)/2;
                int a = x, b = stop;
                while (a && std::abs(at(a-1,mid)-bg) > 6) --a;
                while (b < patchSide && std::abs(at(b,mid)-bg) > 6) ++b;
                if (!a || b == patchSide || (x-a)*dx > 30 || (b-stop)*dx > 30) continue;
                bool clear = true;
                for (int j = y-head; j < y; ++j)
                    for (int i = stop-2*pad-1; i < patchSide; ++i)
                        if (std::abs(at(i,j)-bg) > 7) clear = false;
                for (int j = y; j < patchSide; ++j)
                    for (int i = b+1; i < patchSide; ++i)
                        if (std::abs(at(i,j)-bg) > 7) clear = false;
                if (clear)
                    return Shelf{(a-.5)*dx, height-192+y*3-2., (b-a+1)*dx, (bottom-y)*3+4.};
            }
            x = stop-1;
        }
    }
    return {};
}

template <bool Fine = false>
class Sampler {
  public:
    using Data = std::conditional_t<Fine, Patch, Sample>;
    static constexpr int width = Fine ? patchSide/4 : columns;
    static constexpr int height = Fine ? patchSide : rows+1+sizeof(Interior)/(4*columns);

    bool pending() const { return fence; }

    // A single outstanding result bounds both memory and time on the compositor thread.
    bool take(Data& cells, bool keep) {
        if (!fence)
            return false;
        const GLenum status = glClientWaitSync(fence, 0, 0);
        if (status == GL_TIMEOUT_EXPIRED)
            return false;
        glDeleteSync(std::exchange(fence, nullptr));
        GLint was = 0;
        glGetIntegerv(GL_PIXEL_PACK_BUFFER_BINDING, &was);
        glBindBuffer(GL_PIXEL_PACK_BUFFER, pack);
        const auto* data = keep && status != GL_WAIT_FAILED
                               ? glMapBufferRange(GL_PIXEL_PACK_BUFFER, 0, sizeof cells, GL_MAP_READ_BIT)
                               : nullptr;
        if (data) {
            std::memcpy(&cells, data, sizeof cells);
            glUnmapBuffer(GL_PIXEL_PACK_BUFFER);
        }
        // Retire the small result after use. The compositor's original texture is never copied.
        glBufferData(GL_PIXEL_PACK_BUFFER, sizeof cells, nullptr, GL_STREAM_READ);
        glBindBuffer(GL_PIXEL_PACK_BUFFER, was);
        return data != nullptr;
    }

    bool submit(GLuint texture, bool external, std::array<float, 4> crop = {0, 0, 1, 1}, bool alpha = false, float margin = 0, float logicalHeight = 0, float logicalWidth = 0) {
        State previous(external);
        if (!init(external))
            return false;
        glBindFramebuffer(GL_FRAMEBUFFER, fb);
        if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
            return false;
        glViewport(0, 0, width, height);
        glDisable(GL_BLEND);
        glDisable(GL_SCISSOR_TEST);
        glDisable(GL_DEPTH_TEST);
        glDisable(GL_STENCIL_TEST);
        glDisable(GL_CULL_FACE);
        glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);
        glUseProgram(programs[external]);
        if constexpr (Fine) {
            glUniform4fv(glGetUniformLocation(programs[external], "crop"), 1, crop.data());
            glUniform1i(glGetUniformLocation(programs[external], "alpha"), alpha);
        } else {
            glUniform1f(glGetUniformLocation(programs[external], "margin"), margin);
            glUniform1f(glGetUniformLocation(programs[external], "logicalHeight"), logicalHeight);
            glUniform1f(glGetUniformLocation(programs[external], "logicalWidth"), logicalWidth);
        }
        glBindVertexArray(vao);
        glBindSampler(0, nearest);
        glBindTexture(external ? GL_TEXTURE_EXTERNAL_OES : GL_TEXTURE_2D, texture);
        glDrawArrays(GL_TRIANGLES, 0, 3);
        glBindBuffer(GL_PIXEL_PACK_BUFFER, pack);
        glPixelStorei(GL_PACK_ROW_LENGTH, 0);
        glPixelStorei(GL_PACK_SKIP_PIXELS, 0);
        glPixelStorei(GL_PACK_SKIP_ROWS, 0);
        glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
        constexpr GLfloat blank[4]{};
        glClearBufferfv(GL_COLOR, 0, blank);
        fence = glFenceSync(GL_SYNC_GPU_COMMANDS_COMPLETE, 0);
        return fence != nullptr;
    }

    void close() {
        if (fence)
            glDeleteSync(std::exchange(fence, nullptr));
        for (auto& id : programs) {
            if (id) glDeleteProgram(std::exchange(id, 0));
        }
        glDeleteFramebuffers(1, &fb);
        glDeleteTextures(1, &color);
        glDeleteBuffers(1, &pack);
        glDeleteVertexArrays(1, &vao);
        glDeleteSamplers(1, &nearest);
        fb = color = pack = vao = nearest = 0;
    }

  private:
    struct State {
        GLint program, va, draw, read, pbo, active, binding, ext, sampler, row, skipX, skipY;
        GLint viewport[4];
        GLboolean mask[4];
        bool external;
        static constexpr std::array<GLenum, 5> toggles{GL_BLEND, GL_SCISSOR_TEST, GL_DEPTH_TEST, GL_STENCIL_TEST, GL_CULL_FACE};
        std::array<GLboolean, toggles.size()> enabled;
        explicit State(bool useExternal) : external(useExternal) {
            glGetIntegerv(GL_CURRENT_PROGRAM, &program);
            glGetIntegerv(GL_VERTEX_ARRAY_BINDING, &va);
            glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
            glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
            glGetIntegerv(GL_PIXEL_PACK_BUFFER_BINDING, &pbo);
            glGetIntegerv(GL_PACK_ROW_LENGTH, &row);
            glGetIntegerv(GL_PACK_SKIP_PIXELS, &skipX);
            glGetIntegerv(GL_PACK_SKIP_ROWS, &skipY);
            glGetIntegerv(GL_VIEWPORT, viewport);
            glGetBooleanv(GL_COLOR_WRITEMASK, mask);
            glGetIntegerv(GL_ACTIVE_TEXTURE, &active);
            glActiveTexture(GL_TEXTURE0);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &binding);
            glGetIntegerv(GL_SAMPLER_BINDING, &sampler);
            if (external) glGetIntegerv(GL_TEXTURE_BINDING_EXTERNAL_OES, &ext);
            for (size_t i = 0; i < toggles.size(); ++i) enabled[i] = glIsEnabled(toggles[i]);
        }
        ~State() {
            for (size_t i = 0; i < toggles.size(); ++i)
                (enabled[i] ? glEnable : glDisable)(toggles[i]);
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, draw);
            glBindFramebuffer(GL_READ_FRAMEBUFFER, read);
            glBindBuffer(GL_PIXEL_PACK_BUFFER, pbo);
            glPixelStorei(GL_PACK_ROW_LENGTH, row);
            glPixelStorei(GL_PACK_SKIP_PIXELS, skipX);
            glPixelStorei(GL_PACK_SKIP_ROWS, skipY);
            glBindSampler(0, sampler);
            if (external) glBindTexture(GL_TEXTURE_EXTERNAL_OES, ext);
            glBindTexture(GL_TEXTURE_2D, binding);
            glActiveTexture(active);
            glBindVertexArray(va);
            glViewport(viewport[0], viewport[1], viewport[2], viewport[3]);
            glColorMask(mask[0], mask[1], mask[2], mask[3]);
            glUseProgram(program);
        }
    };

    static GLuint compile(GLenum type, const char* code) {
        GLuint shader = glCreateShader(type);
        glShaderSource(shader, 1, &code, nullptr);
        glCompileShader(shader);
        GLint ok = GL_FALSE;
        glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
        if (!ok) glDeleteShader(std::exchange(shader, 0));
        return shader;
    }

    static GLuint program(bool external) {
        constexpr auto vertex = R"(#version 300 es
            void main() {
                vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
                gl_Position = vec4(p*2.0 - 1.0, 0.0, 1.0);
            })";
        std::string fragment = "#version 300 es\n";
        if (external) fragment += "#extension GL_OES_EGL_image_external_essl3 : require\n";
        fragment += "precision highp float;\n";
        fragment += external ? "uniform samplerExternalOES source;\n" : "uniform sampler2D source;\n";
        if constexpr (Fine) fragment += R"(
            uniform vec4 crop;
            uniform bool alpha;
            out vec4 samples;
            void main() {
                vec2 base = vec2(floor(gl_FragCoord.x)*4.0, floor(gl_FragCoord.y));
                for (int i = 0; i < 4; ++i) {
                    vec2 p = (base + vec2(float(i)+0.5, 0.5))/64.0;
                    vec4 pixel = texture(source, crop.xy + p*crop.zw);
                    samples[i] = alpha ? pixel.a : dot(pixel.rgb, vec3(0.2126,0.7152,0.0722));
                }
            })";
        else fragment += "const int lanes = " + std::to_string(lanes) + ";\n" + R"(
            uniform float logicalHeight, logicalWidth;
            float contrast(vec3 d) { return max(d.r,max(d.g,d.b)); }
            // Codes 32..127 are still occupied. A recurring boundary on
            // successive rows can also be the climbable side of a box.
            float boundary(float x,float y) {
                if(logicalWidth<1. || logicalWidth>2048.) return 1.;
                float a=floor(x*logicalWidth/float(lanes));
                float l=a, r=floor((x+1.)*logicalWidth/float(lanes))-1.;
                float v=(y+4.5)/logicalHeight;
                vec3 bg=texture(source,vec2((r+.5)/logicalWidth,v)).rgb;
                if(contrast(abs(texture(source,vec2((l+.5)/logicalWidth,v)).rgb-bg))<7./255.) return 1.;
                for(int i=0;i<6;++i){
                    float m=floor((l+r)/2.);
                    if(contrast(abs(texture(source,vec2((m+.5)/logicalWidth,v)).rgb-bg))>5./255.) l=m;
                    else r=m;
                }
                return (32.+l-a)/255.;
            }
            // Eight logical rows, with an exact row offset for a straight
            // transition. A busy band can never be mistaken for a floor.
            float bandAt(int index) {
                float y = float((index/lanes)*8);
                if (y >= logicalHeight) return 1.;
                float x = float(index%lanes);
                vec3 previous = vec3(0);
                int edge = 0;
                for(int row=-1; row<8; ++row) {
                    vec3 low=vec3(1), high=vec3(0);
                    float v = (y+float(row)+.5)/logicalHeight;
                    // Four samples in each half of the old eight-tap cell.
                    // Keep the sample positions and stagger between rows.
                    for(int i=0; i<4; ++i) {
                        vec3 q = texture(source,vec2((x+(float(i)+fract((float(row)+1.5)*.625))/4.)/float(lanes),v)).rgb;
                        low=min(low,q);
                        high=max(high,q);
                    }
                    if(contrast(high-low)>7./255.) return boundary(x,y);
                    if(row>=0 && contrast(abs(low-previous))>3.5/255. && edge==0) {
                        vec3 next = texture(source,vec2((x+.5)/float(lanes),v+2./logicalHeight)).rgb;
                        edge=row+1+(contrast(abs(next-previous))>3.5/255.?8:0);
                    }
                    previous=low;
                }
                return float(edge)/255.;
            }
            uniform float margin;
            out vec4 cell;
            void main() {
                vec2 base = floor(gl_FragCoord.xy);
                if (base.y >= 10.) {
                    int index=int(base.y-10.)*64+int(base.x)*4;
                    for(int i=0; i<4; ++i) cell[i]=bandAt(index+i);
                    return;
                }
                if (base.y == 9.0) {
                    // Only contrast leaves the shader. No second pass or fence.
                    for (int i = 0; i < 4; ++i) {
                        float band = mod(base.x, 8.0)*4.0 + float(i);
                        vec3 lo = vec3(1), hi = vec3(0);
                        for (int y = 0; y < 5; ++y) {
                            for (int x = 0; x < 8; ++x) {
                                float u = margin*(float(x)+0.5)/8.0;
                                float v = (band+(float(y)+0.5)/5.0)/32.0;
                                vec3 rgb = texture(source, vec2(base.x < 8.0 ? u : 1.0-u, v)).rgb;
                                lo = min(lo, rgb);
                                hi = max(hi, rgb);
                            }
                        }
                        vec3 span = hi-lo;
                        cell[i] = max(span.r, max(span.g,span.b));
                    }
                    return;
                }
                vec4 sum = vec4(0.0);
                float square = 0.0;
                float darkest = 1.0;
                float lightest = 0.0;
                for (int y = 0; y < 8; ++y) {
                    for (int x = 0; x < 8; ++x) {
                        vec2 uv = (base + (vec2(float(x), float(y)) + 0.5)/8.0) / vec2(16.0,9.0);
                        float luma = dot(texture(source, uv).rgb, vec3(0.2126,0.7152,0.0722));
                        sum += vec4(luma, y >= 4 ? luma : -luma, x >= 4 ? luma : -luma, 0.0);
                        square += luma*luma;
                        darkest = min(darkest, luma);
                        lightest = max(lightest, luma);
                    }
                }
                float mean = sum.x/64.0;
                float detail = max(sqrt(max(0.0, square/64.0 - mean*mean)), (lightest-darkest)*0.45);
                cell = vec4(mean, detail, abs(sum.yz)/32.0);
            })";
        const GLuint vs = compile(GL_VERTEX_SHADER, vertex), fs = compile(GL_FRAGMENT_SHADER, fragment.c_str());
        GLuint result = 0;
        if (vs && fs) {
            result = glCreateProgram();
            glAttachShader(result, vs);
            glAttachShader(result, fs);
            glLinkProgram(result);
            GLint ok = GL_FALSE;
            glGetProgramiv(result, GL_LINK_STATUS, &ok);
            if (!ok) glDeleteProgram(std::exchange(result, 0));
        }
        if (vs) glDeleteShader(vs);
        if (fs) glDeleteShader(fs);
        return result;
    }

    bool init(bool external) {
        if (!programs[external])
            programs[external] = program(external);
        if (!programs[external])
            return false;
        if (!fb) {
            glGenTextures(1, &color);
            glBindTexture(GL_TEXTURE_2D, color);
            glTexStorage2D(GL_TEXTURE_2D, 1, GL_RGBA8, width, height);
            glGenFramebuffers(1, &fb);
            glBindFramebuffer(GL_FRAMEBUFFER, fb);
            glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, color, 0);
            glGenBuffers(1, &pack);
            glBindBuffer(GL_PIXEL_PACK_BUFFER, pack);
            glBufferData(GL_PIXEL_PACK_BUFFER, sizeof(Data), nullptr, GL_STREAM_READ);
            glGenVertexArrays(1, &vao);
            glGenSamplers(1, &nearest);
            glSamplerParameteri(nearest, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
            glSamplerParameteri(nearest, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
            glSamplerParameteri(nearest, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
            glSamplerParameteri(nearest, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        }
        return true;
    }

    GLuint fb = 0, color = 0, pack = 0, vao = 0, nearest = 0;
    GLuint programs[2]{};
    GLsync fence = nullptr;
};
}
