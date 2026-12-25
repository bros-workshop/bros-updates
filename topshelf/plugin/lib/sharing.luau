--!nonstrict
-- Is the screen being recorded or shared? The compositor says 1 when a capture starts and 0 half a second after its
-- last frame, once for every capture: a screenshot taken during a call says 0 while the call goes on, so they are
-- counted. What was said while Pulse started again is lost, so then, whenever something is left after a 0, and before
-- the dot goes, the compositor is asked whether any capture is going on. Pure functions in the Luau/Lua common subset: test/sharing.lua
-- runs them with plain `lua`.
local M = {}

-- on.after(name, ms, fn), on.cancel(name), on.now(): the caller's clock. on.changed(yes): the answer, each time it is a
-- new one. on.any(cb): ask the compositor, cb(yes or no; nil when it did not say). on.keep(saved): what to hand to the
-- next start as `saved`.
function M.new(on, saved)
  saved = saved or {}
  local going, shared = saved.going or 0, saved.shared or false
  local busy = shared
  local since, starts = -math.huge, 0
  local heard = 0
  local ours, awaited, again, guess = saved.ours or 0, false, false, false
  local W = {}
  local function keep() on.keep({ going = going, shared = shared, ours = ours }) end
  local function answer(yes)
    if yes == shared then return end
    shared = yes
    keep()
    on.changed(yes)
  end
  local look
  -- The count says it is over. The dot goes when the compositor says so too, or does not say.
  local function over()
    if not shared then return end
    local asked = heard
    on.any(function(yes)
      if busy then return end
      if yes and asked == heard and ours == 0 and not awaited then   -- its 1 was lost: count it now, its 0 will come
        going = 1
        look()
      elseif yes or asked ~= heard then
        on.after("rec-off", 1000, over)
      else
        answer(false)
      end
    end)
  end
  function look()
    keep()
    if (going > ours) == busy then return end
    busy = going > ours
    if busy then
      on.cancel("rec-off")
      on.after("rec", 1600, function() answer(true) end)   -- a screenshot is over long before that
    else
      on.cancel("rec")
      on.after("rec-off", 3000, over)
    end
  end
  function W.ask()
    local asked = heard
    on.any(function(yes)
      if asked ~= heard then return W.ask() end   -- something started or ended in the meantime
      if yes == false then
        going, ours = 0, 0
      elseif yes and going == 0 then
        going = 1
        if awaited then ours, awaited, again, guess = 1, false, false, true end   -- Studio's, it seems
      end
      look()
    end)
  end
  function W.heard(began)
    heard = heard + 1
    local check = guess and not began
    going = math.max(0, going + (began and 1 or -1))
    if began and awaited then
      ours, awaited, again = 1, false, false
    elseif not began then
      ours, awaited, again, guess = 0, awaited or again, false, false
    else
      -- some recorders start over many times a second; a few screenshots in a row, or all windows at once, do not
      local now = on.now()
      if now - since > 1600 then
        since = now
        starts = 0
      end
      starts = starts + 1
      if starts >= 6 and now - since >= 800 then answer(true) end
    end
    look()
    if check or going > ours and not began then on.after("rec-ask", 1000, W.ask) end
  end
  -- Studio's Top Shelf page is about to copy the bar, to show it large. That one capture does not count, until it ends
  -- or two seconds have passed since Studio last said so. Any other capture still does.
  function W.studio()
    if ours == 0 then awaited = true else again = true end   -- the next copy can start after this one's 0
    on.after("studio", 2000, function()
      ours, awaited, again = 0, false, false
      look()
    end)
  end
  if ours > 0 then W.studio() end
  -- The line to the compositor was cut, or this is a new start.
  function W.reset()
    heard = heard + 1
    W.ask()
  end
  return W
end

return M
