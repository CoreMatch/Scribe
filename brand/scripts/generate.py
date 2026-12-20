"""Build local brand assets from the approved symbol and outlined lettering."""
import hashlib
import io
import json
import subprocess
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as ET

import cairosvg
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / 'source/brand.json').read_text())
ID = CONFIG['id']
NAME = CONFIG['name']
PRIMARY = CONFIG['colors']['primary']
INK = CONFIG['colors']['ink']
SIZES = {
    'symbol': (16, 24, 32, 48, 64, 128, 256, 512, 1024),
    'horizontal': (96, 160, 320, 640, 1280),
    'stacked': (64, 96, 192, 384, 768),
}
PALETTE = {
    'primary-color': (PRIMARY, INK),
    'mono-black': ('#000000', '#000000'),
    'reverse-white': ('#FFFFFF', '#FFFFFF'),
}
MANIFEST = ROOT / f'{ID}-manifest.json'


def source(name):
    svg = (ROOT / f'source/{name}.svg').read_text()
    box = ET.fromstring(svg).get('viewBox').split()
    body = svg.split('>', 1)[1].rsplit('</svg>', 1)[0].strip()
    return re.sub(r'<title>.*?</title>', '', body).strip(), list(map(float, box))


SYMBOL, _ = source('symbol')
WORD, (LEFT, TOP, WIDTH, HEIGHT) = source('wordmark')


def svg(w, h, content):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
            f'viewBox="0 0 {w} {h}" role="img"><title>{NAME}</title>\n'
            f'{content}\n</svg>\n').encode()


def lockup(kind, color, ink):
    # Keep the approved 100-unit symbol intact, including negative space.
    symbol = SYMBOL.replace(PRIMARY, color)
    if kind == 'symbol':
        return svg(1000, 1000, f'<g transform="scale(10)">{symbol}</g>')
    scale = 400 / HEIGHT
    span = round(WIDTH * scale)
    if kind == 'horizontal':
        w, h, sx, x, y = 1160 + span, 1000, 0, 1140, 300
    else:
        w, h = max(1000, span + 40), 1520
        sx, x, y = (w - 1000) / 2, (w - span) / 2, 1100
    return svg(w, h, f'<g transform="translate({sx} 0) scale(10)">{symbol}</g>\n'
               f'<g transform="translate({x} {y}) scale({scale}) translate({-LEFT} {-TOP})">'
               f'{WORD.replace(INK, ink)}</g>')


def raster(data, width):
    _, _, w, h = map(int, ET.fromstring(data).get('viewBox').split())
    return cairosvg.svg2png(bytestring=data, output_width=width, output_height=round(width * h / w))


def print_pair(data):
    # Use process black for neutral artwork and separate the solid RGB fills.
    def separate(match):
        rgb = [float(v) for v in match[1].split()]
        peak = max(rgb)
        cmy = [1 - v / peak for v in rgb] if peak else [0, 0, 0]
        return ' '.join(f'{v:.6f}' for v in (*cmy, 1 - peak)) + ' setcmykcolor'

    eps = cairosvg.svg2eps(bytestring=data).decode('ascii')
    eps = re.sub(r'%%CreationDate:.*', '%%CreationDate: 2026-12-20', eps)
    eps = re.sub(r'(?m)^([0-9.]+ [0-9.]+ [0-9.]+) rg$', separate, eps)
    eps = re.sub(r'(?m)^([01]) g$', lambda m: f'0 0 0 {1-int(m[1])} setcmykcolor', eps)
    eps = '\n'.join(line.rstrip() for line in eps.splitlines()) + '\n'
    pdf = subprocess.run([
        'gs', '-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-dEPSCrop',
        '-sDEVICE=pdfwrite', '-dOmitInfoDate', '-dOmitID', '-dOmitXMP',
        '-sOutputFile=-', '-'
    ], input=eps.encode(), stdout=subprocess.PIPE, check=True).stdout
    return [('eps', eps.encode()), ('pdf', pdf)]


def build():
    files = []

    def save(path, data, kind, variant='primary-color', size=None):
        target = ROOT / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(data)
        files.append(dict(path=path, type=target.suffix[1:], lockup=kind, variant=variant,
                          size=size, sha256=hashlib.sha256(data).hexdigest()))

    for variant, colors in PALETTE.items():
        for kind, widths in SIZES.items():
            stem = f'{ID}-{kind}-{variant}'
            data = lockup(kind, *colors)
            if variant == 'primary-color':
                save(f'master/{ID}-{kind}-master.svg', data, kind)
            save(f'svg/{stem}.svg', data, kind, variant)
            for width in widths:
                save(f'png/{stem}-{width}.png', raster(data, width), kind, variant, width)
            if ID == 'grail' and kind == 'symbol':
                for width in (16, 24, 32):
                    small = data.replace(b'="1000"', f'="{width}"'.encode())
                    save(f'svg/{stem}-{width}.svg', small, kind, variant, width)
            for ext, output in print_pair(data):
                save(f'print/{stem}.{ext}', output, kind, variant)

    for size, role, inset in [(180, 'appicon', 12), (192, 'maskable', 19), (512, 'maskable', 19)]:
        plate = f'<rect width="100" height="100" fill="{PRIMARY}"/>'
        mark = SYMBOL.replace(PRIMARY, '#FFFFFF')
        icon = svg(100, 100, plate + f'<g transform="translate({inset} {inset}) '
                   f'scale({1 - inset / 50})">{mark}</g>')
        save(f'favicon/{ID}-{role}-{size}.png', raster(icon, size), 'icon', size=size)
    ico = io.BytesIO()
    frames = [Image.open(io.BytesIO(raster(lockup('symbol', PRIMARY, INK), w)))
              for w in (256, 64, 48, 32, 24, 16)]
    frames[0].save(ico, 'ICO', sizes=[f.size for f in frames], append_images=frames[1:])
    save('favicon/favicon.ico', ico.getvalue(), 'icon')
    if ID == 'matchcore-org':
        guide = svg(1400, 1400, '<rect x="200" y="200" width="1000" height="1000" '
                    'fill="none" stroke="#999" stroke-dasharray="10 10"/>'
                    f'<g transform="translate(200 200) scale(10)">{SYMBOL}</g>')
        save(f'guides/{ID}-clearspace.svg', guide, 'symbol')
    MANIFEST.write_text(json.dumps(dict(CONFIG, files=files), indent=2, ensure_ascii=False) + '\n')


def verify():
    manifest = json.loads(MANIFEST.read_text())
    files = manifest.pop('files')
    assert manifest == CONFIG
    paths = {f['path'] for f in files}
    assert len(paths) == len(files)
    for variant, colors in PALETTE.items():
        for kind, widths in SIZES.items():
            stem = f'{ID}-{kind}-{variant}'
            data = lockup(kind, *colors)
            assert (ROOT / f'svg/{stem}.svg').read_bytes() == data
            if variant == 'primary-color':
                assert (ROOT / f'master/{ID}-{kind}-master.svg').read_bytes() == data
            for size in widths:
                assert f'png/{stem}-{size}.png' in paths
            for ext in ('pdf', 'eps'):
                assert f'print/{stem}.{ext}' in paths
    assert paths == {str(p.relative_to(ROOT))
                     for folder in ('master', 'svg', 'png', 'print', 'favicon', 'guides')
                     for p in (ROOT / folder).glob('*') if p.is_file()}
    for item in files:
        path = ROOT / item['path']
        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == item['sha256'], path
        if path.suffix == '.svg':
            tree = ET.fromstring(data)
            for node in tree.iter():
                assert node.tag.split('}')[-1] in {'svg', 'g', 'path', 'rect', 'title'}, path
                assert all('href' not in key and 'url(' not in val
                           for key, val in node.attrib.items()), path
            if item['variant'] != 'primary-color':
                assert PRIMARY.encode() not in data and INK.encode() not in data, path
        elif path.suffix == '.png':
            with Image.open(path) as image:
                assert image.width == item['size'] and image.getbbox(), path
                if item['lockup'] == 'symbol':
                    assert image.height == image.width
                    alpha = image.convert('RGBA').getchannel('A')
                    assert alpha.getextrema() == (0, 255), path
                if item['lockup'] == 'icon':
                    assert image.convert('RGBA').getchannel('A').getextrema() == (255, 255)
        elif path.suffix == '.ico':
            assert {(16, 16), (32, 32), (48, 48)} <= Image.open(path).ico.sizes()
        elif path.suffix == '.pdf':
            assert data.startswith(b'%PDF') and b'/Subtype /Image' not in data
        elif path.suffix == '.eps':
            assert data.startswith(b'%!PS') and b'setcmykcolor' in data
    print(f'{NAME}: {len(files)} files verified')


if __name__ == '__main__':
    if '--check' not in sys.argv:
        build()
    verify()
