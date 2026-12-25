-- The red dot: on while anything records or shares the screen, not for screenshots, and right again after Pulse starts
-- again in the middle of it.
local sharing = dofile("topshelf/plugin/lib/sharing.luau")
-- events: { ms, true or false } a capture starts or ends. { ms, "stop" } and { ms, "start" }: Pulse, which hears nothing
-- in between. { ms, "deaf" }: from here on the compositor does not answer. { ms, "studio" }: Studio's page says it copies.
local function run(events, want, why)
  local now, tasks, said, kept, going, deaf, asks = 0, {}, {}, nil, 0, false, 0
  local function start()
    return sharing.new({
      after = function(name, ms, fn) tasks[name] = { at = now + ms, fn = fn } end,
      cancel = function(name) tasks[name] = nil end,
      now = function() return now end,
      changed = function(on) said[#said + 1] = (on and "on " or "off ") .. now end,
      any = function(cb)
        local yes = going > 0
        if deaf then yes = nil end
        asks = asks + 1
        tasks["answer " .. asks] = { at = now + 50, fn = function() cb(yes) end }
      end,
      keep = function(saved) kept = saved end,
    }, kept)
  end
  local watch = start()
  for ms = 0, 30000, 50 do
    now = ms
    local due = {}
    for name, t in pairs(tasks) do
      if t.at <= now then due[#due + 1] = name end
    end
    for _, name in ipairs(due) do
      local fn = tasks[name].fn
      tasks[name] = nil
      fn()
    end
    for _, e in ipairs(events) do
      if e[1] == ms then
        if e[2] == "stop" then
          watch, tasks = nil, {}
        elseif e[2] == "start" then
          watch = start()
          tasks["ask"] = { at = now + 700, fn = watch.reset }
        elseif e[2] == "deaf" then
          deaf = true
        elseif e[2] == "studio" then
          if watch then watch.studio() end
        else
          going = going + (e[2] and 1 or -1)
          if watch then watch.heard(e[2]) end
        end
      end
    end
  end
  local got = table.concat(said, ", ")
  assert(got == want, why .. ": " .. got .. ", wanted " .. want)
end
run({ { 1000, true }, { 1500, false } }, "", "a screenshot")
run({ { 1000, true }, { 1500, false }, { 1800, true }, { 2300, false }, { 2600, true }, { 3100, false } }, "", "screenshots in a row")
run({ { 1000, true }, { 9000, false } }, "on 2600, off 12050", "a share")
run({ { 1000, true }, { 5000, true }, { 5500, false }, { 20000, false } }, "on 2600, off 23050", "a screenshot during a share")
run({ { 1000, true }, { 1500, false }, { 2000, true }, { 20000, false } }, "on 3600, off 23050", "a share right after a screenshot")
local windows, burst = {}, {}
for _ = 1, 8 do windows[#windows + 1] = { 1000, true }; windows[#windows + 1] = { 1500, false } end
run(windows, "", "a picture of every window at once")
for ms = 1000, 9000, 100 do burst[#burst + 1] = { ms, true }; burst[#burst + 1] = { ms + 50, false } end
run(burst, "on 1800, off 12100", "a recorder that starts over all the time")

local again, gone = { 5000, "stop" }, { 5100, "start" }
run({ { 1000, true }, again, gone, { 15000, false } }, "on 2600, off 18050", "a share, and Pulse starts again")
run({ { 1000, true }, again, { 5050, false }, gone }, "on 2600, off 8900", "a share that ends while Pulse is away")
run({ again, { 5050, true }, gone, { 15000, false } }, "on 7450, off 18050", "a share that starts while Pulse is away")
run({ { 1000, true }, { 4000, true }, again, { 5050, false }, gone, { 15000, false } }, "on 2600, off 19100",
  "one of two shares ends while Pulse is away")
run({ { 1000, true }, { 4000, false }, again, gone }, "on 2600, off 8900", "Pulse starts again while the dot is about to go")
run({ { 4900, true }, again, gone, { 5400, false } }, "", "a screenshot, and Pulse starts again")
run({ { 1000, true }, { 3000, "deaf" }, again, gone, { 15000, false } }, "on 2600, off 18050", "the compositor does not answer")
-- Someone drags a slider on Studio's page for five seconds. It copies the bar all the while, and says so each time.
local function page(also)
  local events = { { 1050, true }, { 6500, false } }
  for ms = 1000, 6000, 50 do events[#events + 1] = { ms, "studio" } end
  for _, e in ipairs(also) do events[#events + 1] = e end
  table.sort(events, function(a, b) return a[1] < b[1] end)
  return events
end
run(page({}), "", "Studio's own copies")
run({ { 1000, "studio" }, { 1050, true }, { 2000, "studio" }, { 2050, false }, { 2100, true }, { 3000, "studio" }, { 4500, false } }, "",
  "the page copies again just as its last copy ends")
run(page({ { 500, true }, { 12000, false } }), "on 2100, off 15050", "a share, then the page opens and closes")
run(page({ { 3050, true }, { 12000, false } }), "on 4650, off 15050", "a share that starts while the page copies")
run(page({ { 2020, "stop" }, { 2050, "start" }, { 3000, "stop" }, { 3100, "start" } }), "", "Pulse starts again under the drag")
run(page({ { 950, "stop" }, { 1100, "start" }, { 1450, "stop" }, { 1500, "start" } }), "", "Pulse misses the start of the page's copy")
run(page({ { 950, "stop" }, { 1050, true }, { 1100, "start" }, { 14000, false } }), "on 9600, off 17050",
  "a share starts with the page's copy, and Pulse misses both")
run({ { 1000, "studio" }, { 1200, true }, { 12000, false } }, "on 4600, off 15050", "the page said so, but someone else came")
run({ { 1000, "studio" }, { 1050, true }, { 9000, false } }, "on 4600, off 12050", "the page went quiet, its copy did not")
run(page({ { 500, true }, { 950, "stop" }, { 1100, "start" }, { 12000, false } }), "on 3450, off 15050",
  "a share, and Pulse misses the start of the page's copy")
run(page({ { 500, true }, { 6450, "stop" }, { 6550, "start" }, { 12000, false } }), "on 2100, off 16100",
  "a share, and Pulse misses the end of the page's copy")
run(page({ { 500, true }, { 950, "stop" }, { 1100, "start" }, { 7000, "deaf" }, { 12000, false } }), "on 3450, off 9550",
  "a start was missed and the compositor does not answer")
local rest = { { 500, true }, { 9000, false } }   -- the page at rest copies half a second out of two
for ms = 2000, 20000, 2000 do
  for _, e in ipairs({ { ms, "studio" }, { ms + 50, true }, { ms + 550, false } }) do rest[#rest + 1] = e end
end
table.sort(rest, function(a, b) return a[1] < b[1] end)
run(rest, "on 2100, off 12050", "a share ends while the page is at rest")
print("The red dot follows every recording and share.")
