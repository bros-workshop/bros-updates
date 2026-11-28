// GL state save/restore around everything kickflip does on Hyprland's context (from hypr-burn, MIT).
//
// Hyprland 0.57 shadows GL state in CHyprOpenGLImpl (current program, active texture unit, array buffer,
// blend enable + func, scissor enable, viewport, FB bindings) and in a static "last scissor box". If we
// leave any of it changed, Hyprland's cache silently desyncs and later draws go wrong (for example a
// skipped glBindBuffer makes Hyprland upload vertices into OUR buffer). So we restore the *exact*
// previous values, queried from GL itself, for everything the effect may touch.
#pragma once

#include <GLES3/gl32.h>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip __attribute__((visibility("hidden"))) {

    class CGLStateGuard {
      public:
        CGLStateGuard() {
            glGetIntegerv(GL_CURRENT_PROGRAM, &m_program);
            glGetIntegerv(GL_VERTEX_ARRAY_BINDING, &m_vao);
            glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &m_arrayBuffer);
            glGetIntegerv(GL_ACTIVE_TEXTURE, &m_activeTexture);
            glActiveTexture(GL_TEXTURE0);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &m_tex0);
            glGetIntegerv(GL_SAMPLER_BINDING, &m_sampler0);
            glActiveTexture(GL_TEXTURE1);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &m_tex1);
            glGetIntegerv(GL_SAMPLER_BINDING, &m_sampler1);
            glActiveTexture(GL_TEXTURE0);

            m_blend = glIsEnabled(GL_BLEND);
            glGetIntegerv(GL_BLEND_SRC_RGB, &m_blendSrcRGB);
            glGetIntegerv(GL_BLEND_DST_RGB, &m_blendDstRGB);
            glGetIntegerv(GL_BLEND_SRC_ALPHA, &m_blendSrcA);
            glGetIntegerv(GL_BLEND_DST_ALPHA, &m_blendDstA);
            glGetIntegerv(GL_BLEND_EQUATION_RGB, &m_blendEqRGB);
            glGetIntegerv(GL_BLEND_EQUATION_ALPHA, &m_blendEqA);

            m_scissor = glIsEnabled(GL_SCISSOR_TEST);
            glGetIntegerv(GL_SCISSOR_BOX, m_scissorBox);
            m_stencil = glIsEnabled(GL_STENCIL_TEST);
            m_depth   = glIsEnabled(GL_DEPTH_TEST);
            m_cull    = glIsEnabled(GL_CULL_FACE);
            glGetBooleanv(GL_COLOR_WRITEMASK, m_colorMask);

            glGetIntegerv(GL_VIEWPORT, m_viewport);
            glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &m_drawFB);
            glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &m_readFB);
        }

        ~CGLStateGuard() {
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, (GLuint)m_drawFB);
            glBindFramebuffer(GL_READ_FRAMEBUFFER, (GLuint)m_readFB);
            glViewport(m_viewport[0], m_viewport[1], m_viewport[2], m_viewport[3]);

            glColorMask(m_colorMask[0], m_colorMask[1], m_colorMask[2], m_colorMask[3]);
            setCap(GL_CULL_FACE, m_cull);
            setCap(GL_DEPTH_TEST, m_depth);
            setCap(GL_STENCIL_TEST, m_stencil);
            glScissor(m_scissorBox[0], m_scissorBox[1], m_scissorBox[2], m_scissorBox[3]);
            setCap(GL_SCISSOR_TEST, m_scissor);

            glBlendEquationSeparate((GLenum)m_blendEqRGB, (GLenum)m_blendEqA);
            glBlendFuncSeparate((GLenum)m_blendSrcRGB, (GLenum)m_blendDstRGB, (GLenum)m_blendSrcA, (GLenum)m_blendDstA);
            setCap(GL_BLEND, m_blend);

            glActiveTexture(GL_TEXTURE1);
            glBindSampler(1, (GLuint)m_sampler1);
            glBindTexture(GL_TEXTURE_2D, (GLuint)m_tex1);
            glActiveTexture(GL_TEXTURE0);
            glBindSampler(0, (GLuint)m_sampler0);
            glBindTexture(GL_TEXTURE_2D, (GLuint)m_tex0);
            glActiveTexture((GLenum)m_activeTexture);

            glBindVertexArray((GLuint)m_vao);
            glBindBuffer(GL_ARRAY_BUFFER, (GLuint)m_arrayBuffer);
            glUseProgram((GLuint)m_program);
        }

        CGLStateGuard(const CGLStateGuard&)            = delete;
        CGLStateGuard& operator=(const CGLStateGuard&) = delete;

        // Neutral state for our draw: no stencil/depth/cull masking, all channels writable, no sampler
        // object overriding the snapshot texture's own filtering. (The effect sets blend + scissor itself.)
        static void prepareForEffect() {
            glDisable(GL_STENCIL_TEST);
            glDisable(GL_DEPTH_TEST);
            glDisable(GL_CULL_FACE);
            glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);
            glActiveTexture(GL_TEXTURE1);
            glBindSampler(1, 0);
            glActiveTexture(GL_TEXTURE0);
            glBindSampler(0, 0);
        }

      private:
        static void setCap(GLenum cap, GLboolean on) {
            if (on)
                glEnable(cap);
            else
                glDisable(cap);
        }

        GLint     m_program = 0, m_vao = 0, m_arrayBuffer = 0, m_activeTexture = GL_TEXTURE0, m_tex0 = 0, m_sampler0 = 0, m_tex1 = 0, m_sampler1 = 0;
        GLboolean m_blend = GL_FALSE;
        GLint     m_blendSrcRGB = GL_ONE, m_blendDstRGB = GL_ZERO, m_blendSrcA = GL_ONE, m_blendDstA = GL_ZERO;
        GLint     m_blendEqRGB = GL_FUNC_ADD, m_blendEqA = GL_FUNC_ADD;
        GLboolean m_scissor = GL_FALSE, m_stencil = GL_FALSE, m_depth = GL_FALSE, m_cull = GL_FALSE;
        GLint     m_scissorBox[4] = {0, 0, 0, 0};
        GLboolean m_colorMask[4]  = {GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE};
        GLint     m_viewport[4]   = {0, 0, 0, 0};
        GLint     m_drawFB = 0, m_readFB = 0;
    };

}

#pragma GCC visibility pop
