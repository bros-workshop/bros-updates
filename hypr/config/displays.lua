-- A preview belongs to the compositor. Losing the editor, its helper or its socket
-- cannot disarm the timer. Nothing is written into the user's monitor rules.
local M = {}

function M.begin(hl, monitor, rule_for, own, cabled, closed)
    local trial, kept

    local function physical()
        local live, drm = {}, {}
        for _, m in ipairs(hl.get_monitors({ all = true })) do
            if own(m.name) or cabled(m.name) then
                live[m.name] = m
                if m.hardware_details and m.hardware_details.backend == "drm" then drm[m.name] = m end
            end
        end
        return next(drm) and drm or live
    end

    local function base(m)
        local r = rule_for(m)
        return { output = m.name, mode = r.mode or "preferred", scale = r.scale or "auto",
                 position = r.position or "auto", disabled = r.disabled or false, mirror = r.mirror or "" }
    end

    local function apply(rules)
        for _, r in ipairs(rules) do monitor(r) end
    end

    local function same(a, b)
        return a == b or a and b and a.x == b.x and a.y == b.y
            and a.width == b.width and a.height == b.height
    end

    local function fit(t, box)
        if not box then return hl.tv_fit(t.port, t.generation) end
        return hl.tv_fit(t.port, t.generation, box.x, box.y, box.width, box.height)
    end

    local function live_fit(t)
        local state = hl.get_tv_fit(t.port)
        if state and state.version == 1 and state.generation == t.generation
                and same(state.rect, t.after) then return state end
    end

    local function undo()
        local t = trial
        if not t then return end
        trial = nil
        if t.port then
            -- The same TV may have gone to sleep during the countdown.
            if live_fit(t) then fit(t, t.before) end
        else
            apply(t.before)
        end
    end

    if hl.tv_fit and hl.get_tv_fit then
        hl.on("config.unload", function()
            if trial and trial.port then undo() end
        end)

        function HyprBroTV(action, token, port, generation, box, before)
            if action == "undo" or action == "keep" then
                if not trial or not trial.port or trial.token ~= token then return "expired" end
                if action == "undo" then undo() return "ok" end
                if trial.editing then return "expired" end
                local now = live_fit(trial)
                if not now or now.available ~= true then undo() return "changed" end
                trial = nil
                return "ok"
            end
            local editing = action == "adjust"
            if action == "promote" then
                if not trial or not trial.editing or trial.token ~= token then return "expired" end
                local now = live_fit(trial)
                if not now or now.available ~= true or not box or trial.port ~= port
                        or trial.generation ~= generation then undo() return "changed" end
                before = trial.before
            else
                if trial then return "busy" end
                if not (editing or action == "try") or not cabled(port) then return "changed" end
                local now = hl.get_tv_fit(port)
                if not now or now.version ~= 1 or now.available ~= true or now.generation ~= generation
                        or not same(now.rect, before) then return "changed" end
                if editing and (not now.rect or box) then return "changed" end
                before = now.rect
            end
            -- Promotion replaces the edit watchdog without releasing the slot
            -- or losing the original fit. Only the new review can be kept.
            local review = {token=token, port=port, generation=generation, before=before,
                            after=box, editing=editing}
            hl.timer(function() if trial == review then undo() end end,
                     {timeout=editing and 181000 or 16000, type="oneshot"})
            local result = fit(review, box)
            if result == "ok" then trial = review
            elseif trial then undo() end
            return result
        end
    end

    -- Reset connector overrides even on ports which just vanished. A different
    -- panel arriving on the same port must never inherit a disable or a mirror.
    local function changed(m)
        if trial and trial.port then undo() end
        local current = trial or kept
        if not current or not m or not cabled(m.name) then return end
        trial, kept = nil, nil
        apply(current.base)
        hl.timer(function()
            for _, screen in pairs(physical()) do
                if screen.enabled and not screen.is_mirror then return end
            end
            -- With no real frames the compositor may have no render tick to
            -- apply a queued rule. Reload the untouched local configuration.
            hl.exec_cmd("hyprctl reload")
        end, {timeout = 600, type = "oneshot"})
    end
    hl.on("monitor.removed", changed)
    hl.on("monitor.added", changed)

    function HyprBroDisplays(action, token, before, after, ids, panel_pid)
        if action == "undo" or action == "keep" then
            if not trial or trial.port or trial.token ~= token then return "expired" end
            if action == "undo" then undo()
            else
                kept = nil
                if not trial.reset then kept = trial end
                trial = nil
            end
            return "ok"
        end
        if trial then return "busy" end
        if closed() then return "closed" end
        if action ~= "try" and action ~= "reset" then return "changed" end
        local live, defaults = physical(), {}
        for name, m in pairs(live) do
            if ids[name] ~= m.id then return "changed" end
            defaults[#defaults + 1] = base(m)
        end
        for name in pairs(ids) do if not live[name] then return "changed" end end
        if action == "reset" then after = defaults end

        -- Check again at the point of effect. A connector may have gone
        -- between Python reading the modes and this event loop turn.
        local visible = false
        for _, r in ipairs(after) do
            local m = live[r.output]
            if not m then return "changed" end
            if not r.disabled and r.mirror == "" and m.enabled and m.dpms_status and not m.is_mirror then
                visible = true
            end
        end
        if not visible then return "dark" end
        local review = {token=token, before=before, after=after, base=defaults, reset=action=="reset"}
        hl.timer(function() if trial == review then undo() end end, {timeout=16000, type="oneshot"})
        trial = review
        apply(after)
        -- A workspace can follow a disabled output to a different screen
        -- without becoming visible there. Keep the confirmation in reach.
        -- Automatic restores never receive a window or take focus.
        if panel_pid and panel_pid > 0 then
            hl.timer(function()
                if trial ~= review then return end
                for _, w in ipairs(hl.get_windows()) do
                    if w.pid == panel_pid and w.title == "Hardware" then
                        local active = w.monitor and w.monitor.active_workspace
                        if w.workspace and (not active or w.workspace.id ~= active.id) then
                            hl.dispatch(hl.dsp.focus({ window = "address:" .. w.address }))
                        end
                        return
                    end
                end
            end, { timeout=220, type="oneshot" })
        end
        return "ok"
    end

    return {
        cancel = undo,
        rule = function(m)
            if kept then
                for _, r in ipairs(kept.after) do
                    if r.output == m.name then return r end
                end
            end
            return rule_for(m)
        end,
    }
end

return M
