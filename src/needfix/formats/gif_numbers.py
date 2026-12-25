"""Numbers in front of the pictures of a GIF file that were written over.

The codes of a picture tell how many pixels it has, and end with a code of their own. So a
number is only set right if the picture can be read to its end after that, and has exactly as
many pixels as its width and its height say.
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import replace

from needfix.edits import Edit, Evidence
from needfix.formats.base import MAX_PIXELS
from needfix.formats.gif import (
    DESCRIPTOR,
    END,
    EXTENSION,
    MOST_REST,
    PICTURE,
    SCREEN,
    Picture,
    content,
    palette_size,
)
from needfix.formats.gif_lzw import Lzw
from needfix.formats.gif_view import brightness, roughness

_CONTROL = (0x21, 0xF9, 4, None, None, None, None, 0)
_LOOP = (0x21, 0xFF, 11, *b"NETSCAPE2.0", 3, 1, None, None, 0)
_CONTROLS = re.compile(rb"\x21\xf9\x04.{4}\x00", re.DOTALL)
_MOST_WRONG = 0.25
"""The share of the bytes that are always the same in such a part."""
_FEWEST_PIXELS = 1000
_MOST_CHANGED = 4
"""Bytes in front of one picture."""
_STARTS = (EXTENSION, PICTURE, END)
_PIECE = 16_384
_SMOOTHER = 0.8
_MOST_COMPARED = 10_000_000
_CODE_SIZES = range(2, 9)


def written_over(data: bytes, still_time: Callable[[], None]) -> tuple[Edit, ...]:
    """The numbers that have to be replaced. `still_time` ends the work with an exception."""
    if len(data) < SCREEN + DESCRIPTOR:
        return ()
    new = _Reader(data, still_time).run() or data
    edits, begin = [], None
    for place in range(len(data) + 1):
        differs = place < len(data) and new[place] != data[place]
        if differs and begin is None:
            begin = place
        elif not differs and begin is not None:
            edits.append(Edit.replace(begin, new[begin:place], "header", Evidence.PROBABLE))
            begin = None
    return tuple(edits)


class _Reader:
    def __init__(self, data: bytes, still_time: Callable[[], None]) -> None:
        self._data = bytearray(data)
        self._still_time = still_time
        self._pictures: list[tuple[int, tuple[int, int]]] = []
        self._is_sure = True
        self._is_whole = True
        """Whether every part could be read, one behind the other."""

    def run(self) -> bytes:
        offset = self._behind_the_colours()
        while offset is not None and offset < len(self._data):
            self._still_time()
            offset = self._behind(offset)
        if len(self._pictures) == 1 and self._is_whole:
            self._place_on_screen(*self._pictures[0])
        return bytes(self._data) if self._is_sure or self._is_whole else b""

    def _number(self, offset: int) -> int:
        return int.from_bytes(self._data[offset : offset + 2], "little")

    def _chain_end(self, offset: int) -> int | None:
        """Where the blocks end that begin here, or None if the file ends before."""
        while offset < len(self._data):
            if not self._data[offset]:
                return offset + 1
            offset += self._data[offset] + 1
        return None

    def _write(self, offset: int, number: int) -> None:
        self._data[offset : offset + 2] = number.to_bytes(2, "little")

    def _behind_the_colours(self) -> int | None:
        """Where the first part begins. The number of colours says it."""
        flags = self._data[10]
        found = SCREEN + palette_size(flags)
        if self._is_part(found):
            return found
        for bits in range(8):
            place = SCREEN + palette_size(0x80 | bits)
            if place != found and self._is_part(place):
                self._data[10] = 0x80 | flags & 0x78 | bits
                return place
        return found

    def _is_part(self, offset: int) -> bool:
        """Whether something begins here that is hardly ever there by chance."""
        data = self._data
        if data[offset : offset + 1] == bytes((PICTURE,)):
            width, height = self._number(offset + 5), self._number(offset + 7)
            return 0 < width <= self._number(6) and 0 < height <= self._number(8)
        if any(self._wrong(offset, usual) == 0 for usual in (_CONTROL, _LOOP)):
            return True
        return data[offset : offset + 2] == b"\x21\xfe" and self._chain_end(offset + 2) is not None

    def _wrong(self, offset: int, usual: tuple[int | None, ...]) -> int:
        """How many bytes differ from the usual ones."""
        found = self._data[offset : offset + len(usual)]
        if len(found) < len(usual):
            return len(usual)
        return sum(b is not None and a != b for a, b in zip(found, usual, strict=True))

    def _behind(self, offset: int) -> int | None:
        """Set the part right that begins here, and return where the next one does."""
        data = self._data
        if data[offset] == END and offset + 1 == len(data):
            return None
        for usual in (_CONTROL, _LOOP):
            place = offset + len(usual)
            wrong = self._wrong(offset, usual)
            most = _MOST_WRONG * sum(byte is not None for byte in usual)
            if wrong <= most and place < len(data) and (not wrong or self._is_start(place)):
                for number, byte in enumerate(usual):
                    if byte is not None:
                        data[offset + number] = byte
                return place
        if data[offset] == EXTENSION and data[offset + 1 : offset + 2] != b"\xf9":
            end = self._chain_end(offset + 2)
            if end is not None and end < len(data) and data[end] in _STARTS:
                return end
        return self._picture(offset) or self._next_control(offset)

    def _is_start(self, offset: int) -> bool:
        return self._data[offset] in _STARTS or self._descriptor_fits(offset)

    def _descriptor_fits(self, offset: int) -> bool:
        """Whether everything but the first byte is like in front of a picture."""
        if offset + DESCRIPTOR > len(self._data):
            return False
        box = [self._number(offset + place) for place in (1, 3, 5, 7)]
        across, down = box[0] + box[2], box[1] + box[3]
        return 0 < across <= self._number(6) and 0 < down <= self._number(8)

    def _next_control(self, offset: int) -> int | None:
        """Go on behind a damaged picture."""
        self._is_whole = False
        found = _CONTROLS.search(self._data, offset + 1)
        return found.start() if found else None

    def _picture(self, offset: int) -> int | None:
        """Set right what is in front of the pixels, and return where the picture ends."""
        data = self._data
        if offset + DESCRIPTOR >= len(data):
            return None
        found = data[offset + 9]
        for flags, code_size, start in self._ways(offset):
            end = self._chain_end(start)
            if end is None or (end < len(data) and data[end] not in _STARTS):
                continue
            size = self._number(offset + 5), self._number(offset + 7)
            usual = data[offset] == PICTURE and size == (self._number(6), self._number(8))
            if usual and flags == data[offset + 9] and code_size == data[start - 1]:
                usual = code_size == self._usual_code_size(flags)
            else:
                usual = False
            # The pixels are read later, so this saves time.
            right = size if usual else self._size(offset, self._pixels(start, code_size))
            if right is None:
                continue
            new = bytearray(data[offset : offset + DESCRIPTOR])
            new[0], new[9] = PICTURE, flags
            for place, number in zip((5, 7), right, strict=True):
                new[place : place + 2] = number.to_bytes(2, "little")
            changed = sum(a != b for a, b in zip(new, data[offset:], strict=False))
            if changed + (code_size != data[start - 1]) > _MOST_CHANGED:
                continue  # rather junk in front of the picture
            if changed and right[0] * right[1] < _FEWEST_PIXELS:
                # So few pixels fit by chance, most of all if junk is taken for colours.
                if flags & 0x80 and not found & 0x80:
                    continue
                self._is_sure = False
            data[offset : offset + DESCRIPTOR] = new
            data[start - 1] = code_size
            if flags != found:
                self._settle_rows(offset, start, end)
            self._pictures.append((offset, right))
            return end
        return None

    def _usual_code_size(self, flags: int) -> int:
        """Most programs use as many bits as the numbers of the colours need."""
        own = flags if flags & 0x80 else self._data[10]
        return max(2, (own & 7) + 1)

    def _ways(self, offset: int) -> Iterator[tuple[int, int, int]]:
        """The flags, the size of the codes, and where the first block begins."""
        data, found = self._data, self._data[offset + 9]
        own = (kind | bits for kind in (0x80, 0xC0) for bits in range(8))
        for flags in dict.fromkeys((found, found & 0x40, 0, 0x40, *own)):
            start = offset + DESCRIPTOR + palette_size(flags) + 1
            if start >= len(data):
                continue
            sizes = (data[start - 1], self._usual_code_size(flags), *_CODE_SIZES)
            for code_size in dict.fromkeys(size for size in sizes if size in _CODE_SIZES):
                yield flags, code_size, start

    def _pixels(self, start: int, code_size: int) -> int:
        """How many pixels the blocks hold, or 0 if they cannot be read to their end."""
        lzw, offset = Lzw(code_size, MAX_PIXELS), start
        waiting = b""
        while self._data[offset]:
            size = self._data[offset]
            waiting += self._data[offset + 1 : offset + 1 + size]
            offset += size + 1
            if len(waiting) >= _PIECE or not self._data[offset]:
                self._still_time()
                lzw.feed(waiting)
                waiting = b""
                if lzw.broken:
                    return 0
        return lzw.pixels if lzw.ended and lzw.rest <= MOST_REST else 0

    def _size(self, offset: int, pixels: int) -> tuple[int, int] | None:
        """The width and the height for so many pixels that differ least from what is there."""
        if not pixels:
            return None
        width, height = (self._number(offset + place) for place in (5, 7))
        sizes = [(width, height), (self._number(6), self._number(8))]
        if width and pixels % width == 0:
            sizes.append((width, pixels // width))
        if height and pixels % height == 0:
            sizes.append((pixels // height, height))
        fitting = [size for size in sizes if size[0] * size[1] == pixels and max(size) <= 0xFFFF]
        return min(fitting, key=lambda size: self._changes(offset, size), default=None)

    def _settle_rows(self, offset: int, start: int, end: int) -> None:
        """See from the picture whether its rows are interlaced, for nothing else tells it."""
        flags = self._data[offset + 9]
        if self._number(offset + 5) * self._number(offset + 7) > _MOST_COMPARED:
            return
        own = bytes(self._data[offset + DESCRIPTOR : start - 1])
        colours = own or bytes(self._data[SCREEN : SCREEN + palette_size(self._data[10])])
        box = self._number(offset + 5), self._number(offset + 7), colours, self._data[start - 1]
        one = Picture(offset, start, end, *box, bool(flags & 0x40))
        other = replace(one, interlaced=not one.interlaced)
        light = brightness(colours)
        lzw = Lzw(one.code_size, one.pixels)
        blocks = content(bytes(self._data[:end]), one)
        pixels = b"".join(
            lzw.feed(blocks[i : i + _PIECE]) for i in range(0, len(blocks), _PIECE)
        ).translate(light)
        self._still_time()
        if roughness(pixels, other) < _SMOOTHER * roughness(pixels, one):
            self._data[offset + 9] = flags ^ 0x40

    def _changes(self, offset: int, size: tuple[int, int]) -> tuple[int, bool]:
        """How many bytes change, and whether the picture does not fit on the screen then."""
        new = b"".join(number.to_bytes(2, "little") for number in size)
        old = self._data[offset + 5 : offset + 9]
        outside = size[0] > self._number(6) or size[1] > self._number(8)
        return sum(a != b for a, b in zip(old, new, strict=True)), outside

    def _place_on_screen(self, offset: int, size: tuple[int, int]) -> None:
        """A single picture that fills the screen begins at its corner, and it cannot be larger.
        In an animation, pictures may come in from the side."""
        for place, number in ((1, 6), (3, 8)):
            length = size[place // 2]
            screen, begin = self._number(number), self._number(offset + place)
            if not screen:
                continue  # some programs leave the size of the screen out
            if begin and length == screen:
                self._write(offset + place, 0)
            elif not begin and length > screen:
                self._write(number, length)
