"""Local QR Model 2, byte mode, level L. No URL leaves the application."""
from base64 import b64encode

from django import template

register = template.Library()

# Version, data codewords per block, parity length, alignment centres.
_LAYOUTS = (
    (3, [55], 15, [6, 22]),
    (5, [108], 26, [6, 30]),
    (10, [68]*2 + [69]*2, 18, [6, 28, 50]),
    (20, [107]*3 + [108]*5, 28, [6, 34, 62, 90]),
    (40, [118]*19 + [119]*6, 30, [6, 30, 58, 86, 114, 142, 170]),
)


def _multiply(a, b):
    product = 0
    while b:
        if b & 1:
            product ^= a
        a = (a << 1) ^ (0x11D if a & 128 else 0)
        b >>= 1
    return product


def _parity(block, count):
    # Reed-Solomon generator and remainder over GF(256).
    generator, root = [1], 1
    for _ in range(count):
        generator.append(0)
        for i in range(len(generator)-1, 0, -1):
            generator[i] ^= _multiply(generator[i-1], root)
        root = _multiply(root, 2)
    remainder = [0]*count
    for byte in block:
        factor = byte ^ remainder.pop(0)
        remainder.append(0)
        for i, coefficient in enumerate(generator[1:]):
            remainder[i] ^= _multiply(factor, coefficient)
    return remainder


def _payload(raw, version, lengths, ecc):
    width = 8 if version < 10 else 16
    bits = f'0100{len(raw):0{width}b}' + ''.join(f'{b:08b}' for b in raw) + '0000'
    data = [int(bits[i:i+8], 2) for i in range(0, len(bits), 8)]
    data.extend(([236, 17]*sum(lengths))[:sum(lengths)-len(data)])
    blocks = []
    for length in lengths:
        blocks.append(data[:length])
        data = data[length:]
    parity = [_parity(block, ecc) for block in blocks]
    return ''.join(f'{block[i]:08b}' for group in (blocks, parity)
                   for i in range(max(map(len, group))) for block in group if i < len(block))


def _matrix(version, centres, bits):
    size = 17 + 4*version
    rows = [[None]*size for _ in range(size)]
    for i in range(size):
        rows[6][i] = rows[i][6] = i % 2 == 0
    for x, y in ((3, 3), (size-4, 3), (3, size-4)):
        for a in range(max(0, x-4), min(size, x+5)):
            for b in range(max(0, y-4), min(size, y+5)):
                rows[b][a] = max(abs(x-a), abs(y-b)) not in (2, 4)
    for x in centres:
        for y in centres:
            if (x, y) in ((6, 6), (6, centres[-1]), (centres[-1], 6)):
                continue
            for a in range(-2, 3):
                for b in range(-2, 3):
                    rows[y+b][x+a] = max(abs(a), abs(b)) != 1

    # Both copies of format information for level L, mask 0.
    for i in range(15):
        dark = bool(0x77C4 & (1 << i))
        if i < 8:
            rows[i if i < 6 else i+1][8] = rows[8][size-1-i] = dark
        else:
            rows[8][7 if i == 8 else 14-i] = rows[size-15+i][8] = dark
    rows[size-8][8] = True
    if version >= 7:
        remainder = version << 12
        while remainder.bit_length() >= 13:
            remainder ^= 0x1F25 << (remainder.bit_length()-13)
        for i in range(18):
            x, y = size-11+i%3, i//3
            rows[y][x] = rows[x][y] = bool(((version << 12) | remainder) & (1 << i))

    stream = iter(bits)
    upwards = True
    for right in range(size-1, 0, -2):
        if right <= 6:
            right -= 1
        for y in (reversed(range(size)) if upwards else range(size)):
            for x in (right, right-1):
                if rows[y][x] is None:
                    rows[y][x] = (next(stream, '0') == '1') ^ ((x+y) % 2 == 0)
        upwards = not upwards
    return rows


@register.filter
def qr_image(url):
    raw = url.encode('utf-8')
    for version, lengths, ecc, centres in _LAYOUTS:
        if len(raw) + (2 if version < 10 else 3) <= sum(lengths):
            rows = _matrix(version, centres, _payload(raw, version, lengths, ecc))
            side = len(rows) + 8
            path = ''.join(f'M{x+4} {y+4}h1v1h-1z' for y, row in enumerate(rows)
                           for x, dark in enumerate(row) if dark)
            svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}" '
                   f'shape-rendering="crispEdges"><rect width="100%" height="100%" fill="white"/>'
                   f'<path d="{path}"/></svg>')
            return 'data:image/svg+xml;base64,' + b64encode(svg.encode()).decode()
    return ''
