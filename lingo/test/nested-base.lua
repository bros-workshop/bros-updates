-- Nested test config WITH the shipped base keys: variables + the Shortcuts registry + binds from hypr/config
-- (read from the repo), then the fragments under test — to check how 70-lingo.lua takes over SUPER + Return.
local repo = os.getenv("HYPRBRO_TEST_REPO")
dofile(repo .. "/lingo/test/nested.lua")
for _, f in ipairs({ "variables.lua", "shortcuts.lua", "binds.lua" }) do
    local ok, err = pcall(dofile, repo .. "/hypr/config/" .. f)
    if not ok then print("nested-base: " .. f .. ": " .. tostring(err)) end
end
local dir = os.getenv("HYPRBRO_TEST_FRAGMENTS_LATE")
if dir then
    local fh = io.open(dir .. "/70-lingo.lua", "r")
    if fh then fh:close(); pcall(dofile, dir .. "/70-lingo.lua") end
end
