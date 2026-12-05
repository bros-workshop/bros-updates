-- Pipe Up (BrOS's own dialogs). Installed by pipeup/hooks/install as ~/.config/hypr/hyprbro/<order>-pipeup.lua;
-- core's loader skips it while bailed. Don't edit: reinstall instead.
-- The card is one layer surface: blur only what is behind its glass body (the halo around it stays clear) and no
-- layer animation (the card warms up by itself).
hl.layer_rule({ name = "bro-pipeup", match = { namespace = "^bro-pipeup$" }, blur = true, ignore_alpha = 0.5, no_anim = true })
