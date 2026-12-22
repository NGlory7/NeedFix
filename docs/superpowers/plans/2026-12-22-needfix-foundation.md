# NeedFix Temel (Faz 0–3) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bozuk bir görselin türünü tanıyan (`identify`), sağlam dosyayı ölçülebilir biçimde bozan (`corrupt`, `bench`) ve PNG'de hasarın hangi parçalarda olduğunu gösteren (`scan`) çalışan bir komut satırı aracı.

**Architecture:** Komut satırı ince bir kabuktur. Tür tanıma, düzenleme listesi, bozma aracı ve PNG yapı analizi birbirinden bağımsız saf fonksiyonlardır: bayt alır, değişmez veri nesnesi döndürür. Dosyaya yalnızca `files.py` dokunur.

**Tech Stack:** Python 3.12+, Pillow, hatchling, pytest, Hypothesis, ruff, mypy, GitHub Actions.

**Spec:** [docs/superpowers/specs/2026-12-22-needfix-design.md](../specs/2026-12-22-needfix-design.md)

## Kapsam

Tasarımdaki dokuz faz tek plana sığmaz. Bu plan Faz 0–3'ü kapsar. Sonraki planlar, bir öncekinin ölçümleri görüldükten sonra yazılır:

| Plan | Faz | Not |
|---|---|---|
| **1 (bu)** | 0–3 | Onarımdan bağımsız temel |
| 2 | 4, PNG onarımı | Aynı veride çok sayıda ekleme denemesiyle başlar |
| 3 | 5, JPEG | |
| 4 | 6, GIF ve BMP | |
| 5 | 7–8, ekran ve sürüm | Maket onayıyla başlar |

Tasarımdan küçük sapmalar: Düzenleme listesi Faz 3'ten Faz 2'ye alındı, çünkü `corrupt` yaptığı hasarın geri alınışını bu listeyle kaydeder. `files.py` ve `messages.py` eklendi. `bench` bu planda yalnızca tür tanıma başarısını ölçer, onarım başarısı Plan 2'de eklenir.

## Global Constraints

- Python 3.12+; CI: Windows ve Linux, Python 3.12, 3.13, 3.14.
- Çalışma zamanı bağımlılığı yalnızca Pillow. Flask `needfix[ui]` içindedir ve bu planda kullanılmaz.
- Onarım mantığı standart kütüphaneyle yazılır; Pillow bu planda yalnızca testlerde kullanılır.
- Belirli bir bayta veya desene özel kural yazılmaz. Tekrarlar yalnızca ipucudur, silme gerekçesi değildir.
- Girdinin üzerine hiçbir koşulda yazılmaz. Var olan başka bir dosyanın üzerine yalnızca `--force` ile yazılır.
- Girdi sınırı 50 MB (`50 * 1024 * 1024` bayt).
- Bozuk girdi hiçbir zaman Python hata dökümü üretmez.
- Kullanım ve dosya hatası çıkış kodu 2, tanınmayan tür 3.
- Kullanıcıya görünen metinler Türkçedir ve yalnızca `messages.py` içindedir. Kod, docstring ve commit mesajları İngilizcedir (`feat:`, `fix:`, `test:`, `docs:`, `chore:`).
- Test görselleri testte üretilir, repo'ya görsel konmaz.
- Her commit'in sonunda `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>` bulunur.
- Commit'ler `main`'e atılır; push ve etiket yalnızca faz sonunda, yerel denetimler geçince.

**Ortam:** Bu makinede `python` komutu yok, `py` var. Sanal ortam, OneDrive binlerce dosyayı eşitlemesin diye proje dışında durur:

```bash
py -m venv ~/.venvs/needfix
PY=~/.venvs/needfix/Scripts/python.exe
```

**Tam denetim** (aşağıda "tam denetim" denince): `$PY -m ruff check . && $PY -m ruff format --check . && $PY -m mypy && $PY -m pytest -q`

## Review Focus

1. PNG'nin `IEND` parçasından sonra ek veri olması (CTF'lerde sık görülür): sondaki fazlalık olarak raporlanmalı. → Görev 9
2. Türkçe karakter basamayan Windows konsolu veya boruya yönlendirme: çıktı bozulabilir ama araç çökmemeli. → Görev 5
3. Görsel olmayan dosya (metin, ZIP, PDF, rastgele bayt): tahmin uydurulmamalı, "tanınmadı" denmeli. → Görev 4
4. Yolunda boşluk ve Türkçe karakter olan dosya (bu proje klasörü gibi): normal çalışmalı. → Görev 2
5. Sağlam bir metin parçasının içinde `IDAT` yazısı geçmesi: yeni parça sanılmamalı. → Görev 9

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `src/needfix/__init__.py` | `__version__` (tek kaynak) |
| `src/needfix/__main__.py` | `python -m needfix` |
| `src/needfix/cli.py` | Argümanlar, komutların bağlanması, çıkış kodları |
| `src/needfix/messages.py` | Kullanıcıya görünen bütün Türkçe metinler |
| `src/needfix/files.py` | Sınırlı okuma, güvenli yazma, `NeedFixError` |
| `src/needfix/identify.py` | Bulanık imza + yapı izleri |
| `src/needfix/edits.py` | Düzenleme listesi ve uygulanması |
| `src/needfix/corrupt.py` | Tekrar üretilebilir hasar |
| `src/needfix/bench.py` | Başarı ölçümü |
| `src/needfix/candidates.py` | Tekrar ipuçları |
| `src/needfix/formats/base.py`, `png.py` | Yapı analizi arayüzü ve PNG |
| `src/needfix/report.py` | `scan` sonucunun metin ve JSON hâli |
| `tests/images.py` | Test görseli üreticileri |

---

## Faz 0: İskelet

### Task 1: Kurulabilir paket ve CI

**Files:**
- Create: `.gitattributes`, `.gitignore`, `pyproject.toml`, `LICENSE`, `README.md`, `README.tr.md`, `.github/workflows/ci.yml`, `src/needfix/__init__.py`, `src/needfix/__main__.py`, `src/needfix/cli.py`, `src/needfix/messages.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Produces: `needfix.__version__: str`, `needfix.cli.main(argv: Sequence[str] | None = None) -> int`

- [ ] **Step 1: Yapılandırmayı yaz**
  - `.gitattributes`: `* text=auto eol=lf` ve `*.png *.jpg *.gif *.bmp` için ayrı satırlarda `binary`.
  - `.gitignore`: `__pycache__/`, `.venv/`, `dist/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.hypothesis/`.
  - `pyproject.toml`: hatchling; sürüm `src/needfix/__init__.py`'den dinamik; `requires-python = ">=3.12"`; `dependencies = ["pillow>=12"]`; ekler `ui = ["flask>=3.1"]`, `dev = ["pytest", "hypothesis", "ruff", "mypy"]`; `needfix = "needfix.cli:main"`; mypy `strict = true`, `files = ["src"]`; ruff satır sınırı 100, kurallar `E,F,I,B,UP,SIM`; pytest `testpaths = ["tests"]`, `pythonpath = ["tests"]`.
  - `LICENSE`: MIT, `Copyright (c) 2026 NGlory7`.
- [ ] **Step 2: Kur:** `$PY -m pip install -e ".[dev]"` → hatasız biter.
- [ ] **Step 3: Başarısız testi yaz**

```python
def test_version(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.strip() == f"needfix {needfix.__version__}"

def test_no_command_is_usage_error():
    with pytest.raises(SystemExit) as stop:
        main([])
    assert stop.value.code == 2
```

- [ ] **Step 4: Başarısız olduğunu gör:** `$PY -m pytest tests/test_cli.py -v` → FAIL (import hatası)
- [ ] **Step 5: `main`'i argparse alt komut yapısıyla yaz**, `__version__ = "0.1.0"`. `__main__.py` yalnızca `raise SystemExit(main())` çağırır.
- [ ] **Step 6: CI'yı yaz:** `push` ve `pull_request`'te; `windows-latest`, `ubuntu-latest` × 3.12, 3.13, 3.14; `fail-fast: false`; `permissions: contents: read`; adımlar tam denetimle aynı.
- [ ] **Step 7: README'leri yaz:** Ne yapar, durum ("geliştirme aşamasında, henüz onarım yapmaz"), kurulum, yol haritası, iki dil arasında bağlantı.
- [ ] **Step 8: Tam denetim** → hepsi geçer.
- [ ] **Step 9: Commit'le, etiketle, gönder.** Dört commit: `chore: add project configuration`, `feat: add command line entry point`, `ci: run checks on Windows and Linux`, `docs: add README and license`. Etiket `v0.1.0`. `gh run list --limit 1` → CI başarılı.

---

## Faz 1: Tür tanıma

### Task 2: Güvenli dosya okuma ve yazma

**Files:** Create `src/needfix/files.py`, `tests/test_files.py`; Modify `src/needfix/messages.py`

**Interfaces:**
- Produces:
  - `class NeedFixError(Exception)`: mesajı doğrudan kullanıcıya gösterilir
  - `MAX_INPUT_BYTES = 50 * 1024 * 1024`
  - `read_input(path: Path, max_bytes: int = MAX_INPUT_BYTES) -> bytes`
  - `write_output(path: Path, data: bytes, *, source: Path, force: bool = False) -> None`

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_reads_path_with_spaces_and_turkish_letters(tmp_path):
    path = tmp_path / "bozuk dosya çğışöü"
    path.write_bytes(b"\x89PNG")
    assert read_input(path) == b"\x89PNG"

@pytest.mark.parametrize("make", [missing_file, directory, empty_file])  # local helpers
def test_unreadable_input_is_a_user_error(tmp_path, make):
    with pytest.raises(NeedFixError):
        read_input(make(tmp_path))

def test_rejects_input_over_limit(tmp_path):
    path = tmp_path / "big"; path.write_bytes(b"x" * 11)
    with pytest.raises(NeedFixError):
        read_input(path, max_bytes=10)

def test_never_overwrites_source_even_with_force(tmp_path):
    source = tmp_path / "in"; source.write_bytes(b"original")
    with pytest.raises(NeedFixError):
        write_output(source, b"new", source=source, force=True)
    assert source.read_bytes() == b"original"

def test_existing_output_needs_force(tmp_path):
    source, out = tmp_path / "in", tmp_path / "out"
    source.write_bytes(b"s"); out.write_bytes(b"old")
    with pytest.raises(NeedFixError):
        write_output(out, b"new", source=source)
    assert out.read_bytes() == b"old"
    write_output(out, b"new", source=source, force=True)
    assert out.read_bytes() == b"new"
```

- [ ] **Step 2: FAIL gör:** `$PY -m pytest tests/test_files.py -v`
- [ ] **Step 3: Uygula.** Kaynakla aynı dosya denetimi `os.path.samefile` ile yapılır (kısayol ve büyük/küçük harf farkını da yakalar). Yazma, aynı klasördeki geçici dosyaya yazıp `os.replace` ile taşıyarak yapılır. `OSError` her iki fonksiyonda da `NeedFixError`'a çevrilir.
- [ ] **Step 4: PASS gör**, sonra commit: `feat: add bounded reads and safe writes`

### Task 3: Bulanık imza eşleştirme

**Files:** Create `src/needfix/identify.py`, `tests/test_signature.py`

**Interfaces:**
- Produces:
  - `class FileType(StrEnum)`: `PNG="png"`, `JPEG="jpeg"`, `GIF="gif"`, `BMP="bmp"`
  - `type Signature = tuple[int | None, ...]` (`None` = herhangi bir bayt)
  - `SIGNATURES: dict[FileType, tuple[Signature, ...]]`
  - `@dataclass(frozen=True, slots=True) SignatureMatch(expected: int, matched: int, inserted: int, changed: int, end: int)`: `expected` joker olmayan bayt sayısı, `changed` değişen veya eksik bayt, `end` imzanın bittiği konum
  - `match_signature(data: bytes, signature: Signature, window: int = 64) -> SignatureMatch`

İmzalar: PNG `89 50 4E 47 0D 0A 1A 0A`; JPEG `FF D8 FF E0 00 10 4A 46 49 46`, `FF D8 FF E1 ?? ?? 45 78 69 66`, `FF D8 FF DB`; GIF `47 49 46 38 39 61`, `47 49 46 38 37 61`; BMP `42 4D`.

- [ ] **Step 1: Başarısız testleri yaz**

```python
PNG = SIGNATURES[FileType.PNG][0]
RAW = bytes(PNG)

@pytest.mark.parametrize(("data", "matched", "inserted", "changed", "end"), [
    (RAW + b"rest", 8, 0, 0, 8),
    (b"\xc3\x9d\x5a" + RAW, 8, 3, 0, 11),              # junk before the first byte
    (RAW[:3] + b"\x11\x22\x33\x44\x55" + RAW[3:], 8, 5, 0, 13),
    (RAW[:2] + b"XX" + RAW[4:], 6, 0, 2, 8),           # overwritten bytes
    (RAW[:1] + b"\x07\x08" + RAW[1:5] + b"\x09" + RAW[5:], 8, 3, 0, 11),
])
def test_match(data, matched, inserted, changed, end):
    assert match_signature(data, PNG) == SignatureMatch(8, matched, inserted, changed, end)

def test_wildcards_match_anything():
    exif = SIGNATURES[FileType.JPEG][1]
    assert match_signature(bytes.fromhex("FFD8FFE1ABCD45786966"), exif).matched == 8

@given(st.binary(max_size=80))
def test_never_crashes(data):
    m = match_signature(data, PNG)
    assert m.matched + m.changed == m.expected
```

- [ ] **Step 2: FAIL gör**
- [ ] **Step 3: Uygula.** Dinamik programlamayla hizalama; en düşük maliyet seçilir: değişen bayt 4, eksik imza baytı 5, bir çöp grubunun ilk baytı 3, devamı 0. Eşitlikte daha az çöp bayt içeren hizalama kazanır. Böylece 20 baytlık bir ekleme tek olay sayılır.
- [ ] **Step 4: PASS gör**, commit: `feat: match signatures through inserted and changed bytes`

### Task 4: Tür tanıma

**Files:** Modify `src/needfix/identify.py`; Create `tests/images.py`, `tests/test_identify.py`

**Interfaces:**
- Consumes: `match_signature`, `SIGNATURES`
- Produces:
  - `@dataclass(frozen=True, slots=True) Candidate(type: FileType, score: float, signature: SignatureMatch, clues: tuple[str, ...])`, `score` 0–1
  - `@dataclass(frozen=True, slots=True) Identification(best: Candidate | None, candidates: tuple[Candidate, ...])`, adaylar puana göre azalan ve dört türün hepsi
  - `identify(data: bytes) -> Identification`
  - `tests/images.py`: `png(width=160, height=120, seed=0, idat_size=2048, extra: Sequence[tuple[bytes, bytes]] = ()) -> bytes` (standart kütüphaneyle; `extra` parçaları IHDR'dan sonra), `jpeg(...)`, `gif(...)`, `bmp(...)` (aynı ilk üç parametre, Pillow ile), `SAMPLES: dict[FileType, Callable[..., bytes]]`. İçerik geçişli renk + rastgele gürültüdür.

Yapı izleri: **PNG** `IHDR`, `IDAT`, `IEND`. **JPEG** ilk 4 KB'da `JFIF`/`Exif`, `FF DB`, `FF C0`–`FF C2`; son 64 baytta `FF D9`. **GIF** ilk 1 KB'da `21 F9` veya `2C`; son 64 baytta `3B`. **BMP** 14. konumda 40/108/124, düzlem sayısı 1, bit derinliği 1/4/8/16/24/32, boyut alanı gerçek boyuta en fazla 4096 bayt uzak.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("kind", list(FileType))
def test_healthy_images(kind):
    best = identify(SAMPLES[kind]()).best
    assert best is not None and best.type is kind

@pytest.mark.parametrize("kind", [FileType.PNG, FileType.JPEG])
def test_structure_alone_is_enough(kind):
    data = b"\x55" * 10 + SAMPLES[kind]()[10:]
    best = identify(data).best
    assert best is not None and best.type is kind

@pytest.mark.parametrize("data", [
    b"", b"\x00", b"Merhaba dunya\n" * 200, b"PK\x03\x04" + bytes(500), b"%PDF-1.7\n" * 100,
    *(random.Random(s).randbytes(20_000) for s in range(20)),
])
def test_does_not_guess(data):
    result = identify(data)
    assert result.best is None
    assert len(result.candidates) == 4

@given(st.binary(max_size=2000))
def test_never_crashes(data):
    identify(data)
```

- [ ] **Step 2: FAIL gör**
- [ ] **Step 3: Uygula.** İmza kalitesi ile bulunan izlerin oranı birleştirilir; kısa imza (BMP) tek başına eşiği geçemez. Ağırlıklar ve eşik, yukarıdaki testleri ve Görev 8'deki oranı sağlayacak biçimde sabit olarak dosyanın başında durur.
- [ ] **Step 4: PASS gör**, commit: `feat: identify image types from damaged data`

### Task 5: `needfix identify`

**Files:** Modify `src/needfix/cli.py`, `src/needfix/messages.py`, `tests/test_cli.py`, `README.md`, `README.tr.md`

**Interfaces:**
- Consumes: `read_input`, `NeedFixError`, `identify`
- Produces: her komut `main` içinden çalışır; `NeedFixError` → stderr'e `Hata: <mesaj>`, kod 2. Tür tanınırsa 0, tanınmazsa 3.

Çıktı metni:

```
Tür   : PNG
İmza  : 8/8, araya 3 çöp bayt girmiş
İzler : IHDR, IDAT, IEND
```
```
Tür      : tanınmadı
En yakın : BMP (%12)
```

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_identify_reports_type_and_junk(tmp_path, capsys):
    path = tmp_path / "bozuk"; path.write_bytes(b"\xc3\x9d\x5a" + png())
    assert main(["identify", str(path)]) == 0
    out = capsys.readouterr().out
    assert "PNG" in out and "8/8" in out and "3 çöp bayt" in out

def test_unknown_file_exits_3(tmp_path, capsys):
    path = tmp_path / "x"; path.write_bytes(b"merhaba " * 100)
    assert main(["identify", str(path)]) == 3
    assert "tanınmadı" in capsys.readouterr().out

def test_missing_file_exits_2_without_traceback(tmp_path, capsys):
    assert main(["identify", str(tmp_path / "yok")]) == 2
    assert capsys.readouterr().err.startswith("Hata:")

def test_console_that_cannot_print_turkish(tmp_path):
    path = tmp_path / "a"; path.write_bytes(png())
    run = subprocess.run([sys.executable, "-m", "needfix", "identify", str(path)],
                         capture_output=True, env={**os.environ, "PYTHONIOENCODING": "ascii"})
    assert run.returncode == 0 and b"PNG" in run.stdout and b"Traceback" not in run.stderr
```

- [ ] **Step 2: FAIL gör**
- [ ] **Step 3: Uygula.** `main` başında stdout ve stderr `reconfigure(errors="replace")` ile ayarlanır (akış bunu destekliyorsa).
- [ ] **Step 4: Tam denetim** → geçer. README'lere `identify` örneği eklenir.
- [ ] **Step 5: Commit** `feat: add identify command`, `docs: document identify`; sürüm `0.2.0`, etiket `v0.2.0`, push, CI başarılı.

---

## Faz 2: Bozma ve ölçüm

### Task 6: Düzenleme listesi

**Files:** Create `src/needfix/edits.py`, `tests/test_edits.py`

**Interfaces:**
- Produces:
  - `EditKind(StrEnum)`: `DELETE`, `REPLACE`, `INSERT`; `Evidence(StrEnum)`: `CERTAIN`, `PROBABLE`, `UNCERTAIN`; `EditState(StrEnum)`: `APPLIED`, `SUGGESTED`, `REJECTED` (değerler küçük harfli adları)
  - `@dataclass(frozen=True, slots=True) Edit(kind, offset: int, length: int, data: bytes, reason: str, evidence: Evidence, state: EditState)`
  - `Edit.delete(offset, length, reason, evidence)`, `Edit.replace(offset, data, reason, evidence)`, `Edit.insert(offset, data, reason, evidence)`: `state`, `UNCERTAIN` için `SUGGESTED`, diğerleri için `APPLIED`
  - `class EditConflictError(ValueError)`
  - `apply_edits(source: bytes, edits: Iterable[Edit]) -> bytes`

- [ ] **Step 1: Başarısız testleri yaz**

```python
def D(o, n, e=Evidence.CERTAIN): return Edit.delete(o, n, "t", e)

def test_offsets_refer_to_the_original():
    edits = [Edit.insert(6, b"!", "t", Evidence.CERTAIN), D(1, 2), Edit.replace(4, b"X", "t", Evidence.CERTAIN)]
    assert apply_edits(b"abcdef", edits) == b"adXf!"

def test_uncertain_edits_are_only_suggested():
    edit = D(0, 1, Evidence.UNCERTAIN)
    assert edit.state is EditState.SUGGESTED
    assert apply_edits(b"abc", [edit]) == b"abc"

def test_insert_goes_before_a_delete_at_the_same_offset():
    assert apply_edits(b"abc", [D(1, 1), Edit.insert(1, b"Z", "t", Evidence.CERTAIN)]) == b"aZc"

@pytest.mark.parametrize("edits", [
    [D(0, 3), D(2, 2)], [D(5, 2)], [D(-1, 1)], [D(1, 0)],
    [Edit.insert(1, b"x", "t", Evidence.CERTAIN), Edit.insert(1, b"y", "t", Evidence.CERTAIN)],
])
def test_conflicts_are_rejected(edits):
    with pytest.raises(EditConflictError):
        apply_edits(b"abcdef", edits)
```

- [ ] **Step 2: FAIL gör** → **Step 3: Uygula** → **Step 4: PASS gör**, commit: `feat: add edit list with original offsets`

### Task 7: Tekrar üretilebilir hasar

**Files:** Create `src/needfix/corrupt.py`, `tests/test_corrupt.py`; Modify `src/needfix/cli.py`, `src/needfix/messages.py`

**Interfaces:**
- Consumes: `Edit`, `apply_edits`, `read_input`, `write_output`
- Produces:
  - `JunkStyle(StrEnum)`: `RANDOM="random"`, `REPEATED_BYTE="repeated-byte"`, `PATTERN="pattern"` (rastgele 2–3 baytlık birimin tekrarı)
  - `@dataclass(frozen=True, slots=True) CorruptionOptions(seed: int, insertions: int = 10, min_length: int = 4, max_length: int = 20, styles: tuple[JunkStyle, ...] = tuple(JunkStyle), damage_header: bool = False)`
  - `@dataclass(frozen=True, slots=True) Insertion(offset: int, length: int, style: JunkStyle)`, konum bozuk dosyaya göre
  - `@dataclass(frozen=True, slots=True) CorruptionResult(data: bytes, insertions: tuple[Insertion, ...], undo: tuple[Edit, ...])`
  - `corrupt(original: bytes, options: CorruptionOptions) -> CorruptionResult`
  - `needfix corrupt DOSYA --seed N [--count 10] [--min 4] [--max 20] [--header] [-o ÇIKTI] [--force]`

- [ ] **Step 1: Başarısız testleri yaz**

```python
@given(st.binary(min_size=20, max_size=3000), st.integers(0, 2**32), st.booleans())
def test_undo_restores_the_original(original, seed, header):
    result = corrupt(original, CorruptionOptions(seed=seed, damage_header=header))
    assert apply_edits(result.data, result.undo) == original
    assert len(result.data) == len(original) + sum(i.length for i in result.insertions)

def test_same_seed_same_damage():
    options = CorruptionOptions(seed=7)
    assert corrupt(png(), options) == corrupt(png(), options)

def test_header_damage_changes_one_to_four_of_first_ten_bytes():
    source = png()
    for seed in range(30):
        data = corrupt(source, CorruptionOptions(seed=seed, insertions=0, damage_header=True)).data
        assert 1 <= sum(a != b for a, b in zip(source[:10], data[:10], strict=True)) <= 4
        assert data[10:] == source[10:]

def test_command_writes_damaged_file_and_truth(tmp_path):
    source = tmp_path / "a.png"; source.write_bytes(png())
    assert main(["corrupt", str(source), "--seed", "3"]) == 0
    truth = json.loads((tmp_path / "a.corrupt.truth.json").read_text("utf-8"))
    assert truth["seed"] == 3 and len(truth["insertions"]) == 10
    assert (tmp_path / "a.corrupt").read_bytes() == corrupt(png(), CorruptionOptions(seed=3)).data
```

- [ ] **Step 2: FAIL gör**
- [ ] **Step 3: Uygula.** Ekleme yerleri orijinalde birbirinden farklı konumlardır, böylece iki ekleme birleşmez. Varsayılan çıktı uzantısızdır (`a.corrupt`), CTF'teki gibi. Geçersiz seçenek (negatif sayı, `min > max`, dosyaya sığmayan ekleme sayısı) `NeedFixError` verir. Truth JSON alanları: `seed`, `source` (yalnızca dosya adı), `insertions`, `header_changes`.
- [ ] **Step 4: PASS gör**, commit: `feat: add reproducible corruption tool`

### Task 8: `needfix bench`

**Files:** Create `src/needfix/bench.py`, `tests/test_bench.py`; Modify `src/needfix/cli.py`, `src/needfix/messages.py`, `src/needfix/identify.py` (gerekirse ağırlıklar), README'ler

**Interfaces:**
- Consumes: `corrupt`, `identify`, `FileType`
- Produces:
  - `@dataclass(frozen=True, slots=True) BenchCase(name: str, type: FileType, style: JunkStyle, original: bytes, damaged: CorruptionResult)`
  - `iter_cases(folder: Path, seed: int, min_bytes: int = 5 * 1024, max_bytes: int = 2 * 1024 * 1024) -> Iterator[BenchCase]`: alt klasörler dahil, her dosya her çöp türüyle bir kez (`damage_header=True`), sıralı ve tekrar üretilebilir. Tür uzantıdan alınır (`.png .jpg .jpeg .gif .bmp`); sağlam hâli o tür olarak tanınmayan dosya atlanır
  - `@dataclass(frozen=True, slots=True) BenchSummary(recognised: Mapping[tuple[FileType, JunkStyle], tuple[int, int]])`: (başarılı, toplam)
  - `run_bench(cases: Iterable[BenchCase]) -> BenchSummary`
  - `needfix bench KLASÖR [--seed 1]`: tür × çöp türü tablosu; uygun görsel yoksa kod 2

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize(("kind", "minimum"), [
    (FileType.PNG, 49), (FileType.JPEG, 49), (FileType.GIF, 45), (FileType.BMP, 45),
])
def test_recognition_rate_on_damaged_images(kind, minimum):
    hits = 0
    for seed in range(50):
        damaged = corrupt(SAMPLES[kind](seed=seed), CorruptionOptions(seed=seed, damage_header=True))
        best = identify(damaged.data).best
        hits += best is not None and best.type is kind
    assert hits >= minimum

def test_each_file_is_tried_with_each_junk_style(tmp_path):
    (tmp_path / "alt").mkdir()
    (tmp_path / "alt" / "a.png").write_bytes(png())
    (tmp_path / "tiny.png").write_bytes(png(4, 4))
    cases = list(iter_cases(tmp_path, seed=1))
    assert [c.style for c in cases] == list(JunkStyle)
    assert {c.name for c in cases} == {"alt/a.png"}

def test_empty_folder_is_a_user_error(tmp_path):
    assert main(["bench", str(tmp_path)]) == 2
```

Oranlar bu planın kararıdır, tasarımda yoktur. Tutmazsa önce puanlama düzeltilir; eşik düşürülecekse gerekçesi commit mesajına yazılır.

- [ ] **Step 2: FAIL gör** → **Step 3: Uygula** → **Step 4: Tam denetim** geçer; test paketi 60 saniyenin altında biter.
- [ ] **Step 5: Gerçek görsellerde ölç:** `$PY -m needfix bench "C:/Windows/Web"`. Sonuç README'ye tarih ve dosya sayısıyla yazılır.
- [ ] **Step 6: Commit** `feat: measure recognition on damaged images`, `docs: document corrupt and bench`; sürüm `0.3.0`, etiket `v0.3.0`, push, CI başarılı.

---

## Faz 3: Hasar haritası

### Task 9: PNG yapı analizi

**Files:** Create `src/needfix/formats/__init__.py`, `src/needfix/formats/base.py`, `src/needfix/formats/png.py`, `tests/test_png_structure.py`

**Interfaces:**
- Consumes: `FileType`, `match_signature`
- Produces:
  - `base.Region(label: str, offset: int, length: int, healthy: bool, surplus: int | None)` (frozen dataclass): `surplus` bilinen fazla bayt, bilinmiyorsa `None`
  - `base.Structure(type: FileType, regions: tuple[Region, ...], complete: bool)`: IHDR, en az bir IDAT ve IEND bulunduysa `complete` doğrudur
  - `formats.analyze(file_type: FileType, data: bytes) -> Structure | None`: desteklenmeyen tür için `None`
  - `png.analyze(data: bytes) -> Structure`

Etiketler: `signature`, parça adları (`IHDR`, `IEND`), IDAT için `IDAT #1`, `IDAT #2`…, IEND sonrası `trailing`. Türkçe karşılıkları (`imza`, `dosya sonu`) yalnızca `messages.py` içindedir. Bölgeler boşluksuz ve sıralıdır, toplamları dosya boyuna eşittir. Bir parça bölgesi uzunluk alanından CRC'nin sonuna kadardır.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def broken(data): return {r.label: r.surplus for r in analyze(data).regions if not r.healthy}

def insert_into(data, label, junk):   # middle of that region's data
    r = next(r for r in analyze(data).regions if r.label == label)
    at = r.offset + 8 + (r.length - 12) // 2
    return data[:at] + junk + data[at:]

def test_healthy_png():
    s = analyze(png())
    assert s.complete and all(r.healthy for r in s.regions)
    assert sum(r.length for r in s.regions) == len(png())

def test_surplus_is_located_and_counted():
    assert broken(insert_into(png(), "IDAT #2", b"\xc3\x9d\x5a\x11\x7e")) == {"IDAT #2": 5}

def test_damage_in_several_chunks():
    data = insert_into(insert_into(png(), "IDAT #3", b"abcdefg"), "IHDR", b"\x01\x02\x03\x04")
    assert broken(data) == {"IHDR": 4, "IDAT #3": 7}

def test_data_after_iend_is_reported():
    assert broken(png() + b"gizli mesaj") == {"trailing": 11}

def test_chunk_name_inside_healthy_text_is_not_a_boundary():
    s = analyze(png(extra=[(b"tEXt", b"Comment\x00xxxxIDATyyyyIENDzzzz")]))
    assert all(r.healthy for r in s.regions)
    assert [r.label for r in s.regions].count("IEND") == 1

def test_missing_iend_is_incomplete():
    assert not analyze(png()[:-12]).complete

@given(st.integers(0, 10_000))
def test_regions_always_cover_the_file(seed):
    data = corrupt(png(), CorruptionOptions(seed=seed, damage_header=True)).data
    regions = analyze(data).regions
    assert sum(r.length for r in regions) == len(data)
    assert all(a.offset + a.length == b.offset for a, b in pairwise(regions))
```

- [ ] **Step 2: FAIL gör**
- [ ] **Step 3: Uygula.** Bulunulan parçanın uzunluğu ve CRC'si tutuyorsa doğrudan sonuna atlanır, içindeki isimlere bakılmaz. Tutmuyorsa sonraki bilinen parça adı aranır ve sınır onun 4 bayt öncesi kabul edilir; uzunluk ve CRC'si tutan ad, tutmayana tercih edilir. `surplus = bölge uzunluğu − (yazan uzunluk + 12)`; sonuç negatifse veya yazan uzunluk dosyadan büyükse `None`. İmza bölgesinde 8 baytın hepsi bulunduysa fazlalık `uzunluk − 8`, aksi hâlde `None`. Hiçbir parça adı bulunamazsa bütün dosya tek bir bozuk `signature` bölgesidir. Bilinen adlar: `IHDR PLTE IDAT IEND tRNS gAMA cHRM sRGB iCCP sBIT bKGD hIST pHYs sPLT tIME tEXt zTXt iTXt eXIf cICP acTL fcTL fdAT`.
- [ ] **Step 4: PASS gör**, commit: `feat: map healthy and damaged PNG chunks`

**Bilinen sınır:** Çöp, parça adının tam ortasına girerse o parça öncekiyle birleşik görünür ve fazlalık olduğundan büyük çıkar. Bölünmüş adları bulmak Plan 2'nin işidir.

### Task 10: Tekrar ipuçları

**Files:** Create `src/needfix/candidates.py`, `tests/test_candidates.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True, slots=True) RepeatHint(offset: int, length: int, unit: bytes)`
  - `find_repeats(data: bytes, start: int = 0, end: int | None = None, min_length: int = 6, limit: int = 20) -> tuple[RepeatHint, ...]`: 1–4 baytlık herhangi bir birimin en az 3 kez tekrarı; en uzun `limit` tanesi seçilir, konuma göre sıralı döner

- [ ] **Step 1: Başarısız testleri yaz**

```python
NOISE = bytes(range(1, 100))

@pytest.mark.parametrize("unit", [b"\x00", b"\xc3", b"\xef\xbf\xbd", b"\x12\x34"])
def test_any_unit_is_found_the_same_way(unit):
    data = NOISE + unit * 6 + NOISE
    assert find_repeats(data) == (RepeatHint(99, 6 * len(unit), unit),)

def test_shortest_unit_wins():
    assert find_repeats(b"\xaa" * 12)[0].unit == b"\xaa"

def test_plain_data_has_no_hints():
    assert find_repeats(NOISE) == ()

def test_limit_keeps_the_longest():
    data = b"".join(NOISE + b"\x07" * n for n in range(6, 16))
    assert [h.length for h in find_repeats(data, limit=2)] == [14, 15]
```

- [ ] **Step 2: FAIL gör** → **Step 3: Uygula** (`start`/`end` dışına bakmaz, konumlar dosyaya göredir) → **Step 4: PASS gör**, commit: `feat: find repeated byte patterns as search hints`

### Task 11: `needfix scan`

**Files:** Create `src/needfix/report.py`, `tests/test_scan.py`; Modify `src/needfix/cli.py`, `src/needfix/messages.py`, README'ler

**Interfaces:**
- Consumes: `identify`, `formats.analyze`, `find_repeats`, `read_input`, `write_output`
- Produces:
  - `@dataclass(frozen=True, slots=True) ScanReport(identification: Identification, structure: Structure | None, hints: tuple[RepeatHint, ...])`
  - `scan(data: bytes, file_type: FileType | None = None) -> ScanReport`: ipuçları yalnızca bozuk bölgelerde aranır; yapı analizi yoksa dosyanın tamamında
  - `render_text(report: ScanReport) -> str`, `to_json(report: ScanReport) -> dict[str, object]`
  - `needfix scan DOSYA [--type png|jpeg|gif|bmp] [--report R.json] [--force]`: sorun yoksa 0, varsa 1, tür tanınmazsa 3. `--type` verilince tanıma sonucu ne olursa olsun o tür kullanılır.

```
Tür      : PNG (imza 8/8)
Parçalar : 9/11 sağlam

  0x00000021  IDAT #1  bozuk, 17 fazla bayt
  0x00001046  IDAT #3  bozuk, fazlalık bilinmiyor

Önce bakılacak yerler (kanıt değil, ipucu):
  0x000001A0  12 bayt, C3 tekrarı
```

JPEG, GIF ve BMP'de parça listesi yerine `Bu tür için ayrıntılı inceleme henüz yok.` yazılır ve kod 1 döner, çünkü sağlam olduğu söylenemez. Bozuk bölgede fazlalık 0 ise `bozuk, baytlar değişmiş` yazılır. `complete` yanlışsa bölgeler sağlam olsa bile `PNG'nin zorunlu parçalarından biri eksik.` yazılır ve kod 1 döner; bunu `test_truncated_png_exits_1` ile sabitle (`png()[:-12]`, kod 1, çıktıda `eksik`).

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_healthy_png_exits_0(tmp_path, capsys):
    path = tmp_path / "a"; path.write_bytes(png())
    assert main(["scan", str(path)]) == 0
    assert "Önce bakılacak" not in capsys.readouterr().out

def test_damaged_png_lists_the_chunk(tmp_path, capsys):
    path = tmp_path / "a"; path.write_bytes(png() + b"\xc3" * 12)
    before = path.read_bytes()
    assert main(["scan", str(path), "--report", str(tmp_path / "r.json")]) == 1
    out = capsys.readouterr().out
    assert "dosya sonu" in out and "12 fazla bayt" in out and "C3 tekrarı" in out
    report = json.loads((tmp_path / "r.json").read_text("utf-8"))
    assert report["type"] == "png"
    assert [r["surplus"] for r in report["regions"] if not r["healthy"]] == [12]
    assert path.read_bytes() == before

def test_unsupported_structure_is_not_called_healthy(tmp_path, capsys):
    path = tmp_path / "a"; path.write_bytes(jpeg())
    assert main(["scan", str(path)]) == 1
    assert "henüz yok" in capsys.readouterr().out

def test_type_can_be_forced(tmp_path):
    path = tmp_path / "a"; path.write_bytes(b"merhaba " * 100)
    assert main(["scan", str(path)]) == 3
    assert main(["scan", str(path), "--type", "png"]) == 1

def test_report_never_overwrites_the_input(tmp_path):
    path = tmp_path / "a"; path.write_bytes(png())
    assert main(["scan", str(path), "--report", str(path), "--force"]) == 2
    assert path.read_bytes() == png()
```

- [ ] **Step 2: FAIL gör** → **Step 3: Uygula** → **Step 4: Tam denetim** geçer.
- [ ] **Step 5: Uçtan uca dene:** gerçek bir PNG'yi geçici klasöre kopyala, `corrupt --seed 1 --header`, sonra `identify` ve `scan` çalıştır. Bozuk parçalar, truth dosyasındaki konumlarla karşılaştırılır.
- [ ] **Step 6: Commit** `feat: add scan command`, `docs: document scan`; sürüm `0.4.0`, etiket `v0.4.0`, push, CI başarılı.

---

## Bittiğinde

- `identify`, `corrupt`, `bench` ve `scan` iki işletim sisteminde çalışır, dört etiket GitHub'dadır.
- Tür tanıma başarısı gerçek görsellerde ölçülmüş ve README'ye yazılmıştır.
- Plan 2, `corrupt` ile üretilen çok eklemeli PNG'lerde yapılacak denemeyle başlar.
