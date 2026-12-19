"""Generate our small test game, or serve it over the ordinary shelf protocol offline."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from hashlib import sha1, sha256
from pathlib import Path
import random
import struct
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
GAME = Path.home() / "beacon.gba"


def local_inputs(data):
    # The original stops on the first instruction until the patch restores the entry point.
    source = bytes.fromhex('feffffea') + data[4:]
    assert source != data
    patch = b'PATCH' + bytes(4) + b'\4' + data[:4] + b'EOF'
    return source, patch


def draw():
    from PIL import Image, ImageDraw, ImageFont
    rng = random.Random(382)
    font = str(HERE.parent / 'fonts/chakra-petch/ChakraPetch-Medium.ttf')

    def export(image, name):
        data = bytearray()
        for r, g, b in image.get_flattened_data():
            data.extend(struct.pack('<H', (r >> 3) | ((g >> 3) << 5) | ((b >> 3) << 10)))
        Path(name + '.bin').write_bytes(data)

    img = Image.new('RGB', (240, 160))
    d = ImageDraw.Draw(img)
    for y in range(160):
        d.line((0, y, 239, y), (19 + y, 16 + y // 4, 54 + y // 2))
    for _ in range(125):
        d.point((rng.randrange(240), rng.randrange(95)), rng.choice(['#95a0ee', '#685797', '#fff3d1']))
    d.ellipse((143, 19, 187, 63), fill='#f59186')
    for y in range(29, 64, 3):
        d.line((144, y, 187, y), (19+y, 16+y//4, 54+y//2))
    for i in range(2):
        for x in range(-20, 260, 6):
            y = rng.randrange(88 + i*15, 114 + i*14)
            d.rectangle((x, y, x + 8, 144), ['#412962', '#221c42'][i])
            d.line((x+3, y, x+3, y-rng.randrange(1, 11)), '#462964')
            for j in range(y + 3, 135, 5):
                if rng.randrange(3) == 0:
                    d.line((x+1, j, x+2, j), '#f09272')
    d.rectangle((0, 129, 239, 159), '#11152e')
    d.line((0, 129, 239, 129), '#a46489')
    for x in range(18, 215, 10):
        d.line((x, 96, x+4, 96), '#80daeb')
    d.polygon([(201, 83), (211, 70), (221, 83), (211, 96)], '#f52668', '#fcdd9a')
    d.polygon([(206, 83), (211, 77), (216, 83), (211, 89)], '#fffac7')
    d.text((12, 10), 'BEACON RUN', '#abffe2', font=ImageFont.truetype(font, 16))
    d.text((13, 32), 'SECTOR   01', '#ebcfee', font=ImageFont.truetype(font, 9))
    d.text((120, 143), 'Move right   /   Press A at the beacon', '#e2faff',
           font=ImageFont.truetype(font, 11), anchor='mm')
    export(img, 'sky')
    d.rectangle((30, 51, 210, 114), '#101631', '#7ffad3')
    d.text((120, 72), 'BEACON LIT', '#83ffcb', font=ImageFont.truetype(font, 19), anchor='mm')
    d.text((120, 94), 'Flight complete', '#fff4db', font=ImageFont.truetype(font, 12), anchor='mm')
    d.rectangle((0, 130, 239, 159), '#11152e')
    d.text((120, 143), 'Progress saved', '#e2faff', font=ImageFont.truetype(font, 11), anchor='mm')
    export(img, 'won')
    img = Image.new('RGB', (24, 12))
    d = ImageDraw.Draw(img)
    d.polygon([(0, 6), (8, 4), (8, 8)], '#ffa85f')
    d.polygon([(6, 0), (15, 4), (23, 6), (6, 11), (9, 6)], '#46efc5', '#bffff1')
    d.line((12, 6, 17, 6), '#0b2160')
    export(img, 'ship')


if __name__ == '__main__' and len(sys.argv) == 2 and sys.argv[1] == 'build':
    draw()
    for path, flags in ((GAME, []), (GAME.with_name('clock.gba'), ['-DCLOCK_CART'])):
        subprocess.run(['clang', '-target', 'armv4t-none-eabi', *flags,
                        '-c', HERE / 'beacon.S', '-o', 'beacon.o'], check=True)
        subprocess.run(['ld.lld', '--oformat=binary', '-Ttext=0x08000000',
                        'beacon.o', '-o', path], check=True)
    downloads = Path.home() / 'Downloads'
    downloads.mkdir(exist_ok=True)
    source, patch = local_inputs(GAME.read_bytes())
    with zipfile.ZipFile(downloads / 'unlabeled.zip', 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('original', source)
        z.writestr('change', patch)
elif __name__ == '__main__' and len(sys.argv) == 3 and sys.argv[1] == 'compare':
    from PIL import Image, ImageChops
    for name in ('add_sp_e_timing', 'call_timing', 'jp_timing', 'ret_timing'):
        expected = Image.open(Path(sys.argv[2]) / name / 'baseline_0000.png').convert('RGB')
        data = (Path.home() / (name + '.rgb')).read_bytes()
        got = Image.frombytes('RGB', (160, 144), data)
        delta = ImageChops.difference(expected, got)
        assert max(hi for _, hi in delta.getextrema()) <= 7, (name, delta.getextrema(), delta.getbbox())
        print(f'PASS Mooneye {name} framebuffer')
elif __name__ == '__main__':
    sys.path.insert(0, str(HERE.parent/'cartridges'))
    import session
    data = GAME.read_bytes()
    source, patch = local_inputs(data)
    key = sha1(source).hexdigest()
    item = dict(id='beacon', title='Beacon Run', author='BrOS Arcade', version='1',
                line='Race across the skyline.', qualified=True, original_sha1=key,
                local_only=True, format='ips', size=len(patch), sha256=sha256(patch).hexdigest(),
                output_size=len(data), output_sha256=sha256(data).hexdigest())
    session.lib.BASES = {key: ('Beacon', len(source))}
    session.lib.catalog = lambda: {item['id']: item}
    session.lib.roots = lambda: [Path.home() / 'Downloads']
    session.run()
