-- A picker or a preview stays open until the person closes it, and its answer still arrives whole.
local openEnded = dofile("topshelf/plugin/lib/open_ended.luau")
local function run(argv, quiet)
  local pipe = assert(io.popen(openEnded.command(argv, quiet)))
  local result, calls = nil, 0
  local read = openEnded.reader(function(r) result, calls = r, calls + 1 end)
  for line in pipe:lines() do read(line) end
  pipe:close()
  assert(calls == 1, "the end must be reported exactly once")
  return result
end
local r = run({ "printf", "%s\\n", [=[["/tmp/It's $HOME; `x`.png"]]=] })
assert(r.exitCode == 0 and r.stdout:find([=[["/tmp/It's $HOME; `x`.png"]]=], 1, true))
r = run({ "sh", "-c", "echo warning >&2; echo answer; exit 3" }, true)
assert(r.exitCode == 3 and r.stdout:find("answer", 1, true) and not r.stdout:find("warning", 1, true))
r = run({ "sh", "-c", "echo why >&2; exit 1" })
assert(r.exitCode == 1 and r.stdout:find("why", 1, true))
assert(run({ "/no/such/program" }).exitCode == 127)

local file = assert(io.open("topshelf/plugin/panel_customize.luau"))
local panel = file:read("*a")
file:close()
assert(select(2, panel:gsub("noctalia%.runStream%(openEnded%.command%(", "")) == 2)
assert(not panel:find('runAsync({ "python3", "-I", PICKER', 1, true), "the picker must not run against the clock")

-- "Report a problem" and Apps open from a panel that does not wait for them: a callback would put them on the clock.
file = assert(io.open("topshelf/plugin/lib/sys.luau"))
local sys = file:read("*a")
file:close()
assert(sys:find("if cb == nil then return noctalia.runAsync(argv) end", 1, true) and not sys:find("cb or function", 1, true))
print("Pickers and previews run until the person closes them.")
