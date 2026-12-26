--!nonstrict
-- One reading of this computer for every meter on the bar. The pulse service takes it once a tick and sets it as the
-- state `reading`. Racks and the battery draw from it: they all show the same moment, and no counter is read twice.
--
--   { at, cpu, gpu, ram, swap, net, disk,      the shell's own samples, only what a meter shows
--     card = { kind, busy },                   the GPU's cheap counter. No kind: this one has none
--     power = { chip, limit, cap, status, watts, minutes, path } }
--
-- Nothing is read until a widget asks: `meters` for the shell's samples, `gpu` (with the card to try first), `power`
-- and `disk` for what takes reads of its own. An ask stays. A counter nobody shows any more costs 20 us a tick.
--
-- GPU %: a cheap counter (amdgpu gpu_busy_percent, i915 RC6 residency, xe idle residency: one guarded read a tick).
-- Only without one does a rack fall back to the shell's probe, which walks every fd of every process.
local counters = require("./counters.luau")
local M = { ASKS = { "meters", "gpu", "power", "disk" } }
local ASK = "reading.ask."

function M.ask(what, value)
  value = if value == nil then true else value
  if noctalia.state.get(ASK .. what) ~= value then noctalia.state.set(ASK .. what, value) end
end
-- Hear about new asks.
function M.asked(fn)
  for _, what in ipairs(M.ASKS) do noctalia.state.watch(ASK .. what, fn) end
end

local function number(path)
  return tonumber(noctalia.string.trim(noctalia.readFile(path) or ""))
end
local function pick(from, ...)
  local out = {}
  for _, key in ipairs({ ... }) do out[key] = from and from[key] end
  return out
end

-- The first card with a counter we know, `first` before the others.
local function findCard(first, opts)
  local names, cards = noctalia.listDir("/sys/class/drm") or {}, {}
  table.sort(names)
  if first ~= "" then table.insert(cards, first) end
  for _, name in ipairs(names) do if string.match(name, "^card%d+$") and name ~= first then table.insert(cards, name) end end
  for _, name in ipairs(cards) do
    local base = "/sys/class/drm/" .. name
    local status = base .. "/device/power/runtime_status"
    for _, one in ipairs({
      { "amd", base .. "/device/gpu_busy_percent" },
      { "rc6", base .. "/gt/gt0/rc6_residency_ms" },
      { "rc6", base .. "/power/rc6_residency_ms" },
      { "xe", base .. "/device/tile0/gt0/gtidle/idle_residency_ms" },
    }) do
      local v = counters.gpuCounter(noctalia.readFile, status, one[2])
      if v then
        local card = { kind = one[1], path = one[2], status = status, st = {} }
        if card.kind ~= "amd" then counters.step(card.st, v, noctalia.nowMs(), opts) end
        return card
      end
    end
  end
  return {}
end
local function readCard(card, opts)
  if not card.path then return end
  local v = counters.gpuCounter(noctalia.readFile, card.status, card.path)
  if v == nil then
    card.st, card.busy = {}, nil      -- never average an idle counter across sleep
  elseif card.kind == "amd" then
    card.busy = counters.gauge(v, 0, 100)
    if card.busy then card.busy /= 100 end
  else
    local busy, why = counters.step(card.st, v, noctalia.nowMs(), opts)
    if why ~= "too-soon" then card.busy = busy end
  end
end

-- The CPU package (Intel RAPL), read synchronously and stamped right after: about 20 us. lib/counters.luau turns it
-- into watts and throws out first samples, suspend, resets and clock steps. Its sub-domains (core, uncore) are inside
-- it and are never added to it.
local function findChip(maxDt)
  local base = "/sys/class/powercap/intel-rapl:0"
  local energy = number(base .. "/energy_uj")
  if not energy then return {} end
  local chip = { path = base .. "/energy_uj", st = {} }
  local at = noctalia.nowMs()
  local limit, most = number(base .. "/constraint_0_power_limit_uw"), nil
  for i = 1, 2 do
    local uw = number(base .. "/constraint_" .. i .. "_power_limit_uw")
    if uw and uw > 0 and (most == nil or uw > most) then most = uw end
  end
  if limit and limit > 0 then chip.limit = limit / 1e6 end
  chip.opts = { convert = counters.watts, lo = 0, min_dt = 500, max_dt = maxDt, wrap = number(base .. "/max_energy_range_uj"),
    hi = counters.maxPackageWatts(chip.limit, most and most / 1e6) }
  counters.step(chip.st, energy, at, chip.opts)
  return chip
end
local function readChip(chip, power)
  if not chip.path then return end
  local energy = number(chip.path)
  local watts, why = counters.step(chip.st, energy, noctalia.nowMs(), chip.opts)
  if why ~= "too-soon" then power.chip = watts end      -- too soon: keep the last good value, the baseline stays put
end

local function findBattery()
  if noctalia.getenv("TOPSHELF_TESTBED") == "1" and noctalia.getenv("TOPSHELF_FAKE_BATTERY") then
    return noctalia.getenv("TOPSHELF_FAKE_BATTERY")
  end
  local names = noctalia.listDir("/sys/class/power_supply") or {}
  table.sort(names)
  for _, name in ipairs(names) do
    if string.match(name, "^BAT") then return "/sys/class/power_supply/" .. name .. "/uevent" end
  end
  return nil
end
local function readBattery(power, data)
  local f = {}
  for k, v in string.gmatch(data or "", "POWER_SUPPLY_([%w_]+)=([^\n]+)") do f[k] = v end
  local cap = counters.gauge(tonumber(f.CAPACITY), 0, 110)
  power.cap, power.status = cap and math.min(cap, 100), f.STATUS
  local uw = tonumber(f.POWER_NOW)
  if uw == nil and tonumber(f.CURRENT_NOW) and tonumber(f.VOLTAGE_NOW) then
    uw = tonumber(f.CURRENT_NOW) * tonumber(f.VOLTAGE_NOW) / 1e6
  end
  power.watts = counters.batteryWatts(uw)
  local left, full = tonumber(f.ENERGY_NOW), tonumber(f.ENERGY_FULL)
  if left == nil and tonumber(f.CHARGE_NOW) then left, full = tonumber(f.CHARGE_NOW), tonumber(f.CHARGE_FULL) end
  power.minutes = counters.batteryMinutes(power.status, left, full, tonumber(f.POWER_NOW) or tonumber(f.CURRENT_NOW))
end

-- A function that takes a reading, or gives nil while nobody has asked for one. The last power numbers outlive a new
-- start of the plugin, so they do not blink. The battery's file can be slow: what it says is in the next reading.
function M.new(maxDt)
  local card, chip, was = nil, nil, noctalia.state.get("reading") or {}
  local power = was.power or {}
  local gpuOpts = { convert = counters.busy, lo = 0, hi = 1, min_dt = 500, max_dt = maxDt }
  return function()
    local function asked(what) return noctalia.state.get(ASK .. what) end
    if not asked("meters") then return nil end
    local s = noctalia.systemStats()
    local now = {
      at = noctalia.nowMs(), cpu = pick(s and s.cpu, "usagePercent", "tempC"), gpu = pick(s and s.gpu, "usagePercent", "tempC"),
      ram = pick(s and s.ram, "usagePercent", "usedMb"), swap = pick(s and s.swap, "usedMb", "totalMb"),
      net = pick(s and s.net, "rxBytesPerSec", "txBytesPerSec"),
    }
    if asked("disk") then now.disk = pick(noctalia.diskStats("/"), "usagePercent") end
    if asked("gpu") then
      card = card or findCard(asked("gpu"), gpuOpts)
      readCard(card, gpuOpts)
      now.card = { kind = card.kind, busy = card.busy }
    end
    if asked("power") then
      if not chip then
        chip = findChip(maxDt)
        power.path, power.limit = findBattery(), chip.limit
      end
      readChip(chip, power)
      if power.path then
        noctalia.readFileAsync(power.path, function(data) readBattery(power, data) end)
      end
      now.power = power
    end
    return now
  end
end

-- -> the draw in watts, what it is measured from and how much is a full meter; nothing when there is no telling.
function M.watts(power)
  if power.status == "Discharging" and (power.watts or 0) > 0 then return power.watts, "bat", 45 end      -- the whole laptop
  local top = math.max(15, power.limit or 28)
  if power.chip then return power.chip, "rapl", top end      -- the CPU package, on AC or without a battery
  if power.status == "Charging" and (power.watts or 0) > 0 then return power.watts, "charge", top end      -- no RAPL
  return nil
end
-- In 0.5 W steps below 10 W and whole watts above, so the bar does not change every tick.
function M.wattsText(w)
  if not w then return "—" end
  return if w < 10 then string.format("%.1fW", math.round(w * 2) / 2) else string.format("%.0fW", math.round(w))
end
-- The shell shows at most 3 lines of 280 units in a hover text: every one is under about 120 characters.
function M.wattsTip(from)
  if from == "bat" then return "PWR - whole-laptop power draw, from the battery's discharge rate" end
  if from == "charge" then return "PWR - charge rate into the battery (this machine has no CPU power counter)" end
  return "PWR - CPU chip power (Intel RAPL): cores, built-in GPU, memory controller; 2 s average. On battery: whole laptop."
end

return M
