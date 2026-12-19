-- Load an upgraded profile the way a session would, under the stub `hl`, and print what is bound (JSON).
-- A helper of core/test/t_shortcut_migrate.py (not a test of its own): after core/lib/shortcut_migrate.py upgraded a
-- fixture profile and the shipped binds.lua was put in place, this runs the registry, the base binds, the installed
-- components' fragments, the
-- person's local/*.lua files and the added shortcuts, and reports every live bind.
--     lua5.4 shortcut_after_upgrade.lua REPO HYPR STATE EDITIONS_JSON COMPONENTS_CSV
do -- test guard: docs/TEST-GUARD.md
    local sandbox = os.getenv("HYPRBRO_TEST_SANDBOX")
    if not sandbox or sandbox == "" then
        io.stderr:write("test guard: HYPRBRO_TEST_SANDBOX is not set; run this through tools/testguard run\n")
        os.exit(3)
    end
end

local REPO, HYPR, STATE, EDITIONS, COMPONENTS = arg[1], arg[2], arg[3], arg[4], arg[5] or ""
assert(REPO and HYPR and STATE and EDITIONS, "usage: shortcut_after_upgrade.lua REPO HYPR STATE EDITIONS COMPONENTS")
package.path = REPO .. "/hypr/?.lua;" .. package.path
local Stub = dofile(REPO .. "/hypr/tools/shortcut_stub.lua")
local G = dofile(REPO .. "/hypr/tools/gen-shortcut-classic.lua")
local M = dofile(REPO .. "/hypr/config/shortcut_migrate.lua")

local notices = {}
HyprShortcutsPaths = {
    overrides = HYPR .. "/config/shortcuts-overrides.lua", state = STATE, hypr_dir = HYPR,
    config_dir = REPO .. "/hypr/config", editions = EDITIONS, verify = false,
    exec = function(cmd) notices[#notices + 1] = cmd end, bro = "/stub/bin/bro",
}
local hl = Stub.new()
Stub.set_globals()
dofile(REPO .. "/hypr/config/shortcuts.lua")
local S = HyprShortcuts

dofile(HYPR .. "/config/binds.lua")
local wanted = {}
for c in COMPONENTS:gmatch("[^,%s]+") do wanted[c] = true end
for _, c in ipairs(G.COMPONENTS) do
    if wanted[c.name] then assert(load(G.fragment_text(REPO, c), "@" .. REPO .. "/" .. c.file))() end
end

local files = {}
local p = io.popen("ls -1 '" .. HYPR .. "/local' 2>/dev/null")
for name in p:lines() do if name:match("%.lua$") then files[#files + 1] = name end end
p:close()
table.sort(files)
for _, name in ipairs(files) do
    local chunk = assert(loadfile(HYPR .. "/local/" .. name))
    local ok, err = pcall(chunk)
    if not ok then S.load_errors[#S.load_errors + 1] = "local/" .. name .. ": " .. tostring(err) end
end
S.apply_added()

local function describe(d)
    if type(d) == "table" and d.stub then
        local a = d.args and d.args[1]
        return d.stub .. (type(a) == "string" and (" " .. a) or "")
    end
    return type(d)
end
local live = {}
for _, b in ipairs(hl.live) do
    local k = M.normalize(b.keys) .. ((b.opts and b.opts.release) and " (release)" or "") .. (b.submap and (" [" .. b.submap .. "]") or "")
    live[k] = live[k] or {}
    table.insert(live[k], describe(b.dispatcher))
end
local rows = {}
for _, e in ipairs(S.binds) do
    if e.slot then rows[e.slot] = (e.effective ~= nil and e.effective ~= "" and not e.disabled) and S.normalize(e.effective) or "" end
end
io.stdout:write(M.json_encode({ live = live, rows = rows, conflicts = S.conflict_list, errors = S.load_errors,
    notices = notices, edition = S.edition }) .. "\n")
