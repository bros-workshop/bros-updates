"""Arcade-owned shelf worker. One process per open shelf, JSON lines over pipes."""
import errno
import json
from http.client import HTTPException
from itertools import islice
import os
from pathlib import Path
import select
import sys
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parent))
import library as lib


class Shelf:
    def __init__(self, items, emit, transfer=lib.fetch):
        self.items = {i['id']: i for i in items if i['qualified']}
        self.emit = emit
        self.transfer = transfer
        self.pending = None
        self.seen = {}
        self.known = set()
        self.installed = {i['id'] for i in self.items.values() if i.get('output_size') and
                          lib.verified(lib.locations(i)[0], i['output_sha256'], i['output_size']) is not None}
        needed = [i for i in self.items.values() if i['id'] not in self.installed]
        bases = {i['original_sha1'] for i in needed if i['original_sha1']}
        self.missing = {key for key in bases if lib.cached(key) is None}
        free = [i for i in needed if not i['original_sha1']]
        self.games = lib.LocalGames(free)
        self.missing.update(i['id'] for i in free)
        self.patches = dict(p for i in needed if (p := lib.local_patch(i)))
        self.missing.update(k for k, n in self.patches.items()
                            if lib.verified(lib.patch_path(k), k, n) is None)

    def rows(self):
        ready = []
        for item in sorted(self.items.values(), key=lambda i: bool(i['original_sha1'])):
            if item['id'] not in self.installed:
                local = lib.local_patch(item)
                if item['original_sha1'] in self.missing or (local and local[0] in self.missing):
                    continue
            ready.append(item['id'])
        message = dict(event='rows', ready=ready)
        local = self.installed.union(self.games.paths)
        if local:
            message['local'] = sorted(local)
        self.emit(message)

    def scan(self, folders=None):
        if not self.missing:
            return
        self.scan_paths(lib.files(lib.roots() if folders is None else folders))

    def scan_paths(self, paths):
        found = lib.scan_paths(self.missing, paths, self.seen, self.patches, self.games)
        self.known.update(found)
        if found & self.missing:
            self.missing.difference_update(found)
            self.rows()
        if self.pending and found:
            self.play(self.pending)

    def play(self, key, download=False):
        item = self.items[key]
        base = item['original_sha1']
        if key not in self.installed and base in self.missing:
            self.pending = key
            versions = self.known.intersection(lib.ALTERNATES.get(base, ()))
            self.emit(dict(event='waiting', need=lib.BASES[base][0],
                           found=[lib.BASES[k][0] for k in sorted(versions)]))
            return
        self.pending = None
        if item.get('local_only') or (not base and key not in self.missing):
            self.emit(dict(event='prepare'))
        progress = lambda done, size: self.emit(dict(event='download', done=done, size=size))
        # A Play click stays offline even if the file disappeared after listing.
        if key in self.games.paths:
            game, save = lib.prepare(item, progress, local_game=self.games.paths[key])
        else:
            transfer = self.transfer if download and key in self.missing else None
            game, save = lib.prepare(item, progress, transfer)
        self.emit(dict(event='launch', game=str(game), save=str(save), sha256=item['output_sha256']))


def display_size(size):
    return f"{size // 1024} KB" if 0 < size < 1000000 and size % 1024 == 0 else f"{size/1e6:.2f} MB"


def emit(message):
    if message['event'] == 'rows':
        items = lib.catalog()
        saves = (lib.locations(items[key])[1] for key in message['ready'])
        if any(save.is_file() or save.with_suffix('.sav.quick').is_file() for save in saves):
            message['saved'] = True
        local = message.pop('local', [])
        message['details'] = {}
        downloads = []
        for key in message['ready']:
            item = items[key]
            offline = bool(item['original_sha1']) or key in local
            size = item.get('output_size', item['size']) if offline else item['size']
            if not offline:
                downloads.append(size)
            message['details'][key] = dict(title=item['title'], author=item['author'], line=item['line'],
                                           version=item['version'], local=offline, size=display_size(size))
        if len(downloads) > 1:
            message['summary'] = f"All {len(downloads)} optional downloads total {display_size(sum(downloads))}"
        elif downloads:
            message['summary'] = f"One optional download · {display_size(downloads[0])}"
        elif message['ready']:
            message['summary'] = "Ready to play offline"
    print(json.dumps(message, separators=(',', ':')), flush=True)


def failure_reason(error):
    """Send only a known cause over the pipe. Paths and URLs stay private."""
    if isinstance(error, HTTPError):
        return 'author'
    if isinstance(error, TimeoutError) or isinstance(getattr(error, 'reason', None), TimeoutError):
        return 'timeout'
    if isinstance(error, (ConnectionResetError, ConnectionAbortedError)):
        return 'interrupted'
    if isinstance(error, (HTTPException, URLError, ConnectionError)):
        return 'connection'
    if isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.EDQUOT):
        return 'space'
    if isinstance(error, (ValueError, FileNotFoundError)):
        return 'verify'
    return 'files'


def run():
    shelf = Shelf(lib.catalog().values(), emit)
    shelf.rows()
    seen_mounts = set(lib.roots())
    inbox = b''
    action = {'op': 'scan'}
    scans = []
    count_requested = False
    download = None
    while True:
        try:
            op = action['op']
            if op == 'scan':
                scans = [lib.files(lib.roots())]
            elif op == 'count':
                count_requested = True
            elif op == 'play':
                shelf.play(action['id'])
            elif op == 'download':
                # Finish the current discovery pass first. A copy may already be on disk.
                download = action['id']
                emit(dict(event='prepare'))
            elif op == 'cancel':
                download = None
                shelf.pending = None
            elif op == 'drop':
                scans.append(lib.files([Path(action['path'])]))
            elif op == 'watch':
                current = set(lib.roots())
                scans.append(lib.files([Path.home()/'Downloads', *(current-seen_mounts)]))
                seen_mounts = current
            # Let an immediate play request or a dropped folder jump ahead of a long search.
            if scans and shelf.missing:
                batch = list(islice(scans[-1], 32))
                if not batch:
                    scans.pop()
                else:
                    shelf.scan_paths(batch)
            if not shelf.missing:
                scans.clear()
            if download and (not scans or download not in shelf.missing):
                key, download = download, None
                shelf.play(key, download=True)
            if count_requested and not scans:
                # The launcher can now retire this worker. An open shelf keeps watching.
                emit(dict(event='counted'))
                count_requested = False
        except (OSError, ValueError, KeyError, HTTPException) as error:
            download = None
            scans.clear()
            shelf.pending = None
            emit(dict(event='error', reason=failure_reason(error)))
        timeout = 0 if scans else (2 if shelf.missing else None)
        if b'\n' not in inbox and not select.select([0], [], [], timeout)[0]:
            action = {'op': 'next' if scans else 'watch'}
            continue
        while b'\n' not in inbox:
            block = os.read(0, 8192)
            if not block:
                return
            inbox += block
        line, inbox = inbox.split(b'\n', 1)
        action = json.loads(line)


if __name__ == '__main__':
    if sys.argv[1:] == ['--check']:
        # Doctor checks the installed worker and its dependencies without scanning anyone’s files.
        items = lib.catalog()
        if not any(item['qualified'] for item in items.values()):
            sys.exit('No supported games in the catalog')
        for item in items.values():
            if item['qualified']:
                if not item['original_sha1']:
                    lib.check_download(item)
                lib.local_patch(item)
                lib.locations(item)
    else:
        run()
