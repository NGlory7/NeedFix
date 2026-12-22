# NeedFix

[Türkçe](README.tr.md)

NeedFix takes an image file whose bytes have been mixed with junk, works out
what kind of file it is, and finds the damage. The idea comes from a CTF
challenge that had to be solved by deleting junk bytes by hand in a hex editor.

**Status:** early development. NeedFix does not repair files yet.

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
| 0.5 | PNG repair |
| 0.6 | JPEG repair |
| 0.7 | GIF and BMP repair |
| 0.8 | Review screen for uncertain regions |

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

`needfix corrupt FILE --seed N` damages a healthy file on purpose. It writes
`<name>.corrupt` without an image extension, plus a `.truth.json` file that
records every change. The same seed always gives the same damage; `--header` also
overwrites 1 to 4 of the first 10 bytes.

`needfix bench FOLDER` damages every image in a folder (10 insertions of 4 to 20
bytes and a damaged header, once per kind of junk) and reports how many are still
recognised.

### Measured recognition

Images of 5 KB to 2 MB below `C:/Windows/SystemApps` on one Windows 11 machine,
2026-12-22, seed 1:

| Type | Files | Random bytes | One repeated byte | Repeated pattern |
|---|---|---|---|---|
| PNG | 493 | 493/493 | 493/493 | 493/493 |
| JPEG | 20 | 20/20 | 20/20 | 20/20 |
| GIF | 8 | 8/8 | 8/8 | 7/8 |
| BMP | 1 | 1/1 | 1/1 | 1/1 |

This measures type recognition, not repair, and comes from a single source of
images. An icon or archive that starts with a whole PNG is reported as PNG.

## Develop

```
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
```

Design and plans live in [docs/superpowers](docs/superpowers).

## License

[MIT](LICENSE)
