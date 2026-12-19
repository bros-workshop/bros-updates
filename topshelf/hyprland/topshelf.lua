-- HyprBro Top Shelf: glass for the island layer. Noctalia names plugin layers
-- "noctalia-plugin:<author>/<plugin>:<entry>", which the stock "noctalia" layer rule does not match.
-- xray: blur only what is behind the bar strip (wallpaper/plasma), like the bar itself - cheap.
hl.layer_rule({
    name = "hyprbro-topshelf-island",
    match = { namespace = "^noctalia-plugin:hyprbro/topshelf:.+$" },
    no_anim = true,
    ignore_alpha = 0.3,
    blur = true,
    xray = true,
})

-- SUPER + X opens Top Shelf's shelf (quick settings) instead of Noctalia's control center. The base config keeps
-- control-center on this key (a base bind can't point at a panel that may not be installed); this fragment binds
-- the same action again while Top Shelf is installed and not bailed (core's loader skips fragments while bailed;
-- uninstall removes the fragment). The shortcut registry replaces the base entry: one row in the Shortcuts
-- overlay (SUPER + /), and a remap made there keeps working.
-- (An adopted config keeps its own, older registry, which cannot replace by slot: there the key is unbound first.)
if not (rawget(_G, "HyprShortcuts") and HyprShortcuts.replaces_slots) then hl.unbind("SUPER + X") end
hl.bind("SUPER + X", hl.dsp.exec_cmd("noctalia msg panel-toggle hyprbro/topshelf:shelf"),
    { description = "Top Shelf: quick settings (the shelf)", action = "quick_controls.open" })
