--!nonstrict
-- Commands a person ends, not a clock: a file picker, a preview window. noctalia.runAsync stops a command after 5 s
-- (60 s at most), which closed them in the person's hands. A stream has no limit but does not say when its command is
-- over, so the shell prints the exit status as the last line. Pure functions in the Luau/Lua common subset:
-- test/open-ended.lua runs them with plain `lua`.
local M = {}
local DONE = "topshelf command done "

-- quiet: drop stderr (its lines would otherwise mix with the output)
function M.command(argv, quiet)
  local words = {}
  for i, word in ipairs(argv) do words[i] = "'" .. string.gsub(tostring(word), "'", "'\\''") .. "'" end
  return table.concat(words, " ") .. (quiet and " 2>/dev/null" or " 2>&1") .. "; printf '\\n" .. DONE .. "%s\\n' \"$?\""
end

-- collects the lines and calls cb once, with the same fields runAsync gives
function M.reader(cb)
  local lines = {}
  return function(line)
    local code = string.match(line, "^" .. DONE .. "(%d+)$")
    if not code then lines[#lines + 1] = line; return end
    cb({ exitCode = tonumber(code), stdout = table.concat(lines, "\n"), stderr = "" })
  end
end

return M
