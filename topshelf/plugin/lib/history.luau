-- Plain Lua as well as Luau. One bounded window per rack meter, fed only by the existing tick.
local M = {}
local function level(x, steps)
  return math.min(steps, math.max(0, math.floor(x * steps + 0.5)))
end

-- Keep consecutive wall-clock buckets. A paused clock, suspend or a backwards jump
-- must never turn a single high sample into a long run of high samples.
-- -> true when a new bucket has begun.
function M.record(window, ms, value, up)
  local slot = math.floor(ms / 12000)
  local prev = window[#window]
  if prev and (slot < prev.slot or slot - prev.slot >= 10) then
    for i = #window, 1, -1 do window[i] = nil end
    prev = nil
  end
  if not prev or prev.slot ~= slot then
    for i = prev and prev.slot + 1 or slot, slot do
      if #window == 10 then table.remove(window, 1) end
      window[#window + 1] = { slot = i, peak = 0, up = 0, total = 0, count = 0 }
    end
  end
  local b = window[#window]
  b.peak = math.max(b.peak, value)
  b.up = math.max(b.up, up or 0)
  b.count = b.count + 1
  b.total = b.total + value
  return not prev or prev.slot ~= slot
end

-- The two minutes as n points, for a line that starts now. false where nothing was seen.
function M.line(window, n, up)
  local out = {}
  for i = 1, n do
    local b = window[#window - 10 + math.ceil(i * 10 / n)]
    out[i] = b ~= nil and b.count > 0 and (up and b.up or b.total / b.count)
  end
  return out
end

-- CPU and GPU use independent windows and the same load scale.
function M.load(window, mode, value)
  local out = {}
  if mode == "layout" then
    -- Ten 12-second peaks plus now. Preserve whole percentages for the readout.
    for i = 1, 10 do
      local b = window[#window + i - 10]
      out[i] = b and b.count > 0 and level(b.peak, 100) or -1
    end
    out[11] = level(value, 100)
    return out
  elseif mode == "columns" then
    for i = 1, 10 do
      local b = window[#window + i - 10]
      out[i] = b and b.count > 0 and level(b.peak, 10) or -1
    end
  elseif mode == "dials" then
    for i = 1, 4 do
      local a, b = window[#window + i * 2 - 9], window[#window + i * 2 - 8]
      local count = (a and a.count or 0) + (b and b.count or 0)
      out[i] = count > 0 and level(((a and a.total or 0) + (b and b.total or 0)) / count, 10) or -1
    end
  else
    local sum, count, peak = 0, 0, 0
    for i = math.max(1, #window - 4), #window do
      local b = window[i]
      sum, count, peak = sum + b.total, count + b.count, math.max(peak, b.peak)
    end
    local mean = sum / math.max(1, count)
    if mode == "range" then
      return { level(value, 32), level(mean, 32), level(peak, 32) }
    end
    local state = "—"
    if value >= 0.65 and value - mean >= 0.45 then state = "ϟ"
    elseif value - mean >= 0.12 then state = "↗"
    elseif mean - value >= 0.12 then state = "↘"
    elseif value >= 0.5 then state = "=" end
    return { level(value, 10), state }
  end
  out[#out + 1] = level(value, 10)
  return out
end

function M.net(window, mode, rx, tx)
  -- Independent recent highs. A floor keeps tiny background packets at one step.
  local down, up = 65536, 65536
  for _, b in ipairs(window) do down, up = math.max(down, b.peak), math.max(up, b.up) end
  local steps = ({ layout = 20, columns = 5, range = 32, signs = 3, dials = 10 })[mode]
  local function flow(rate, high)
    if rate == 0 then return 0 end
    return math.max(1, level(rate / high, steps))
  end
  if mode == "layout" then
    local out = {}
    for i = 1, 10 do
      local b = window[#window + i - 10]
      out[i] = b and b.count > 0 and flow(b.peak, down) or -1
      out[i + 11] = b and b.count > 0 and flow(b.up, up) or -1
    end
    out[11], out[22] = flow(rx, down), flow(tx, up)
    return out
  end
  return { flow(rx, down), flow(tx, up) }
end

-- Traffic on one scale for everybody, in 20 steps: 10 KB/s is nothing, 1 MB/s is past half, 20 MB/s is full. Under
-- M.QUIET it is a computer talking to itself, 0. Ten 12-second peaks, then now. -1 where nothing was seen.
M.QUIET = 20e3
function M.traffic(window, rx, tx)
  local function share(rate) return math.min(1, math.log(rate / 1e4) / math.log(2000)) end
  local function step(rate) return rate < M.QUIET and 0 or math.max(1, level(share(rate), 20)) end
  local function five(rate) return rate and rate >= M.QUIET and math.max(1, math.ceil(share(rate) * 5)) or 0 end
  local out = { down = {}, up = {}, five = { down = five(rx), up = five(tx) } }
  for i = 1, 10 do
    local b = window[#window + i - 10]
    local seen = b and b.count > 0
    out.down[i], out.up[i] = seen and step(b.peak) or -1, seen and step(b.up) or -1
  end
  out.down[11], out.up[11] = step(rx or 0), step(tx or 0)
  return out
end

return M
