--!nonstrict
local M = {}

M.PANEL = "hyprbro/topshelf:send"
M.ORDER = { "auto", "chill", "full-send", "locked-in" }
M.LEVELS = {
  auto = { label = "Auto", icon = "refresh", color = "accent" },
  chill = { label = "Chill", icon = "leaf", color = "good", effect = "Lighter blur · shorter motion · calmer plasma" },
  ["full-send"] = { label = "Full send", icon = "bolt", color = "accent2", effect = "Deck effects at full quality" },
  ["locked-in"] = { label = "Locked-in", icon = "device-gamepad-2", color = "warn", effect = "Effects and motion off · opaque windows" },
}

function M.command(...)
  if noctalia.getenv("TOPSHELF_TESTBED") == "1" then
    return { (noctalia.getenv("HOME") or "") .. "/.local/bin/bro", "send", ... }
  end
  -- Noctalia may start with a PATH that omits the user bin directory.
  return { "sh", "-c", 'b=$(command -v bro || echo "$HOME/.local/bin/bro"); exec "$b" "$@"', "bro", "send", ... }
end

function M.cycle(choice, direction)
  local i = table.find(M.ORDER, choice) or 1
  return M.ORDER[(i - 1 + direction) % #M.ORDER + 1]
end

return M
