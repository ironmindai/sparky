"""Screenshot post-processing: crop, downscale, numbered element marks."""
from PIL import Image, ImageDraw, ImageFont

FONTS = ['/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
         '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf']
# High-contrast hues that survive on both light and dark UIs.
PALETTE = ['#e6194b', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#008080',
           '#d6249f', '#9a6324', '#0b7a0b', '#c2185b', '#1565c0', '#b8860b']


class View:
    """Mapping between logical screen pixels and pixels of a saved image."""

    def __init__(self, x, y, w, h, scale):
        self.x, self.y, self.w, self.h, self.scale = x, y, w, h, scale

    def to_image(self, sx, sy):
        return (sx - self.x) * self.scale, (sy - self.y) * self.scale

    def to_screen(self, ix, iy):
        return self.x + ix / self.scale, self.y + iy / self.scale

    def as_dict(self):
        return {'x': self.x, 'y': self.y, 'w': self.w, 'h': self.h, 'scale': self.scale}


def render(frame, stream, region=None, max_edge=1568):
    """Crop a native-resolution monitor frame to `region` (logical screen
    rect, default the whole monitor) and fit it within `max_edge`."""
    native = frame.width / stream.w  # physical pixels per logical pixel
    if region is None:
        region = (stream.x, stream.y, stream.w, stream.h)
    x, y, w, h = region
    x0, y0 = max(x, stream.x), max(y, stream.y)
    x1, y1 = min(x + w, stream.x + stream.w), min(y + h, stream.y + stream.h)
    if x1 <= x0 or y1 <= y0:
        raise ValueError('requested region is off this monitor')
    box = tuple(round(v * native) for v in (x0 - stream.x, y0 - stream.y, x1 - stream.x, y1 - stream.y))
    img = frame.crop(box)
    # Never upscale past logical size... unless the region is small, where the
    # extra native detail is free legibility.
    scale = min(max_edge / max(img.size), 1.0)
    if scale < 1.0:
        size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
        img = img.resize(size, Image.LANCZOS, reducing_gap=2.0)
    return img, View(x0, y0, x1 - x0, y1 - y0, img.width / (x1 - x0))


def _font(size):
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def draw_marks(img, view, nodes):
    """Outline each node and tag it with its id. Returns the ids drawn."""
    draw = ImageDraw.Draw(img, 'RGBA')
    size = max(11, min(16, round(img.width / 110)))
    font = _font(size)
    taken = []
    drawn = []
    for node in nodes:
        x, y, w, h = node['rect']
        x0, y0 = view.to_image(x, y)
        x1, y1 = view.to_image(x + w, y + h)
        if x1 < 0 or y1 < 0 or x0 > img.width or y0 > img.height:
            continue
        color = PALETTE[node['id'] % len(PALETTE)]
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), outline=color, width=2)
        label = str(node['id'])
        tw = draw.textlength(label, font=font) + 6
        th = size + 4
        # Tag inside the top-left corner of roomy boxes; outside small ones so
        # the control itself stays visible. Slide along if a tag is already there.
        inside = [(x0, y0), (x1 - tw, y0), (x0, y1 - th), (x1 - tw, y1 - th)]
        outside = [(x0, y0 - th), (x0, y1), (x0 - tw, y0), (x1, y0)]
        roomy = (y1 - y0) >= 3 * th and (x1 - x0) >= 3 * tw
        spots = inside + outside if roomy else outside + inside
        for lx, ly in spots:
            lx = min(max(lx, 0), img.width - tw)
            ly = min(max(ly, 0), img.height - th)
            if not any(lx < bx + bw and lx + tw > bx and ly < by + bh and ly + th > by
                       for bx, by, bw, bh in taken):
                break
        taken.append((lx, ly, tw, th))
        draw.rectangle((lx, ly, lx + tw, ly + th), fill=color)
        draw.text((lx + 3, ly + 1), label, fill='white', font=font)
        drawn.append(node['id'])
    return drawn
