"""Generated cartridge files and patches only. No external downloads."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import io
import json
import lzma
from pathlib import Path
import struct
import subprocess
import sys
import unittest
import zipfile
import zlib
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'cartridges'))
import library as lib
from session import Shelf, failure_reason
from patch import apply


def var(n, vcd=False):
    if vcd:
        return bytes([n]) if n < 128 else bytes([128 | n >> 7, n & 127])
    return bytes([128+n]) if n < 128 else bytes([n & 127])+var((n >> 7)-1)


def checksummed(fmt, src, result, instructions):
    body = fmt + var(len(src)) + var(len(result)) + instructions
    body += struct.pack('<II', zlib.crc32(src), zlib.crc32(result))
    return body + struct.pack('<I', zlib.crc32(body))


def xdelta(src, result, sections, mask=0):
    def number(n):
        return var(n, True)
    parts = [number(len(s))+lzma.compress(s) if mask & (1 << i) else s
             for i, s in enumerate(sections)]
    delta = number(len(result)) + bytes([mask]) + b''.join(number(len(s)) for s in parts)
    delta += struct.pack('>I', zlib.adler32(result))+b''.join(parts)
    header = b'\xd6\xc3\xc4\x00' + (b'\x01\x02' if mask else b'\x00')
    return header+b'\x05'+number(len(src))+b'\x00'+number(len(delta))+delta


def gba():
    # ARM branch to self, generated title and header checksum. No logo or BIOS.
    data = bytearray(512)
    data[:4] = bytes.fromhex('feffffea')
    data[160:172] = b'ARCADE TEST '
    data[178] = 150
    data[189] = (-sum(data[160:189])-25) & 255
    return bytes(data)


class Patches(unittest.TestCase):
    def test_formats(self):
        src = b'abcdef'
        cases = [
            ('ips', b'PATCH\0\0\1\0\1X\0\0\3\0\0\0\2ZEOF\0\0\5', b'aXcZZ'),
            ('ups', checksummed(b'UPS1',src,b'abcXef',var(3)+bytes([100 ^ 88,0])),b'abcXef'),
            ('bps', checksummed(b'BPS1',src,b'abXefXXX',var(0)+var(4)+var(1)+b'X'+var(6)+var(8)+var(3)+var(4)+var(7)+var(4)),b'abXefXXX'),
        ]
        for fmt, data, result in cases:
            with self.subTest(fmt=fmt):
                self.assertEqual(apply(src,data,fmt), result)
                for end in range(len(data)):
                    if fmt == "ips" and end == len(data)-3:  # optional truncate field
                        continue
                    with self.assertRaises(ValueError):
                        apply(src,data[:end],fmt)
                if fmt != 'ips':
                    with self.assertRaises(ValueError):
                        apply(b'broken',data,fmt)

    def test_ups_large_runs_and_bounds(self):
        src = b'A' * 70000
        target = b'B' * 80000
        mask = b'\x03' * len(src) + target[len(src):]
        data = checksummed(b'UPS1',src,target,var(0)+mask+b'\0')
        self.assertEqual(apply(src,data,'ups'), target)
        for invalid in (mask, mask+b'!\0'):
            data = checksummed(b'UPS1',src,target,var(0)+invalid)
            with self.assertRaises(ValueError):
                apply(src,data,'ups')

    def test_xdelta(self):
        src, result = b'abcdef', b'bcde!bcde!bcde!ZZZ'
        # COPY source, ADD, overlapping COPY target, RUN.
        sections = [b'!Z', bytes([20,2,19,10,0,3]), bytes([1,6])]
        for mask in range(8):
            data = xdelta(src,result,sections,mask)
            self.assertEqual(apply(src,data,'xdelta'),result)
            with self.assertRaises(ValueError):
                apply(b'broken',data,'xdelta')
            with self.assertRaises(ValueError):
                apply(src,data[:-1],'xdelta')
        for codec in (1,16,32):
            with self.assertRaisesRegex(ValueError, 'compression'):
                apply(src,data[:5]+bytes([codec])+data[6:],'xdelta')

    def test_address_modes(self):
        src = b'abcdef'
        result = b'!abcdabcdabcdabcd!'
        patch_data = xdelta(src,result,[b'!!',bytes([163,36,52,253]),bytes([0,11,0,0])])
        self.assertEqual(apply(src,patch_data,'xdelta'),result)


class Finder(unittest.TestCase):
    def setUp(self):
        self.home = Path.home()
        self.folder = self.home/'Downloads'
        self.folder.mkdir(exist_ok=True)
        self.src = gba()
        self.key = hashlib.sha1(self.src).hexdigest()
        self.other = hashlib.sha1(bytes(512)).hexdigest()
        bases = patch.dict(lib.BASES,{self.key:('Test',512),self.other:('Wrong',512)})
        bases.start()
        self.addCleanup(bases.stop)
        alternatives = patch.dict(lib.ALTERNATES, {self.key: {self.other}})
        alternatives.start()
        self.addCleanup(alternatives.stop)
        self.addCleanup(lib.original(self.key).unlink, missing_ok=True)

    def test_folder(self):
        folder = self.home/'my folder'
        folder.mkdir()
        (folder/'wrong').write_bytes(bytes(512))
        (folder/'link').symlink_to(folder)
        seen = {}
        self.assertEqual(lib.scan([self.key],[folder],seen),{self.other})
        self.assertIsNone(lib.cached(self.key))
        (folder/'anything').write_bytes(self.src)
        self.assertEqual(lib.scan([self.key],[folder],seen),{self.key})
        self.assertEqual(lib.cached(self.key),self.src)

    def test_archives(self):
        path = self.folder/'unknown'
        for fmt in ('zip','7zip'):
            with self.subTest(fmt=fmt):
                (self.home/'blob').write_bytes(self.src)
                subprocess.run(['bsdtar','--format',fmt,'-cf',path,'-C',self.home,'blob'],check=True)
                self.assertEqual(lib.scan([self.key],[self.folder]),{self.key})
                self.assertEqual(lib.cached(self.key),self.src)
                path.unlink()

    def test_two_originals_in_one_archive(self):
        path = self.home/'collection'
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('first', self.src)
            z.writestr('second', bytes(512))
        self.addCleanup(lib.original(self.other).unlink, missing_ok=True)
        self.assertEqual(lib.scan([self.key,self.other], [path], {}), {self.key,self.other})
        self.assertEqual(lib.cached(self.key), self.src)
        self.assertEqual(lib.cached(self.other), bytes(512))

    def test_install(self):
        original = self.home/'mine'
        original.write_bytes(self.src)
        lib.scan([self.key],[original])
        update = b'PATCH\0\0\4\0\1XEOF'
        result = self.src[:4]+b'X'+self.src[5:]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr('../../escape',update)
        payload = buf.getvalue()
        digest = lambda b: hashlib.sha256(b).hexdigest()
        item = dict(id='test',format='ips',original_sha1=self.key,size=len(payload),output_size=len(result),
                    sha256=digest(payload),output_sha256=digest(result),
                    member_size=len(update),member_sha256=digest(update))
        game, save = lib.prepare(item,None,lambda *_: payload)
        self.assertEqual(game.read_bytes(),result)
        self.assertFalse((self.home/'escape').exists())
        self.assertEqual(original.read_bytes(),self.src)
        save.write_bytes(b'progress')
        lib.prepare(item,None,lambda *_: self.fail('downloaded twice'))
        item['output_sha256'] = digest(self.src)
        for bad in (b'bad',payload):
            with self.assertRaises(ValueError):
                lib.prepare(item,None,lambda *_: bad)
            self.assertEqual(game.read_bytes(),result)
        lib.remove(item)
        self.assertEqual(save.read_bytes(),b'progress')
        self.assertFalse(game.exists())

    def test_promotion_and_resume(self):
        payload = b'PATCH\0\0\4\0\1XEOF'
        result = self.src[:4]+b'X'+self.src[5:]
        item = dict(id='test-hack', qualified=True, local_only=True, format='ips', original_sha1=self.key,
                    size=len(payload), sha256=hashlib.sha256(payload).hexdigest(),
                    output_sha256=hashlib.sha256(result).hexdigest())
        lib.atomic(lib.patch_path(item['sha256']), payload)
        self.addCleanup(lib.patch_path(item['sha256']).unlink, missing_ok=True)
        events = []
        shelf = Shelf([item, self.free_game(), dict(id='disabled', qualified=False)], events.append)
        shelf.rows()
        self.assertEqual(events[-1], dict(event='rows',ready=['free']))
        shelf.play(item['id'])
        folder = self.home/'drop'
        folder.mkdir()
        (folder/'wrong').write_bytes(bytes(512))
        shelf.scan([folder])
        self.assertEqual(events[-1], dict(event='waiting',need='Test',found=['Wrong']))
        (folder/'copy').write_bytes(self.src)
        shelf.scan([folder])
        self.assertEqual(events[-3]['ready'], ['free','test-hack'])
        self.assertEqual(events[-3]['local'], ['free'])
        self.assertEqual(events[-1]['event'], 'launch')
        self.assertEqual(Path(events[-1]['game']).read_bytes(), result)
        self.assertFalse(Shelf([item],events.append).missing)

    def local_game(self):
        payload = b'PATCH\0\0\4\0\1YEOF'
        result = self.src[:4]+b'Y'+self.src[5:]
        key = hashlib.sha256(payload).hexdigest()
        item = dict(id='local', format='ips', qualified=True, local_only=True,
                    original_sha1=self.key, size=len(payload), sha256=key,
                    output_sha256=hashlib.sha256(result).hexdigest(), output_size=len(result))
        self.addCleanup(lib.patch_path(key).unlink, missing_ok=True)
        for path in lib.locations(item):
            self.addCleanup(path.unlink, missing_ok=True)
        return item, payload, result

    def test_local_patch_then_original(self):
        item, payload, result = self.local_game()
        events = []
        def offline(*_):
            self.fail('local title requested a transfer')
        shelf = Shelf([item], events.append, offline)
        shelf.rows()
        empty = dict(event='rows', ready=[])
        self.assertEqual(events[-1], empty)
        mystery = self.home/'unlabeled'
        mystery.write_bytes(bytes(len(payload)))
        shelf.scan([mystery])
        self.assertEqual(events[-1], empty)
        mystery.write_bytes(payload)
        shelf.scan([mystery])
        self.assertEqual(events[-1], empty)
        wrong = self.home/'other edition'
        wrong.write_bytes(bytes(512))
        shelf.scan([wrong])
        shelf.play('local')
        self.assertEqual(events[-1], dict(event='waiting', need='Test', found=['Wrong']))
        source = self.home/'right edition'
        source.write_bytes(self.src)
        shelf.scan([source])
        self.assertEqual(events[-3]['ready'], ['local'])
        self.assertEqual([e['event'] for e in events[-2:]], ['prepare','launch'])
        game, save = lib.locations(item)
        self.assertEqual(game.read_bytes(), result)
        self.assertEqual(source.read_bytes(), self.src)
        self.assertEqual(mystery.read_bytes(), payload)
        self.assertFalse(lib.original(self.other).exists())
        save.write_bytes(b'progress')
        lib.original(self.key).unlink()
        lib.patch_path(item['sha256']).unlink()
        reopened = Shelf([item], events.append, offline)
        reopened.rows()
        self.assertEqual(events[-1]['ready'], ['local'])
        reopened.play('local')
        self.assertEqual(events[-1]['event'], 'launch')
        game.write_bytes(bytes(len(result)))
        Shelf([item], events.append, offline).rows()
        self.assertEqual(events[-1], empty)
        lib.remove(item)
        self.assertEqual(save.read_bytes(), b'progress')

    def test_local_archive_and_corrupt_cache(self):
        item, payload, result = self.local_game()
        item.update(member_size=item['size'], member_sha256=item['sha256'],
                    size=300, sha256='0'*64)
        bundle = self.home/'bundle'
        with zipfile.ZipFile(bundle, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('game', self.src)
            z.writestr('../unexpected', payload)
            z.writestr('ignored.exe', b'irrelevant')
        events = []
        shelf = Shelf([item], events.append)
        shelf.scan([bundle])
        self.assertEqual(events[-1]['ready'], ['local'])
        self.assertFalse((self.home/'unexpected').exists())
        cached = lib.patch_path(item['member_sha256'])
        self.assertEqual(cached.read_bytes(), payload)
        cached.write_bytes(bytes(len(payload)))
        with self.assertRaises(ValueError):
            shelf.play('local')
        self.assertFalse(lib.locations(item)[0].exists())
        retry = Shelf([item], events.append)
        retry.rows()
        self.assertFalse(events[-1]['ready'])
        retry.scan([bundle])
        retry.play('local')
        self.assertEqual(lib.locations(item)[0].read_bytes(), result)

    def test_edition_messages(self):
        fire = '41cb23d8dccc8ebd7c649cd8fbb58eeace6e2fdc'
        sacred = 'c25b145e37456171ada4b0d440bf88a19f4d509f'
        emerald = 'f3ae088181bf583e55daf962a92bb46f4f1d07b7'
        events = []
        shelf = Shelf([dict(id=k, original_sha1=k, qualified=True) for k in (fire, sacred, emerald)], events.append)
        shelf.known.update({'dd5945db9b930750cb39d00c84da8571feebf417',
                            '48671a710cab196cdddd1560e76ef1edfb689943'})
        shelf.play(fire)
        self.assertEqual(events[-1]['found'], ['FireRed (English, revision 1)'])
        shelf.play(sacred)
        self.assertEqual(events[-1]['found'], ['The Sacred Stones (Virtual Console)'])
        shelf.play(emerald)
        self.assertEqual(events[-1]['found'], [])

    def test_error_messages_use_known_causes_only(self):
        from errno import ENOSPC
        from urllib.error import HTTPError, URLError
        with HTTPError("private", 404, "missing", {}, io.BytesIO()) as missing:
            self.assertEqual(failure_reason(missing), "author")
        for exc, code in ((URLError(TimeoutError()), "timeout"),
                          (ConnectionResetError(), "interrupted"),
                          (URLError("private address"), "connection"),
                          (ValueError("bad hash"), "verify"),
                          (OSError(ENOSPC, "private path"), "space"),
                          (PermissionError("private path"), "files")):
            self.assertEqual(failure_reason(exc), code)

    def test_worker_closes(self):
        code = ("import sys; sys.path.insert(0,sys.argv[1]); import session; "
                "session.lib.roots=lambda: []; session.run()")
        run = subprocess.run([sys.executable, '-IB', '-c', code, Path(lib.__file__).parent],
                             input=b'', capture_output=True, timeout=5, check=True)
        rows = json.loads(run.stdout)
        self.assertEqual(rows['ready'], ['skyland','dustline','kakuro','blind-jump','gematrix','waternet'])
        self.assertFalse(any(i['local'] for i in rows['details'].values()))
        self.assertEqual(rows['details']['waternet']['size'], '4.63 MB')
        self.assertEqual(rows['details']['kakuro']['size'], '32 KB')
        self.assertEqual(rows['summary'], 'All 6 optional downloads total 51.28 MB')

    def test_native_client(self):
        root = Path(__file__).resolve().parents[1]
        client = self.home/'client'
        flags = subprocess.check_output(['pkg-config','--cflags','--libs','sdl3','json-c'],text=True)
        subprocess.run(['cc','-Wall','-Wextra','-Werror','-Isrc','src/cartridge.c',
                        'test/cartridge_client.c','-o',client,*flags.split()], cwd=root,check=True)
        folder = self.home/'a "folder"'
        folder.mkdir()
        (folder/'mystery').write_bytes(bytes(512))
        subprocess.run([client,root/'test/cartridge_fixture.py',folder], timeout=8,check=True)
        self.assertEqual((lib.ROOT/'games/generated.gba').read_bytes(), bytes(4)+b'X'+bytes(507))

    def test_arrival_while_waiting(self):
        fixture = Path(__file__).with_name('cartridge_fixture.py')
        self.addCleanup((self.folder/'inserted').unlink, missing_ok=True)
        target = lib.ROOT/'originals'/hashlib.sha1(bytes(512)).hexdigest()
        self.addCleanup(target.unlink, missing_ok=True)
        with subprocess.Popen([sys.executable,'-IB',fixture],stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,bufsize=0) as child:
            try:
                import select
                def receive():
                    self.assertTrue(select.select([child.stdout], [], [], 6)[0])
                    return json.loads(child.stdout.readline())
                self.assertEqual(receive(), dict(event='rows', ready=[], details={}))
                child.stdin.write(b'{"op":"play","id":"generated"}\n')
                self.assertEqual(receive()['event'], 'waiting')
                (self.folder/'inserted').write_bytes(bytes(512))
                self.assertEqual(receive()['ready'], ['generated'])
                self.assertEqual(receive()['event'], 'launch')
                child.stdin.close()
                self.assertEqual(child.wait(timeout=2), 0)
            finally:
                if child.poll() is None:
                    child.kill()

    def free_game(self):
        digest = hashlib.sha256(self.src).hexdigest()
        item = dict(id='free', qualified=True, original_sha1=None, size=len(self.src),
                    output_size=len(self.src), sha256=digest, output_sha256=digest,
                    platform='gba', format='gba', download='https://github.com/example/game')
        for path in lib.locations(item):
            self.addCleanup(path.unlink, missing_ok=True)
        return item

    def test_download_consent_and_reuse(self):
        item = self.free_game()
        events, requests = [], []
        def transfer(game, progress):
            requests.append(game['id'])
            progress(len(self.src), len(self.src))
            return self.src
        shelf = Shelf([item], events.append, transfer)
        shelf.rows()
        shelf.scan([])
        with self.assertRaises(ValueError):
            shelf.play('free')
        self.assertEqual(requests, [])
        shelf.play('free', download=True)
        self.assertEqual([e['event'] for e in events[-2:]], ['download','launch'])
        game, save = lib.locations(item)
        self.assertEqual(game.read_bytes(), self.src)
        save.write_bytes(b'progress')
        again = Shelf([item], events.append, transfer)
        again.rows()
        self.assertEqual(events[-1]['local'], ['free'])
        again.play('free')
        game.write_bytes(bytes(len(self.src)))
        with self.assertRaises(ValueError):
            again.play('free')
        game.unlink()
        with self.assertRaises(ValueError):
            again.play('free')
        self.assertEqual(requests, ['free'])
        self.assertEqual(save.read_bytes(), b'progress')

    def test_free_archive_and_raw_game(self):
        item = self.free_game()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            z.writestr('decoy.gba', bytes(len(self.src)))
            z.writestr('../../escape', self.src)
        payload = buf.getvalue()
        item.update(format='zip', member_size=len(self.src), member_sha256=item['output_sha256'],
                    size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        game, _ = lib.locations(item)
        path = self.home/'renamed'
        events = []
        def offline(*_):
            self.fail('unexpected download')
        for data in (payload, self.src):
            path.write_bytes(data)
            shelf = Shelf([item], events.append, offline)
            shelf.scan([path])
            self.assertEqual(events[-1]['local'], ['free'])
            self.assertFalse(game.exists())
            path.write_bytes(bytes(len(data)))
            with self.assertRaises(ValueError):
                shelf.play('free')
            self.assertFalse(game.exists())
            path.write_bytes(data)
            shelf.play('free', download=True)
            self.assertEqual(game.read_bytes(), self.src)
            self.assertFalse((self.home/'escape').exists())
            game.unlink()
        for change in (dict(member_size=1), dict(member_sha256='0'*64), dict(output_sha256='0'*64)):
            with self.assertRaises(ValueError):
                lib.prepare(dict(item, **change), None, lambda *_: payload)
            self.assertFalse(game.exists())

    def test_pinned_downloads(self):
        item = self.free_game()
        with patch('urllib.request.build_opener') as make:
            for change in (dict(qualified=False), dict(sha256=None), dict(output_size=1),
                           dict(download='http://github.com/game'), dict(original_sha1=self.key)):
                with self.assertRaises(ValueError):
                    lib.fetch(dict(item, **change), None)
            make.assert_not_called()
            for data in (self.src[:-1], self.src+b'!', bytes(len(self.src))):
                make.return_value.open.return_value = io.BytesIO(data)
                with self.assertRaises(ValueError):
                    lib.prepare(item, lambda *_: None, lib.fetch)
                self.assertFalse(lib.locations(item)[0].exists())

    def test_catalog(self):
        games = lib.catalog()
        local = {'gaia','emerald-legacy','morrow'}
        free = {'skyland','dustline','kakuro','blind-jump','gematrix','waternet'}
        self.assertEqual({i['id'] for i in games.values() if i['qualified']}, local | free)
        for item in games.values():
            if item['id'] in free:
                lib.check_download(item)
                self.assertTrue(item['page'].startswith('https://github.com/'))
                continue
            if item['qualified']:
                self.assertTrue(item.get('local_only'))
                key, size = lib.local_patch(item)
                self.assertRegex(key, '^[a-f0-9]{64}$')
                self.assertGreater(size, 0)
                self.assertRegex(item['output_sha256'], '^[a-f0-9]{64}$')
                self.assertTrue(0 < item['output_size'] <= lib.LIMIT)
                self.assertTrue(item['page'].startswith('https://'))
            with self.assertRaises(ValueError):
                lib.fetch(item,None)


if __name__ == '__main__':
    unittest.main()
