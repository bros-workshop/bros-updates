#!/usr/bin/env python3
"""A stalled or broken local reader must preserve the shipped repair and log the fault."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import io
import json
import os
from pathlib import Path
import sys
from contextlib import redirect_stderr
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from recovery import CANDIDATE, command_words

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / 'lingo/lib'))


def main():
    with TemporaryDirectory() as home, patch.dict(os.environ, {
            'HOME': home, 'PATH': '/usr/bin', 'HYPRBRO_ROOT': str(root),
            'XDG_RUNTIME_DIR': home, 'HYPRLAND_INSTANCE_SIGNATURE': 'test',
            'WAYLAND_DISPLAY': 'wayland-test'}, clear=True):
        from lingo import rescue, values

        def run(argv):
            out = io.StringIO()
            with redirect_stderr(out):
                rescue.offer(argv)
            return out.getvalue()

        moves = [(["dropin", "apply"], "put the deck on the boot screens"),
                 (["dolpinx", "apply"], "another move")]
        assert rescue.exact_suffix_repair(["dolphin", "apply"], moves[:1]) == moves[:1]
        assert rescue.exact_suffix_repair(["dolphin", "apply"], moves) == []
        assert rescue.exact_suffix_repair(["dolphin", "aply"], moves) == []

        argv = ['deck', 'hellfire']
        expected = run(argv)
        assert any(command_words(command) == ['deck', 'ride', 'hellfire']
                   for _, command in CANDIDATE.findall(expected)), expected
        stop = Event()

        def slow():
            if stop.wait(5):
                return []
            raise AssertionError('recovery waited for a blocked reader')

        for read in (OSError('a private pathname'), slow):
            values._local_cache.clear()
            with patch.object(values, '_read_decks', side_effect=read):
                assert run(argv) == expected
        stop.set()
        log = Path(home) / '.local/state/hyprbro/lingo/misses.jsonl'
        errors = [row for row in map(json.loads, log.read_text().splitlines()) if row['kind'] == 'error']
        assert [(row['typed'], row['error']) for row in errors] == [('decks', 'OSError'), ('decks', 'TimeoutError')]
        assert 'private pathname' not in log.read_text()
    print('Failed and stalled providers preserved the static candidates and logged both faults.')


if __name__ == '__main__':
    main()
