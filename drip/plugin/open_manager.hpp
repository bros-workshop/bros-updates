// Drop-ins: open effects on LIVE windows through Hyprland 0.57's public window-transformer API.
//
// Hyprland renders a window that has an active Render::IWindowTransformer into a work buffer (the window with
// its border/shadow/glow decorations) and calls transform() with it; we draw the effect into our own work
// buffer and return it; Hyprland composites that at the window's z-position, with workspace offset/alpha, and
// draws the window's blur through a blur alpha matte that it ALSO passes through transform() (we shape it with
// the same reveal mask, so the frosted glass forms with the window). No function hooks are involved:
//   window.openLate event  -> chooseOpen() -> attach CDripTransformer (+ replace the windowsIn popin)
//   render.pre             -> retire finished effects (outside the render pass); on a paced step (pacing.hpp)
//                             damage the effect area on that monitor
//   transform()            -> draw at the pacer's frame time; ask the pacer for the next step while unfinished
//   window close / unload  -> deactivate + removeInactive() so no object of ours outlives the plugin
#pragma once

#include "globals.hpp"

#include <hyprland/src/desktop/DesktopTypes.hpp>
#include <hyprland/src/render/transformer/Transformer.hpp>

#include "../effect/Effects.hpp"

#include <chrono>
#include <optional>
#include <vector>

DRIP_NS_BEGIN

    class CDripTransformer : public Render::IWindowTransformer {
      public:
        CDripTransformer(PHLWINDOWREF window, drip::Kind kind, float duration, float seed);
        virtual ~CDripTransformer();

        virtual Render::SWindowTransformBuffer transform(Render::CRenderContext& ctx, const Render::SWindowTransformBuffer& in,
                                                         const Render::SWindowTransformContext& context) override;
        virtual int                            priority() const override;
        virtual bool                           active() const override;
        virtual bool                           blocksDirectScanout() const override;
        virtual CBox                           transformedExtents(const CBox& currentBox) const override;
        virtual CBox                           sourceBoxForOutput(const CBox& outputBox, const CBox& inputBox) const override;
        virtual void                           preWindowRender(Render::CRenderContext& ctx, CSurfacePassElement::SRenderData* pRenderData) override;

        float                                  progress(std::chrono::steady_clock::time_point now) const;
        // Global logical box the effect may draw into right now (window bounding box + margins + offsets).
        CBox                                   extentsGlobal() const;

        PHLWINDOWREF                           m_window;
        drip::Kind                             m_kind;
        float                                  m_duration;
        float                                  m_seed;
        bool                                   m_quiet = false;  // Silk
        std::optional<Vector2D>                m_point;          // Silk: where it comes from, from the window's corner, logical px
        bool                                   m_neat      = false;  // Pour: the calm one
        std::chrono::steady_clock::time_point  m_start;
        bool                                   m_live      = true;  // false = retired (active() false), waiting for removal
        bool                                   m_loggedFirst = false;
        unsigned                               m_frames      = 0;

      private:
        CBox withMargins(const CBox& box) const;
        struct SCtxState {
            const void* ctx         = nullptr;
            bool        expectMatte = false;
            int         calls       = 0;
        };
        std::vector<SCtxState> m_ctx;
        bool                   consumeMatte(const Render::CRenderContext& ctx);
    };

    class COpenManager {
      public:
        COpenManager() = default;
        ~COpenManager();

        void   onWindowOpen(const PHLWINDOW& w);
        void   onWindowClose(const PHLWINDOW& w);  // unmapping: retire its drop-in now
        bool   visibleOn(const PHLMONITOR& m) const; // a live effect is on a shown workspace and overlaps m
        void   damageOn(const PHLMONITOR& m);        // damage those effects' area on m only
        void   sweep();                       // retire finished effects + remove them (never inside a render pass)
        void   dropAll(const char* why);      // retire + remove everything now (unload / inert); not inside a render pass
        size_t count() const {
            return m_live.size();
        }

        // registry (transformers register/unregister themselves; Hyprland owns them)
        void add(CDripTransformer* t);
        void remove(CDripTransformer* t);

      private:
        void                           retire(CDripTransformer* t, bool damage);
        std::vector<CDripTransformer*> m_live;
        int                            m_lastTrick = -1; // Silk
    };

    extern COpenManager* g_open;

DRIP_NS_END
