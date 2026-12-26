-- Run from the checkout root under tools/testguard run lua topshelf/test/history.lua
assert(os.execute('tools/testguard check')) -- test guard: docs/TEST-GUARD.md
local history = dofile("topshelf/plugin/lib/history.luau")
local cpu = {}
local function sample(ms, value)
  history.record(cpu, ms, value)
  return history.load(cpu, "columns", value)
end
local first = sample(0, 0.08)
assert(first[9] == -1 and first[10] == 1 and first[11] == 1)
sample(2000, 0.99)
local cooled = sample(11999, 0.12)
assert(cooled[10] == 10 and cooled[11] == 1)
local nextSlot = sample(12000, 0.07)
assert(nextSlot[9] == 10 and nextSlot[10] == 1)
-- Tiny input changes that paint the same picture must produce the same signature.
assert(table.concat(nextSlot, ",") == table.concat(sample(14000, 0.08), ","))
assert(history.load(cpu, "range", 0.08)[3] == 32)
assert(history.load(cpu, "signs", 0.98)[2] == "ϟ")
assert(history.load(cpu, "dials", 0.08)[4] == 3)
assert(sample(108000, 0.2)[1] == 10)
assert(sample(120000, 0.2)[1] == 1 and #cpu == 10)
assert(sample(240000, 0.2)[9] == -1 and #cpu == 1)
assert(sample(0, 0.9)[9] == -1 and #cpu == 1)
assert(history.load(cpu, "signs", 0.92)[2] == "=")
assert(history.load(cpu, "signs", 0.1)[2] == "↘")
-- A real zero on the GPU is a sample, never a copy of the CPU's spike.
local gpu = {}
history.record(gpu, 0, 0)
assert(history.load(gpu, "columns", 0)[10] == 0)
assert(history.load(cpu, "columns", 0.9)[10] == 9)
history.record(gpu, 12000, 0.8)
assert(history.load(gpu, "range", 0.8)[2] == 13)
assert(history.load(gpu, "dials", 0.8)[4] == 4)
assert(history.load(gpu, "signs", 0.8)[2] == "↗")
local net = {}
history.record(net, 0, 1000000, 100000)
for mode, steps in pairs({ columns=5, range=32, signs=3, dials=10 }) do
  local both = history.net(net, mode, 1000000, 100000)
  assert(both[1] == steps and both[2] == steps)
  local trickle = history.net(net, mode, 1, 0)
  assert(trickle[1] == 1 and trickle[2] == 0)
end
history.record(net, 120000, 100000, 0)
assert(history.net(net, "columns", 100000, 0)[1] == 5)
local trace = history.load(gpu, "layout", .98)
assert(#trace == 11 and trace[8] == -1 and trace[9] == 0 and trace[10] == 80 and trace[11] == 98)
history.record(net, 144000, 50000, 500000)
local flow = history.net(net, "layout", 25000, 100000)
assert(#flow == 22 and flow[8] == 20 and flow[9] == -1 and flow[10] == 10 and flow[11] == 5)
assert(flow[19] == 0 and flow[20] == -1 and flow[21] == 20 and flow[22] == 4)
-- One scale for everybody: a computer talking to itself is 0, 20 MB/s and more is full.
local flows = history.traffic(net, 19999, 25e6)
assert(flows.down[11] == 0 and flows.five.down == 0 and flows.up[11] == 20 and flows.five.up == 5)
assert(flows.down[7] == -1 and flows.down[8] == 6 and flows.up[8] == 0 and flows.down[9] == -1 and flows.up[10] == 10)
assert(history.traffic(net, 2.1e5, 1.8e6).five.down == 3 and history.traffic({}, nil, nil).up[11] == 0)
-- A new bucket is the moment to keep the past. A line that starts now draws it.
local kept = {}
assert(history.record(kept, 0, 0.2, 5) and not history.record(kept, 2000, 0.4, 7) and history.record(kept, 12000, 1))
local line = history.line(kept, 30)
assert(#line == 30 and not line[24] and math.abs(line[25] - 0.3) < 1e-9 and line[27] == line[25] and line[28] == 1 and line[30] == 1)
assert(history.line(kept, 30, true)[25] == 7 and not history.line({}, 30)[30])
print("History peaks, signatures, clock gaps, trends and directional scales passed")
