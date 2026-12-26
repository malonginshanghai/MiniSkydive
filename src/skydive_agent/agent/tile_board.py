"""Local Mahjong !! recognition with layered geometry and free-position rim detection."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from itertools import combinations

import numpy as np
from PIL import Image

from ..types import ScreenFrame

Slot = tuple[int, float, float]  # layer, column, row (wings and cap use half slots)
Bounds = tuple[int, int, int, int]
SIZE = (690, 486)


def _slots():
    for row, count in enumerate((12, 8, 10, 12, 12, 10, 8, 12)):
        for col in range((12-count)//2, (12+count)//2):
            yield 0, col, row
    for col in (-1, 12, 13):
        yield 0, col, 3.5
    for level in (1, 2, 3):
        for row in range(level, 8-level):
            for col in range(2+level, 10-level):
                yield level, col, row
    yield 4, 5.5, 3.5


def origin(t: Slot) -> tuple[int, int]:
    level, col, row = t
    if level == -1:  # Unstructured board, coordinates in the rescaled image.
        return int(col), int(row)
    return int(72 + 42*col - 6*level), int(32 + 54*row - 6*level)


SLOTS = tuple(_slots())
ABOVE = {t: {u for u in SLOTS if u[0] > t[0] and abs(u[1]-t[1]) < 1 and abs(u[2]-t[2]) < 1}
         for t in SLOTS}
SIDES = {t: tuple({u for u in SLOTS if u[0] == t[0] and u[1] == t[1]+side and abs(u[2]-t[2]) < 1}
                  for side in (-1, 1)) for t in SLOTS}


def free_slots(occupied: set[Slot]) -> set[Slot]:
    if occupied and next(iter(occupied))[0] == -1:
        return {t for t in occupied if any(
            not any(35 <= sign*(x-t[1]) <= 46 and abs(y-t[2]) < 50 for _, x, y in occupied)
            for sign in (-1, 1))}
    if not occupied.issubset(ABOVE.keys()):
        # Registered integer stacks include their supporting layers.
        return {t for t in occupied if (t[0]+1, t[1], t[2]) not in occupied
                and any((t[0], t[1]+side, t[2]) not in occupied for side in (-1, 1))}
    return {t for t in occupied if ABOVE[t].isdisjoint(occupied)
            and any(side.isdisjoint(occupied) for side in SIDES[t])}


def _span(mask: np.ndarray) -> tuple[int, int]:
    edges = np.diff(np.r_[0, mask, 0])
    left, right = np.where(edges > 0)[0], np.where(edges < 0)[0]
    if not len(left):
        return 0, 0
    i = np.argmax(right-left)
    return int(left[i]), int(right[i])


def _bounds(image: Image.Image) -> Bounds | None:
    r, g, b = np.asarray(image)[::2, ::2].astype(np.int16).transpose(2, 0, 1)
    wood = (r > 170) & (r-g > 26) & (g-b > 33) & (b > 74) & (r-b < 145)
    # A nearly full vertical column on a zoomed board can split the wood mask.
    coverage = wood.mean(0)
    for threshold in (.04, .02, None):
        mask = coverage > (threshold or .04)
        if threshold is None:
            # Dense vertical stacks can divide one table into strips.
            cols = np.flatnonzero(mask)
            for a, b in zip(cols, cols[1:]):
                if 1 < b-a <= .08*len(mask):
                    mask[a:b] = True
        left, right = _span(mask)
        if right-left < 250:
            continue
        top, bottom = _span(wood[:, left:right].mean(1) > .045)
        ratio = (bottom-top)/(right-left)
        if wood[top:bottom, left:right].mean() < .18:
            continue
        if not .68 < ratio < .725:
            # A capture can trim the right wood margin. Only extrapolate the
            # empty margin if a continuous strip of background is still visible.
            if not (.725 <= ratio < .87 and right == wood.shape[1]
                    and wood[top:bottom-20, right-8:right].mean() > .95):
                continue
            right = round(left + (bottom-top)*690/486)
        y = 2*top
        if bottom-top < (right-left)*484/690:
            y = round(2*bottom - 2*(right-left)*486/690)
        return 2*left, y, 2*right, 2*bottom
    return None


def _occupied(pixels: np.ndarray) -> set[Slot]:
    # A face has a raised white rim. Sample across the rim to distinguish
    # overlapping levels, whose top edges differ by just six canonical pixels.
    found = set()
    for t in reversed(SLOTS):
        if not ABOVE[t].isdisjoint(found):
            found.add(t)
            continue
        x, y = origin(t)
        patch = pixels[y-4:y+54, x+5:x+37]
        stripe = patch[:9].mean((1, 2))
        peak = stripe[4:8].max()
        if peak < 221.5 or peak-stripe[:3].min() < 15.5:
            continue
        # The half-slot cap straddles four lower faces. A seam through the
        # middle of those faces can have a large gradient but no continuous rim.
        if t[0] == 4 and peak < 240 and patch[4:8, :, :2].mean(2).min(1).max() < 226:
            continue
        face = patch[9:46]
        white = (face.min(2) > 174) & (np.ptp(face, axis=2) < 45)
        if white.mean() >= .235:
            found.add(t)
    return found


def _unexplained(pixels: np.ndarray, occupied: set[Slot], timer=(-36, -140), right_edge=44) -> int:
    # Only tile-sized clusters matter. Ignore the timer and isolated JPEG speckle.
    white = (pixels.min(2) > 178) & (np.ptp(pixels, axis=2) < 48)
    for t in occupied:
        x, y = origin(t)
        white[max(0, y-2):y+56, max(0, x-2):x+right_edge] = False
    white[timer[0]:, timer[1]:] = False
    return int(white.sum())


def _discover(pixels: np.ndarray) -> tuple[np.ndarray, set[Slot]] | None:
    """Locate exposed faces from horizontal rim runs without assuming rows or a slot list.

    Unknown stacks are not extrapolated. Require both an intact face and a clear
    side before clicking. Re-run discovery on every capture, including reveals.
    """
    rim = pixels.mean(2) >= 242
    edges = np.diff(np.pad(rim.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, left = np.where(edges == 1)
    widths = np.where(edges == -1)[1] - left
    likely = widths[(widths >= 23) & (widths <= 76)]
    if not len(likely):
        return None
    width = int(np.percentile(likely, 75)) + 4
    # Flat synthetic and unshaded faces have no inset at the top edge.
    if 39 <= width <= 46:
        width = 42
    scale = 42 / width
    if width != 42:
        size = tuple(round(n*scale) for n in SIZE)
        pixels = np.asarray(Image.fromarray(pixels.astype("uint8")).resize(size), dtype=np.float32)
    found = set()
    h, w = pixels.shape[:2]
    for i in np.argsort(-widths):
        length = int(widths[i])
        if length < .72*width:
            break
        # Adjacent faces may have no gap between their upper rims.
        count = max(1, round((length+2)/width))
        if abs(length - count*width) > width*.28:
            continue
        for j in range(count):
            x = round((left[i]+length/2)*scale + (j-count/2)*42)
            y = round(rows[i]*scale)
            if x < 0 or y < 3 or x+42 > w or y+53 > h:
                continue
            # Align to the first bright scanline, not the widest scanline.
            while y > 3 and pixels[y-1, x+6:x+35].mean() >= 242:
                y -= 1
            if y+54 > h or any(abs(x-u) < 35 and abs(y-v) < 46 for _, u, v in found):
                continue
            face = pixels[y+4:y+47, x+3:x+38]
            if ((face.min(2) > 172) & (np.ptp(face, axis=2) < 47)).mean() < .27:
                continue
            if pixels[y-3:y, x+5:x+37].mean() > 235:
                continue
            found.add((-1, x, y))
    if not found or len(found) > 144 or _unexplained(pixels, found) > 540:
        return None
    # An offset layer can leave most of a lower rim intact. Treating
    # overlapping faces as a flat board can make a covered tile clickable.
    if any(abs(x-u) < 39 and abs(y-v) < 51
           for (_, x, y), (_, u, v) in combinations(found, 2)):
        return None
    return pixels, found


def _feature(pixels: np.ndarray, t: Slot) -> tuple[np.ndarray, bool]:
    x, y = origin(t)
    face = pixels[y:y+54, x:x+42]
    inside = face[4:-5, 3:-4]
    # A highlighted upper tile overlaps the right and bottom of its lower
    # neighbours. Require yellow in the unobstructed interior as well as
    # across the face. Exclude the red/orange ink on character tiles.
    r, g, b = inside.transpose(2, 0, 1)
    tint = (r-b > 14) & (g > 170) & (r-g < 28) & (r > 180)
    selected = tint.mean() > .32 and tint[:32, :21].mean() > .26
    bg = np.percentile(inside, 89, axis=(0, 1)).astype(np.float32)
    ink = np.clip(bg-face-(12 if selected else 22), 0, 192)
    return ink, bool(selected)


def _unit(a: np.ndarray) -> np.ndarray:
    return a / np.sqrt((a*a).sum() + 1)


_MIN_SHAPE = .86


def _alignments(inks: np.ndarray, right: int, radius: int) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """Batch all legal translations before rejecting any face on shape."""
    def rows(dx, dy):
        pixels = inks[:, 4+dy:47+dy, 4+dx:right+dx].reshape(len(inks), -1)
        norm = np.sqrt(np.einsum("ij,ij->i", pixels, pixels) + 1)
        return pixels / norm[:, None]

    reference = rows(0, 0)
    offsets = {}
    for dy in range(-radius, radius+1):
        for dx in range(-radius, radius+1):
            scores = reference @ rows(dx, dy).T
            # Allow for float32 rounding between BLAS and the final scalar check.
            for i, j in zip(*np.where(np.triu(scores >= _MIN_SHAPE-1e-5, 1))):
                offsets.setdefault((i, j), []).append((dx, dy))
    return offsets


def _score(a: np.ndarray, b: np.ndarray, right: int, *, refine: bool = False,
           offsets=None) -> float:
    # Compare both the whole symbol and its top (e.g. 三萬 and 五萬 share 萬).
    # The rescan widens the translation search while preserving match thresholds.
    # A white dragon has no ink. Only accept two completely blank centres,
    # and prefer printed faces when both are available.
    if max(a[5:46, 4:29].max(), b[5:46, 4:29].max()) < 8:
        return .92
    if offsets is not None and not offsets:
        return 0.
    aa = _unit(a[4:47, 4:right])
    # Similar black strokes do not compensate for an extra coloured symbol.
    # Apply after the cheap shape filter, and only to monochrome-vs-colour
    # mismatches: selection highlights attenuate saturation substantially.
    colours = []
    for f in (a, b):
        region = f[5:46, 4:30]
        cutoff = np.clip(.30*float(region.max()), 20, 45)
        colours.append(float((np.ptp(region, axis=2) > cutoff).mean()))
    if min(colours) < .01 and max(colours) > .10:
        return 0.
    head = _unit(a[3:18, 4:right])
    centre = _unit(a[10:42, 12:29])
    best = 0.
    if offsets is None:
        radius = 3 if refine else 2
        offsets = [(x, y) for x in range(-radius, radius+1) for y in range(-radius, radius+1)]
    for dx, dy in offsets:
        full = (aa * _unit(b[4+dy:47+dy, 4+dx:right+dx])).sum()
        if full < _MIN_SHAPE:
            continue
        top = (head * _unit(b[3+dy:18+dy, 4+dx:right+dx])).sum()
        # Four and five bamboo share the same outer marks. Reject a
        # mismatch in the centre even when the surrounding ink agrees.
        middle = b[10+dy:42+dy, 12+dx:29+dx]
        # Two empty centres agree. Zero vectors have no cosine direction.
        if a[10:42, 12:29].max() < 8 and middle.max() < 8:
            core = 1.
        else:
            core = (centre * _unit(middle)).sum()
        if top >= .80 and core >= .84:
            best = max(best, float(.65*full + .35*top))
    return best


@dataclass
class Board:
    bounds: Bounds
    occupied: set[Slot]
    pixels: np.ndarray
    grid: tuple[float, float, float] | None = None
    surface: Bounds | None = None
    pitch: float | None = None  # Only exposed faces are known, no total count.

    def playable(self) -> bool:
        return bool(self.occupied) and (self.pitch is not None or len(self.occupied) % 2 == 0)

    def center(self, tile: Slot) -> tuple[int, int]:
        left, top, right, bottom = self.bounds
        x, y = origin(tile)
        height, width = self.pixels.shape[:2]
        return round(left+(x+21)*(right-left)/width), round(top+(y+27)*(bottom-top)/height)

    def free(self) -> set[Slot]:
        if self.pitch is not None:
            return self.occupied.copy()
        slots = free_slots(self.occupied)
        if not slots or next(iter(slots))[0] != -1:
            return slots
        # Require a clear side on an unknown layout, even if the neighbour
        # detector missed a face. Never click through an overlapping stack.
        def clear_side(t):
            x, y = origin(t)
            for start in (x-8, x+47):
                if 0 <= start <= self.pixels.shape[1]-4:
                    edge = self.pixels[y+3:y+50, start:start+4]
                    if (edge[:, :, 0]-edge[:, :, 2] > 50).mean() > .92:
                        return True
            return False
        return {t for t in slots if clear_side(t)}

    def _patch(self, t: Slot) -> np.ndarray:
        x, y = origin(t)
        return self.pixels[y+4:y+47, x+4:x+36]

    def unchanged_partner(self, before: Board, pair: tuple[Slot, Slot]) -> bool:
        """Only for one click in flight: selection tint or the pointer may hide the first face."""
        first, second = pair
        if self.occupied != before.occupied or self.pixels.shape != before.pixels.shape:
            return False
        if not set(pair).issubset(self.free()) or self.highlighted() != [first]:
            return False
        if abs(self._patch(second)-before._patch(second)).mean() > 3:
            return False
        # Allow only a local change on the tile just selected. A shuffle must
        # always trigger a new search even when all the positions still exist.
        delta = np.abs(self.pixels-before.pixels).mean(2)
        x, y = origin(first)
        delta[max(0, y-3):y+58, max(0, x-3):x+46] = 0
        delta[-36:, -140:] = 0
        return np.count_nonzero(delta > 22) < 90

    def stable_reflow(self, before: Board, prior: Board, pair: tuple[Slot, Slot]) -> bool:
        if (len(self.occupied) != len(before.occupied)-2 or self.occupied != prior.occupied
                or self.pixels.shape != prior.pixels.shape or self.highlighted()):
            return False
        # Verify face movement, not only the set of coordinates. Two cards
        # can move into the vacated locations during the same animation.
        if any(np.abs(self._patch(t)-prior._patch(t)).mean() > 6 for t in self.free()):
            return False
        for t in pair:
            if t not in self.occupied:
                continue
            old = _feature(before.pixels, t)[0]
            new = _feature(self.pixels, t)[0]
            if _score(old, new, 36, refine=True) >= .85:
                return False
        return True

    def exposed_removed(self, before: Board, prior: Board, pair: tuple[Slot, Slot]) -> bool:
        """Visible counts can grow after a successful move. Check the two faces instead."""
        if (self.pitch != before.pitch or prior.pitch != self.pitch or self.highlighted()
                or self.pixels.shape != before.pixels.shape or self.pixels.shape != prior.pixels.shape):
            return False
        outside = np.abs(self.pixels-before.pixels).mean(2)
        for t in pair:
            x, y = origin(t)
            now = self._patch(t)
            if np.abs(now-prior._patch(t)).mean() > 5 or np.abs(now-before._patch(t)).mean() < 12:
                return False
            old = _feature(before.pixels, t)[0]
            new, selected = _feature(self.pixels, t)
            patch = self._patch(t)
            wood = ((patch[:, :, 0]-patch[:, :, 1] > 26) &
                    (patch[:, :, 1]-patch[:, :, 2] > 33)).mean() > .85
            if not wood and (selected or _score(old, new, 36, refine=True) >= .85):
                return False
            # A newly revealed copy might be shifted by a layer.
            for u in self.occupied:
                a, b = origin(u)
                if abs(x-a) <= 9 and abs(y-b) <= 9:
                    if _score(old, _feature(self.pixels, u)[0], 36, refine=True) >= .85:
                        return False
            outside[y-5:y+62, x-6:x+51] = 0
        # A new deal, overlay or moved window is not evidence of success.
        outside[-40:, -180:] = 0
        return np.count_nonzero(outside > 32) < 400

    def highlighted(self) -> list[Slot]:
        return [t for t in self.free() if _feature(self.pixels, t)[1]]

    def candidates(self, *, refine: bool = False, ignore_selection: bool = False):
        free = sorted(self.free())
        features = {t: _feature(self.pixels, t) for t in free}
        selected = [] if ignore_selection else [t for t in free if features[t][1]]
        matches = []
        if len(free) < 2 or len(selected) > 1:
            return selected, matches
        inks = np.stack([features[t][0] for t in free])
        alignments = {}
        for i, j in combinations(range(len(free)), 2):
            a, b = free[i], free[j]
            if selected and (len(selected) != 1 or selected[0] not in (a, b)):
                continue
            # A raised neighbour casts a shadow over the rightmost pixels.
            shadow = any((t[0]+1, t[1]+1, t[2]) in self.occupied for t in (a, b))
            right = 30 if shadow else 36
            if right not in alignments:
                alignments[right] = _alignments(inks, right, 3 if refine else 2)
            score = _score(inks[i], inks[j], right, offsets=alignments[right].get((i, j), ()))
            if score >= .90:
                # Only the other tile needs a click if one is already highlighted.
                pair = (b, a) if features[b][1] else (a, b)
                matches.append((score, pair))
        return selected, sorted(matches, reverse=True)


def _fit_grid(pixels: np.ndarray) -> tuple[float, int] | None:
    """Register a zoomed board against visible horizontal rims, ignoring tile art."""
    edges = np.diff(np.pad((pixels.mean(2) >= 242).astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, left = np.where(edges == 1)
    widths = np.where(edges == -1)[1] - left
    keep = (widths >= 26) & (widths <= 52)
    if keep.sum() < 8:
        return None
    # Nearest integer grid with a two-pixel tolerance for JPEG/Retina rounding.
    model = np.zeros((486, 690), dtype=np.float32)
    for slot in SLOTS:
        x, y = origin(slot)
        model[y:y+4, x+18:x+24] = .5
        model[y+1:y+3, x+19:x+23] = 1.
    x = (left[keep] + widths[keep]/2) - 345
    y = rows[keep] - 243
    best = (0., 1., 0)
    for scale in np.arange(120, 181) / 150:
        cols = (345 + x/scale).round().astype(int).clip(0, 689)
        offsets = np.arange(-6, 7)
        lines = (243 + (y[None, :]-offsets[:, None])/scale).round().astype(int).clip(0, 485)
        scores = model[lines, cols].mean(1)
        i = int(scores.argmax())
        if scores[i] > best[0]:
            best = float(scores[i]), float(scale), int(offsets[i])
    confidence, scale, dy = best
    if confidence >= .5 and abs(scale-1) > .012:
        return scale, dy
    return None


def _registered(image: Image.Image, bounds: Bounds, pixels: np.ndarray):
    fit = _fit_grid(pixels)
    if not fit:
        return None
    scale, dy = fit
    left, top, right, bottom = bounds
    w, h = right-left, bottom-top
    x, y = round(w*(1-scale)/2), round(h*((1-scale)/2+dy/486))
    r, b = x+round(w*scale), y+round(h*scale)
    # Only the wood rectangle may supply pixels. A title bar, zoom buttons
    # or another app outside the crop must not be mistaken for tile faces.
    raw = image.crop(bounds).crop((x, y, r, b))
    aligned = np.asarray(raw.resize(SIZE, Image.Resampling.BICUBIC), dtype=np.float32)
    slots = _occupied(aligned)
    if not slots or len(slots) % 2 or _unexplained(aligned, slots) > 540:
        return None
    return Board((left+x, top+y, left+r, top+b), slots, aligned)


def _stack_grid(pixels: np.ndarray) -> tuple[float, float, float] | None:
    """Vote for pitch and phase from visible rim segments, independent of the deal."""
    edges = np.diff(np.pad((pixels.mean(2) >= 242).astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, left = np.where(edges == 1)
    widths = np.where(edges == -1)[1] - left
    keep = (widths >= 26) & (widths <= 58)
    if keep.sum() < 12:
        return None
    x = left[keep] + widths[keep]/2 - 345
    y = rows[keep] - 243
    # A higher face shifts its top-left corner diagonally. For each possible
    # height, vote modulo one tile pitch. No footprint or row length is assumed.
    shift = 6*np.arange(5)[:, None]
    best = (0., 1., 0, 0)
    for scale in np.arange(120, 201)/150:
        a = (x/scale+345-93+shift).round().astype(int) % 42
        b = (y/scale+243-33.5+shift).round().astype(int) % 54
        votes = np.bincount((b*42+a).ravel(), minlength=42*54).reshape(54, 42)
        v = np.pad(votes, 2, mode="wrap")
        v = v[2:-2] + .6*(v[1:-3]+v[3:-1]) + .2*(v[:-4]+v[4:])
        v = v[:, 2:-2] + .7*(v[:, 1:-3]+v[:, 3:-1]) + .4*(v[:, :-4]+v[:, 4:])
        j, i = np.unravel_index(v.argmax(), v.shape)
        if v[j, i] > best[0]:
            best = float(v[j, i]), float(scale), int(i), int(j)
    score, scale, dx, dy = best
    if score < .28*len(x):
        return None

    # Subpixel least squares on inliers keeps bottom rows aligned on Retina
    # and compressed session frames. Reject ambiguous single-height evidence.
    for _ in range(3):
        a = x/scale + 345-93 + shift-dx
        b = y/scale + 243-33.5 + shift-dy
        cx = np.round(a/42)*42
        cy = np.round(b/54)*54
        level, k = np.where((abs(a-cx) < 3) & (abs(b-cy) < 2.5))
        if len(k) < .5*len(x) or not np.any(level):
            return None
        xx = cx[level, k] + 93 - 6*level - 345
        yy = cy[level, k] + 33.5 - 6*level - 243
        if np.ptp(xx) < 75 or np.ptp(yy) < 50:
            return None
        u, v = xx-xx.mean(), yy-yy.mean()
        scale = (u@x[k]+v@y[k])/(u@u+v@v)
        dx = x[k].mean()/scale - xx.mean()
        dy = y[k].mean()/scale - yy.mean()
    # Equivalent phases can shift every stack one level up. Anchor the
    # lowest supported rim at level zero instead of inventing a hidden floor.
    shift_to_base = 6*int(level.min())
    return float(scale), float(dx-shift_to_base), float(dy-shift_to_base)


def _stacked(image: Image.Image, bounds: Bounds, grid: tuple[float, float, float]) -> Board | None:
    scale, dx, dy = grid
    left, top, right, bottom = bounds
    w, h = right-left, bottom-top
    # Shift the coordinate origin by whole pitches only. Preserve all the wood
    # and a small margin for the contrast samples just above the first rim.
    x0 = round(w*scale*((345/scale+dx-345+4) % 42-46)/690)
    y0 = round(h*scale*((243/scale+dy-243+4) % 54-58)/486)
    width, height = max(round(w*scale), w-x0), max(round(h*scale), h-y0)
    size = round(690*width/(w*scale)), round(486*height/(h*scale))
    raw = image.crop(bounds).crop((x0, y0, x0+width, y0+height))
    p = np.asarray(raw.resize(size, Image.Resampling.BICUBIC), dtype=np.float32)
    occupied = set()
    for row in range(size[1]//54+1):
        for col in range(-1, size[0]//42):
            for level in range(4, -1, -1):
                x, y = origin((level, col, row))
                if x+42 > size[0] or y+54 > size[1]:
                    continue
                patch = p[y-4:y+54, x+5:x+37]
                stripe = patch[:8].mean((1, 2))
                peak = stripe[4:8].max()
                # A symbol reaching the rim can darken it. In that case
                # demand strong contrast across several lines above the rim.
                # A bevel or a shadow can resemble another layer after a
                # removal. A real rim has bright pixels even beside dark ink.
                rim = patch[4:8].mean(2)
                if peak < 239 and (rim > 241).sum(1).max() < 5:
                    continue
                if peak < 218:
                    # A floating cursor badge can interrupt the middle. Require
                    # both ends of the same rim and contrast above both ends.
                    ends = np.stack([patch[:8, :3].mean((1, 2)), patch[:8, -5:].mean((1, 2))])
                    if (np.ptp(patch[:8], axis=2) > 80).mean() < .20 or not np.any(
                            ((ends[:, 4:] > 245) & (ends[:, 4:] > ends[:, :4].min(1)[:, None]+20)).all(0)):
                        continue
                elif peak-stripe[:3].min() < 15.5:
                    # A taller neighbour on the right can cover the rim's end.
                    core = patch[:8, :22].mean((1, 2))
                    if core[4:].max() < 248 or core[4:].max()-core[:3].min() < 16:
                        continue
                elif (peak < 239 and patch[4:8, :16].mean((1, 2)).max() < 246
                      and (peak-stripe[:3].mean() < 42
                           or patch[4:8, :, :2].mean(2).min(1).max() < 170)):
                    # The corner where two shadows meet can create a high
                    # average gradient, but never a continuous light rim.
                    continue
                face = patch[9:46]
                if ((face.min(2) > 174) & (np.ptp(face, axis=2) < 45)).mean() < .235:
                    continue
                occupied.update((z, col, row) for z in range(level+1))
                break
    timer = round((h-y0-h*36/486)*size[1]/height), round((w-x0-w*140/690)*size[0]/width)
    # The sloped right wall extends beyond the face by up to six pixels.
    if len(occupied) > 144 or _unexplained(p, occupied, timer, right_edge=48) > 540:
        return None
    transform = left+x0, top+y0, left+x0+width, top+y0+height
    return Board(transform, occupied, p, grid, bounds)


def _lower_rims_left(p: np.ndarray, x: int, y: int) -> bool:
    """A free edge can overlook another layer rather than bare wood.

    In face units, a lower layer shifts the start of a tile to the right
    and down by six pixels. Look for two consecutive clipped rims beside
    that edge, a tile height apart. A full-width neighbour at any offset
    (including a half row) blocks it, even if its bottom is hidden.
    """
    if x < 44 or y < 54:
        return False
    strip = p[y-54:y+54, x-42:x-3].mean(2)
    bright = strip >= 241
    if np.any((bright[5:-4, :10].sum(1) >= 7) & (bright[5:-4].sum(1) >= 29)):
        return False
    # A printed stroke or a single gap does not establish the layer.
    inner = strip[:, -20:]
    rim = ((inner >= 241).sum(1) >= 14) & (inner.mean(1) > 238)
    short = bright[:, :7].sum(1) <= 2
    rows = np.flatnonzero(rim & short)
    for r in rows:
        if r >= 51:
            break
        if r < 4 or abs(r-27) <= 4:
            continue
        if np.any(abs(rows-r-54) <= 3):
            return True
    return False


def _exposed(image: Image.Image, bounds: Bounds, pixels: np.ndarray,
             pitch: float | None = None) -> Board | None:
    """Find intact upper faces on staggered stacks without assuming hidden tiles."""
    edges = np.diff(np.pad((pixels.mean(2) >= 242).astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, starts = np.where(edges == 1)
    widths = np.where(edges == -1)[1] - starts
    likely = widths[(widths >= 21) & (widths <= 65)]
    if pitch is None:
        if len(likely) < 4:
            return None
        # Bright rims are slightly narrower than the face. Short runs can
        # be partially covered, so measure pitch from the long runs.
        pitch = float(np.percentile(likely, 90)) + 3.6
    scale = 42/pitch
    size = tuple(round(d*scale) for d in SIZE)
    p = np.asarray(image.crop(bounds).resize(size, Image.Resampling.BICUBIC), dtype=np.float32)
    visible = set()
    ledges = set()
    for i in np.argsort(-widths, kind="stable"):
        if widths[i] < .72*pitch:
            break
        if widths[i] > 1.06*pitch:
            continue
        x = round((starts[i]+widths[i]/2)*scale-21)
        y = round(rows[i]*scale-1.55)
        if x < 7 or y < 3 or x+50 >= size[0] or y+57 >= size[1]:
            continue
        if any(abs(x-u) < 30 and abs(y-v) < 39 for _, u, v in visible):
            continue
        # The bottom bevel must run across the face. A neighbour covering
        # half a tile breaks this line even if the top rim is intact.
        foot = p[y+49:y+57, x+5:x+36].mean(2)
        stripe = foot[foot.mean(1).argmin()]
        if stripe.mean() > 188 or np.percentile(stripe, 90) > 203:
            continue
        # Require continuous side evidence. A printed dark stroke alone
        # cannot stand in for the grey side wall or uncovered background.
        side = p[y+6:y+46, x+40:x+50]
        wall = ((side.mean(2) < 174) & (np.ptp(side, axis=2) < 38)).mean(0) > .87
        left = p[y+6:y+46, x-6:x-2].mean(1)
        face = p[y+5:y+46, x+4:x+37]
        if ((face.min(2) > 173) & (np.ptp(face, axis=2) < 52)).mean() < .22:
            continue
        tile = (-1, int(x), int(y))
        if _lower_rims_left(p, x, y):
            ledges.add(tile)
        elif not (wall[1:] & wall[:-1]).any() and (left[:, 0]-left[:, 2] > 62).mean() < .95:
            # The game paints a selected tile gold, obscuring the grey wall.
            if not _feature(p, tile)[1]:
                continue
        visible.add(tile)
    # At a shallow offset almost the whole lower face can remain in view.
    # The same evidence that frees the upper tile rules out those below it.
    visible = {t for t in visible if not any(
        0 < x-t[1] < 39 and abs(y-t[2]) < 51 for _, x, y in ledges)}
    # Only confirm an empty table when there is no unexplained face area.
    # Zero available faces on a blocked table is not an empty table.
    if len(visible) > 144 or (not visible and _unexplained(pixels, set()) > 540):
        return None
    return Board(bounds, visible, p, pitch=pitch)


def recognition_problem(frame: ScreenFrame, board: Board | None) -> tuple[str, str]:
    if board is not None:
        if board.occupied:
            return "odd_count", f"识别到 {len(board.occupied)} 张牌，数量为奇数，暂时无法确认叠层。"
        return "empty", "已找到牌桌，但没有检测到剩余牌。"
    with Image.open(BytesIO(frame.jpeg_bytes)) as image:
        if image.size != (frame.width, frame.height):
            return "frame_size", "截图尺寸与屏幕不一致，请重新共享屏幕。"
        if not _bounds(image.convert("RGB")):
            return "missing_table", "未找到完整牌桌，请检查 Mahjong !! 窗口是否可见。"
    return "layout", "已找到牌桌，但无法确认牌位和叠层，已暂停以免误点。"


def recognize(frame: ScreenFrame, grid: tuple[float, float, float] | None = None,
              pitch: float | None = None) -> Board | None:
    with Image.open(BytesIO(frame.jpeg_bytes)) as source:
        if source.size != (frame.width, frame.height):
            return None
        image = source.convert("RGB")
    bounds = _bounds(image)
    if not bounds:
        return None
    if grid is not None:
        # Reuse only the optical calibration. Every height and face is read anew.
        aligned = _stacked(image, bounds, grid)
        if aligned is not None and not len(aligned.occupied) % 2:
            return aligned
    pixels = np.asarray(image.crop(bounds).resize(SIZE, Image.Resampling.BICUBIC), dtype=np.float32)
    if pitch is not None:
        return _exposed(image, bounds, pixels, pitch)
    occupied = _occupied(pixels)
    # The raised right side projects a few pixels past the printed face.
    # On a large board those narrow strips alone can exceed the area of
    # a missing tile and wrongly discard the reconstructed layers.
    if _unexplained(pixels, occupied, right_edge=46) > 540:
        aligned = _registered(image, bounds, pixels)
        if aligned is not None:
            return aligned
        fit = _stack_grid(pixels)
        stacked = _stacked(image, bounds, fit) if fit is not None else None
        if stacked is not None and stacked.occupied:
            board = stacked
        else:
            alternative = _discover(pixels)
            if alternative is None:
                return _exposed(image, bounds, pixels)
            flat, slots = alternative
            return Board(bounds, slots, flat)
    else:
        board = Board(bounds, occupied, pixels)
    if len(board.occupied) % 2:
        # Staggered rims may coincidentally fit a subset of standard slots.
        # Only override an inconsistent count with independent layer evidence.
        partial = _exposed(image, bounds, pixels)
        if partial and any(_lower_rims_left(partial.pixels, *origin(t)) for t in partial.occupied):
            return partial
    return board

