# NeedFix

[Türkçe](README.tr.md)

NeedFix takes an image file whose bytes have been mixed with junk, works out
what kind of file it is, finds the damage and repairs it. The idea comes from a CTF
challenge that had to be solved by deleting junk bytes by hand in a hex editor.

**Status:** early development. NeedFix repairs PNG files with a damaged header and a few
pieces of junk. The more junk there is, the more often the result is only partial.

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
| 0.7 | JPEG repair |
| 0.8 | GIF and BMP repair |
| 0.9 | Review screen for uncertain regions |

## Install

Requires Python 3.12 or newer.

```
pip install git+https://github.com/NGlory7/NeedFix
```

The command line speaks Turkish.

## Use

`needfix identify FILE` recognises a PNG, JPEG, GIF or BMP file without looking
at its extension, even when its header is damaged:

```
> needfix identify bozuk
Tür   : PNG
İmza  : 8/8, araya 3 çöp bayt girmiş
İzler : IHDR, IDAT, IEND
```

It says that the signature is complete once 3 junk bytes are skipped, and lists
the structures found in the rest of the file. The exit code is 0 when the type
is recognised, 3 when it is not, and 2 when the file cannot be read.

`needfix repair FILE` repairs a PNG file and writes the result to a new file:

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
| AÇILIYOR (opens) | The picture opens, but something could not be proven, such as a chunk that was left out | 0 |
| KISMİ (partial) | Only a part of the picture opens; the unsolved places are listed | 1 |
| BAŞARISIZ (failed) | Nothing of the picture opens; no file is written | 3 |

A long deletion next to a chunk may take the remains of another damaged chunk with it,
such as a text that holds the answer. NeedFix then reports the place and does not call
the result verified.

Data behind the end of the picture is not copied, but its place and size are reported,
because it may be hidden there on purpose. `--report R.json` writes every single edit
as JSON, `--budget 120` allows a longer search than 60 seconds, and `--jobs 4` limits
the number of processes.

Up to two pieces of junk in a chunk are found with its checksum alone. For more, NeedFix
unpacks the picture step by step: behind junk the rows turn into noise, so it looks for
the deletions that calm the picture. The checksum of the picture data proves the result.

Known limits:

- Many pieces of junk in one chunk are often not solved completely, see the measurement
  below. Most PNG files keep the whole picture in one chunk.
- More than two pieces in a chunk are not solved for interlaced pictures and for 16 bits
  per colour, and pieces longer than 64 bytes are only found if at most two are left.

`needfix scan FILE` shows which chunks of a PNG file are damaged and, where the
file reveals it, how many bytes too many they hold:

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
3 when the type is not recognised. JPEG, GIF and BMP are recognised, but their
structure is not checked yet.

Known limits:

- A chunk whose name is split by junk is shown as `tanınmayan` (unknown). If the
  chunk before it is damaged too, both are shown as one and the surplus is too large.
- Only the order of the header chunk and the checksums are verified, not the picture
  itself. A PNG with a whole `IDAT` chunk missing is still reported as healthy.

`needfix corrupt FILE --seed N` damages a healthy file on purpose. It writes
`<name>.corrupt` without an image extension, plus a `.truth.json` file that
records every change. The same seed always gives the same damage; `--header` also
overwrites 1 to 4 of the first 10 bytes.

`needfix bench FOLDER` damages every image in a folder (10 insertions of 4 to 20
bytes and a damaged header, once per kind of junk) and reports how many are still
recognised.

With `--repair` it measures the repair instead. `--count` sets the number of
insertions and `--limit` the number of files.

### Measured repair

100 random PNG files of 5 KB to 2 MB below `C:/Windows/SystemApps` on one Windows 11
computer, 2026-12-22, seed 1, damaged header, junk of 4-20 bytes. Counted are files
that came back byte for byte:

| Insertions per file | Random bytes | One byte repeated | Pattern repeated | Wrongly verified |
|---|---|---|---|---|
| 1 | 100/100 | 100/100 | 100/100 | 0 |
| 2 | 99/100 | 98/100 | 100/100 | 0 |
| 3 | 19/25 | 11/25 | 16/25 | 0 |
| 4 | 4/10 | 7/10 | 3/10 | 0 |
| 6 | 1/10 | 2/10 | 0/10 | 0 |
| 10 | 0/10 | 0/10 | 0/10 | 0 |

Every file got one process and 60 seconds; `repair` uses up to 8 processes. The three
failures with two insertions are single chunks of 1.7 to 1.9 MB. The settings of the search were chosen with
files from the same folder, so expect less on other pictures.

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
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
```

Design and plans live in [docs/superpowers](docs/superpowers).

## License

[MIT](LICENSE)
