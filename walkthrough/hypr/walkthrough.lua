-- HyprBro Walk Through (bro tutorial). Installed by walkthrough/hooks/install as ~/.config/hypr/hyprbro/96-walkthrough.lua.
-- The tutorial animates itself: its overlay and its windows appear without the desktop's open animations or Drip's
-- effects (a full-screen layer popping in from 70% read as an awkward zoom). Don't edit: reinstall instead.
hl.layer_rule({ name = "bro-tutorial", match = { namespace = "^bro-tutorial$" }, no_anim = true })
hl.window_rule({ name = "bro-tutorial-term", match = { class = "^bro-tutorial-term$" }, no_anim = true })
