"""The part of a damaged picture that can be seen, as a file that every program opens.

Most programs refuse a file as soon as one of its checksums or blocks is wrong, even if half
of the picture is in order.
"""

import io
import warnings
from math import isqrt

from PIL import Image

from needfix.errors import NeedFixError
from needfix.formats.gif import blocks, content
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_view import painted
from needfix.identify import FileType
from needfix.painting import header_of, paint, picture_data

SHOWN = (FileType.PNG, FileType.GIF)
"""The types that are refused. The others open with whatever is there."""
_MOST_PIXELS = 40_000_000


def preview(file_type: FileType, data: bytes) -> bytes | None:
    """A PNG file, transparent where nothing is known. None if the file opens as it is, or if
    there is nothing to see."""
    if file_type not in SHOWN or _opens(data):
        return None
    try:
        image = _png(data) if file_type is FileType.PNG else _gif(data)
    except (NeedFixError, OSError, SyntaxError, ValueError):  # Pillow raises them all
        return None
    if image is None or image.getchannel("A").getbbox() is None:
        return None
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def _opens(data: bytes) -> bool:
    """Whether another program shows the whole file."""
    try:
        with warnings.catch_warnings():  # large pictures are allowed
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=["PNG", "GIF"]) as image:
                for number in range(getattr(image, "n_frames", 1)):
                    image.seek(number)
                    image.load()
    except Exception:  # Pillow raises many kinds of errors on damaged files
        return False
    return True


def _png(data: bytes) -> Image.Image | None:
    header = header_of(data)
    if header is None:
        return None
    packed, colours = picture_data(data)
    width, height = header.width, header.height
    # Larger pictures are made smaller. High and narrow ones would be as well without this.
    most = max(width, -(-height // 4))
    if width * height > _MOST_PIXELS:
        most = max(1, isqrt(_MOST_PIXELS * width // height))
    return paint(header, colours, packed, 0, height, most)


def _gif(data: bytes) -> Image.Image | None:
    """The first picture of which something can be seen."""
    for part in blocks(data, lambda _, picture: True):
        picture = part.picture
        if picture is None or picture.pixels > _MOST_PIXELS:
            continue
        pixels = Lzw(picture.code_size, picture.pixels).feed(content(data, picture))
        if pixels:
            return painted(pixels, picture, picture.palette)
    return None
