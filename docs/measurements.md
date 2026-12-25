# Measurements

[Türkçe](measurements.tr.md) · [Back to the start](../README.md)

How often NeedFix works, measured on 25 and 26 December 2026 with the code of version 1.0.0 on one
Windows 11 computer with 20 threads. Bad results are listed like good ones.

**How it was measured.** Every healthy picture was damaged three times, once with each kind of junk:
random bytes, one byte repeated, and a short pattern repeated. The junk came in pieces of 4 to 20
bytes at random places, and 1 to 4 of the first ten bytes were written over. Then the file was repaired
without any help, for at most 60 seconds. All damage follows from a seed, so it can be made again with
`needfix bench`.

**Two sets of pictures.** While NeedFix was written, its rules were tried on some pictures, and that makes
the results on them a little too good. So there is a second set, which was used for the first time here:
100 PNG and 30 JPEG files from games and programs on the same computer. The second set tells more about
your files. There were no GIF and BMP files left for it, so its files were converted.

**Two errors that this found.** The second set showed two errors in the repair of GIF files that the first one had
not: a place that looks like the end of the picture could hide all of it, and a damaged screen size stayed as it was
if the time was up. Both were fixed, and the GIF tables were measured again. The GIF files made from JPEG are no
longer unused, though, so there is a third set for GIF: 30 files made from the PNG files of the second set.

- [Goals](#goals)
- [PNG](#png), [JPEG](#jpeg), [GIF and BMP](#gif-and-bmp)
- [Bytes that were written over in the header](#bytes-that-were-written-over-in-the-header)
- [With the repair screen](#with-the-repair-screen)
- [Recognising the type](#recognising-the-type)
- [Healthy files, and files damaged beyond hope](#healthy-files-and-files-damaged-beyond-hope)

## Goals

These were set in the design document before or while the parts were written. The first three had to be
reached, or there would be no version 1.0.

| Goal | Wanted | Measured | |
|---|---|---|---|
| Wrong results that are called verified | 0 | 0 | reached |
| PNG, 1 piece of junk, the same byte for byte | 99 % | 576 of 576 | reached |
| PNG, 2 pieces | 99 % | 576 of 576 | reached |
| PNG, 3 pieces | 60 % | 514 of 576 (89 %) | reached |
| JPEG, 1 piece, 95 % of the picture right | 90 % | 161 of 174 (93 %) | reached |
| JPEG, 3 pieces | 75 % | 137 of 174 (79 %) | reached, but only 65 of 87 in the second set |
| JPEG, 10 pieces | 50 % | 63 of 174 (36 %) | **missed**; 28 of 51 with photos |
| Photos as BMP, 1 / 3 / 10 pieces | 95 / 85 / 40 % | 99 / 99 / 91 % | reached |
| Photos as GIF, 1 / 3 / 10 pieces | 95 / 75 / 35 % | 100 / 99 / 88 % | reached |
| Real GIF files, 1 / 3 pieces | 90 / 55 % | 99 / 94 % | reached |
| Healthy files that are changed | 0 | 0 of 1,347 | reached; 4 lost bytes behind their end |

## PNG

Counted are files that came back **byte for byte**, which their checksums prove. The first set is a random
sample of the PNG files of 5 KB to 2 MB below `C:/Windows/SystemApps`, most of them icons. One process
for each file.

| Pieces of junk | Set | Random bytes | One byte repeated | Pattern repeated |
|---|---|---|---|---|
| 1 | first | 92/92 | 92/92 | 92/92 |
|   | second | 100/100 | 100/100 | 100/100 |
| 2 | first | 92/92 | 92/92 | 92/92 |
|   | second | 100/100 | 100/100 | 100/100 |
| 3 | first | 68/92 | 87/92 | 80/92 |
|   | second | 84/100 | 99/100 | 96/100 |
| 4 | first | 10/27 | 24/27 | 22/27 |
| 6 | first | 5/27 | 22/27 | 22/27 |
| 10 | first | 2/27 | 18/27 | 18/27 |
|   | second | 3/30 | 25/30 | 22/30 |

Junk that repeats itself is found far more often, because compressed data hardly ever does. The bytes
themselves do not matter. Many pieces of random junk are rarely solved completely, because every single
place has to be right.

Eight photos below `C:/Windows/Web`, turned into PNG files of at most 420 pixels (about 100 KB, one chunk,
seed 2, 8 processes):

| Pieces of junk | Random bytes | One byte repeated | Pattern repeated |
|---|---|---|---|
| 3 | 8/8 | 8/8 | 7/8 |
| 6 | 1/8 | 8/8 | 8/8 |
| 10 | 2/8 | 8/8 | 7/8 |

Half of the files were done in 0.1 seconds with up to three pieces. With ten, half of the first set took more than 34
seconds, and files that are not solved use up their 60 seconds.

## JPEG

A JPEG file seldom comes back byte for byte, because a few small blocks next to the junk stay different. So
counted are files whose **picture is at least 95 % right**, and in brackets is how much of all pictures is
right on average. 8 processes for each file.

| Pieces of junk | 17 photos of 700 pixels | 12 other files of 20-500 KB | Second set, 29 files |
|---|---|---|---|
| 1 | 49/51 (99 %) | 33/36 (96 %) | 79/87 (96 %) |
| 3 | 43/51 (94 %) | 29/36 (92 %) | 65/87 (86 %) |
| 10 | 28/51 (82 %) | 13/36 (62 %) | 22/87 (57 %) |

One at a time, half of the 12 other files with one piece of junk were done in 4 seconds. Two at once, as in the
table, they took 6, 10 and 15 seconds (median) with one, three and ten pieces.

With ten pieces in a small file, several of them stand in the same row, and nothing tells them
apart. Drawings with stripes or small text do worse than photos.

Which results can be trusted? In all sets together, 160 results were called AÇILIYOR (opens) with one piece, and 157
of them were right; with three pieces, 135 of 140. With ten it was only 58 of 76. Of the 146 results
that were called KISMİ (partial), 12 were right.

## GIF and BMP

Again, files whose picture is at least 95 % right. Photos and the second set were turned into files of
at most 420 pixels. The real GIF files come from installed programs, most of them are small drawings and
animations. One process for each file.

| Pieces of junk | 34 photos as BMP | Second set as BMP | 34 photos as GIF | Second set as GIF | Third set as GIF | 23 real GIF files |
|---|---|---|---|---|---|---|
| 1 | 101/102 (100 %) | 88/90 (100 %) | 102/102 (100 %) | 90/90 (100 %) | 90/90 (100 %) | 68/69 (98 %) |
| 3 | 101/102 (100 %) | 88/90 (99 %) | 101/102 (99 %) | 88/90 (98 %) | 86/90 (95 %) | 65/69 (97 %) |
| 10 | 93/102 (99 %) | 76/90 (94 %) | 90/102 (90 %) | 76/90 (87 %) | 63/90 (78 %) | 48/69 (78 %) |

With ten pieces the median time was 2 seconds for BMP, and 2 to 7 for GIF, depending on the set; with fewer
pieces it was below two seconds. GIF files that are not solved may use up their 60 seconds.

Which results can be trusted? Of the GIF files that were called AÇILIYOR (opens), 350 of 351 were right with one
piece, 338 of 341 with three, and 271 of 291 with ten. For BMP files it was all of 187, 189 of 190, and 169 of 191.

## Bytes that were written over in the header

Here nothing was added, but one or two bytes in front of the pixels were replaced by others, anywhere but
among the colours. Counted are files whose picture is at least 95 % right after the repair.

| Type | 1 byte, version 0.13.0 | 1 byte | 2 bytes | 1 byte, files not made by NeedFix's tests |
|---|---|---|---|---|
| PNG | 200/200 | 200/200 | 183/200 | 210/210 (second set) |
| BMP | 117/200 | 199/200 | 189/200 | |
| GIF | 77/200 | 178/200 | 157/200 | 143/161 (real GIF files) |
| JPEG | 135/200 | 193/200 | 190/200 | **94/210** (second set) |

The first three columns are 20 photos that Pillow saved with at most 300 pixels. For JPEG they are misleading:
Pillow uses the tables that the standard suggests, and NeedFix knows those. Many programs calculate their
own for every picture. If a byte in one of them is wrong, nothing tells what stood there: of the 116 files that
were not repaired in the last column, 113 had the wrong byte in such a table. Of 39 wrong
bytes at other places in the header, 36 were set right.

## With the repair screen

A program played the part of a person: it looked for the first place that was wrong, pointed at it
roughly, and took the choice that looked best around it (`tools/try_screen.py`). It knew the original picture. You do
not, so expect less. NeedFix first tried alone for 20 seconds.

| Files | Pieces of junk | Right without help | Right with the screen | Clicks for each file | Wait after a click |
|---|---|---|---|---|---|
| 12 photos as PNG, 420 pixels | 10 | 25/36 | 27/36 | 1.6 | 1.4 s |
| 12 other JPEG files, 20-500 KB | 3 | 22/36 | 34/36 | 0.8 | 3.4 s |
| The same JPEG files | 10 | 5/36 | 29/36 | 3.5 | 2.6 s |
| 10 photos as JPEG, 700 pixels | 10 | 14/30 | 23/30 | 4.6 | 3.0 s |
| 34 photos as BMP, 420 pixels | 10 | 98/102 | 101/102 | 0.1 | 4.7 s |
| 34 photos as GIF, 420 pixels | 10 | 89/102 | 90/102 | 0.4 | 2.9 s |
| 23 real GIF files | 3 | 64/69 | 68/69 | 0.1 | 0.7 s |
| The same GIF files | 10 | 48/69 | 51/69 | 0.7 | 0.8 s |

## Recognising the type

All pictures of 5 KB to 2 MB below `C:/Windows/SystemApps`, with ten pieces of junk and a damaged header:

| Type | Random bytes | One byte repeated | Pattern repeated |
|---|---|---|---|
| PNG | 493/493 | 493/493 | 493/493 |
| JPEG | 20/20 | 20/20 | 20/20 |
| GIF | 8/8 | 8/8 | 8/8 |
| BMP | 1/1 | 1/1 | 1/1 |

Of 3,251 files that are no pictures, such as programs, fonts, archives and documents, none was taken for one.

## Healthy files, and files damaged beyond hope

1,347 healthy files from installed programs were given to `repair`: 602 PNG, 496 JPEG, 221 GIF and 28 BMP.
1,343 of them stayed the same byte for byte. Four had something behind the end of the picture, which was left out and
reported, and nothing else.

20,000 small files of each type were damaged wildly (`tools/fuzz_repair.py`): bytes added, written over and cut
out at one to five places, most of them close to where the parts of the file begin. None of them made NeedFix
crash, and none was wrongly called verified.
