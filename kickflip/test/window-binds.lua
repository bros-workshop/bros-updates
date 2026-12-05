-- Exercise the generated fragment after an adopted configuration has bound the old actions.
local fragment, shortcuts = ...
local binds, dispatched, neighbor = {}, nil, nil
local function move(options) return options end
hl = {
    dsp = { window = { move = move } },
    plugin = {},
    get_config = function() return nil end,
    get_monitor = function() return neighbor end,
    define_submap = function() end,
    unbind = function(chord) binds[chord] = {} end,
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

dofile(shortcuts)
local left, right = "SUPER + SHIFT + Left", "SUPER + SHIFT + Right"
local alias = "SUPER + CONTROL + SHIFT + Right"

hl.bind(left, hl.dsp.window.move({ monitor = "l" }))
hl.bind(right, hl.dsp.window.move({ monitor = "r" }))
hl.bind(right, function() error("a conflicting older bind ran") end)
hl.bind(alias, hl.dsp.window.move({ workspace = "m+1" }))

-- The overlay tracks remaps by the original chord.
local remapped = "SUPER + SHIFT + Home"
local entry = HyprShortcuts.by_id[left:lower()]
entry.kb:remove()
entry.effective = remapped
entry.kb = hl.__shortcuts_raw.bind(remapped, entry.dispatcher)

dofile(fragment)
assert(#binds[right] == 1, "both old Right handlers must be removed")
assert(#binds[left] == 0 and #binds[remapped] == 1, "the saved remap should win")
assert(#binds[alias] == 1, "the workspace alias should stay bound")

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
assert(dispatched == "l", "a remapped legacy bind should use Kickflip")

-- Number keys: workspace N unless monitor N is named and connected.
local two = "SUPER + SHIFT + code:11"
assert(#binds[two] == 1, "the number key should be bound once")
neighbor = nil
MONITOR2 = "DP-1"
binds[two][1].action()
assert(dispatched.workspace == "m~2" and dispatched.follow, "an unplugged monitor falls back to workspace 2")
neighbor = true
binds[two][1].action()
assert(dispatched.monitor == "DP-1", "a connected monitor still wins")
MONITOR2 = ""
binds[two][1].action()
assert(dispatched.workspace == "m~2", "an unnamed monitor falls back to workspace 2")
