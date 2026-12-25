# Guide

[Türkçe](guide.tr.md) · [Back to the start](../README.md)

What every command does, what its results mean, and where it ends. How often it works is in
[measurements.md](measurements.md). The commands and the screen speak Turkish.

- [Recognise a file](#recognise-a-file)
- [Repair a file](#repair-a-file): [PNG](#png-files), [JPEG](#jpeg-files),
  [GIF and BMP](#gif-and-bmp-files), [folders and hidden data](#whole-folders-and-hidden-data)
- [The repair screen](#the-repair-screen)
- [See the damage](#see-the-damage)
- [Damage files and measure](#damage-files-and-measure)
- [JSON reports](#json-reports)

## Recognise a file

`needfix identify FILE` recognises a PNG, JPEG, GIF or BMP file without looking at its extension,
even when its header is damaged:

```
> needfix identify bozuk
Tür   : PNG
Kanıt : güçlü
İmza  : 8/8, araya 3 çöp bayt girmiş
İzler : IHDR, IDAT, IEND
Önerilen ad : bozuk.png
```

It says that the signature is complete once 3 junk bytes are skipped, and lists the structures
found in the rest of the file. A better name is suggested if the extension is missing or belongs
to another type. The exit code is 0 when the type is recognised, 3 when it is not, and 2 when the
file cannot be read.

If the beginning of a file is gone, its end or its inner structure often still tells what it was
before the damage:

```
> needfix identify bozuk
Tür   : kesin değil; bozulmadan önce büyük olasılıkla PNG'ydi
İzler : IEND
Not   : dosyanın başı yok ya da çok bozuk, onarılamayabilir
Önerilen ad : bozuk.png
```

`repair` tries such a file as well, but only keeps a result that opens. Archives, documents and
text are named as what they are. A BMP without its header leaves no traces.

An unknown kind of container that starts with a whole image can be mistaken for that image.

## Repair a file

`needfix repair FILE` writes the repaired picture to a new file:

```
> needfix repair bozuk
Tür     : PNG (imza 5/8, 3 bayt değişmiş veya eksik)
Silinen : 2 yerde 22 bayt (kesin 2)
Değişen : 3 yerde 3 bayt
Sonuç   : DOĞRULANDI, 4/4 sağlama toplamı tutuyor
Çıktı   : bozuk.fixed.png
```

Here 22 bytes were deleted in 2 places and 3 bytes of the header were restored. The result
(`Sonuç`) is one of these:

| Result | Meaning | Exit code |
|---|---|---|
| DOĞRULANDI (verified) | Every checksum is right and the picture opens | 0 |
| AÇILIYOR (opens) | The picture opens, but something could not be proven, such as a chunk that was left out. JPEG, GIF and BMP files never get more than this | 0 |
| KISMİ (partial) | Only a part of the picture opens or is in its place; the unsolved places are listed | 1 |
| BAŞARISIZ (failed) | Nothing of the picture opens; no file is written | 3 |

Most programs refuse a `KISMİ` PNG, GIF or BMP file, even if half of it is in order. So NeedFix
writes `<name>.preview.png` next to such a result: the part of the picture that opens, transparent
elsewhere. It is only there to be looked at and is not the repaired file.

Junk is not all that can be wrong. If a byte in the header was **written over**, such as one of the
width, NeedFix works it out again from the rest of the file, but only if the rest speaks against
it. Files that are merely unusual stay as they are.

Data behind the end of the picture is not copied, but its place and size are reported, because it
may be hidden there on purpose. Files of more than 50 MB and pictures of more than 100 megapixels are
refused.

| Option | Meaning |
|---|---|
| `-o OUT` | another name or folder for the result |
| `--extra` | write what was hidden behind the picture to a file of its own |
| `--budget 120` | search for up to 120 seconds instead of 60 |
| `--jobs 4` | use at most 4 processes instead of 8 |
| `--type png` | do not guess the type |
| `--report R.json` | write [every single edit as JSON](#json-reports) |
| `--force` | write over files that exist |

### PNG files

Up to two pieces of junk in a chunk are found with its checksum alone. For more, NeedFix unpacks
the picture step by step: behind junk the rows turn into noise, so it looks for the deletions that
calm the picture. Junk that repeats itself, whatever its bytes are, hardly ever occurs in
compressed data, so all of it is tried at once before. The checksum of the picture data proves the
result.

A long deletion next to a chunk may take the remains of another damaged chunk with it, such as a
text that holds the answer. NeedFix then reports the place and does not call the result verified.

Known limits:

- Many pieces of junk in one chunk are often not solved completely. Most PNG files keep the whole
  picture in one chunk.
- Two pieces closer to each other than a few hundred bytes can rarely be found by looking at the
  picture, on the screen neither.
- More than two pieces in a chunk are not found for interlaced pictures and for 16 bits per colour,
  but can be deleted by hand on the screen. Pieces longer than 64 bytes are only found if at most
  two are left.
- Junk inside the length, the name or the checksum of a chunk, together with more pieces in the
  same chunk, may be impossible to solve even by hand.

### JPEG files

A JPEG file has no checksum, so nothing proves a repair, and a damaged one mostly opens, too:
behind a piece of junk the picture goes on, but it has moved and its colours are off. NeedFix uses
exactly that. It looks for rows that fit better to the row above when they are moved or
recoloured, tries the deletions around that place, and takes the one whose picture fits best.

```
> needfix repair bozuk
Tür     : JPEG (imza 9/10, 1 bayt değişmiş veya eksik)
Silinen : 5 yerde 76 bayt (kesin 1, olası 4)
Değişen : 1 yerde 1 bayt
Sonuç   : AÇILIYOR, ama her şeyi kanıtlayan bir sağlama toplamı yok
Çıktı   : bozuk.fixed.jpg
```

`AÇILIYOR` means that the file has exactly the blocks that its picture needs. If blocks are missing
or left over, the result is `KISMİ`, even though the file opens. It is `KISMİ`, too, if the time
was up, or if a damaged file has places left that look suspicious. If a file looks healthy, nothing
is deleted without very clear signs, and suspicious places are only listed.

Known limits:

- The number of blocks may be right by chance although the picture is not. So have a look at the
  repaired picture, and at the places that are listed as suspicious.
- The repaired picture may differ in a few small blocks around every piece of junk. A file comes
  back byte for byte only now and then.
- Junk that neither moves the picture nor changes its colours visibly is not found.
- Junk in the first row, in plain areas and at the start of a row is hard to notice.
- A byte that was written over inside a **table of the header** is only set right if the file uses
  the tables that the standard suggests. Many cameras and programs calculate their own for every
  picture, and nothing tells what stood there.
- Several pieces of junk inside one of these tables cannot be solved.
- Progressive JPEG files get their header repaired, but their picture is left as it is. NeedFix says
  so, and the repair screen cannot help with them either.
- In files with restart markers after every few squares, the repair screen finds no choices, because
  there is too little to compare. Bytes can still be chosen by hand.

### GIF and BMP files

Neither has a checksum, but both tell more than a JPEG. In a **BMP** file the size of the picture
says how many bytes there have to be. Behind a piece of junk the rows are shifted, and exactly one
row shows it, because it does not fit to the one above. NeedFix works out for every place and
length how much a deletion would help and takes those that help most and add up to the surplus.
Numbers in a damaged header are worked out again from each other.

In a **GIF** file the pixels come in blocks of equal length with that length in front. So the place
of the next length tells in which block the junk is and how much of it. Inside the block most
deletions lead to impossible codes. Among the others NeedFix takes the one whose picture has the
right number of pixels and is the smoothest. All pictures of an animation are repaired.

`AÇILIYOR` means for both that the size of the picture is exactly right. If bytes are left over for
which no place was found, or a picture had to be left out, the result is `KISMİ`. Files that are
healthy already are not changed; only data behind their end is left out and reported.

Known limits:

- The size may be right although a part of the picture is shifted by a few pixels. So have a look at
  the repaired picture.
- Deletions may be a byte or two off where junk and picture look alike. This is hardly ever visible,
  but the file is then not the same byte for byte.
- Junk among the colours of a GIF is hard to place, so some colours may stay wrong. On the repair
  screen, click at a wrong colour to see others.
- In drawings and screenshots saved as BMP, a few bytes of junk in a plain area leave hardly any
  trace. About a third of such pieces are not found or put at a wrong place.
- Pieces longer than 64 bytes are only found if there is no other junk in the picture of a BMP, and
  not at all in a GIF.
- Compressed BMP files, those with the 12-byte header of OS/2, and GIF files whose blocks have
  different lengths get only their header repaired, or nothing at all.
- Some numbers of a GIF header cannot be known if they were written over, such as the place of a
  small picture on a larger screen.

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
`-o` names another folder for the results. Files that were repaired before are skipped unless you
add `--force`, and one that cannot be read does not stop the others. With `--report` the results of
all files go into one JSON file. The exit code is 0 if all pictures open that were looked at now, 1
if one does not, and 3 if there is none.

If something was hidden behind the end of a picture, NeedFix says what it seems to be: an archive, a
document, another picture, text, or data of an unknown type. With `--extra` it is written to
`<name>.extra.zip` or the like; the repair screen offers it after saving. Less than 65 bytes of an
unknown type count as junk.

## The repair screen

`needfix ui FILE` opens the repair of a file in the browser. NeedFix first tries alone, for up to 20
seconds (`--budget`). For every piece of junk that is left it shows where the picture breaks, offers
a few deletions together with their results, and asks:

- Choose the one where the picture goes on properly.
- If the picture breaks somewhere else, click there, and NeedFix searches around that place.
- If nothing fits, choose the bytes yourself in the table below.
- Undo a wrong deletion, or put it back with its mark beside the picture.

`needfix ui` without a file opens a page on which you can drop one, or choose it. Browsers do not
tell where such a file comes from, so the result is saved like a download. From the repair, "Başka
dosya" leads back to that page.

In a **PNG** file, NeedFix deletes clear cases itself, and the checksum finds the last one or two
pieces and proves the result. For interlaced pictures and 16 bits per colour there are no
suggestions, only the choice by hand.

In a **JPEG** file nothing proves the result. Behind a piece of junk the picture goes on, but it has
moved by a few squares or its colours are off. Click exactly where that begins, and compare the
choices with the first tile, which shows the picture as it is now. The top of the page tells how
many squares are too many or missing. When their number is right, NeedFix asks whether anything
still looks wrong, because only you can see that.

![A JPEG file on the screen: the marked spot, and the choices next to the picture as it is](images/ekran-jpeg.jpg)

In a **GIF or BMP** file the number of bytes too many is known, and NeedFix finds a place for each
of them. So the picture is whole, but a part of it may be shifted, or its colours may be wrong.
Click there. Every choice is a whole solution that spreads the deletions differently. The pictures
of an animation are shown one at a time, with buttons below to go through them.

Everything can be done with the keyboard.

The screen runs on your computer only. It sends nothing to the internet and loads nothing from
elsewhere. Its address holds a secret key: without it, other programs on your computer get an empty
page and nothing about the file. The input file stays as it is; the result is written to
`<name>.fixed.png` (or `.jpg`, `.gif`, `.bmp`) when you save it. Ctrl+C in the terminal closes the
screen.

## See the damage

`needfix scan FILE` shows which parts of a file are damaged and, where the file reveals it, how many
bytes too many they hold:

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

Repeated bytes in damaged chunks are listed as hints, never as proof. Add `--report R.json` for JSON
output and `--type png` to skip recognition. The exit code is 0 when everything is healthy, 1 when
it is not or cannot be checked, and 3 when the type is not recognised.

Known limits:

- A chunk whose name is split by junk is shown as `tanınmayan` (unknown). If the chunk before it is
  damaged too, both are shown as one and the surplus is too large.
- Only the order of the header chunk and the checksums are verified, not the picture itself. A PNG
  with a whole `IDAT` chunk missing is still reported as healthy.
- In a JPEG file the segments and the number of blocks are checked. Junk that only changes colours is
  not noticed here, but `repair` looks for it.
- In a GIF file the number of pixels is checked, and in a BMP file the size. Bytes that were
  overwritten are not noticed.

## Damage files and measure

`needfix corrupt FILE --seed N` damages a healthy file on purpose. It writes `<name>.corrupt`
without an image extension, plus a `.truth.json` file that records every change. The same seed
always gives the same damage; `--header` also overwrites 1 to 4 of the first 10 bytes.

`needfix bench FOLDER` damages every image in a folder (10 insertions of 4 to 20 bytes and a damaged
header, once per kind of junk) and reports how many are still recognised.

With `--repair` it measures the repair instead. `--count` sets the number of insertions and
`--limit` the number of files. JPEG, GIF and BMP files are also compared by what is seen: how many
pictures are at least 95 % right. `--as gif --size 420` turns every image into a GIF of at most 420
pixels first; `png` and `bmp` work as well.

## JSON reports

`--report R.json` writes what a command found. Every report has a `version`, now 1. Within a main
version of NeedFix, fields may be added, but none is renamed, removed or gets another meaning. All
offsets count bytes from the beginning of the **damaged** file, and `data` and `unit` are written as
hex digits.

**`repair`**

| Field | Meaning |
|---|---|
| `type` | `png`, `jpeg`, `gif`, `bmp`, or `null` if the file is none of them. Then only `version` and `type` are there |
| `outcome` | `verified`, `opens`, `partial` or `failed` |
| `checks_passed`, `checks_total` | How many checksums are right, and how many there are |
| `in_time` | `false` if the search ended because its time was up |
| `checked` | `false` if NeedFix could not look into every part, as in progressive JPEG files |
| `output`, `preview` | The files that were written, or `null` |
| `edits` | Every change: `kind` (`delete`, `insert` or `replace`), `offset`, `length`, `data` (the new bytes), `reason`, `evidence` (`certain` or `probable`), `state` |
| `unsolved` | The places that are still wrong: `label`, `offset`, `length` |
| `extra` | What was hidden behind the picture: `offset`, `length`, `type`, `output`; or `null` |

For a folder, the report is a list with one entry for each file. Such an entry also has `file`,
`problem` (why the file could not be read, or `null`) and `done` (`true` if it was repaired before
and skipped).

**`scan`**

| Field | Meaning |
|---|---|
| `type` | As above |
| `signature` | `expected` and `matched` bytes, and how many were `inserted` or `changed` |
| `complete` | Whether every part is there that the format needs |
| `checked` | Whether NeedFix could look into every part |
| `regions` | Every part of the file: `label`, `offset`, `length`, `healthy`, `surplus` (bytes too many, or `null` if unknown) |
| `hints` | Bytes that repeat themselves in damaged parts: `offset`, `length`, `unit` |

**`corrupt`** writes the seed, the name of the original, all `insertions` (`offset` in the damaged
file, `length`, `style`) and all `header_changes` (`offset`, `original`).
