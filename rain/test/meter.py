"""One diagnostic Lift window, using the isolated compositor's PID."""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(os.environ["HYPRBRO_ROOT"])/"lift/lib"))
from lift.meter import Meter
from lift.probes import ProbeSet

watcher = int(sys.argv[1])
def groups():
    children = Path(f"/proc/{watcher}/task/{watcher}/children").read_text().split()
    return {"compositor": {int(os.environ["RAIN_COMPOSITOR_PID"])},
            "clients": {watcher, *map(int, children)}}
p = ProbeSet(want_battery=False)
p.detect()
r = Meter(p).window(8, groups)["metrics"]
print(sys.argv[2], {k: round(v, 3) for k, v in r.items() if k in (
    "gpu_w", "package_w", "compositor_gpu_ms", "compositor_cpu_pct", "clients_cpu_pct",
    "clients_gpu_ms", "other_gpu_ms", "other_cpu_pct")}, flush=True)
