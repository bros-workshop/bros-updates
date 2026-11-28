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
-- control-center on this key (a base bind can't point at a panel that may not be installed); this fragment takes
-- it over while Top Shelf is installed and not bailed (core's loader skips fragments while bailed; uninstall removes
-- the fragment) - same move as lingo's SUPER + Return. If the Shortcuts overlay (SUPER + /) recorded the base bind,
-- its entry's action is swapped in place (one entry, a remap made there keeps working); else unbind + bind.
local function take_over(keys, dispatcher, opts)
    local S = rawget(_G, "HyprShortcuts")
    local ok = pcall(function()
        local e = S and S.by_id and S.by_id[S.normalize(keys):lower()]
        if not e or e.disabled then error("not recorded") end
        if e.kb then e.kb:remove() end
        local raw = (hl.__shortcuts_raw and hl.__shortcuts_raw.bind) or hl.bind
        local kb = raw(e.effective or keys, dispatcher, opts)
        if not kb then error("bind failed") end
        e.kb, e.dispatcher, e.opts, e.action, e.is_function = kb, dispatcher, opts, nil, false
        e.source, e.line = "hyprbro/60-topshelf.lua", 0
    end)
    if not ok then
        hl.unbind(keys)
        hl.bind(keys, dispatcher, opts)
    end
end
take_over("SUPER + X", hl.dsp.exec_cmd("noctalia msg panel-toggle hyprbro/topshelf:shelf"),
    { description = "Top Shelf: quick settings (the shelf)" })
