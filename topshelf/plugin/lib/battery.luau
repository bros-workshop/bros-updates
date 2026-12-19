-- Battery display math. Also consumed by the plain Lua regression tests.
local M = {}

function M.steps(cap, count)
  if cap <= 0 then return 0 end
  if cap >= 100 then return count end
  return math.max(1, math.min(count - 1, math.floor(cap * count / 100 + 0.5)))
end

function M.marker(status, cap)
  if status == "Charging" and (not cap or cap < 100) then return "charge" end
  if cap and cap < 20 and status ~= "Full" then return "low" end
  if status == "Not charging" and (not cap or cap < 99) then return "plug" end
  return ""
end

-- One logical grid unit maps to a whole number of device pixels. Keep the
-- full row within the same budget as the smooth skin.
function M.grid(scale, target, limit)
  local pixels = math.max(1, math.min(math.floor(target * scale + 0.5), math.floor(limit * scale)))
  return pixels / scale, pixels
end

return M
