local status = HyprBro.status
if not HyprBro.paths_used or not status or status.bailed or status.benched or status.pin_blocked then return end
local file = io.open(HyprBro.paths_used.config .. "/bruddy.json", "r")
if not file then return end
local text = file:read("a")
file:close()
-- A desktop BrOS adopted keeps its own config folder, so this cannot lean on the shortcut editor's JSON reader.
-- Little Bro's command always writes this flat file itself.
if text and text:match('^%s*{[^{}]*"enabled"%s*:%s*"on"%s*[,}]') and text:match("^%s*{[^{}]*}%s*$") then
    HyprBro.load_plugin("bruddy")
end
