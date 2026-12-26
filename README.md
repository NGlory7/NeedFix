# NeedFix

[Türkçe](README.tr.md)

NeedFix repairs PNG, JPEG, GIF and BMP files with a damaged header and junk bytes inside. It works
out what kind of file it is, finds the junk, deletes it and brings the picture back. Where there is
too much of it, it shows you the picture and asks.

The idea comes from a CTF challenge that had to be solved by deleting junk bytes by hand in a hex
editor.

![The repair screen: a picture that is mostly unpacked, deletions to choose from, and the bytes](docs/images/ekran.jpg)

- A byte is never treated as junk because of its value. A region is junk only if removing it repairs
  the structure of the file or the picture.
- The input file is never modified.
- A result that cannot be proven is never reported as verified.

## Install

Requires Python 3.12 or newer. On Windows:

```
py -m pip install "needfix[ui] @ https://github.com/NGlory7/NeedFix/archive/refs/heads/main.zip"
```

On Linux and macOS, write `python3` instead of `py`. If the system refuses to install it, use a virtual
environment. Without the repair screen, write `needfix` instead of `needfix[ui]`, and Flask is not
installed.

If your terminal does not find the `needfix` command afterwards, write `py -m needfix` instead, for
example `py -m needfix repair bozuk`. The commands and the screen speak Turkish.

## Repair a file

```
> needfix repair bozuk
Tür     : PNG (imza 5/8, 3 bayt değişmiş veya eksik)
Silinen : 2 yerde 22 bayt (kesin 2)
Değişen : 3 yerde 3 bayt
Sonuç   : DOĞRULANDI, 4/4 sağlama toplamı tutuyor
Çıktı   : bozuk.fixed.png
```

The file needs no extension. Here 22 bytes were deleted in 2 places, 3 bytes of the header were
restored, and all 4 checksums prove the result (`Sonuç`), which is one of these:

| Result | Meaning |
|---|---|
| DOĞRULANDI (verified) | Every checksum is right and the picture opens |
| AÇILIYOR (opens) | The picture opens, but nothing proves that it is right. JPEG, GIF and BMP files never get more than this, so have a look at them |
| KISMİ (partial) | Only a part of the picture could be saved. The rest is listed, and `<name>.preview.png` shows what there is |
| BAŞARISIZ (failed) | Nothing of the picture opens; no file is written |

## Choose for yourself

```
> needfix ui bozuk
```

opens the repair in your browser. It shows where the picture breaks, and offers a few deletions with
their results: choose the one where the picture goes on properly. You can point at another place,
choose the bytes by hand, and take everything back. Without a file name, the page lets you drop a
file. It runs on your computer only and sends nothing to the internet.

## All commands

| Command | What it does |
|---|---|
| `needfix identify FILE` | Tells what a file is, or was before the damage, and a name with the right extension |
| `needfix scan FILE` | Lists the damaged parts, and how many bytes too many they hold |
| `needfix repair FILE` | Repairs a file. `--extra` also saves what was hidden behind the picture |
| `needfix repair FOLDER` | Repairs every picture in a folder |
| `needfix ui [FILE]` | Opens the repair screen |
| `needfix corrupt FILE --seed N` | Damages a healthy file on purpose, to try all this |
| `needfix bench FOLDER` | Measures how often the type is recognised or, with `--repair`, how often a repair works |

The [guide](docs/guide.md) describes them with all options, exit codes and the JSON reports. From
version 1.0 on, these only change with a new main version.

## How often it works

Healthy pictures were damaged with a wrong header and junk of 4 to 20 bytes at random places, and
repaired without any help. A PNG counts if it came back byte for byte, all others if at least 95 % of the
picture is right:

| Type | 1 piece | 3 pieces | 10 pieces |
|---|---|---|---|
| PNG | 300/300 | 279/300 (93 %) | 50/90 (56 %) |
| JPEG | 79/87 (91 %) | 65/87 (75 %) | 22/87 (25 %) |
| GIF | 90/90 | 86/90 (96 %) | 63/90 (70 %) |
| BMP | 88/90 (98 %) | 88/90 (98 %) | 76/90 (84 %) |

These are pictures that were never used while NeedFix was written. The GIF and BMP files were made from JPEG
and PNG files. No damaged file was ever called verified without being right.

- For a PNG with ten pieces, it matters what the junk is: with random bytes only 3 of 30 came back, with
  junk that repeats itself 47 of 60.
- The repair screen helps most with JPEG files that hold much junk: in 36 tries with 12 other files and ten
  pieces, 29 results were right instead of 5. A program that knew the right picture did the choosing there, so
  expect less.

All measurements are in [measurements.md](docs/measurements.md).

## Limits

- With much junk in a small file, two pieces are often too close to each other to be told apart, on
  the screen neither. Photos do better than drawings and icons.
- The picture of a **progressive** JPEG file, and compressed BMP files, are not repaired, only their headers.
- If a byte in the header was written over, NeedFix works it out from the rest of the file. That is not
  possible for the tables that many JPEG files hold for their own picture only.
- A result that is not verified may be shifted by a few pixels, or a few colours may be wrong.

There is more about each type in the [guide](docs/guide.md).

## Develop

```
pip install -e ".[dev,ui]"
ruff check . && ruff format --check . && mypy && pytest
```

What changed in which version is in the [changelog](CHANGELOG.md). The design and the plans (in Turkish)
are in [docs/superpowers](docs/superpowers).

## License

[MIT](LICENSE)
