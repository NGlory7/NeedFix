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

## Develop

```
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
```

Design and plans live in [docs/superpowers](docs/superpowers).

## License

[MIT](LICENSE)
