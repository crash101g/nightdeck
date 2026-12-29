# Nightdeck: a small QR code maker. Copyright (C) 2026 crash101g. GPL-3.0-or-later.
"""Text up to 134 bytes to a grid of dark and light squares (byte mode, error correction L, versions 1 to 6)."""
SIZES = [(19, 7, 1), (34, 10, 1), (55, 15, 1), (80, 20, 1), (108, 26, 1), (68, 18, 2)]  # data and check bytes in a block, blocks
MASKS = [lambda y, x: (y + x) % 2, lambda y, x: y % 2, lambda y, x: x % 3, lambda y, x: (y + x) % 3, lambda y, x: (y // 2 + x // 3) % 2,
         lambda y, x: y * x % 2 + y * x % 3, lambda y, x: (y * x % 2 + y * x % 3) % 2, lambda y, x: ((y + x) % 2 + y * x % 3) % 2]
POWER, LOG = [1] * 512, [0] * 256
for i in range(1, 512):
    POWER[i] = POWER[i - 1] << 1 ^ (0x11D if POWER[i - 1] > 127 else 0)
for i in range(255):
    LOG[POWER[i]] = i


def checks(data, count):
    by = [1]
    for n in range(count):
        by = [(by[i] if i < len(by) else 0) ^ (POWER[LOG[by[i - 1]] + n] if i else 0) for i in range(len(by) + 1)]
    rest = list(data) + [0] * count
    for i in range(len(data)):
        if lead := rest[i]:
            for j, value in enumerate(by):
                rest[i + j] ^= POWER[LOG[value] + LOG[lead]]
    return rest[-count:]


def grid(text):
    data = text.encode()
    version = next(v for v, (size, _, blocks) in enumerate(SIZES, 1) if len(data) + 2 <= size * blocks)
    size, extra, blocks = SIZES[version - 1]
    bits = f"0100{len(data):08b}" + "".join(f"{b:08b}" for b in data) + "0000"
    whole = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    whole += [(236, 17)[i % 2] for i in range(size * blocks - len(whole))]
    parts = [whole[i * size:(i + 1) * size] for i in range(blocks)]
    ends = [checks(part, extra) for part in parts]
    stream = "".join(f"{part[i]:08b}" for group, n in ((parts, size), (ends, extra)) for i in range(n) for part in group)
    side = 17 + 4 * version
    fixed = {}

    def box(y, x, r):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if 0 <= y + dy < side and 0 <= x + dx < side:
                    fixed[y + dy, x + dx] = int(max(abs(dy), abs(dx)) not in (2, 4) if r == 4 else max(abs(dy), abs(dx)) != 1)

    for i in range(side):
        fixed[6, i] = fixed[i, 6] = 1 - i % 2
    for y, x in ((3, 3), (3, side - 4), (side - 4, 3)):
        box(y, x, 4)
    if version > 1:
        box(side - 7, side - 7, 2)
    around = [(8, i) for i in (0, 1, 2, 3, 4, 5, 7, 8)] + [(i, 8) for i in (7, 5, 4, 3, 2, 1, 0)]
    other = [(side - 1 - i, 8) for i in range(7)] + [(8, side - 8 + i) for i in range(8)]
    for place in around + other + [(side - 8, 8)]:
        fixed[place] = 1
    spots, x, up = [], side - 1, True
    while x > 0:
        x -= x == 6
        spots += [(y, x - k) for y in (range(side - 1, -1, -1) if up else range(side)) for k in (0, 1) if (y, x - k) not in fixed]
        x, up = x - 2, not up
    best = None
    for number, mask in enumerate(MASKS):
        cells = dict(fixed)
        for i, (y, x) in enumerate(spots):
            cells[y, x] = (int(stream[i]) if i < len(stream) else 0) ^ (mask(y, x) == 0)
        rest = kind = 8 | number  # level L
        rest <<= 10
        for i in range(4, -1, -1):
            if rest >> i + 10 & 1:
                rest ^= 0x537 << i
        code = (kind << 10 | rest) ^ 0x5412
        for i, (a, b) in enumerate(zip(around, other)):
            cells[a] = cells[b] = code >> 14 - i & 1
        cells[side - 8, 8] = 1
        rows = [[cells[y, x] for x in range(side)] for y in range(side)]
        cost = abs(sum(map(sum, rows)) * 20 // side ** 2 - 10) * 10
        for line in rows + [list(c) for c in zip(*rows)]:
            text_ = "".join(map(str, line))
            cost += sum(len(run) - 2 for run in text_.replace("01", "0 1").replace("10", "1 0").split() if len(run) > 4) + 40 * (text_.count("10111010000") + text_.count("00001011101"))
        cost += 3 * sum(rows[y][x] == rows[y + 1][x] == rows[y][x + 1] == rows[y + 1][x + 1] for y in range(side - 1) for x in range(side - 1))
        if best is None or cost < best[0]:
            best = cost, rows
    return best[1]
