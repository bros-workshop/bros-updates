-- Offer a local handoff. Search text reaches Apps only when the person selects it.
local sys = require("./lib/sys.luau")

function onQuery(text)
  local query = noctalia.string.trim(text)
  if #query < 2 then
    launcher.setResults(text, {})
    return
  end
  launcher.setResults(text, {
    { id = query, title = "Get it in Apps", subtitle = "Search for " .. query .. " on Flathub", score = -1 },
  })
end

function onActivate(query)
  local bro = (noctalia.getenv("HOME") or "") .. "/.local/bin/bro"
  sys.act({ "env", "HYPRBRO_APPS_QUERY=" .. query, if noctalia.fileExists(bro) then bro else "bro", "apps" })
end
