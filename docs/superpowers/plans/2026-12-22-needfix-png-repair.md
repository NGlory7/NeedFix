# NeedFix PNG Onarımı (Faz 4) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `needfix repair bozuk` komutu, içine çöp karışmış ve başlığı bozulmuş bir PNG'yi temizler, sonucu dosyanın kendi sağlama toplamlarıyla kanıtlar ve ne yaptığını raporlar.

**Architecture:** Onarım iki katmandır. Kesin katman her parçayı tek başına ele alır ve en fazla iki çöpü yalnızca CRC hesabıyla bulur. Resim katmanı, aynı parçada daha çok çöp varsa resmin karıncalanmaya başladığı yerden ilk çöpleri bulur ve son ikisini yine kesin katmana bırakır. Dosyanın tamamını kanıtlayan tek yer `verify` fonksiyonudur.

**Tech Stack:** Python 3.12+, `zlib`, Pillow, `concurrent.futures`, pytest, Hypothesis.

**Spec:** [docs/superpowers/specs/2026-12-22-needfix-design.md](../specs/2026-12-22-needfix-design.md)

## Deneme sonuçları

Plan yazılmadan önce tek kullanımlık bir betikle denendi. Veri: `C:/Windows/SystemApps` altındaki gerçek PNG'lerin sıkıştırılmış verisinden 8–64 KB'lık kesitler, 4–20 baytlık rastgele çöpler, bilinen toplam fazlalık. Yalnızca 8 bit ve geçmeli olmayan resimler. İlk iki satır rastgele baytlarda ölçüldü, son satır dosyaların kendisinden sayıldı.

| Soru | Sonuç |
|---|---|
| Bir parçada 2 çöp, yalnızca CRC ile bulunur mu? | Doğru çözüm 147/147 denemede bulunanların arasındaydı. 64 KB'ta 1 saniyeden kısa |
| CRC'ye uyan çözüm tek midir? | Hayır. 8 KB'ta çoğunlukla tek, 32 KB ve üstünde neredeyse hiç |
| Birden çok çözümden en sakin resmi vereni seçmek doğru mudur? | 364/364 (8 KB'ta 323, 64 KB'ta 41) |
| Aynı parçada 3 çöp, tek çekirdek 15 sn | 11/20 |
| 4 çöp, tek çekirdek 48 sn | 2/4 |
| 6 çöp, tek çekirdek 48 sn | 1/4 |
| 10 çöp, tek çekirdek 48 sn | 0/7 |
| 3 ve üstü çöpte CRC tek başına kanıt mıdır? | Hayır. 15 denemenin 5'inde yanlış sonuç da CRC'ye uydu |
| Gerçek PNG'lerde IDAT sayısı | 498 dosyanın 482'sinde tek IDAT var |

Bundan çıkanlar:

1. CTF'teki gibi her yere serpilmiş çöpte bütün çöpler çoğunlukla aynı parçaya düşer. Resim katmanı istisna değil, asıl durumdur.
2. IDAT'ta CRC'nin tutması yetmez. Adler-32 ve resmin tam boyutu da tutmadan `kesin` denmez.
3. 3–4 çöp umut verici, 10 çöp bu denemeyle çözülmedi. Örneklem küçüktür; 10 çöplük denemelerin üçü yanlış bir CRC uyumunda erken durdu, gerçek araçta Adler-32 bunları eleyip aramayı sürdürür.
4. Resim denemeleri bir çöpün en fazla 20 bayt olduğunu biliyordu. Gerçek araç bunu bilmez ve 64 bayta kadar dener, bu da pencere başına yaklaşık üç kat iş demektir. Çok çekirdek bunu dengeler, sonucu Görev 10 ölçer.

## Tasarımda değişiklik önerileri

Bu plan onaylanınca geçerli olur:

| Tasarımda | Öneri | Neden |
|---|---|---|
| "10 dağınık ekleme, birebir ≥ %80" | Bu planın sonunda ölçülüp yazılır. Bu planın hedefi: aynı IDAT'ta 2 çöp ≥ %99, 3 çöp ≥ %60 | Ölçüm 10 çöpte %80'i desteklemiyor |
| "Pillow yalnızca son doğrulama ve önizleme için" | Resmin sakinliğini ölçmek için de kullanılır | Satırları saf Python'da açmak aramayı kullanılamaz hâle getiriyor |
| Faz 4 → v0.5.0 | 4a kesin onarım v0.5.0, 4b resim katmanı v0.6.0; JPEG v0.7.0, GIF/BMP v0.8.0, ekran v0.9.0 | 4a tek başına işe yarar, erken yayımlanır |

Çözülemeyen dosyada araç yine de çıktı yazar, sonucu KISMİ der ve kalan bozuk yerleri gösterir. Bu yerleri kullanıcı ekran fazında gözle seçer.

## Global Constraints

- Önceki planın kısıtları geçerlidir: Python 3.12+, tek çalışma zamanı bağımlılığı Pillow, girdi sınırı 50 MB, Türkçe metinler yalnızca `messages.py` içinde, kod ve commit mesajları İngilizce, commit'ler `main`'e, push ve etiket faz sonunda.
- Belirli bir bayta veya desene özel kural yazılmaz.
- Yanlış sonuca DOĞRULANDI denmesi: 0. `VERIFIED` yalnızca `verify` fonksiyonunda üretilir.
- Açılmış görsel sınırı 100 megapiksel (`100_000_000` piksel). Sınır, veri açılmadan önce IHDR'den denetlenir.
- Arama süresi varsayılan 60 sn, `--budget SANİYE`.
- Çıktı adı verilmezse `<ad>.fixed.png`. Girdinin üzerine hiçbir koşulda yazılmaz, var olan dosyanın üzerine yalnızca `--force` ile.
- Çıkış kodları: DOĞRULANDI ve AÇILIYOR 0, KISMİ 1, kullanım hatası 2, BAŞARISIZ 3, iptal 130.
- `search.py` PNG'yi bilmez, `formats/` komut satırını bilmez.

**Tam denetim:** `$PY -m ruff check . && $PY -m ruff format --check . && $PY -m mypy && $PY -m pytest -q` (`PY=~/.venvs/needfix/Scripts/python.exe`)

## Review Focus

1. `IEND`'den sonra veri olan dosya (CTF'lerde gizli veri olabilir): çıktıya alınmaz, ama yeri ve boyutu raporda yazılır. → Görev 4
2. Çöpün parçanın verisine değil uzunluk, ad veya CRC alanına düşmesi: yine çözülür. → Görev 2
3. IHDR'de çok büyük boyut yazan küçük dosya: bellek dolmadan anlaşılır mesajla durur. → Görev 4
4. Zaten sağlam dosya: "onarılacak bir şey yok" der, dosya yazmaz, 0 döner. → Görev 5
5. Geçmeli, paletli, 1 bit ve 16 bit resimler: çökmez, yanlış DOĞRULANDI demez. → Görev 4 ve 8

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `src/needfix/crc.py` (yeni) | CRC-32 hesabıyla silinecek yerleri bulma. PNG'yi bilmez |
| `src/needfix/formats/png_chunk.py` (yeni) | Tek bir parçanın onarımı: alanlar, ad, uzunluk, en fazla iki çöp |
| `src/needfix/formats/png_repair.py` (yeni) | Bütün dosya: imza, IHDR, parçaların birleştirilmesi, `verify` |
| `src/needfix/formats/png_picture.py` (yeni) | Satır düzeni, satırları açma, sakinlik modeli |
| `src/needfix/formats/png_search.py` (yeni) | Resme bakarak sıradaki çöp için aday bulma |
| `src/needfix/search.py` (yeni) | Süre sınırlı en iyi-önce arama. Formatı bilmez |
| `src/needfix/formats/base.py` | `Outcome`, `RepairResult` eklenir |
| `src/needfix/formats/__init__.py` | `repair` yönlendirmesi eklenir |
| `src/needfix/report.py`, `messages.py`, `cli.py`, `bench.py` | `repair` komutu ve onarım ölçümü |

---

## Faz 4a: Kesin onarım (v0.5.0)

### Task 1: CRC ile silinecek yeri bulma

**Files:** Create `src/needfix/crc.py`, Test `tests/test_crc.py`

**Interfaces:**
- Produces: `type Deletions = tuple[tuple[int, int], ...]` — artan sırada, çakışmayan `(offset, length)`; konumlar verilen verideki yerlerdir.
- Produces: `find_deletions(data: bytes, surplus: int, prefix_crc: int, crc: int, *, max_pieces: int = 2, limit: int = 2000, deadline: float | None = None) -> list[Deletions]` — toplam `surplus` baytlık, en fazla `max_pieces` parçalı silmelerden, kalan verinin `zlib.crc32(rest, prefix_crc) == crc` olmasını sağlayanlar. Tek parçalı çözüm varsa iki parçalılar aranmaz. `deadline`, `time.monotonic()` değeridir; dolunca o ana kadar bulunanlar döner.
- Produces: `remove(data: bytes, deletions: Deletions) -> bytes`

- [ ] **Step 1: Başarısız testleri yaz**

```python
def damaged(seed, size, lengths):
    rng = random.Random(seed)
    good = rng.randbytes(size)
    data = good
    for offset, length in zip(sorted(rng.sample(range(size + 1), len(lengths)), reverse=True), lengths):
        data = data[:offset] + rng.randbytes(length) + data[offset:]
    return good, data

@pytest.mark.parametrize("seed", range(20))
@pytest.mark.parametrize("lengths", [(1,), (300,), (4, 20), (1, 1), (60, 3)])
def test_original_is_among_the_solutions(seed, lengths):
    good, data = damaged(seed, 1500, lengths)
    found = find_deletions(data, sum(lengths), PREFIX, zlib.crc32(good, PREFIX))
    assert good in [remove(data, d) for d in found]
    assert all(zlib.crc32(remove(data, d), PREFIX) == zlib.crc32(good, PREFIX) for d in found)

def test_junk_at_both_ends()          # çöp 0 konumunda ve en sonda
def test_no_surplus_returns_one_empty_solution_only_when_crc_fits()   # [()] veya []
def test_surplus_larger_than_data_is_no_solution()                    # []
def test_result_size_is_limited()     # hepsi 0 olan 4000 bayt, limit=50 → len <= 50
def test_deadline_in_the_past_returns_quickly()                       # 200 KB, < 1 sn
```

- [ ] **Step 2: Çalıştır, başarısız olduğunu gör.** Run: `$PY -m pytest -q tests/test_crc.py` — Expected: `ModuleNotFoundError: needfix.crc`

- [ ] **Step 3: Uygula.** Her baytın CRC'ye katkısı kendi konumuna göre normalize edilir, böylece "a'dan önce kes, b'den sonra kes" iki bağımsız terime ayrılır ve ikinci terim sözlükten bulunur:

```python
# up(c): c times x^8 (one zero byte); down(c): the inverse. n = len(data) - surplus
# U[i] = sum of contributions of data[:i], byte j weighted with down applied j times
# S_k[i] = up applied k times to U[i]   (the same bytes once k bytes before them are gone)
# goal = down^n(crc ^ 0xFFFFFFFF) ^ (prefix_crc ^ 0xFFFFFFFF)
# one piece  (a, K):            U[a] ^ S_K[a + K] ^ S_K[-1] == goal
# two pieces (a, k1), (b, k2):  (U[a] ^ S_k1[a + k1]) ^ (S_k1[b] ^ S_K[b + k2] ^ S_K[-1]) == goal
#                               for every k1 in 1..K-1, with a + k1 < b
left: dict[int, list[int]]      # value of the first bracket -> every a, not only the first
```

- [ ] **Step 4: Testler geçsin.** Expected: hepsi geçer, dosya 10 saniyeden kısa sürer.
- [ ] **Step 5: Commit** — `feat: find junk with the CRC alone`

### Task 2: Tek bir parçanın onarımı

**Files:** Create `src/needfix/formats/png_chunk.py`, Modify `src/needfix/formats/png.py` (`_NAMES` → `CHUNK_NAMES`), Test `tests/test_png_chunk.py`

**Interfaces:**
- Consumes: `find_deletions`, `Region`, `Edit`.
- Produces: `@dataclass(frozen=True, slots=True) class ChunkFix: name: bytes; content: bytes; edits: tuple[Edit, ...]; pieces: int` — `edits` bölgenin kendi başlangıcına göre konumlanır, kanıtı `CERTAIN`.
- Produces: `fix_chunk(raw: bytes, expected: bytes | None, deadline: float) -> list[ChunkFix]` — `raw` tek bir bölgenin baytlarıdır. CRC'ye uyan bütün onarımlar, önce az parçalı olanlar. Boş liste: çözülemedi.
- Produces: `read_frame(raw: bytes) -> tuple[bytes, bytes, int, int] | None` — uzunluk ve ad alanı sağlamsa `(ad, çöplü içerik, fazlalık, yazan CRC)`; Görev 8 kullanır.

Denenen okumalar, sırayla: (1) alanlar sağlam, çöp içerikte; (2) uzunluk veya ad alanında bir çöp (`offset` 0–7) ve içerikte en fazla bir çöp; (3) CRC alanında bir çöp ve içerikte en fazla bir çöp; (4) yalnızca uzunluk alanı değişmiş; (5) yalnızca ad değişmiş; (6) içerik `IEND` gibi boşsa sabit 12 bayt.

- [ ] **Step 1: Başarısız testleri yaz**

```python
CHUNK = chunk(b"tEXt", b"Comment\0" + random.Random(1).randbytes(400))

@pytest.mark.parametrize("offset", [0, 2, 4, 6, 8, 200, 408, 410, 412])   # length, name, content, CRC
def test_one_piece_anywhere(offset):
    raw = CHUNK[:offset] + b"\x9d\x5a\x11\x7e\xc3" + CHUNK[offset:]
    fix = fix_chunk(raw, b"tEXt", FAR)[0]
    assert apply_edits(raw, fix.edits) == CHUNK and fix.pieces == 1

def test_two_pieces_in_the_content()
def test_one_piece_in_the_name_and_one_in_the_content()
def test_changed_length_field()       # tek REPLACE, konum 0, 4 bayt
def test_changed_name()               # tek REPLACE, konum 4, b"tEXt"
def test_healthy_chunk_needs_no_edit()                # pieces == 0, edits == ()
def test_iend_with_junk_anywhere()    # 0..12 arası her konum
def test_overwritten_content_is_not_solved()          # [] döner
def test_content_equals_what_the_edits_produce()
```

- [ ] **Step 2: Başarısız olduğunu gör.** Expected: `ModuleNotFoundError`
- [ ] **Step 3: Uygula.** `Region` başındaki çöp, `offset` 0'daki çöp olarak aynı yoldan çözülür.
- [ ] **Step 4: Testler geçsin**, tam denetim temiz.
- [ ] **Step 5: Commit** — `feat: repair a single PNG chunk`

### Task 3: Sonuç türleri ve imza

**Files:** Modify `src/needfix/formats/base.py`, Create `src/needfix/formats/png_repair.py`, Test `tests/test_png_repair.py`

**Interfaces:**
- Produces (`base.py`): `class Outcome(StrEnum): VERIFIED, OPENS, PARTIAL, FAILED`
- Produces (`base.py`): `@dataclass(frozen=True, slots=True) class RepairResult: outcome: Outcome; data: bytes; edits: tuple[Edit, ...]; unsolved: tuple[Region, ...]; checks_passed: int; checks_total: int`. `edits` özgün dosyadaki konumlarla; `apply_edits(source, edits) == data` her zaman doğrudur.
- Produces (`png_repair.py`): `signature_edits(head: bytes) -> tuple[Edit, ...]`

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("head", [
    SIG, b"", SIG[2:], b"\0" + SIG[1:], SIG[:3] + b"\x9d\x5a\x11" + SIG[3:], bytes(8), b"junk" + SIG,
])
def test_signature_is_restored(head):
    edits = signature_edits(head)
    assert apply_edits(head, edits) == SIG
    assert (edits == ()) == (head == SIG)
```

- [ ] **Step 2: Başarısız olduğunu gör.**
- [ ] **Step 3: Uygula.** `difflib.SequenceMatcher(None, head, SIGNATURE, autojunk=False).get_opcodes()` çıktısı düzenlemeye çevrilir. PNG imzasının tek geçerli değeri olduğu için kanıt `CERTAIN`.
- [ ] **Step 4: Testler geçsin.**
- [ ] **Step 5: Commit** — `feat: restore the PNG signature`

### Task 4: Bütün dosyanın onarımı ve doğrulama

**Files:** Modify `src/needfix/formats/png_repair.py`, `src/needfix/formats/__init__.py`, `src/needfix/messages.py`, Test `tests/test_png_repair.py`

**Interfaces:**
- Consumes: `analyze`, `fix_chunk`, `signature_edits`.
- Produces: `repair(data: bytes, deadline: float, jobs: int = 1) -> RepairResult`
- Produces: `verify(data: bytes) -> tuple[Outcome, int, int]` — sonuç, tutan ve toplam sağlama sayısı. Yalnızca verinin kendisine bakar; `repair` bu sonucu yükseltemez, yalnızca `VERIFIED`'ı `OPENS`'a düşürebilir.
- Produces: `MAX_PIXELS = 100_000_000`, `formats.repair(file_type, data, deadline, jobs) -> RepairResult | None` (desteklenmeyen türde `None`).

`verify` kuralları:

| Sonuç | Koşul |
|---|---|
| `VERIFIED` | İmza tam, IHDR ilk, bütün CRC'ler tutuyor, IDAT'lar birleşince zlib akışı Adler-32 dahil hatasız bitiyor, açılan boyut IHDR'nin gerektirdiğine tam eşit, her satır filtresi 0–4, Pillow açıyor |
| `OPENS` | Yukarıdakiler tutuyor ama `repair` IDAT dışındaki bir CRC'yi yeniden yazdı veya bozuk bir yardımcı parçayı çıkardı |
| `PARTIAL` | En az bir tam satır açılıyor |
| `FAILED` | Hiçbir satır açılmıyor |

Dosya düzeyindeki kararlar: Bir IDAT için birden çok çözüm varsa hepsi sırayla denenir (en fazla 200 birleşim), `VERIFIED` veren seçilir; hiçbiri vermezse ilki `PROBABLE` olur. IHDR bozuk ama açılan veri sağlamsa genişlik ve yükseklik, açılan boyutun bölenlerinden CRC'ye uyanla bulunur; bir veya iki baytı değişmiş IHDR, CRC farkından bulunur. `IEND` yoksa eklenir. CRC alanı bozulmuş IDAT'ın verisini Adler-32 doğruluyorsa CRC'si yeniden yazılır ve sonuç `VERIFIED` kalabilir. Çözülemeyen yardımcı parça (adının ilk harfi küçük) `PROBABLE` kanıtla çıkarılır. `IEND` sonrası `CERTAIN` kanıtla çıkarılır ve gerekçesi `trailing` olur.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("seed", range(25))
def test_one_piece_per_chunk_comes_back_exactly(seed)      # png(), her parçaya bir çöp + damage_header
    # result.data == original, outcome VERIFIED, unsolved == ()
def test_edits_reproduce_the_output()                      # apply_edits(source, edits) == data
def test_two_pieces_in_one_large_idat()                    # idat_size=10**9
def test_trailing_data_is_removed_and_reported()           # reason "trailing", offset ve length doğru
def test_wrong_size_in_ihdr_is_found()                     # genişlik+yükseklik baytları değişmiş → aynı dosya
def test_missing_iend_is_added()
def test_overwritten_crc_of_an_idat_is_rewritten()         # Adler tutuyor: birebir, VERIFIED
def test_unsolvable_text_chunk_is_left_out()               # OPENS, resim aynı
def test_overwritten_pixels_are_partial()                  # PARTIAL, unsolved IDAT'ı gösterir
def test_huge_dimensions_are_refused_before_decoding()     # 60000x60000: NeedFixError, tracemalloc < 50 MB
def test_right_crc_but_wrong_picture_size_is_not_verified()
def test_wrong_adler_is_not_verified()                     # CRC'si doğru yazılmış bozuk Adler
@pytest.mark.parametrize("kind", ["palette", "one-bit", "sixteen-bit", "grey-alpha", "interlaced"])
def test_other_kinds_of_pictures(kind)                     # tek çöp → birebir, VERIFIED
@given(...) def test_never_claims_a_wrong_result(...)      # rastgele hasar: VERIFIED ⇒ pikseller aynı; istisna yok
```

- [ ] **Step 2: Başarısız olduğunu gör.**
- [ ] **Step 3: Uygula.** Açma `zlib.decompressobj().decompress(data, max_length)` ile sınırlıdır. `tests/images.py` geçmeli resim üretemediği için küçük bir Adam7 yazıcısı eklenir.
- [ ] **Step 4: Testler geçsin**, tam denetim temiz.
- [ ] **Step 5: Commit** — `feat: repair PNG files and verify the result`

### Task 5: `needfix repair`

**Files:** Modify `src/needfix/cli.py`, `report.py`, `messages.py`, Test `tests/test_repair_command.py`

**Interfaces:**
- Produces (`report.py`): `render_repair(source_type: FileType, match: SignatureMatch | None, result: RepairResult, output: Path | None) -> str`, `repair_to_json(...) -> dict[str, object]` (alanlar: `type`, `outcome`, `checks_passed`, `checks_total`, `edits[{kind, offset, length, data, reason, evidence, state}]`, `unsolved[{label, offset, length}]`, `output`).
- Komut: `needfix repair DOSYA [-o ÇIKTI] [--type T] [--report R.json] [--budget 60] [--jobs N] [--force]`

Çıktı örneği:

```
Tür     : PNG (imza 8/8, araya 3 çöp bayt girmiş)
Silinen : 2 yerde 24 bayt (kesin 2)
Değişen : 1 yerde 4 bayt
Sonuç   : DOĞRULANDI, 4/4 sağlama toplamı tutuyor
Çıktı   : bozuk.fixed.png
```

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_repairs_and_writes_next_to_the_input()        # bozuk.fixed.png == özgün, girdi değişmedi, çıkış 0
def test_healthy_file_writes_nothing()                 # "Onarılacak bir şey yok", çıkış 0, yeni dosya yok
def test_partial_result_is_written_and_named()         # "KISMİ", çözülemeyen yerin adresi, çıkış 1
def test_failed_repair_writes_nothing()                # çıkış 3
def test_trailing_data_is_mentioned()                  # "dosya sonunda 512 bayt"
def test_existing_output_needs_force()                 # çıkış 2
def test_report_matches_the_output()                   # JSON'daki düzenlemeler uygulanınca çıktı çıkar
def test_unsupported_type()                            # JPEG: "henüz onarılamıyor", çıkış 2
def test_budget_must_be_positive()                     # çıkış 2
```

- [ ] **Step 2: Başarısız olduğunu gör.**
- [ ] **Step 3: Uygula.** Çıktı yolları aramadan önce denetlenir, böylece 60 saniye beklenip hata alınmaz.
- [ ] **Step 4: Testler geçsin.** Elle deneme: gerçek bir PNG kopyası `corrupt --count 2 --header` ile bozulur, onarılır, sha256 karşılaştırılır.
- [ ] **Step 5: Commit** — `feat: add the repair command`

### Task 6: Onarım ölçümü ve v0.5.0

**Files:** Modify `src/needfix/bench.py`, `cli.py`, `messages.py`, `README.md`, `README.tr.md`, Test `tests/test_bench.py`

**Interfaces:**
- `iter_cases(..., insertions: int = 10)`; `run_repair_bench(cases, budget: float, jobs: int) -> RepairSummary` — `exact`, `verified`, `falsely_verified`, `total` alanları `(FileType, JunkStyle)` başına. Dosyalar `ProcessPoolExecutor` ile paralel, her dosya tek işlemde.
- Komut: `needfix bench KLASÖR --repair [--count N] [--limit N] [--budget S] [--jobs N]`; `--limit` dosyaları seed ile seçer.

- [ ] **Step 1: Başarısız testleri yaz** — `test_exact_repairs_are_counted`, `test_wrong_but_verified_is_counted_separately` (sahte `repair` ile), `test_limit_is_reproducible`, `test_result_does_not_depend_on_jobs`.
- [ ] **Step 2: Başarısız olduğunu gör.**
- [ ] **Step 3: Uygula**, testler ve tam denetim geçsin.
- [ ] **Step 4: Ölç.** `needfix bench C:/Windows/SystemApps --repair --count N --limit 100` komutu N = 1 ve 2 için. Expected: `falsely_verified` 0; N = 1 ve N = 2 birebir ≥ %99. Altındaysa sebep bulunmadan sürüm çıkmaz.
- [ ] **Step 5: README'leri güncelle** (onarım örneği, ölçüm tablosu, "3 ve üstü çöp henüz çözülmüyor" sınırı), commit, v0.5.0, push, CI yeşil.

---

## Faz 4b: Resme bakarak onarım (v0.6.0)

### Task 7: Resim düzeni ve sakinlik modeli

**Files:** Create `src/needfix/formats/png_picture.py`, Test `tests/test_png_picture.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True, slots=True) class Layout: stride: int; bpp: int; total: int` ve `Layout.from_ihdr(ihdr: bytes) -> Layout | None` (geçmeli resimde `None`: resim katmanı onda çalışmaz).
- Produces: `unfilter(rows: bytes, previous: bytes, layout: Layout) -> Image.Image` — ilk satırı `previous` olan gri matris. Satırlar sıkıştırmasız küçük bir PNG'ye sarılıp Pillow'a açtırılır.
- Produces: `roughness(matrix, layout) -> bytes` — her 48 baytlık dilimin bir üst satırdan ortalama farkı (`ImageChops.difference` + `Image.reduce`).
- Produces: `CalmModel.learn(calm: bytes, noise: bytes = b"") -> CalmModel`, `CalmModel.score(values: bytes, start: tuple[float, float] = (0.0, 0.0)) -> tuple[float, float]` — `(toplam, en iyi ara toplam)`; sakin dilim artı, karıncalı dilim eksi puan alır. Önsel dağılım geometriktir (ortalama 6 ve 50, ağırlık 20), dilim puanı −4 ile 4 arasında kırpılır.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("filter_type", range(5))
def test_unfilter_matches_the_original_pixels(filter_type)
def test_partial_rows_continue_from_the_previous_row()
def test_noise_scores_below_a_calm_picture()
def test_score_can_continue()       # score(a + b) == score(b, start=score(a))
def test_interlaced_has_no_layout()
def test_width_smaller_than_one_segment()
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Commit** — `feat: tell a calm picture from noise`

### Task 8: Sıradaki çöp için adaylar

**Files:** Create `src/needfix/formats/png_search.py`, Test `tests/test_png_search.py`

**Interfaces:**
- Consumes: `Layout`, `CalmModel`, `read_frame`.
- Produces: `@dataclass(frozen=True, slots=True) class Guess: offset: int; length: int; gain: float`
- Produces: `class IdatState` — verinin `position` baytına kadarı doğru kabul edilir; `advance(offset: int, length: int) -> IdatState` özgün nesneyi değiştirmez.
- Produces: `alarms(state) -> list[int]`, `guesses(state, surplus: int, deadline: float, max_length: int = 64) -> list[Guess]` (kazanca göre azalan).

Yöntem (denemeden):
1. Veri silme yapılmadan açılır, dilim puanları toplanır. Toplam en yüksek değerinden 15 puan düşünce bir alarm yazılır ve sayım o yerden yeniden başlar.
2. Her alarm için `[yer − 600, yer + 100]` penceresinde her konum ve uzunluk denenir. `data[p-1] == data[p-1+k]` olan konum bir öncekiyle aynı sonucu verir, atlanır.
3. Eleme üç aşamalıdır: iki satır (en az 2500 bayt) → en iyi 1/12'si (en az 120) 9000 bayt → en iyi 40'ı 100.000 bayt. `p`'den önceki kısım bir kez hesaplanır.
4. Kazanç, silme yapılmamış hâle göre puan farkıdır. 60'ı geçen aday bulununca sonraki alarmlara bakılmaz.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_true_position_is_among_the_first_guesses()   # 20 seed, 3 çöplü 160x120 resim: ilk 5'te ≥ 14
def test_state_is_not_changed_by_advance()
def test_calm_edges_do_not_stop_the_search()          # resimde keskin yatay kenar, çöp sonra
def test_deadline_is_respected()
@pytest.mark.parametrize("kind", ["palette", "one-bit", "sixteen-bit"])
def test_other_kinds_do_not_crash(kind)
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Commit** — `feat: guess the next junk from the picture`

### Task 9: Süre sınırlı arama

**Files:** Create `src/needfix/search.py`, Modify `src/needfix/formats/png_repair.py`, Test `tests/test_search.py`, `tests/test_png_repair.py`

**Interfaces:**
- Produces: `class Problem[S, R](Protocol): def expand(self, state: S) -> Iterable[tuple[float, S]]; def finish(self, state: S) -> R | None; def progress(self, state: S) -> float`
- Produces: `best_first(problem, start, deadline) -> tuple[R | None, S]` — çözüm ve en çok ilerleyen durum.
- `png_repair.repair`: `fix_chunk` boş dönen veya hiçbir çözümü doğrulanmayan IDAT'ta devreye girer. `finish`, kalan fazlalığı `find_deletions` ile en fazla iki parçada çözer ve **yalnızca** Adler-32 ile boyut tutuyorsa sonuç döndürür. Birden çok IDAT varsa sırayla ilerlenir ve parça sınırlarında CRC denetlenir.
- Paralellik: `jobs > 1` ise pencereler `ProcessPoolExecutor` ile bölünür. Veri işçilere bir kez, başlatıcıyla verilir. Varsayılan `min(8, os.cpu_count() or 1)`.
- Süre dolunca en çok ilerleyen durumun silmeleri `PROBABLE` kanıtla uygulanır, sonuç en fazla `PARTIAL` olur.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_best_first_finds_the_cheapest_path()          # oyuncak problem
def test_best_first_returns_the_furthest_state_when_time_is_up()
@pytest.mark.parametrize("seed", SOLVED_SEEDS)         # uygulamada seçilen 5 seed, 3 çöp, tek IDAT
def test_three_pieces_in_one_idat(seed)                # birebir, VERIFIED
def test_accidental_crc_match_is_not_accepted()        # CRC tutan ama Adler tutmayan çözüm atlanır
def test_time_limit_gives_a_partial_picture()          # budget 1 sn: PARTIAL, silmeler PROBABLE, < 5 sn
def test_same_result_with_one_and_four_jobs()
def test_interrupt_stops_the_workers()                 # çıkış 130, işlem kalmaz
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. Tam test süresi 30 saniyeyi aşmaz.
- [ ] **Step 5: Commit** — `feat: search for many pieces of junk in one chunk`

### Task 10: Ölçüm, karar noktası ve v0.6.0

- [ ] **Step 1: Ölç.** `bench --repair --limit 40 --budget 60` komutu N = 3, 4, 6 ve 10 için. Expected: `falsely_verified` 0, N = 3 birebir ≥ %60.
- [ ] **Step 2: Karar.** N = 3 hedefin altındaysa en çok kaybedilen aşama (alarm, sıralama veya süre) ölçülür ve bir kez iyileştirilir. Yine altındaysa sonuç olduğu gibi yazılır, kalan iş ekrana bırakılır.
- [ ] **Step 3: Tasarımın 11. bölümündeki 10 çöp hedefini** ölçülen değere göre gerekçesiyle güncelle.
- [ ] **Step 4: README'leri güncelle**, commit, v0.6.0, push, CI yeşil.

## Bittiğinde

- Tam denetim temiz, CI iki sistemde ve üç Python sürümünde yeşil, bütün dalın bağımsız incelemesi yapılmış.
- 10 çöpte otomatik başarı düşük kalırsa sıradaki planın JPEG yerine ekran olması kullanıcıya önerilir: motor çöp başına birkaç aday üretir, doğru olanı insan gözü seçer.
