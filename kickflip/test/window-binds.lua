-- Exercise the generated fragment's carry keys against the shortcut registry (hypr/config/shortcuts.lua).
-- Kickflip binds the SAME action as the base config's bind (window.carry.left ...), which the registry treats as a
-- replacement: one entry, one live bind, remaps carry over. It never calls hl.unbind.
local fragment, shortcuts = ...
local binds, dispatched, neighbor = {}, nil, nil
local function move(options) return options end
hl = {
    dsp = { window = { move = move } },
    plugin = {},
    get_config = function() return nil end,
    get_monitor = function() return neighbor end,
    define_submap = function() end,
    unbind = function() error("Kickflip must not unbind: it binds the action again") end,
    dispatch = function(action) dispatched = action end,
    bind = function(chord, action)
        local list = binds[chord] or {}
        binds[chord] = list
        local binding = { action = action }
        function binding:remove()
            for i, bound in ipairs(list) do
                if bound == self then table.remove(list, i); return end
            end
        end
        list[#list + 1] = binding
        return binding
    end,
}
local function reset() for k in pairs(binds) do binds[k] = nil end dispatched, neighbor = nil, nil end

local left, right = "SUPER + SHIFT + Left", "SUPER + SHIFT + Right"
local alias = "SUPER + CONTROL + SHIFT + Right"

---------------------------------------------------------------------------
-- 1. The stock configuration: the base binds name their actions.
---------------------------------------------------------------------------
dofile(shortcuts)
hl.bind(left, hl.dsp.window.move({ monitor = "l" }), { action = "window.carry.left" })
hl.bind(right, hl.dsp.window.move({ monitor = "r" }), { action = "window.carry.right" })
hl.bind(alias, hl.dsp.window.move({ workspace = "m+1" }), { action = "window.carry_workspace.right" })

-- A remap made in the overlay is saved against the action.
local remapped = "SUPER + SHIFT + Home"
local ok = HyprShortcuts.set("window.carry.left", remapped)
assert(ok:find('"ok":true', 1, true), ok)

dofile(fragment)
HyprShortcuts.apply_added()
assert(#binds[right] == 1, "Kickflip's bind replaces the base bind: one live bind")
assert(#(binds[left] or {}) == 0 and #binds[remapped] == 1, "the saved remap should carry over to Kickflip's bind")
assert(#binds[alias] == 1, "the workspace alias should stay bound once")
assert(HyprShortcuts.by_id["window.carry.right"].replaced_by, "the registry records the replacement")

binds[right][1].action()
assert(dispatched.workspace == "m+1" and dispatched.follow, "stock fallback on one monitor")
neighbor = true
binds[right][1].action()
assert(dispatched.monitor == "r", "use the neighboring monitor")
hl.plugin.kickflip = { move_window = function(dir) dispatched = dir; return true end }
binds[alias][1].action()
assert(dispatched == "r", "workspace alias should use Kickflip even with a neighbor")
neighbor = nil
binds[remapped][1].action()
assert(dispatched == "l", "a remapped bind should use Kickflip")

-- Number keys: workspace N unless monitor N is named and connected.
local two = "SUPER + SHIFT + code:11"
assert(#binds[two] == 1, "the number key should be bound once")
neighbor = nil
hl.plugin.kickflip = nil
MONITOR2 = "DP-1"
binds[two][1].action()
assert(dispatched.workspace == "m~2" and dispatched.follow, "an unplugged monitor falls back to workspace 2")
neighbor = true
binds[two][1].action()
assert(dispatched.monitor == "DP-1", "a connected monitor still wins")
MONITOR2 = ""
binds[two][1].action()
assert(dispatched.workspace == "m~2", "an unnamed monitor falls back to workspace 2")

---------------------------------------------------------------------------
-- 2. An adopted configuration: its own binds, with no action names. Kickflip's keys win on the same keys.
---------------------------------------------------------------------------
reset()
HyprShortcuts = nil
dofile(shortcuts)
hl.bind(left, hl.dsp.window.move({ monitor = "l" }))
hl.bind(right, hl.dsp.window.move({ monitor = "r" }))
hl.bind(right, function() error("a conflicting older bind ran") end)
hl.bind(alias, hl.dsp.window.move({ workspace = "m+1" }))
dofile(fragment)
HyprShortcuts.apply_added()
assert(#binds[right] == 1, "both old Right handlers must give way")
assert(#binds[left] == 1, "the old Left handler gives way too")
assert(#binds[alias] == 1, "the workspace alias should stay bound once")
neighbor = nil
binds[right][1].action()
assert(dispatched.workspace == "m+1", "the surviving bind is Kickflip's")
