"""System Python bridge. Only raw RGB leaves this process."""

import struct
import sys

import gi

gi.require_version("Gly", "2")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib, Gly


def main():
    limit, square = map(int, sys.argv[1:])
    data = sys.stdin.buffer.read(12 * 1024 * 1024 + 1)
    if not data or len(data) > 12 * 1024 * 1024:
        return 1
    loader = Gly.Loader.new_for_bytes(GLib.Bytes.new(data))
    loader.set_sandbox_selector(Gly.SandboxSelector.BWRAP)
    loader.set_accepted_memory_formats(Gly.MemoryFormatSelection.R8G8B8)
    image = loader.load()
    if not 0 < image.get_width() * image.get_height() <= limit:
        return 1
    frame = image.next_frame()
    w, h = frame.get_width(), frame.get_height()
    if not 0 < w * h <= limit or frame.get_memory_format() != Gly.MemoryFormat.R8G8B8:
        return 1
    pixels = GdkPixbuf.Pixbuf.new_from_bytes(
        frame.get_buf_bytes(),
        GdkPixbuf.Colorspace.RGB,
        False,
        8,
        w,
        h,
        frame.get_stride(),
    )
    if square:
        edge = min(w, h)
        pixels = pixels.new_subpixbuf((w - edge) // 2, (h - edge) // 2, edge, edge)
        w = h = min(edge, 640)
        if edge > w:
            pixels = pixels.scale_simple(w, h, GdkPixbuf.InterpType.BILINEAR)
    stride = pixels.get_rowstride()
    raw = memoryview(pixels.get_pixels())
    out = sys.stdout.buffer
    out.write(struct.pack(">II", w, h))
    for row in range(h):
        out.write(raw[row * stride : row * stride + 3 * w])
    return 0


if __name__ == "__main__":
    sys.exit(main())
