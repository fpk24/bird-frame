"""Run from the repository root: python tools/draw_squirmington.py

Squirmington, drawn from scratch as a plate: sitting, tail round his paws,
looking at the viewer. Drawn at 4x and shrunk, greys only (the frame dithers)."""
import math, random
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageChops

W, H = 1600, 1760
rnd = random.Random(11)

def spline(pts, n=16, closed=True):
    p = [np.array(q, float) for q in pts]
    out = []
    m = len(p)
    rng = range(m) if closed else range(m - 1)
    for i in rng:
        p0 = p[i - 1] if (closed or i > 0) else p[i]
        p1, p2 = p[i], p[(i + 1) % m]
        p3 = p[(i + 2) % m] if (closed or i + 2 < m) else p2
        for t in np.linspace(0, 1, n, endpoint=False):
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                                   + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)))
    if not closed:
        out.append(tuple(p[-1]))
    return out

def shape(poly):
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).polygon(poly, fill=255)
    return m

def ellipse(cx, cy, rx, ry):
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)
    return m

def tube(points, widths):
    """A tapering stroke (for the tail): union of circles along a curve."""
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    pts = spline(points, n=40, closed=False)
    for i, (x, y) in enumerate(pts):
        w = np.interp(i / (len(pts) - 1), np.linspace(0, 1, len(widths)), widths)
        d.ellipse((x - w, y - w, x + w, y + w), fill=255)
    return m, pts

U = lambda *ms: ImageChops.lighter(ms[0], ms[1]) if len(ms) == 2 else U(U(ms[0], ms[1]), *ms[2:])

# ---- silhouette parts -------------------------------------------------------
head = shape(spline([(800, 300), (930, 330), (1035, 430), (1075, 560), (1050, 690), (960, 790),
                     (800, 830), (640, 790), (550, 690), (525, 560), (565, 430), (670, 330)]))
ear_l = shape(spline([(560, 470), (575, 330), (610, 175), (650, 190), (720, 300), (760, 340)], n=10))
ear_r = shape(spline([(1040, 470), (1025, 330), (990, 175), (950, 190), (880, 300), (840, 340)], n=10))
body = shape(spline([(690, 760), (910, 760), (1010, 860), (1080, 1020), (1120, 1220), (1135, 1420),
                     (1100, 1560), (800, 1590), (500, 1560), (465, 1420), (480, 1220), (520, 1020),
                     (590, 860)]))
haunch_l = ellipse(560, 1400, 150, 190)
haunch_r = ellipse(1040, 1400, 150, 190)
leg_l = shape(spline([(665, 980), (770, 980), (775, 1300), (770, 1560), (660, 1565), (650, 1300)], n=8))
leg_r = shape(spline([(830, 980), (935, 980), (950, 1300), (940, 1565), (830, 1560), (825, 1300)], n=8))
paw_l = ellipse(712, 1560, 78, 44)
paw_r = ellipse(888, 1560, 78, 44)
TAIL = [(1060, 1460), (1180, 1500), (1190, 1585), (1040, 1620), (820, 1622), (650, 1605),
        (560, 1565), (535, 1505), (560, 1462)]
TAIL_W = [44, 48, 48, 46, 42, 38, 32, 26, 18]
tail, tail_pts = tube(TAIL, TAIL_W)

cat = U(head, ear_l, ear_r, body, haunch_l, haunch_r, leg_l, leg_r, paw_l, paw_r, tail, ellipse(1120, 1490, 70, 60))
cat_a = np.asarray(cat, float) / 255

# ---- tone: a black cat with a soft sheen ------------------------------------
tone = np.full((H, W), 40.0)                       # ink: very dark grey
def glow(mask_img, amount, blur):
    g = np.asarray(mask_img.filter(ImageFilter.GaussianBlur(blur)), float) / 255
    return g * amount * 1.5
# light falls from the upper left
tone += glow(ellipse(730, 420, 170, 90), 70, 45)            # crown
tone += glow(ellipse(640, 620, 70, 120), 35, 40)            # left cheek
tone += glow(ellipse(980, 640, 50, 100), 18, 40)            # right cheek
tone += glow(ellipse(700, 900, 120, 70), 55, 50)            # left shoulder
tone += glow(ellipse(800, 1000, 50, 160), 28, 45)           # chest
tone += glow(ellipse(560, 1290, 90, 110), 60, 50)           # left haunch
tone += glow(ellipse(1050, 1300, 70, 90), 25, 45)           # right haunch
tone += glow(ellipse(715, 1150, 30, 200), 40, 25)           # left foreleg
tone += glow(ellipse(880, 1150, 25, 200), 22, 25)           # right foreleg
tone += glow(ellipse(620, 230, 25, 60), 50, 20)             # left ear rim
# inner ears: a little lighter, with a darker centre
for poly in ([(590, 430), (615, 250), (700, 340)], [(1010, 430), (985, 250), (900, 340)]):
    tone += glow(shape(spline(poly, n=8)), 38, 14)

# separations between overlapping parts: thin light rims so the shape reads
img = Image.fromarray(np.clip(tone, 0, 255).astype(np.uint8))
d = ImageDraw.Draw(img)
def rim(pts, fill=78, width=5, closed=False):
    d.line(spline(pts, n=12, closed=closed), fill=fill, width=width, joint="curve")
rim([(668, 990), (655, 1300), (662, 1540)], 70, 5)                      # left leg edge
rim([(772, 985), (776, 1300), (770, 1535)], 62, 4)
rim([(828, 985), (824, 1300), (832, 1535)], 58, 4)
rim([(936, 985), (950, 1300), (940, 1540)], 52, 4)
rim([(650, 1548), (712, 1528), (785, 1550)], 80, 5)                     # paw tops
rim([(815, 1548), (888, 1528), (962, 1550)], 66, 5)
rim([(560, 690), (640, 780), (800, 815), (960, 780), (1040, 690)], 58, 5)  # jaw line
# tail top edge catches the light
tp = tail_pts
# the tail passes in front of the paws: give it a clear upper edge and a lit band
n = len(tp)
edge_pts, lit_pts = [], []
for i in range(n - 1):
    (x0, y0), (x1, y1) = tp[i], tp[i + 1]
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1
    nx, ny = -dy / L, dx / L                     # normal pointing to the tail's upper side
    w = np.interp(i / (n - 1), np.linspace(0, 1, len(TAIL_W)), TAIL_W)
    edge_pts.append((x0 + nx * (w - 2), y0 + ny * (w - 2)))
    lit_pts.append((x0 + nx * (w - 14), y0 + ny * (w - 14)))
front = slice(int(n * 0.28), n - 1)
d.line(edge_pts[front], fill=6, width=7, joint="curve")
d.line(lit_pts[int(n * 0.30):int(n * 0.92)], fill=92, width=7, joint="curve")
rim([(560, 1225), (500, 1330), (520, 1470)], 80, 6)                     # haunch curve
rim([(1040, 1225), (1100, 1330), (1080, 1470)], 55, 5)

# fur: short strokes, lighter where the light falls
tone_now = np.asarray(img, float)
for _ in range(5200):
    x, y = rnd.uniform(470, 1140), rnd.uniform(170, 1640)
    if cat_a[int(y), int(x)] < 1:
        continue
    t = tone_now[int(y), int(x)]
    if rnd.random() > (t - 22) / 55:
        continue
    if y < 800:                                   # head: radiating from the nose
        ang = math.atan2(y - 700, x - 800)
    else:                                         # body: falling downward, slightly outward
        ang = math.pi / 2 + (x - 800) / 900
    ln = rnd.uniform(14, 30)
    c = int(min(150, t + rnd.uniform(18, 40)))
    d.line([(x, y), (x + ln * math.cos(ang), y + ln * math.sin(ang))], fill=c, width=2)

# ---- face -------------------------------------------------------------------
def eye(cx, cy, flip):
    w, h = 68, 42
    top = [(cx - w, cy + 4), (cx - w * 0.4, cy - h * 0.62), (cx + w * 0.4, cy - h * 0.62), (cx + w, cy - 6 * flip)]
    bot = [(cx + w, cy - 6 * flip), (cx + w * 0.4, cy + h), (cx - w * 0.4, cy + h), (cx - w, cy + 4)]
    poly = spline(top, n=10, closed=False) + spline(bot, n=10, closed=False)
    m = Image.new("L", (W, H), 0); ImageDraw.Draw(m).polygon(poly, fill=255)
    iris = Image.new("L", (W, H), 0)
    di = ImageDraw.Draw(iris)
    for r, c in [(58, 150), (48, 190), (36, 215)]:       # pale amber: light in the middle
        di.ellipse((cx - r, cy - r + 4, cx + r, cy + r + 4), fill=c)
    di.ellipse((cx - 11, cy - 36, cx + 11, cy + 42), fill=18)   # slit pupil
    di.ellipse((cx - 30, cy - 14, cx - 16, cy), fill=250)       # catch-light
    img.paste(iris, (0, 0), m)
    # heavy, half-closed upper lid: his unimpressed look
    lid_y = cy - h * 0.12
    lid = Image.new("L", (W, H), 0)
    ImageDraw.Draw(lid).rectangle((cx - w - 5, cy - h - 10, cx + w + 5, lid_y), fill=255)
    img.paste(Image.new("L", (W, H), 30), (0, 0), ImageChops.multiply(lid, m))
    lid_line = [(cx - w, cy + 4), (cx - w * 0.45, lid_y + 2), (cx + w * 0.45, lid_y + 2), (cx + w, cy - 6 * flip)]
    d.line(spline(lid_line, n=10, closed=False), fill=6, width=12, joint="curve")
    d.line(spline(bot, n=10, closed=False), fill=20, width=5, joint="curve")
eye(690, 585, 1)
eye(910, 585, -1)
# brows: a little furrow for his grumpy look
d.line(spline([(620, 525), (690, 520), (750, 540)], n=8, closed=False), fill=60, width=5)
d.line(spline([(850, 540), (910, 520), (980, 525)], n=8, closed=False), fill=50, width=5)
# muzzle, nose, mouth
for cx in (765, 835):
    m = ellipse(cx, 725, 48, 34).filter(ImageFilter.GaussianBlur(10))
    img.paste(Image.new("L", (W, H), 48), (0, 0), m)
d.polygon(spline([(770, 668), (830, 668), (800, 708)], n=6), fill=52)
d.line([(782, 674), (812, 674)], fill=85, width=4)
d.line([(800, 708), (800, 740)], fill=14, width=5)
d.line(spline([(800, 740), (780, 758), (755, 752)], n=8, closed=False), fill=14, width=5)
d.line(spline([(800, 740), (820, 758), (845, 752)], n=8, closed=False), fill=14, width=5)
# whisker dots
for cx, sgn in ((760, -1), (840, 1)):
    for i in range(3):
        for j in range(3):
            d.ellipse((cx + sgn * j * 14 - 3, 718 + i * 13 - 3, cx + sgn * j * 14 + 3, 718 + i * 13 + 3), fill=70)

# collar and tag
d.line(spline([(640, 790), (720, 825), (800, 835), (880, 825), (960, 790)], n=10, closed=False), fill=55, width=7)
d.ellipse((790, 842, 846, 898), fill=165, outline=40, width=5)
d.ellipse((805, 858, 831, 882), outline=120, width=3)
d.line([(818, 835), (818, 846)], fill=100, width=4)

# ---- composite on paper -----------------------------------------------------
paper = Image.new("L", (W, H), 255)
shadow = ellipse(840, 1655, 460, 48).filter(ImageFilter.GaussianBlur(28))
paper.paste(Image.new("L", (W, H), 205), (0, 0), shadow)
alpha = cat.filter(ImageFilter.GaussianBlur(1.2))
paper.paste(img, (0, 0), alpha)
# outline, like an engraver's line
edge = cat.filter(ImageFilter.FIND_EDGES).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(1))
paper.paste(Image.new("L", (W, H), 10), (0, 0), edge)

# whiskers last: pale over the dark face, grey over the paper
wl = Image.new("L", (W, H), 0)
wd = ImageDraw.Draw(wl)
for sgn, x0 in ((-1, 760), (1, 840)):
    for k, (dy, reach, droop) in enumerate([(-8, 330, -30), (6, 360, 5), (20, 330, 45), (34, 290, 80)]):
        pts = spline([(x0, 722 + dy), (x0 + sgn * reach * 0.45, 712 + dy + droop * 0.2),
                      (x0 + sgn * reach, 720 + dy + droop)], n=20, closed=False)
        wd.line(pts, fill=255, width=5, joint="curve")
on_cat = ImageChops.multiply(wl, cat)
off_cat = ImageChops.subtract(wl, cat)
paper.paste(Image.new("L", (W, H), 215), (0, 0), on_cat)
paper.paste(Image.new("L", (W, H), 95), (0, 0), off_cat)

out = paper.resize((400, 440), Image.LANCZOS)
out.convert("RGB").save("cloud/assets/squirmington.webp", quality=95)
# preview copies

