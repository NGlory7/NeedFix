# Changelog

From version 1.0.0 on, the commands with their options, the exit codes, the names of the files
that are written and the fields of the JSON reports only change with a new main version.
Something may be added at any time. Every report says in `version` which format it has.

**Do not use 0.5.0 and 0.6.0.** They can call a wrong result verified. This was fixed in 0.6.1.

## 1.0.0 (2026-12-26)

The first version with stable commands.

- Bytes that were written over in the header of a BMP, GIF or JPEG file are set right, such as the
  size of the picture. Before, only added bytes were found there. BMP files with a wrong height,
  which hides a part of the picture, are repaired as well. Files that are only unusual stay as
  they are.
- A BMP file whose end is missing is a partial result now, and not a failed one.
- A partial PNG, GIF or BMP result comes with `<name>.preview.png`, which shows the part of the picture
  that opens. Most programs refuse the result itself. The repair screen offers the same after saving.
- Fixed: Ctrl+C while the processes of a search were starting could print an error of Python.
- Fixed: on Windows, a repair could wait for ever at its end if another process was just starting.
  This was rare, and is probably in all versions since 0.6.0.
- Fixed: a GIF file with much junk could be written with a size that is far too large, although the size
  of its picture was known.
- Fixed: a GIF picture was given up if something close to its beginning looked like its end.
- All JSON reports have a `version`, and repair reports have a `preview`.
- A guide to every command, and all measurements, repeated with pictures that were never used before,
  are in `docs`.

## 0.13.0 (2026-12-25)

- `identify` tells what a file without its beginning probably was, how strong the evidence is, and
  a name with the right extension. Archives, documents and text are called by their names.
- `repair` tries a type that is only probable, but keeps the result only if it opens.
- GIF files without their first bytes are recognised.
- Junk that repeats itself is left out of PNG files all at once, which solves more files with
  many pieces.

## 0.12.0 (2026-12-25)

- `repair FOLDER` repairs all pictures of a folder.
- What was hidden behind the end of a picture is named, and saved with `--extra`. (0.11.0 has
  both already, but does not mention them.)
- `ui` without a file opens a page to drop one on.
- Fixed: 1 of about 50,000 damaged BMP files ended with an error. 0.10.0 and 0.11.0 have it, too.

## 0.11.0 (2026-12-25)

- The repair screen for GIF and BMP files.

## 0.10.0 (2026-12-25)

- `scan` and `repair` for GIF and BMP files.
- `bench --as` turns pictures into another type first.
- Fixed: a repair could wait for ever when its time was up.

## 0.9.0 (2026-12-24)

- The repair screen for JPEG files.

## 0.8.0 (2026-12-24)

- `scan` and `repair` for JPEG files, guided by the picture.

## 0.7.0 (2026-12-23)

- `ui`, the repair screen: it shows where a PNG picture breaks and asks what to delete.
- A faster search in chunks with many pieces of junk.

## 0.6.1 (2026-12-22)

- Fixed: a result could be called verified although a chunk next to a long deletion was lost.
- Fixed: processes are started in a safe way on Linux.

## 0.6.0 (2026-12-22), do not use

- Many pieces of junk in one PNG chunk are found by looking at the picture.

## 0.5.0 (2026-12-22), do not use

- `repair` for PNG files with little junk, proven by checksums.

## 0.4.1 (2026-12-22)

- Fixes from the first review: wiped headers are recognised, files that merely contain a picture
  are not taken for one, and bad paths end with a message.

## 0.4.0 (2026-12-22)

- `scan` shows which parts of a PNG file are damaged.

## 0.3.0 (2026-12-22)

- `corrupt` and `bench`: damage that can be repeated, and measurements.

## 0.2.0 (2026-12-22)

- `identify` recognises the type of a damaged file.

## 0.1.0 (2026-12-22)

- The skeleton of the project.
