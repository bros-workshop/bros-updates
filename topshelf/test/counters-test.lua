-- Top Shelf: regression test for plugin/lib/counters.luau.
-- Plain Lua (5.4/5.5): counters.luau is written in the subset Luau and Lua share.
--   lua test/counters-test.lua            (from topshelf/)
-- Synthetic energy samples exercise the meter without accessing system hardware.
local here = (arg and arg[0] or "test/counters-test.lua"):match("^(.*)/[^/]*$") or "."
local C = dofile(here .. "/../plugin/lib/counters.luau")

local pass, fail = 0, 0
local function check(name, ok, detail)
  if ok then pass = pass + 1 else fail = fail + 1 end
  print((ok and "ok   " or "FAIL ") .. name .. (detail and ("  [" .. detail .. "]") or ""))
end
local function near(a, b, tol) return a ~= nil and b ~= nil and math.abs(a - b) <= tol end
local function fmt(x) return x == nil and "nil" or string.format("%.2f", x) end

for _, status in ipairs({"suspended", "suspending", "resuming", "error", "", "active", "unsupported"}) do
  local reads = 0
  local function read(path)
    if path == "power/runtime_status" then return status ~= "" and status .. "\n" or nil end
    reads = reads + 1
    return "42\n"
  end
  local v = C.gpuCounter(read, "power/runtime_status", "gpu_busy_percent")
  local awake = status == "active" or status == "unsupported"
  check("GPU driver reads for " .. status, reads == (awake and 1 or 0) and v == (awake and 42 or nil))
end

local battery = dofile(here .. "/../plugin/lib/battery.luau")
for _, count in ipairs({10, 12, 20, 44}) do
  local previous = 0
  for percent = 0, 100 do
    local level = battery.steps(percent, count)
    assert(level >= previous and level <= count)
    assert((level == 0) == (percent == 0))
    assert((level == count) == (percent == 100))
    previous = level
  end
end
check("five hearts at 55%", battery.steps(55, 20) == 11)
check("three hearts at 55%", battery.steps(55, 12) == 7)
check("low charge", battery.marker("Discharging", 10) == "low")
check("charging even when low", battery.marker("Charging", 10) == "charge")
check("charge limit", battery.marker("Not charging", 80) == "plug")
check("full at charge limit", battery.marker("Not charging", 99) == "" and C.batteryFull("Not charging", 99))
check("over 99%", battery.steps(101, 20) == 20 and battery.marker("Charging", 100) == "")
check("unknown rate", C.batteryMinutes("Discharging", 400, 900, nil) == nil)
for scale120 = 60, 480 do
  for _, bar in ipairs({0.86, 1, 1.1, 1.2, 1.5}) do
    local scale = scale120 / 120 * bar
    local step, pixels = battery.grid(scale, 1.35, 1.6)
    assert(near(step * scale, pixels, 1e-6) and pixels == math.floor(pixels))
    assert(pixels == 1 or step <= 1.600001)
  end
end

-- Energy in microjoules, timestamps in milliseconds, nominal draw 15 W.
local wrap = 300000000000
local rec = {}
for _, ms in ipairs({0, 2000, 4000, 6000, 8000, 10000, 12000, 12002}) do
  rec[#rec + 1] = {t = ms, e = 1000000 + 15000 * ms}
end
check("fixture includes a close pair after regular ticks", #rec == 8 and rec[8].t - rec[7].t == 2)

local HI = C.maxPackageWatts(40, 120)
check("ceiling from PL4", near(HI, 138, 0.01), fmt(HI))
local function raplOpts() return { convert = C.watts, lo = 0, hi = HI, wrap = wrap, min_dt = 500, max_dt = 37500 } end

-- 1. normal 2 s ticks: every interval is a sane package power
do
  local st, opts, all = {}, raplOpts(), true
  local _, why = C.step(st, rec[1].e, rec[1].t, opts)
  check("first sample is a baseline, nothing shown", why == "baseline")
  local got = {}
  for i = 2, 6 do
    local w, why2 = C.step(st, rec[i].e, rec[i].t, opts)
    got[#got + 1] = fmt(w)
    if why2 ~= "ok" or not near(w, 15, 0.01) then all = false end
  end
  check("synthetic 2 s ticks give 15 W", all, table.concat(got, " "))
end

-- 2. THE BUG, reproduced: the old code stamped the async read when it was queued. Startup: discover() takes a sync
--    baseline at t=0, readSources() queues an async read at t=2 ms, Noctalia's shared 2-thread IO pool is busy with
--    every plugin's startup work and runs it at t=143 ms. Package draw during startup ~5.5 W.
local function legacy(lastE, lastT, e, queuedAt, maxRange)
  if lastE ~= nil and queuedAt > lastT then
    local de = e - lastE
    if de < 0 and maxRange then de = de + maxRange end
    if de >= 0 then return de / ((queuedAt - lastT) * 1000) end
  end
  return nil
end
do
  local e0 = rec[1].e
  local eRun = e0 + math.floor(5.5 * 143 * 1000)          -- energy actually counted by the time the read ran
  local old = legacy(e0, 0, eRun, 2, wrap)
  check("old algorithm shows the bug (~394 W)", near(old, 393.25, 0.5), fmt(old) .. " W")
  -- new: synchronous read, stamped when it completed (143 ms): too soon -> nothing new published, baseline kept
  local st, opts = {}, raplOpts()
  C.step(st, e0, 0, opts)
  local w, why = C.step(st, eRun, 143, opts)
  check("new: 143 ms after the baseline is too soon (meter shows '—', not 394)", w == nil and why == "too-soon", why)
  check("new: baseline kept", st.t == 0 and st.v == e0)
  local w2, why2 = C.step(st, e0 + math.floor(5.5 * 2000 * 1000), 2000, opts)
  check("new: first full interval is right (5.5 W)", why2 == "ok" and near(w2, 5.5, 0.01), fmt(w2))
end

-- 3. two reads 2 ms apart: the second is ignored, the next tick spans a full interval
do
  local st, opts = {}, raplOpts()
  C.step(st, rec[6].e, rec[6].t, opts)
  local w1, why1 = C.step(st, rec[7].e, rec[7].t, opts)
  local w2, why2 = C.step(st, rec[8].e, rec[8].t, opts)
  check("reads 2 ms apart: first ok, second too soon", why1 == "ok" and why2 == "too-soon", fmt(w1))
  local old = legacy(rec[7].e, rec[7].t, rec[8].e, rec[8].t, wrap)
  check("legacy math accepts the short interval", near(old, 15, 0.01), fmt(old))
end

-- 4. counter wrap at max_energy_range_uj
do
  local st, opts = {}, raplOpts()
  C.step(st, wrap - 30000000, 0, opts)                       -- 30 J before the wrap
  local w, why = C.step(st, 36000000, 2000, opts)            -- 36 J after it, 2 s later
  check("wrap: (30 J + 36 J) / 2 s = 33 W", why == "ok" and near(w, 33, 0.001), fmt(w))
end

-- 5. long gap (10 min suspend; nowMs is the wall clock, so it includes suspend time): re-baseline, show nothing
do
  local st, opts = {}, raplOpts()
  C.step(st, rec[1].e, 0, opts)
  local w, why = C.step(st, rec[1].e + 900000000, 600000, opts)   -- 900 J over the suspend
  check("10 min gap: nothing shown", w == nil and why == "gap", why)
  local w2, why2 = C.step(st, rec[1].e + 900000000 + 20000000, 602000, opts)
  check("first tick after the gap is right (10 W)", why2 == "ok" and near(w2, 10, 0.001), fmt(w2))
end

-- 6. idle ticks (15 s) are not gaps
do
  local st, opts = {}, raplOpts()
  C.step(st, 1000000000, 0, opts)
  local w, why = C.step(st, 1000000000 + 15000 * 4 * 1000, 15000, opts)
  check("15 s idle tick: 4 W", why == "ok" and near(w, 4, 0.001), fmt(w))
end

-- 7. tick drift: irregular intervals (late/early ticks) at a constant 20 W always read 20 W
do
  local st, opts, t, e, all = {}, raplOpts(), 0, 5000000000, true
  C.step(st, e, t, opts)
  local seen = {}
  for _, dt in ipairs({ 1500, 2600, 1900, 2000, 3400, 700, 2050 }) do
    t, e = t + dt, e + 20 * dt * 1000
    local w = C.step(st, e, t, opts)
    seen[#seen + 1] = fmt(w)
    if not near(w, 20, 0.001) then all = false end
  end
  check("drifting tick intervals at 20 W", all, table.concat(seen, " "))
end

-- 8. driver reset after resume (counter restarts low): with a wrap range the reset looks like a very large energy jump -> implausible
do
  local st, opts = {}, raplOpts()
  C.step(st, 150000000000, 0, opts)
  local w, why = C.step(st, 2000000, 2000, opts)
  check("reset with wrap range known: implausible, '—'", w == nil and why == "implausible", why)
  local w2, why2 = C.step(st, 2000000 + 24000000, 4000, opts)
  check("next tick after the reset is right (12 W)", why2 == "ok" and near(w2, 12, 0.001), fmt(w2))
  local st2, o2 = {}, raplOpts()
  o2.wrap = nil
  C.step(st2, 150000000000, 0, o2)
  local _, why3 = C.step(st2, 2000000, 2000, o2)
  check("reset without wrap range: re-baseline", why3 == "reset", why3)
end

-- 9. implausible spike within a normal interval
do
  local st, opts = {}, raplOpts()
  C.step(st, 0, 0, opts)
  local w, why = C.step(st, 394 * 2000 * 1000, 2000, opts)
  check("394 W over 2 s on a PL4=120 W part: '—'", w == nil and why == "implausible", why)
end

-- 10. wall clock stepped backwards (NTP after resume): start over instead of waiting for the clock to catch up
do
  local st, opts = {}, raplOpts()
  C.step(st, 100, 100000, opts)
  local _, why = C.step(st, 200, 95000, opts)
  check("clock step back: re-baseline", why == "clock" and st.t == 95000, why)
  local w2, why2 = C.step(st, 200 + 16000000, 97000, opts)
  check("next tick after the step is right (8 W)", why2 == "ok" and near(w2, 8, 0.001), fmt(w2))
end

-- ------------------------------------------------------------------------------------------------ GPU RC6
do
  local opts = { convert = C.busy, lo = 0, hi = 1, min_dt = 500, max_dt = 37500 }
  local st = {}
  C.step(st, 1000, 0, opts)
  local b, why = C.step(st, 1000 + 1500, 2000, opts)
  check("rc6: 1.5 s idle of 2 s = 25 % busy", why == "ok" and near(b, 0.25, 1e-9), fmt(b))
  local _, why2 = C.step(st, 2600, 2010, opts)
  check("rc6: read 10 ms later is too soon", why2 == "too-soon")
  local b3 = C.step(st, 2500 + 2000, 4000, opts)
  check("rc6: fully idle = 0 % busy", near(b3, 0, 1e-9), fmt(b3))
  local b4, why4 = C.step(st, 4500 + 2300, 6000, opts)
  check("rc6: more idle than wall time (glitch) -> '—'", b4 == nil and why4 == "implausible", why4)
  local _, why5 = C.step(st, 12, 8000, opts)
  check("rc6: residency reset after resume -> re-baseline", why5 == "reset", why5)
end

-- ------------------------------------------------------------------------------------------- battery + limits
check("99% charge hold reads full", C.batteryFull("Not charging", 99))
check("80% charge limit keeps percentage", not C.batteryFull("Not charging", 80))
check("99% discharging keeps estimate", not C.batteryFull("Discharging", 99))
check("battery 0 uW -> nil", C.batteryWatts(0) == nil)
check("battery signed -7.2 W -> 7.2", near(C.batteryWatts(-7200000), 7.2, 1e-9))
check("battery 400 W -> nil", C.batteryWatts(400000000) == nil)
check("time to full with a trickle rate (> 48 h) -> nil", C.batteryMinutes("Charging", 50e6, 51e6, 0.01e6) == nil)
check("time left 50 Wh at 10 W = 300 min", near(C.batteryMinutes("Discharging", 50e6, 60e6, 10e6), 300, 1e-9))
check("time left with a signed current", near(C.batteryMinutes("Discharging", 3e6, 4e6, -1.5e6), 120, 1e-9))
check("no time for 'Not charging'", C.batteryMinutes("Not charging", 50e6, 60e6, 1e6) == nil)
check("ceiling with only PL1 = 4x", C.maxPackageWatts(35, nil) == 140)
check("ceiling floor 60 W", C.maxPackageWatts(10, nil) == 60)
check("ceiling unknown = 250 W", C.maxPackageWatts(nil, nil) == 250)
check("gauge rejects NaN / out of range", C.gauge(0 / 0, 0, 100) == nil and C.gauge(140, -30, 130) == nil and C.gauge(55, -30, 130) == 55)

print(string.format("\ncounters-test: %d passed, %d failed", pass, fail))
os.exit(fail == 0 and 0 or 1)
