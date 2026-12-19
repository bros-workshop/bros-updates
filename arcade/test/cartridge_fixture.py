"""Child process fixture for the SDL pipe. Entirely synthetic and offline."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'cartridges'))
import session

key = hashlib.sha1(bytes(512)).hexdigest()
session.lib.BASES = {key: ('Synthetic', 512)}
session.lib.roots = lambda: []
patch = b'PATCH\0\0\4\0\1XEOF'
game = bytes(4)+b'X'+bytes(507)
item = dict(id='generated', title='Test', author='Test', version='1', line='Test',
            qualified=True, original_sha1=key, format='ips', size=len(patch),
            sha256=hashlib.sha256(patch).hexdigest(), output_sha256=hashlib.sha256(game).hexdigest())
session.lib.catalog = lambda: {'generated': item}
prepare = session.lib.prepare
session.lib.prepare = lambda i, p, t: prepare(i, p, lambda *_: patch)
session.run()
