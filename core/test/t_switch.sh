#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Use the real Deck writers and switch. Stand in only for Halfpipe's Lua gate
# (config/lua/Deck.cpp), so an unsupported call can't silently cost a reload.
set -euo pipefail
. "$(dirname "$0")/lib.sh"
t_world switch
export HYPRBRO_ROOT="$REPO" HYPRBRO_BATCH=1
. "$REPO/core/lib/hooks.sh"
mkdir -p "$HYPRBRO_STATE/installed" "$HYPRBRO_HALFPIPE_DIR/test"
echo test >"$HYPRBRO_HALFPIPE_DIR/test/manifest"
for c in pacer kickflip drip; do echo test >"$HYPRBRO_HALFPIPE_DIR/test/hypr-$c.so"; done
for c in longboard send pacer kickflip drip dropin fit; do touch "$HYPRBRO_STATE/installed/$c"; done
# Fit's ride calls fitapply.fragment too. Skip building every icon and cursor.
"$REPO/longboard/bin/bro-longboard" ride abracadabro --no-hooks
jq '.cursor.floppy = true | .cursor.buttons = "lefty"' "$HYPRBRO_DECK" >"$W/deck"
mv "$W/deck" "$HYPRBRO_DECK"
"$REPO/longboard/hooks/deck" "$HYPRBRO_DECK" --files
python3 -IB "$REPO/fit/toolkit/fitapply.py" fragment | bro_fragment 30 fit
"$REPO/pacer/hooks/install"
for c in kickflip drip send; do "$REPO/$c/hooks/deck" "$HYPRBRO_DECK"; done
"$REPO/dropin/hooks/deck" "$HYPRBRO_DECK" --fragment
_bro_fragment_index
HYPRLAND_INSTANCE_SIGNATURE=test lua - "$REPO" <<'LUA'
local root = arg[1]
local bro = dofile(root .. "/hypr/hyprbro.lua")
bro.paths_used, bro.status = bro.paths(), { guard = { first_parse = true } }
bro.plugin_path = function() return root .. "/pacer/install/tested-minors" end
local function value() end
local function refused() error("registration during a switch", 2) end
hl = {
    config = value, animation = value, curve = value, env = value,
    get_config = function() return true end, version = function() return "0.57.2" end,
    bind = refused, unbind = refused, on = refused, plugin = { load = refused },
    dsp = { exec_cmd = value, window = { move = value } }, deck = {}
}
setmetatable(hl, { __index = function(_, name) error("hl." .. name .. " is not a value", 2) end })
function hl.deck.apply(request)
    assert(request.rewritten)
    local seen, errors = {}, {}
    for _, file in ipairs(request.files) do
        seen[file:match("[^/]+$")] = true
        local ok, err = pcall(dofile, file)
        if not ok then errors[#errors+1] = err end
    end
    for _, name in ipairs({"20-longboard", "30-fit", "40-pacer", "50-kickflip", "60-drip", "80-dropin", "80-send"}) do
        assert(seen[name .. ".lua"], "missing " .. name)
    end
    assert(#errors == 0, table.concat(errors, "\n"))
end
ride, shell = {}, {}
dofile(root .. "/core/lib/deck-switch.lua")
assert(hl.bind == refused and hl.on == refused and hl.plugin.load == refused)
LUA
echo "Deck switch: generated fragments accepted"
