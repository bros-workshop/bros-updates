-- Exercise the actual Lua trial slot without loading a compositor.
do -- test guard: docs/TEST-GUARD.md
    local sandbox = os.getenv("HYPRBRO_TEST_SANDBOX")
    if not sandbox or sandbox == "" then os.exit(3) end
end
local displays = dofile(arg[1] .. "/hypr/config/displays.lua")
local events, timers, delay = {}, {}, nil
local screen = {id=1, name="HDMI-A-1", enabled=true, dpms_status=true}
local state = {version=1, generation="plug1", available=true}
local hl = {
    get_monitors=function() return {screen} end,
    on=function(name, fn) events[name]=fn end,
    timer=function(fn, opts)
        assert((opts.timeout == 16000 or opts.timeout == 181000) and opts.type == "oneshot")
        delay = opts.timeout
        timers[#timers+1] = fn
    end,
}
local function begin()
    return displays.begin(hl, function() end, function() return {} end,
        function() return false end, function(name) return name==screen.name end,
        function() return false end)
end
begin()
assert(not HyprBroTV and not events["config.unload"])
function hl.get_tv_fit(port)
    if port == screen.name then return state end
end
function hl.tv_fit(port, generation, x, y, w, h)
    if port ~= screen.name or generation ~= state.generation then return "changed" end
    state.rect = x and {x=x,y=y,width=w,height=h}
    return "ok"
end
local owner = begin()
local rules = {{output=screen.name,mirror="",mode="kept"}}
local function layout()
    return HyprBroDisplays("try","layout",{},rules,{[screen.name]=1})
end
local commands = {
    layout=layout,
    kept=function() return owner.rule(screen).mode or "default" end,
    expire=function() timers[#timers]() end,
    previous=function() timers[#timers-1]() end,
    delay=function() return delay end,
    removed=function() events["monitor.removed"](screen) end,
    first=function() timers[1]() end,
    reload=events["config.unload"],
    lid=owner.cancel,
    sleep=function() state.available=false end,
    wake=function() state.available=true end,
    swap=function() state.generation="plug2" state.rect=nil end,
    drift=function() state.rect.x=state.rect.x+1 end,
    read=function()
        local r=state.rect
        return state.generation.." "..tostring(state.available)..(r and
            (" %d %d %d %d"):format(r.x,r.y,r.width,r.height) or "")
    end,
}
local ipc = {HyprBroDisplays=HyprBroDisplays, HyprBroTV=HyprBroTV}
for line in io.lines() do
    local run = commands[line] or assert(load("return "..line, "ipc", "t", ipc))
    print(run() or "ok")
    io.flush()
end
