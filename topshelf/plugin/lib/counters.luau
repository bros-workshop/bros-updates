--!nonstrict
-- Top Shelf: turn monotonically increasing kernel counters into rates, safely.
--
-- Written in the common subset of Luau and Lua 5.4/5.5 (no compound assignment, no if-expressions, no
-- math.clamp/math.round) so test/counters-test.lua can run it under plain `lua` with recorded counter sequences.
--
-- Round-3 bug this exists for ("PKG 394W" on a 28 W laptop, captured right after the 05:14 live install): the rack
-- read RAPL's energy_uj with readFileAsync but stamped each sample with the time the read was *queued*.
-- readFileAsync runs on Noctalia's ScriptIoPool, two worker threads shared by every plugin (luau_host.cpp:2866,
-- script_io_pool.h:25); during startup that pool is busy, so the first async read ran ~0.1-0.3 s after it was
-- queued, while the synchronous baseline taken by discover() was only a few ms older by the queue-time clock: a real
-- energy delta over a few hundred ms divided by a few ms. The same happens whenever two reads are queued close
-- together (resume from frozen + the immediate tick that follows a Send change) and the pool delays one of them.
-- noctalia.nowMs() is also the *wall* clock (system_clock, luau_host.cpp:626), so it can step backwards (NTP) and
-- it includes suspend.
-- Rules now:
--   * the caller reads the counter synchronously (a sysfs read is ~20 us) and stamps it right after the read;
--   * a sample closer than min_dt to the baseline is ignored (the baseline is kept, nothing new is published);
--   * a clock that went backwards, a gap longer than max_dt (suspend, long freeze) or a counter that went
--     backwards without a known wrap range (driver reset after resume) re-baselines and publishes nothing;
--   * a backwards step with a known wrap range (RAPL max_energy_range_uj) is a wrap: delta + range;
--   * a result outside [lo, hi] is implausible: published as nil (the meter shows "—") and the baseline moves on.
local M = {}

-- PM core status does not enter the graphics driver. Never touch a driver
-- attribute during suspend/resume or when we cannot establish the device state.
function M.gpuCounter(read, statusPath, path)
  local status = (read(statusPath) or ""):match("^%s*(%S+)")
  if status ~= "active" and status ~= "unsupported" then return nil end
  return tonumber(read(path) or "")
end

-- state: { v = last value or nil, t = last ms or nil }; returns rate (or nil) and the reason string for tests/logs
function M.step(state, v, t, opts)
  local minDt = opts.min_dt or 500
  local maxDt = opts.max_dt or 30000
  if v == nil or t == nil then return nil, "no-sample" end
  if state.v == nil or state.t == nil then
    state.v, state.t = v, t
    return nil, "baseline"
  end
  local dt = t - state.t
  if dt < 0 then
    state.v, state.t = v, t            -- the wall clock stepped back: start over instead of waiting it out
    return nil, "clock"
  end
  if dt < minDt then
    return nil, "too-soon"             -- keep the older baseline: the next sample gets a full interval
  end
  if dt > maxDt then
    state.v, state.t = v, t
    return nil, "gap"
  end
  local dv = v - state.v
  if dv < 0 then
    if opts.wrap and opts.wrap > 0 and state.v <= opts.wrap then
      dv = dv + opts.wrap
    else
      state.v, state.t = v, t
      return nil, "reset"
    end
  end
  state.v, state.t = v, t
  local rate = opts.convert(dv, dt)
  if rate ~= rate or rate < (opts.lo or 0) or rate > opts.hi then
    return nil, "implausible"
  end
  return rate, "ok"
end

-- RAPL energy_uj (µJ) over dt ms -> watts
function M.watts(dv, dt) return dv / (dt * 1000) end

-- GPU idle-residency ms (i915 RC6, xe gtidle) over dt ms -> busy fraction
function M.busy(dv, dt)
  local idle = dv / dt
  if idle > 1.02 then return -1 end   -- more idle than wall time: counter glitch -> implausible
  if idle > 1 then idle = 1 end
  return 1 - idle
end

-- plausibility ceiling for a 2 s average of package power, from the RAPL constraints (watts):
-- pl1 = long_term, plMax = the largest of short_term / peak_power. A 2 s average can never exceed the peak limit
-- (PL4 bounds the instantaneous draw); +15 % covers firmware overshoot. Only PL1 known: 4x PL1. Nothing: 250 W.
function M.maxPackageWatts(pl1, plMax)
  local hi
  if plMax and plMax > 0 and (pl1 == nil or plMax >= pl1) then
    hi = plMax * 1.15
  elseif pl1 and pl1 > 0 then
    hi = pl1 * 4
  else
    return 250
  end
  if hi < 60 then hi = 60 end
  if hi > 500 then hi = 500 end
  return hi
end

-- battery power_now (µW) -> watts or nil; drivers report 0, negative (signed current) or garbage at times
function M.batteryWatts(uw)
  if uw == nil then return nil end
  local w = uw / 1e6
  if w < 0 then w = -w end
  if w < 0.05 or w > 300 then return nil end
  return w
end

-- battery time left / to full in minutes, or nil when it would be nonsense: a near-zero rate at the end of a charge
-- (or right after plugging in) gives "99h"; > 48 h is never a real estimate on a laptop
function M.batteryMinutes(status, now_, full, rate)
  if now_ == nil or rate == nil then return nil end
  if rate < 0 then rate = -rate end   -- some drivers report a signed current while discharging
  if rate == 0 then return nil end
  local m
  if status == "Discharging" then
    m = 60 * now_ / rate
  elseif status == "Charging" and full then
    m = 60 * (full - now_) / rate
  else
    return nil
  end
  if m ~= m or m < 0 or m > 48 * 60 then return nil end
  return m
end

function M.batteryFull(status, cap)
  return status == "Full" or (status == "Not charging" and cap ~= nil and cap >= 99)
end

-- a gauge reading (percent, °C) that must lie in [lo, hi]; nil otherwise
function M.gauge(v, lo, hi)
  if v == nil or v ~= v or v < lo or v > hi then return nil end
  return v
end

return M
