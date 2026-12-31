"""Build readable dark terminal colors from a tiny sample of a cover."""

from collections import defaultdict
from colorsys import rgb_to_hls
from dataclasses import dataclass


def mix(a, b, weight):
    return tuple(round(x + (y - x) * weight) for x, y in zip(a, b))


def hex_color(rgb):
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def luminance(rgb):
    def linear(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = map(linear, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def readable(rgb):
    # Leave contrast headroom for the compositor's transparent backgrounds.
    for step in range(11):
        color = mix(rgb, (255, 255, 255), step / 10)
        if luminance(color) >= 0.45:
            return color


@dataclass(frozen=True)
class Palette:
    primary: tuple[int, int, int]
    secondary: tuple[int, int, int]

    def variables(self):
        if self == DEFAULT:
            return {
                "cover-accent": "#ff3349",
                "cover-detail": "#f3f3f3",
                "cover-base": "#070707",
                "cover-side": "#101010",
                "cover-bar": "#191919",
                "cover-field": "#252525",
                "cover-focus": "#323232",
                "cover-selected": "#42151c",
                "cover-hover": "#292124",
                "cover-scroll": "#555555",
            }
        colors = {"accent": self.primary, "detail": self.secondary}
        for name, base, amount in (
            ("base", 10, 0.04),
            ("side", 14, 0.065),
            ("bar", 17, 0.085),
            ("field", 22, 0.105),
            ("focus", 27, 0.15),
            ("selected", 21, 0.16),
            ("hover", 20, 0.09),
            ("scroll", 41, 0.23),
        ):
            colors[name] = mix((base, base, base + 3), self.primary, amount)
        return {"cover-" + key: hex_color(value) for key, value in colors.items()}


DEFAULT = Palette((255, 51, 73), (243, 243, 243))


def extract(image):
    if image is None:
        return DEFAULT
    # Group nearby shades before weighting by frequency and saturation.
    buckets = defaultdict(list)
    for rgb in image.samples(40, 40):
        buckets[tuple(v // 32 for v in rgb)].append(rgb)
    swatches = [
        (len(group), tuple(round(sum(channel) / len(group)) for channel in zip(*group)))
        for group in sorted(buckets.values(), key=len, reverse=True)[:12]
    ]

    def chroma(rgb):
        return max(rgb) - min(rgb)

    def score(pair):
        count, rgb = pair
        return count**0.5 * (chroma(rgb) + 8)

    _, primary = max(swatches, key=score)
    if chroma(primary) < 18:
        return Palette((226, 226, 226), (181, 188, 196))

    def hue(rgb):
        return rgb_to_hls(*(v / 255 for v in rgb))[0]

    def distinct(pair):
        distance = abs(hue(primary) - hue(pair[1]))
        return score(pair) * min(distance, 1 - distance)

    _, secondary = max(swatches, key=distinct)
    if chroma(secondary) < 18 or secondary == primary:
        secondary = mix(primary, (255, 255, 255), 0.78)
    return Palette(readable(primary), readable(secondary))
