-- A Deck ride on Halfpipe, without a reload. bro_ride_commit (hooks.sh) sends this text to the compositor. Before it
-- come `local ride = { cursor = { theme, size } }`, the pointer of the Deck if the ride brings one, and
-- `local shell = { wait = { layer }, limit = ms }`, empty or the layer of the shell (told at the same moment) whose
-- next picture brings all of this to the screen.
--
-- hl.deck.apply runs the fragments the ride wrote once more, takes what they set, and changes exactly what
-- differs, in one frame. It leaves what a reload of the same files leaves. What a fragment registers (its module,
-- its binds, its start handler) was set up when the configuration was read and stays as it is, so those calls do
-- nothing while the fragments run here.
--
-- Halfpipe refuses, and changes nothing, when a fragment does anything else besides setting values, when a
-- fragment is new or gone, or when any other configuration file was written again. The answer is then not "ok"
-- and the ride reloads as before.
if not (type(hl) == "table" and type(hl.deck) == "table" and hl.deck.apply) then error("deck: no one-frame switch in this compositor", 0) end
local bro = rawget(_G, "HyprBro")
if not (type(bro) == "table" and type(bro.status) == "table" and bro.paths_used and bro.list_fragments) or bro.status.bailed then
    error("deck: the loader is not in its ordinary state", 0)
end
-- What is being tried on in Studio (trial.lua) goes back first, so none of it counts as the look before the ride.
local trial = rawget(_G, "BrosTrial")
if trial then trial.off() end
local files = {}
for _, f in ipairs(bro.list_fragments(bro.paths_used)) do files[#files + 1] = bro.paths_used.fragments .. "/" .. f.file end

local kept = {}
local function quiet(t, name)
    if type(t) == "table" and type(rawget(t, name)) == "function" then
        kept[#kept + 1] = { t, name, rawget(t, name) }
        rawset(t, name, function() end)
    end
end
quiet(hl, "bind")
quiet(hl, "unbind")
quiet(hl, "on")
quiet(hl.plugin, "load")
quiet(bro, "load_plugin")
local ok, why = pcall(hl.deck.apply, { files = files, rewritten = true, cursor = ride.cursor, wait = shell.wait, limit = shell.limit })
for i = #kept, 1, -1 do rawset(kept[i][1], kept[i][2], kept[i][3]) end
if not ok then error(why, 0) end
