#!/usr/bin/env python3
"""Exercise the dispatcher, including cancellation and execution, in an isolated PTY."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def read_menu(master):
    output = b''
    while b'Enter to bail' not in output:
        assert select.select([master], [], [], 5)[0], output
        output += os.read(master, 4096)
    return output


def attempt(env, argv, select_choice):
    master, slave = pty.openpty()
    try:
        with subprocess.Popen([ROOT / 'bin/bro', *argv],
                              stdin=slave, stdout=slave, stderr=slave, env=env) as proc:
            try:
                select_choice(master)
                return proc.wait(timeout=10)
            finally:
                if proc.poll() is None:
                    proc.kill()
    finally:
        os.close(slave)
        os.close(master)


def repair_key(key):
    def press(master):
        output = read_menu(master)
        assert b'1. bro set bar cockpit ' in output, output
        os.write(master, key)
    return press


def press_label(master, label):
    menu = read_menu(master)
    match = re.search(rb'^\s*([1-9])\. ' + re.escape(label) + rb'(?:\s|$)', menu, re.M)
    assert match, menu
    os.write(master, match[1])


def more_then_cancel(master):
    first = read_menu(master)
    assert b'0 for more' in first, first
    assert len(re.findall(rb'^\s*[1-9]\. ', first, re.M)) == 9, first
    os.write(master, b'0')
    next_page = read_menu(master)
    assert first != next_page and b'0 for more' in next_page, (first, next_page)
    os.write(master, b'\r')


def see_display_only_repair(master):
    output = b''
    while b'See bro help' not in output:
        assert select.select([master], [], [], 5)[0], output
        output += os.read(master, 4096)
    assert b'1. bro dropin apply ' in output, output
    assert b'Hit a number' not in output and b'Enter to bail' not in output, output


def main():
    with tempfile.TemporaryDirectory(prefix='bro-choice-') as temp:
        home = Path(temp)
        runtime = home / 'run'
        runtime.mkdir(mode=0o700)
        env = dict(HOME=temp, XDG_RUNTIME_DIR=str(runtime), LANG='C.UTF-8', PATH='/usr/bin',
                   HYPRBRO_ROOT=str(ROOT), HYPRBRO_NO_LIVE='1')
        # A native typo hint exits on its own, even at a terminal. No choice is applied.
        for argv, hint, code in (
            (['deck', 'ride', 'hlelfire'], b'bro deck ride hellfire', 2),
            (['hardware', 'tv-statu'], b'bro hardware tv-status', 1),
        ):
            def read_hint(master):
                output = b''
                while hint not in output:
                    assert select.select([master], [], [], 5)[0], output
                    output += os.read(master, 4096)
                assert b'Hit a number' not in output and b'Enter to bail' not in output, output
            assert attempt(env, argv, read_hint) == code
            assert not (home / '.local/state/hyprbro/longboard/current').exists()
            assert not list((home / '.config').rglob('*.json'))
        typo = ['shelf', 'set', 'profile', 'cockpitx']
        for key in (b'\r', b'\x1b'):
            assert attempt(env, typo, repair_key(key)) != 0
            assert not list((home / '.config').rglob('*.json'))
        assert attempt(env, ['set'], more_then_cancel) == 0
        assert not list((home / '.config').rglob('*.json'))
        assert attempt(env, typo, repair_key(b'1')) == 0
        assert any(json.loads(p.read_text()).get('profile') == 'cockpit'
                   for p in (home / '.config').rglob('*.json'))
        log = home / '.local/state/hyprbro/lingo/misses.jsonl'
        rows = [json.loads(line) for line in log.read_text().splitlines()]
        assert len(rows) == 3 and rows[-1]['suggested'] == 'set bar cockpit', rows
        assert log.stat().st_mode & 0o077 == 0
        assert all(row['time'] and 'cockpitx' in row['typed'] for row in rows), rows
        assert not any(row['suggested'] for row in rows[:2])
        assert attempt(env, ['set', 'bar', 'profile'], lambda master: press_label(master, b'hud')) == 0
        assert any(json.loads(p.read_text()).get('profile') == 'hud'
                   for p in (home / '.config').rglob('*.json'))
        assert attempt(env, ['dolphin', 'apply'], see_display_only_repair) != 0
        assert not (home / '.config/hyprbro/dropin').exists()
    print('Enter and Esc canceled, 0 paged, and only the selected sandbox profiles were applied.')


if __name__ == '__main__':
    main()
