require("config.misc")
-- hypr-pacer plugin: rainbow border rotation at 15 fps + glow drawn only where it is visible.
-- Version allowlist + crash guard live in the loader (skipped after a crash = static border).
-- Source, docs and rollback: ~/.local/src/hypr-pacer/README.md
local pacerOk, pacer = pcall(dofile, os.getenv("HOME") .. "/.local/lib/hypr-pacer/loader.lua")
if pacerOk then pacer.setup({ border_fps = 15, partial_preblur = true, partial_preblur_max_pct = 90 }) end

-- hypr-burn: closing windows burn away in fire. Off switch: hypr-burn-off (also works from a TTY).
-- Source, docs and maintenance: ~/.local/src/hypr-burn/install/README.md
pcall(require, "config.hypr-burn")
-- hypr-burn tuning (only once the plugin has registered its options)
if hl.get_config("plugin.burn.enabled") ~= nil then
    hl.config({ plugin = { burn = { neighbor_delay = 1.2 } } })
    -- The search bar (SUPER + G) just closes; it shouldn't go up in flames every time.
    hl.config({ plugin = { burn = { exclude_class = "^(steam_app_.*|steam_proton|gamescope|.*\\.exe|hypr-search)$" } } })
end
