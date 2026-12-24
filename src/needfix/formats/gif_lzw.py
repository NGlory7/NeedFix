"""A decoder for the picture data of a GIF that can be stopped, copied and gone on with.

Junk moves all the codes behind it, and most often one of them is then impossible. To find
out where that happens, the same beginning has to be continued in many ways.
"""

from typing import Self

MOST_CODES = 4096
LONGEST_CODE = 12


class Lzw:
    """The codes are read from the lowest bit of each byte to the highest one."""

    __slots__ = (
        "_bits",
        "_clear",
        "_count",
        "_most",
        "_previous",
        "_width",
        "_words",
        "broken",
        "ended",
        "pixels",
        "rest",
    )

    def __init__(self, code_size: int, most: int) -> None:
        """`most` is the number of pixels in the picture. More of them are an error."""
        self._clear = 1 << code_size
        self._most = most
        self._bits = self._count = 0
        self._words: list[bytes] = []
        self._reset()
        self.pixels = 0
        self.ended = False
        """Whether the code for the end was read."""
        self.broken = False
        """Whether an impossible code was read, or too many pixels came out."""
        self.rest = 0
        """The number of bytes behind the end."""

    def _reset(self) -> None:
        # The codes for a new beginning and for the end have no pixels.
        self._words = [*(bytes((i,)) for i in range(self._clear)), b"", b""]
        self._width = self._clear.bit_length()
        self._previous = b""

    def copy(self) -> Self:
        other = self.__class__.__new__(self.__class__)
        other._clear, other._most = self._clear, self._most
        other._bits, other._count = self._bits, self._count
        other._words, other._width = self._words[:], self._width
        other._previous = self._previous
        other.pixels, other.rest = self.pixels, self.rest
        other.ended, other.broken = self.ended, self.broken
        return other

    @property
    def complete(self) -> bool:
        """Whether all pixels of the picture are there and nothing was wrong."""
        return self.pixels == self._most and not self.broken

    def feed(self, data: bytes) -> bytes:
        """Go on with these bytes, and return the pixels up to the first error."""
        if self.broken:
            return b""
        if self.ended:
            self.rest += len(data)
            return b""
        clear, end = self._clear, self._clear + 1
        words, width, previous = self._words, self._width, self._previous
        bits, count = self._bits, self._count
        found, left = [], self._most - self.pixels
        for place, byte in enumerate(data):
            bits |= byte << count
            count += 8
            if count < width:
                continue
            # No code has less than two bits, but a byte may end more than one.
            while count >= width:
                code = bits & (1 << width) - 1
                bits >>= width
                count -= width
                known = len(words)
                if code == clear:
                    self._reset()
                    words, width, previous = self._words, self._width, b""
                    continue
                if code == end:
                    self.ended = True
                    break
                if not previous:
                    if code > clear:
                        self.broken = True
                        break
                    word = words[code]
                elif code < known:
                    word = words[code]
                elif code == known < MOST_CODES:
                    word = previous + previous[:1]
                else:
                    self.broken = True
                    break
                left -= len(word)
                if left < 0:
                    self.broken = True
                    break
                if previous and known < MOST_CODES:
                    words.append(previous + word[:1])
                    if known + 1 == 1 << width and width < LONGEST_CODE:
                        width += 1
                found.append(word)
                previous = word
            if self.ended or self.broken:
                self.rest += len(data) - place - 1
                break
        self._width, self._previous, self._bits, self._count = width, previous, bits, count
        pixels = b"".join(found)
        self.pixels += len(pixels)
        return pixels
