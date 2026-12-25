# NeedFix

[Türkçe](README.tr.md)

NeedFix takes an image file whose bytes have been mixed with junk, works out
what kind of file it is, finds the damage and repairs it. The idea comes from a CTF
challenge that had to be solved by deleting junk bytes by hand in a hex editor.

**Status:** early development. NeedFix repairs PNG, JPEG, GIF and BMP files with a damaged
header and junk inside. Where there is too much junk, it asks you which deletion is right.

![The repair screen: a half unpacked picture, deletions to choose from, and the bytes](docs/images/ekran.jpg)

## Principles

- A byte is never treated as junk because of its value. A region is junk only
  if removing it repairs the structure of the file.
- The input file is never modified.
- A result that cannot be proven is never reported as verified.

## Roadmap

| Version | Content |
|---|---|
| 0.1 | Project skeleton |
| 0.2 | `identify`: recognise the type of a damaged file |
| 0.3 | `corrupt`, `bench`: reproducible damage and measurements |
| 0.4 | `scan`: map the damage in a PNG file |
| 0.5 | `repair`: PNG files with little junk, proven by checksums |
| 0.6 | PNG files with much junk, guided by the picture |
| 0.7 | `ui`: a screen that asks about uncertain places; a faster search |
| 0.8 | JPEG repair, guided by the picture |
| 0.9 | The repair screen for JPEG files |
| 0.10 | GIF and BMP repair |
| 0.11 | The repair screen for GIF and BMP files |
| 0.12 | Whole folders, hidden data, and a page to drop a file on |
| 0.13 | What a file without its beginning was; PNG junk that repeats itself |

## Install

Requires Python 3.12 or newer.

```
pip install "needfix[ui] @ git+https://github.com/NGlory7/NeedFix"
```

Without the repair screen, write `needfix` instead of `needfix[ui]`, and Flask is not
installed. The command line and the screen speak Turkish.

## Use

`needfix identify FILE` recognises a PNG, JPEG, GIF or BMP file without looking
at its extension, even when its header is damaged:

```
> needfix identify bozuk
Tür   : PNG
Kanıt : güçlü
İmza  : 8/8, araya 3 çöp bayt girmiş
İzler : IHDR, IDAT, IEND
Önerilen ad : bozuk.png
```

It says that the signature is complete once 3 junk bytes are skipped, and lists
the structures found in the rest of the file. A better name is suggested if the
extension is missing or belongs to another type. The exit code is 0 when the type
is recognised, 3 when it is not, and 2 when the file cannot be read.

If the beginning of a file is gone, its end or its inner structure often still tells what it
was before the damage:

```
> needfix identify bozuk
Tür   : kesin değil; bozulmadan önce büyük olasılıkla PNG'ydi
İzler : IEND
Not   : dosyanın başı yok ya da çok bozuk, onarılamayabilir
Önerilen ad : bozuk.png
```

`repair` tries such a file as well, but only keeps a result that opens. Archives, documents and
text are named as what they are. A BMP without its header leaves no traces.

`needfix repair FILE` repairs a PNG, JPEG, GIF or BMP file and writes the result to a new
file:

```
> needfix repair bozuk
Tür     : PNG (imza 5/8, 3 bayt değişmiş veya eksik)
Silinen : 2 yerde 22 bayt (kesin 2)
Değişen : 3 yerde 3 bayt
Sonuç   : DOĞRULANDI, 4/4 sağlama toplamı tutuyor
Çıktı   : bozuk.fixed.png
```

Here 22 bytes were deleted in 2 places and 3 bytes of the header were restored. The
result (`Sonuç`) is one of these:

| Result | Meaning | Exit code |
|---|---|---|
| DOĞRULANDI (verified) | Every checksum is right and the picture opens | 0 |
| AÇILIYOR (opens) | The picture opens, but something could not be proven, such as a chunk that was left out. JPEG, GIF and BMP files never get more than this | 0 |
| KISMİ (partial) | Only a part of the picture opens or is in its place; the unsolved places are listed | 1 |
| BAŞARISIZ (failed) | Nothing of the picture opens; no file is written | 3 |

Most programs refuse a `KISMİ` PNG, GIF or BMP file, even if half of it is in order. So NeedFix writes
`<name>.preview.png` next to such a result: the part of the picture that opens, transparent
elsewhere. It is only there to be looked at and is not the repaired file.

A long deletion next to a chunk may take the remains of another damaged chunk with it,
such as a text that holds the answer. NeedFix then reports the place and does not call
the result verified.

Data behind the end of the picture is not copied, but its place and size are reported,
because it may be hidden there on purpose. `--report R.json` writes every single edit
as JSON, `--budget 120` allows a longer search than 60 seconds, and `--jobs 4` limits
the number of processes.

### PNG files

Up to two pieces of junk in a chunk are found with its checksum alone. For more, NeedFix
unpacks the picture step by step: behind junk the rows turn into noise, so it looks for
the deletions that calm the picture. The checksum of the picture data proves the result.

Known limits:

- Many pieces of junk in one chunk are often not solved completely, see the measurement
  below. Most PNG files keep the whole picture in one chunk.
- Two pieces closer to each other than a few hundred bytes can rarely be found by looking at
  the picture, on the screen neither.
- More than two pieces in a chunk are not found for interlaced pictures and for 16 bits per
  colour, but can be deleted by hand on the screen. Pieces longer than 64 bytes are only
  found if at most two are left.
- Junk inside the length, the name or the checksum of a chunk, together with more pieces in
  the same chunk, may be impossible to solve even by hand.

### JPEG files

A JPEG file has no checksum, so nothing proves a repair, and a damaged one mostly opens, too:
behind a piece of junk the picture goes on, but it has moved and its colours are off. NeedFix
uses exactly that. It looks for rows that fit better to the row above when they are moved or
recoloured, tries the deletions around that place, and takes the one whose picture fits best.

```
> needfix repair bozuk
Tür     : JPEG (imza 9/10, 1 bayt değişmiş veya eksik)
Silinen : 5 yerde 76 bayt (kesin 1, olası 4)
Değişen : 1 yerde 1 bayt
Sonuç   : AÇILIYOR, ama her şeyi kanıtlayan bir sağlama toplamı yok
Çıktı   : bozuk.fixed.jpg
```

`AÇILIYOR` means that the file has exactly the blocks that its picture needs. If blocks are
missing or left over, the result is `KISMİ`, even though the file opens. It is `KISMİ`, too,
if the time was up, or if a damaged file has places left that look suspicious. If a file looks
healthy, nothing is deleted without very clear signs, and suspicious places are only listed.

Known limits:

- The number of blocks may be right by chance although the picture is not. So have a look at
  the repaired picture, and at the places that are listed as suspicious.
- The repaired picture may differ in a few small blocks around every piece of junk. A file
  comes back byte for byte only now and then.
- Junk that neither moves the picture nor changes its colours visibly is not found.
- Junk in the first row, in plain areas and at the start of a row is hard to notice.
- Progressive JPEG files get their header repaired, but their picture is left as it is.
  NeedFix says so, and the repair screen cannot help with them either.
- In files with restart markers after every few squares, the repair screen finds no choices,
  because there is too little to compare. Bytes can still be chosen by hand.
- Several pieces of junk inside one of the tables in the header cannot be solved.

### GIF and BMP files

Neither has a checksum, but both tell more than a JPEG. In a **BMP** file the size of the
picture says how many bytes there have to be. Behind a piece of junk the rows are shifted, and
exactly one row shows it, because it does not fit to the one above. NeedFix works out for every
place and length how much a deletion would help and takes those that help most and add up to
the surplus. Numbers in a damaged header are worked out again from each other.

In a **GIF** file the pixels come in blocks of equal length with that length in front. So the
place of the next length tells in which block the junk is and how much of it. Inside the block
most deletions lead to impossible codes. Among the others NeedFix takes the one whose picture
has the right number of pixels and is the smoothest. All pictures of an animation are repaired.

`AÇILIYOR` means for both that the size of the picture is exactly right. If bytes are left over
for which no place was found, or a picture had to be left out, the result is `KISMİ`. Files that
are healthy already are not changed; only data behind their end is left out and reported.

Known limits:

- The size may be right although a part of the picture is shifted by a few pixels. So have a
  look at the repaired picture.
- Deletions may be a byte or two off where junk and picture look alike. This is hardly ever
  visible, but the file is then not the same byte for byte.
- Junk among the colours of a GIF is hard to place, so some colours may stay wrong. On the
  repair screen, click at a wrong colour to see others.
- In drawings and screenshots saved as BMP, a few bytes of junk in a plain area leave hardly any
  trace. About a third of such pieces are not found or put at a wrong place.
- Pieces longer than 64 bytes are only found if there is no other junk in the picture of a BMP,
  and not at all in a GIF.
- Compressed BMP files, those with the 12-byte header of OS/2, and GIF files whose blocks have
  different lengths get only their header repaired, or nothing at all.

### Whole folders and hidden data

`needfix repair FOLDER` repairs every picture in a folder, but not in the folders within it:

```
> needfix repair ctf
bozuk: PNG, DOĞRULANDI -> bozuk.fixed.png
ekran.dat: BMP, AÇILIYOR -> ekran.dat.fixed.bmp; arkasında bir ZIP arşivi (yazmak için: --extra)
kedi.jpg: JPEG, sağlam
notlar.txt: resim değil

Toplam: 2 dosya onarıldı, 1 sağlam, 1 resim değil
```

The name of a result holds the whole name of the file, so `a.png` and `a.dat` do not get mixed up.
`-o` names another folder for the results. Files that were repaired before are skipped unless
you add `--force`, and one that cannot be read does not stop the others. With `--report` the
results of all files go into one JSON file. The exit code is 0 if all pictures open that were
looked at now, 1 if one does not, and 3 if there is none.

If something was hidden behind the end of a picture, NeedFix says what it seems to be: an
archive, a document, another picture, text, or data of an unknown type. With `--extra` it is
written to `<name>.extra.zip` or the like; the repair screen offers it after saving. Less than 65 bytes of an unknown type count as junk.

### The repair screen

`needfix ui FILE` opens the repair of a file in the browser. NeedFix first tries alone, for up
to 20 seconds (`--budget`). For every piece of junk that is left it shows where the picture
breaks, offers a few deletions together with their results, and asks:

- Choose the one where the picture goes on properly.
- If the picture breaks somewhere else, click there, and NeedFix searches around that place.
- If nothing fits, choose the bytes yourself in the table below.
- Undo a wrong deletion, or put it back with its mark beside the picture.

`needfix ui` without a file opens a page on which you can drop one, or choose it. Browsers do not
tell where such a file comes from, so the result is saved like a download. From the repair, "Başka
dosya" leads back to that page.

In a PNG file, NeedFix deletes clear cases itself, and the checksum finds the last one or two
pieces and proves the result. For interlaced pictures and 16 bits per colour there are no
suggestions, only the choice by hand.

In a JPEG file nothing proves the result. Behind a piece of junk the picture goes on, but it
has moved by a few squares or its colours are off. Click exactly where that begins, and
compare the choices with the first tile, which shows the picture as it is now. The top of the
page tells how many squares are too many or missing. When their number is right, NeedFix asks
whether anything still looks wrong, because only you can see that.

![A JPEG file on the screen: the marked spot, and the choices next to the picture as it is](docs/images/ekran-jpeg.jpg)

In a GIF or BMP file the number of bytes too many is known, and NeedFix finds a place for each of
them. So the picture is whole, but a part of it may be shifted, or its colours may be wrong.
Click there. Every choice is a whole solution that spreads the deletions differently. The
pictures of an animation are shown one at a time, with buttons below to go through them.

Everything can be done with the keyboard.

The screen runs on your computer only: it sends nothing to the internet, loads nothing from
elsewhere, and does not answer without the secret key in its address. The input file stays
as it is; the result is written to `<name>.fixed.png` (or `.jpg`, `.gif`, `.bmp`) when you save it.
Ctrl+C in the terminal closes the screen.

`needfix scan FILE` shows which parts of a file are damaged and, where the file reveals it, how
many bytes too many they hold:

```
> needfix scan bozuk
Tür      : PNG (imza 7/8, 1 bayt değişmiş veya eksik)
Parçalar : 1/3 sağlam

  0x00000000  imza        bozuk, fazlalık bilinmiyor
  0x00000008  IHDR        bozuk, baytlar değişmiş
  0x00000021  IDAT #1     bozuk, 74 fazla bayt

Önce bakılacak yerler (kanıt değil, ipucu):
  0x00006B83  17 bayt, 9B tekrarı
```

Repeated bytes in damaged chunks are listed as hints, never as proof. Add
`--report R.json` for JSON output and `--type png` to skip recognition. The exit
code is 0 when everything is healthy, 1 when it is not or cannot be checked, and
3 when the type is not recognised.

Known limits:

- A chunk whose name is split by junk is shown as `tanınmayan` (unknown). If the
  chunk before it is damaged too, both are shown as one and the surplus is too large.
- Only the order of the header chunk and the checksums are verified, not the picture
  itself. A PNG with a whole `IDAT` chunk missing is still reported as healthy.
- In a JPEG file the segments and the number of blocks are checked. Junk that only changes
  colours is not noticed here, but `repair` looks for it.
- In a GIF file the number of pixels is checked, and in a BMP file the size. Bytes that were
  overwritten are not noticed.

`needfix corrupt FILE --seed N` damages a healthy file on purpose. It writes
`<name>.corrupt` without an image extension, plus a `.truth.json` file that
records every change. The same seed always gives the same damage; `--header` also
overwrites 1 to 4 of the first 10 bytes.

`needfix bench FOLDER` damages every image in a folder (10 insertions of 4 to 20
bytes and a damaged header, once per kind of junk) and reports how many are still
recognised.

With `--repair` it measures the repair instead. `--count` sets the number of
insertions and `--limit` the number of files. JPEG, GIF and BMP files are also compared by what
is seen: how many pictures are at least 95 % right. `--as gif --size 420` turns every image into
a GIF of at most 420 pixels first; `png` and `bmp` work as well.

### Measured repair

100 random PNG files of 5 KB to 2 MB below `C:/Windows/SystemApps` on one Windows 11
computer, 2026-12-23, seed 1, damaged header, junk of 4-20 bytes. Counted are files
that came back byte for byte:

| Insertions per file | Random bytes | One byte repeated | Pattern repeated | Wrongly verified |
|---|---|---|---|---|
| 1 | 100/100 | 100/100 | 100/100 | 0 |
| 2 | 100/100 | 100/100 | 100/100 | 0 |
| 3 | 17/23 | 22/23 | 21/23 | 0 |
| 4 | 6/10 | 8/10 | 7/10 | 0 |
| 6 | 4/10 | 8/10 | 7/10 | 0 |
| 10 | 2/10 | 6/10 | 5/10 | 0 |

Junk that repeats itself, whatever its bytes are, hardly ever occurs in compressed data. So all of
it is tried at once, and the checksum decides. The rows from 3 insertions on were measured with
that on 2026-12-25, with a smaller sample.

Every file got one process and 60 seconds; `repair` uses up to 8 processes. The settings of
the search were chosen with files from the same folder, so expect less on other pictures.

Most of these pictures are small icons. Photos tell more to someone who looks at them. On the
same computer, 8 photos below `C:/Windows/Web` were turned into PNG files of at most 420
pixels (about 100 KB, one chunk; `bench --as-png 420`, seed 2, 8 processes and 60 s each; before
junk that repeats itself was tried at once):

| Insertions per file | Random bytes | One byte repeated | Pattern repeated | Wrongly verified |
|---|---|---|---|---|
| 3 | 8/8 | 7/8 | 7/8 | 0 |
| 6 | 1/8 | 6/8 | 4/8 | 0 |
| 10 | 2/8 | 2/8 | 3/8 | 0 |

The repair screen was tried on 24 files of this size: 12 photos, damaged at random twice,
with ten pieces of junk each. A simulated person who always chooses the picture that goes on
properly finished 15 of them, with 8 questions per file and about one second of waiting per
question on average. In most of the others, two pieces were less than 500 bytes apart.

JPEG files are judged by what is seen, because they seldom come back byte for byte. Counted
are pictures that are at least 95 % right, on the same computer on 2026-12-24 with seed 1, a
damaged header, junk of 4-20 bytes, 8 processes and 60 seconds for each file. Every picture
was damaged once with each of the three kinds of junk:

| Insertions per file | 17 photos of 700 pixels | 12 other JPEG files of 20-500 KB | Typical time |
|---|---|---|---|
| 1 | 49/51 | 33/36 | 5-7 s |
| 3 | 43/51 | 29/36 | 8-11 s |
| 10 | 28/51 | 13/36 | 15 s |

None of 275 healthy JPEG files from installed programs was changed. When a repair of these
damaged files ended with `AÇILIYOR`, the picture was right in 116 of 122 cases (one file per
process, up to 100 s). The rules were chosen with pictures from the same sets, so expect less
on others. Drawings with stripes or small text do worse than photos: with one piece of junk, a
few of them looked worse after the repair.

On the repair screen, more of them can be saved. A simulated person pointed roughly at the
first place that looked wrong, at most three times, and took the choice with which the picture
was right for the longest stretch (`tools/try_screen.py`, 2026-12-24, seed 1, 20 seconds
alone, 5 processes for each file):

| Files | Insertions per file | Nearly right alone | With the screen | Clicks per file | Wait after a click |
|---|---|---|---|---|---|
| 12 JPEG files of 20-500 KB | 3 | 27/36 | 34/36 | 0.8 | 2 s |
| The same files | 10 | 10/36 | 31/36 | 2.9 | 2 s |
| 10 photos of 700 pixels | 10 | 16/30 | 23/30 | 3.6 | 3 s |

This person knew the original picture. You do not, so expect less. Most of the files that were
left had several pieces of junk within one row.

GIF and BMP files are judged by what is seen, too. 34 photos were turned into files of
at most 420 pixels (`bench --as`, 2026-12-25, seed 1, a damaged header, junk of 4-20 bytes, 60
seconds for each file). The real files are 31 different GIF files of
3-400 KB from installed programs, most of them small drawings and animations.

| Insertions per file | Photos as BMP | Photos as GIF | Real GIF files |
|---|---|---|---|
| 1 | 101/102 | 102/102 | 88/93 |
| 3 | 101/102 | 101/102 | 78/93 |
| 10 | 93/102 | 90/102 | 49/93 |

A BMP file took up to 4 seconds and a GIF file mostly 1 to 10, both with a single process. Of
243 real GIF files that ended with `AÇILIYOR`, 214 were right. None of 369 healthy GIF and 234
healthy BMP files lost anything but 9 bytes behind the end of one of them. The rules were
chosen with pictures from the same sets, so expect less on others.

The repair screen was tried with them as well. A simulated person looked at the pictures with junk
in them, pointed roughly at the first place that looked wrong, at most three times for each file,
and took the choice that looked best around it (`tools/try_screen.py --type gif`, 2026-12-25, seed
1, 20 seconds alone, one process for each file):

| Files | Insertions per file | Nearly right alone | With the screen | Clicks per file | Wait after a click |
|---|---|---|---|---|---|
| 23 real GIF files of 5-400 KB | 3 | 64/69 | 68/69 | 0.1 | 1 s |
| The same files | 10 | 48/69 | 51/69 | 0.7 | 1 s |
| 34 photos as GIF | 10 | 89/102 | 90/102 | 0.4 | 3 s |
| 34 photos as BMP | 10 | 98/102 | 101/102 | 0.1 | 2 s |

With little junk, most of what goes wrong in real GIF files are the colours, and those are quickly
put right. With much junk in a small file the screen seldom helps.

### Measured recognition

Images of 5 KB to 2 MB below `C:/Windows/SystemApps` on one Windows 11 machine,
2026-12-22, seed 1:

| Type | Files | Random bytes | One repeated byte | Repeated pattern |
|---|---|---|---|---|
| PNG | 493 | 493/493 | 493/493 | 493/493 |
| JPEG | 20 | 20/20 | 20/20 | 20/20 |
| GIF | 8 | 8/8 | 8/8 | 8/8 |
| BMP | 1 | 1/1 | 1/1 | 1/1 |

This measures type recognition, not repair, and comes from a single source of
images. ZIP, PDF, MP3, icon and similar files are not mistaken for an image inside
them, but an unknown kind of container that starts with a whole image can be.

## Develop

```
pip install -e ".[dev,ui]"
ruff check . && ruff format --check . && mypy && pytest
```

Design and plans live in [docs/superpowers](docs/superpowers).

## License

[MIT](LICENSE)
