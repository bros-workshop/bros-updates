-- The laptop's own screen leaves the desktop while the lid is shut next to another display.
-- Zone says when the lid moves (tell_lid in zone/src/zone/watch.c). The rest happens here, inside the compositor, so
-- the last other display going brings the laptop's screen back whether or not Zone is running.
local lid = {}

local function own(name) return name:match("^eDP%-") or name:match("^LVDS%-") or name:match("^DSI%-") end
-- A display with a cable. Virtual ones (HEADLESS-1, FALLBACK) show nobody anything.
local function cabled(name)
    return name:match("^DP%-") or name:match("^HDMI%-") or name:match("^DVI%-") or name:match("^VGA%-")
end

-- "SIGNATURE shut" or "SIGNATURE open", so that a settings reload with the lid shut changes nothing.
local dir, me = os.getenv("XDG_RUNTIME_DIR"), os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
local note = dir and me and dir .. "/hyprbro/lid"

local function recall()
    local f = note and io.open(note, "r")
    if not f then return false end
    local line = f:read("a")
    f:close()
    return line == me .. " shut\n"
end

local function remember(shut)
    local f = note and io.open(note, "w")
    if not f then return end
    f:write(me, shut and " shut\n" or " open\n")
    f:close()
end

function lid.begin(hl)
    local monitor = hl.monitor
    local rules = {} -- what the person's settings say, the latest last
    -- Elsewhere the last display going would show a stand-in for a moment, and programs can be lost over that.
    if not hl.screens_return then return function() end end

    hl.monitor = function(rule)
        if type(rule) == "table" and type(rule.output) == "string" then
            local kept = {}
            for i, old in ipairs(rules) do
                if old.output == rule.output then kept = table.remove(rules, i) break end
            end
            for key, value in pairs(rule) do kept[key] = value end
            rules[#rules + 1] = kept
        end
        return monitor(rule)
    end

    -- The rule the compositor would pick for this display, the way it picks one.
    local function rule_for(m)
        for i = #rules, 1, -1 do
            local by = rules[i].output:match("^desc:%s*(.-)%s*$")
            if rules[i].output == m.name or by and (m.description or ""):gsub(",", ""):sub(1, #by) == by then return rules[i] end
        end
        for _, rule in ipairs(rules) do
            if rule.output == "" then return rule end
        end
        return { mode = "preferred", position = "auto", scale = "auto" }
    end

    return function()
        local shut, away = recall(), {}

        local ok, displays = pcall(function()
            return require("config.displays").begin(hl, monitor, rule_for, own, cabled, function() return shut end)
        end)

        local function settle(gone)
            local others = false
            local all = hl.get_monitors({ all = true })
            for _, m in ipairs(all) do
                others = others or m.name ~= gone and m.enabled and cabled(m.name) and true
            end
            for _, m in ipairs(all) do
                local rule = own(m.name) and (ok and displays.rule(m) or rule_for(m))
                local leave = shut and others
                if rule and not rule.disabled and leave ~= (away[m.name] or false) then
                    local mine = {}
                    for key, value in pairs(rule) do mine[key] = value end
                    mine.output, mine.disabled = m.name, leave
                    away[m.name] = leave
                    monitor(mine)
                end
            end
        end

        -- Never no screen at all. A changed rule waits for the next picture that is drawn; a reload does not wait.
        local function check()
            for _, m in ipairs(hl.get_monitors()) do
                if own(m.name) or cabled(m.name) then return end
            end
            if next(away) then hl.exec_cmd("hyprctl reload") end
        end

        function HyprBroLid(state)
            if ok and shut ~= (state == true) then displays.cancel() end
            shut = state == true
            remember(shut)
            settle()
        end

        -- An opened lid also counts when Zone is not there to say so. Zone alone says shut.
        local raw = hl.__shortcuts_raw
        if raw and raw.bind then raw.bind("switch:off:Lid Switch", function() HyprBroLid(false) end, { locked = true }) end
        hl.on("monitor.added", function(m)
            -- It may have been dark when it left. If it has to be dark now, Zone sees to that next.
            if m and away[m.name] ~= nil then
                away[m.name] = false
                hl.dispatch(hl.dsp.dpms({ action = "enable", monitor = m.name }))
            end
            settle()
        end)
        hl.on("monitor.removed", function(m)
            settle(m and m.name)
            hl.timer(check, { timeout = 700, type = "oneshot" })
        end)
        settle()
    end
end

return lid
