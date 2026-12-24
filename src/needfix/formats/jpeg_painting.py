"""Shows a part of a JPEG picture, also of one that is still damaged."""

import io
import warnings

from PIL import Image

from needfix import messages
from needfix.errors import NeedFixError
from needfix.formats.base import MAX_PIXELS
from needfix.formats.jpeg import END

type Box = tuple[int, int, int, int]
"""Left, top, right and bottom edge in pixels."""


def paint(data: bytes, box: Box, width: int) -> Image.Image:
    """This part of the picture, made smaller if it is wider.

    A box that reaches over an edge of the picture is moved. Where the scan has ended, a
    decoder paints everything in one colour.
    """
    if not data.endswith(END):
        data += END  # otherwise a picture that is cut off is refused
    try:
        with warnings.catch_warnings():  # the size is checked here
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
                size = image.size
                if size[0] * size[1] > MAX_PIXELS:
                    raise NeedFixError(messages.TOO_LARGE_TO_SHOW)
                left, right = _inside(box[0], box[2], size[0])
                top, bottom = _inside(box[1], box[3], size[1])
                factor = min(1.0, width / (right - left))
                # Reading fewer pixels is much faster, but never gives too few of them.
                image.draft(None, (round(size[0] * factor), round(size[1] * factor)))
                # Only this part is converted, for a second copy of all would take much memory.
                if factor == 1:
                    return image.crop((left, top, right, bottom)).convert("RGB")
                across, down = image.width / size[0], image.height / size[1]
                part = left * across, top * down, right * across, bottom * down
                wanted = round((right - left) * factor), max(1, round((bottom - top) * factor))
                return image.resize(wanted, Image.Resampling.BOX, part).convert("RGB")
    except NeedFixError:
        raise
    except Exception as error:  # Pillow raises many kinds of errors on damaged files
        raise NeedFixError(messages.NO_PICTURE) from error


def _inside(first: int, last: int, size: int) -> tuple[int, int]:
    """Move a stretch into the picture. It has at least one pixel."""
    length = max(1, min(last - first, size))
    first = max(0, min(first, size - length))
    return first, first + length
