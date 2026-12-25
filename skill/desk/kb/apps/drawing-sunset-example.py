"""Sunset-over-the-sea, as hand-wobbled freehand strokes. Canvas 1000x600."""
import math, random, sys
OX, OY = 107, 80
out = sys.argv[1]

class Noise:
    def __init__(self, seed):
        r = random.Random(seed)
        self.c = [(r.uniform(.7, 1.3) * f, r.uniform(0, 6.28), a) for f, a in ((1, 1), (2.3, .5), (4.9, .25))]
    def __call__(self, t):
        return sum(a * math.sin(f * t + p) for f, p, a in self.c) / 1.75

strokes = {}
def add(colour, pts):
    strokes.setdefault(colour, []).append([(OX + min(max(x, 6), 994), OY + min(max(y, 6), 594)) for x, y in pts])

def frange(a, b, n):
    return [a + (b - a) * i / n for i in range(n + 1)]

# mountains: back ridge (dark purple) and front ridge (purple)
n1, n2 = Noise(1), Noise(2)
add(69, [(x, 392 - 150 * abs(math.sin(x / 120 + 2.2)) ** 1.4 * (.55 + .45 * math.sin(x / 260 + 1)) + 5 * n1(x / 9))
         for x in frange(240, 900, 220)])
add(70, [(x, 396 - 185 * abs(math.sin(x / 105 + .5)) ** 1.25 * (.6 + .4 * math.sin(x / 230)) + 6 * n2(x / 8))
         for x in frange(10, 640, 210)])

# sun: one spiral from the middle out, then rays
cx, cy, n3 = 760, 170, Noise(3)
add(80, [(cx + (3 + 58 * t) * math.cos(t * 11 * math.pi) + 1.5 * n3(t * 40),
          cy + (3 + 58 * t) * math.sin(t * 11 * math.pi) + 1.5 * n3(t * 40 + 9)) for t in frange(0, 1, 420)])
rnd = random.Random(4)
for k in range(14):
    a = k / 14 * 2 * math.pi + .1
    r0, r1 = 74, 104 + rnd.uniform(0, 26)
    add(84, [(cx + r * math.cos(a) - 4 * math.sin(a) * math.sin((r - r0) / 7),
              cy + r * math.sin(a) + 4 * math.cos(a) * math.sin((r - r0) / 7)) for r in frange(r0, r1, 14)])

# sea: horizon, then rows of waves drawn alternately left-to-right and back
n5 = Noise(5)
add(94, [(x, 402 + 2.5 * n5(x / 30)) for x in frange(10, 990, 200)])
rows = [(432, 6, 62), (462, 8, 74), (494, 10, 88), (528, 12, 100), (562, 14, 116)]
for i, (y0, amp, wl) in enumerate(rows):
    nz = Noise(10 + i)
    xs = frange(12, 988, 300)
    pts = [(x, y0 + amp * math.sin(2 * math.pi * x / wl + i * 1.7) ** 3 + amp * .5 * math.sin(2 * math.pi * x / wl + i * 1.7) + 2 * nz(x / 20)) for x in xs]
    add(94 if i % 2 == 0 else 96, pts if i % 2 == 0 else pts[::-1])

# sun's reflection: zigzag squiggles widening toward the viewer
for j, y0 in enumerate((414, 446, 478, 511, 545, 578)):
    w = 26 + 17 * j
    add(79, [(cx + w * math.sin(t * math.pi * (2.5 + j * .5)) * (1 - .15 * t), y0 + 9 * t - 4.5) for t in frange(0, 1, 40 + 12 * j)])

# clouds: loopy scribbles
for (x0, y0, w, loops, seed) in ((90, 95, 190, 6, 20), (400, 60, 230, 7, 21), (560, 120, 120, 4, 22)):
    nz = Noise(seed)
    add(57, [(x0 + w * t + 20 * math.cos(2 * math.pi * loops * t + math.pi),
              y0 - 15 * math.sin(2 * math.pi * loops * t) * (.6 + .4 * math.sin(math.pi * t)) + 3 * nz(t * 20)) for t in frange(0, 1, 60 * loops)])

# sailboat: hull, mast (black), sail and pennant (red)
bx, by = 300, 462
add(53, [(bx - 62 + 124 * t, by + 24 * math.sin(math.pi * t) ** .8) for t in frange(0, 1, 40)] +
        [(bx + 62 - 124 * t, by + 1.5 * math.sin(t * 20)) for t in frange(0, 1, 34)])
add(53, [(bx + 1.2 * math.sin(t * 9), by - 118 * t) for t in frange(0, 1, 32)])
add(75, [(bx + 7 + 64 * t - 10 * math.sin(math.pi * t), by - 112 + 100 * t) for t in frange(0, 1, 34)] +
        [(bx + 71 - 64 * t, by - 12 + 1.5 * math.sin(t * 15)) for t in frange(0, 1, 20)] +
        [(bx + 7, by - 12 - 100 * t) for t in frange(0, 1, 28)])
add(75, [(bx - 6 - 50 * t + 8 * math.sin(math.pi * t), by - 104 + 88 * t) for t in frange(0, 1, 28)] +
        [(bx - 56 + 50 * t, by - 16) for t in frange(0, 1, 16)] + [(bx - 6, by - 16 - 88 * t) for t in frange(0, 1, 24)])
add(75, [(bx + 26 * t, by - 119 - 5 * math.sin(t * 2 * math.pi) * t - 3 * t) for t in frange(0, 1, 12)])

# birds: two wing arcs each
for (x, y, s) in ((150, 190, 1.0), (205, 160, .8), (118, 150, .7), (500, 175, .9), (548, 150, .7), (930, 70, .8)):
    add(53, [(x - 20 * s + 20 * s * t, y - 11 * s * math.sin(math.pi * t) ** .7 + 4 * s * t) for t in frange(0, 1, 10)] +
            [(x + 20 * s * t, y + 4 * s - 11 * s * math.sin(math.pi * t) ** .7 - 4 * s * t) for t in frange(0, 1, 10)])

total = 0
for colour, ss in strokes.items():
    with open(f'{out}/c{colour}.txt', 'w') as f:
        for pts in ss:
            total += len(pts)
            f.write(' '.join(f'{x:.1f},{y:.1f}' for x, y in pts) + '\n\n')
print({c: len(s) for c, s in strokes.items()}, 'points', total)
