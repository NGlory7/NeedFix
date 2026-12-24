# GIF ve BMP Onarımı (Faz 6a) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `needfix repair` ve `needfix scan`, içine çöp karışmış ve başlığı bozulmuş GIF ve BMP dosyalarında da çalışır.

**Architecture:** İki biçim birbirine benzemez, bu yüzden her birinin kendi modülleri olur. BMP sıkıştırılmamıştır: çöpten sonra satırlar kayar, toplam fazlalık başlıktan bilinir. Motor satırları sırayla izler, bütün olası kaymaları birlikte taşır ve sonunda toplamı tam tutanı seçer. GIF'in verisi eşit boyda bloklara bölünmüştür: çöpün hangi blokta ve kaç bayt olduğu bu ızgaradan okunur, bloğun içindeki kesin yerini ise LZW kodlarının geçerliliği, üretilen piksel sayısı ve resmin düzgünlüğü belirler.

**Tech Stack:** Python 3.12+, Pillow (`ImageChops`, `ImageMath`), pytest, Hypothesis.

**Spec:** [docs/superpowers/specs/2026-12-22-needfix-design.md](../specs/2026-12-22-needfix-design.md), 6. bölümün GIF ve BMP kısmı, 10, 11 ve 12. bölümler.

## Deneme sonuçları

Plan yazılmadan önce tek kullanımlık betiklerle ölçüldü. Çöpler (4–20 bayt, üç tür) yalnızca resim verisine eklendi, başlık sağlamdı. Her dosya tek işlemle çalıştı. "Doğru", JPEG'deki gibi göze görünendir: 8×8'lik karelerin en az %95'inin parlaklığı doğru.

| Küme | 1 çöp | 3 çöp | 10 çöp | En uzun süre |
|---|---|---|---|---|
| BMP, 8 bit gri fotoğraf | 12/12 (hepsi bayt bayt aynı) | 17/18 (11'i aynı) | 8/18, resmin ortalama %88'i doğru | 13,5 sn |
| BMP, 24 bit renkli fotoğraf | 18/18 (17'si aynı; ilk, basit yöntemle) | 10/12 | 5/12, ortalama %87 | 14,5 sn |
| BMP, 256 renk paletli fotoğraf | 13/18 (basit yöntemle) | 10/12 | 4/12, ortalama %89 | 11,2 sn |
| GIF, 400 piksellik fotoğraf | 27/27 (25'i aynı) | 22/27 (20'si aynı) | 8/21 (6'sı aynı) | 45 sn |
| GIF, kurulu programlardan 22 dosya, ilk kare | 64/66 bayt bayt aynı | 38/66 (30'u aynı) | denenmedi | 18 sn |

24 bit ve paletli BMP'nin 1 ve 3 çöp sayıları daha katı bir ölçüyle alındı: baytların en az %95'i özgündekiyle aynı.

| Soru | Cevap |
|---|---|
| "En belirgin yeri sil, tekrarla" yöntemi BMP'de yeter mi? | Hayır. 3 çöpte 24 gri dosyanın 14'ü (bayt ölçüsüyle). Bir yanlış uzunluk sonrasını bozuyor. Bütün kaymaları birlikte izleyince 24'te 21 |
| BMP başlığına giren çöpün yeri, alanların birbirini tutmasından bulunur mu? | 300 denemenin 300'ünde doğru çözüm bulundu, 299'unda başka çözüm yoktu |
| Sağlam GIF'lerin veri blokları eşit boyda mı? | Kurulu programlardaki 112 farklı GIF'in hepsinde (255 ya da 254 bayt, sonuncusu hariç) |
| Sağlam BMP'lerin sonunda fazladan bayt olur mu? | 12 dosyanın 9'unda 2 bayt var ve başlık onları da sayıyor |
| GIF'te piksel sayısının tam çıkması doğruluğu kanıtlar mı? | Hayır. 3 çöpte tam çıkan 40 sonucun en az ikisi gözle görülür biçimde yanlıştı |

Bundan çıkanlar:

1. BMP tasarımda düşünüldüğünden çok daha kolay. Yerini kullanıcıya sormak şart değil, çoğu dosya kendiliğinden düzelir.
2. İki biçimde de en zor durum, iki çöpün aynı satıra ya da aynı bloğa düşmesi.
3. Dosyanın sonundaki fazlalık çöp olmayabilir. "Fazla bayt var, öyleyse içeride çöp vardır" varsayımı sağlam dosyayı bozar.

## Tasarımdan farklar (onaya sunulur)

| Tasarımdaki | Öneri | Neden |
|---|---|---|
| BMP'de kararı büyük ölçüde kullanıcı ekranda verir | BMP de otomatik onarılır | Kaymaları birlikte izleyen yöntemle 1 ve 3 çöpte 54 denemenin 49'u düzeldi |
| Faz 6 tek parça, v0.10.0 | 6a otomatik onarım v0.10.0 (bu plan), 6b ikisinin onarım ekranı v0.11.0, sonra v1.0.0 | JPEG'de olduğu gibi: otomatik sonuç ölçülmeden ekranın neyi sorması gerektiği bilinemez |
| GIF ve BMP için sayısal hedef yok | Aşağıdaki hedefler; başarı göze görünene göre ölçülür | Çöpün birkaç bayt yanındaki silme aynı resmi verir |
| GIF ve BMP en fazla AÇILIYOR alır | Aynı kalır, koşulu netleşir: GIF'te **her karenin** piksel sayısı tam ve bitiş kodu yerinde, BMP'de silinenlerin toplamı fazlalığa eşit | Yarım kalmış onarım da "açılır" |

Kapsam dışı, ama söylenir: sıkıştırılmış BMP (RLE), 12 baytlık eski OS/2 başlığı, blokları eşit boyda olmayan GIF'te resim verisi (yalnızca başlık ve öteki bölümler onarılır). Onarım ekranı GIF ve BMP için bu sürümde açılmaz, `needfix ui` bunu söyler.

## Global Constraints

- Önceki planların kısıtları geçerlidir: Python 3.12+, onarım için tek çalışma zamanı bağımlılığı Pillow, Türkçe metinler yalnızca `messages.py` içinde, kod ve commit mesajları İngilizce, commit'ler `main`'e, commit e-postası noreply adresi.
- Hiçbir silme kuralı belirli bir bayta veya desene bağlı olamaz.
- GIF ve BMP hiçbir zaman DOĞRULANDI almaz.
- Sağlam bir dosya değişmez: en az 100 gerçek ve 200 üretilmiş GIF ve BMP'de 0 değişiklik. Sonunda fazladan veri olan sağlam dosyada yalnızca o veri ayrılır ve bildirilir.
- Süre bütçesine uyulur; bozuk girdi hata dökümü üretmez; 100 milyon pikselden büyük resim reddedilir. GIF'te sınır, bütün karelerin toplamı için de geçerlidir.
- PNG ve JPEG sonuçları değişmez.
- **Yayım sırası:** push → CI yeşil → rastgele denemelerin sonucu okunmuş → etiket. Aynı komutta ikisi yapılmaz.

**Hedefler** (bozuk başlık dahil, dosya başına 8 işlem, 60 sn; resmin en az %95'i doğru):

| Ölçüt | 1 çöp | 3 çöp | 10 çöp |
|---|---|---|---|
| BMP, fotoğraflar | ≥ %95 | ≥ %85 | ≥ %40 |
| GIF, fotoğraflar | ≥ %95 | ≥ %75 | ≥ %35 |
| GIF, gerçek dosyalar | ≥ %90 | ≥ %55 | ölçülür, hedef yok |

**Tam denetim:** `$PY -m ruff check . && $PY -m ruff format --check . && $PY -m mypy && $PY -m pytest -q` (`PY=~/.venvs/needfix/Scripts/python.exe`)

## Review Focus

1. Sonunda gizli veri ya da 2 dolgu baytı olan sağlam BMP ve GIF: içeriden hiçbir şey silinmemeli, veri "sonda fazlalık" diye bildirilmeli. → Görev 3 ve 6
2. Piksel sayısı tam ama resmi yanlış GIF: aynı sayıyı veren çözümler arasından resmi en düzgün olan seçilmeli, emin olunamayan yer listelenmeli. → Görev 6
3. Kötü niyetli dosya: birkaç baytta dev boyut, binlerce kare, hiç bitmeyen blok zinciri, bozuk LZW. Süre ve bellek sınırlı kalmalı. → Görev 4 ve 5
4. İki çöpün aynı satıra (BMP) veya aynı bloğa (GIF) düşmesi: sonuç KISMİ olabilir ama öteki çöplerin onarımı bozulmamalı. → Görev 3 ve 6
5. Küçük ve düz resimler (birkaç satırlık ikon, tek renk, 1 ve 4 bit): çökme olmamalı, tek renkli yerdeki belirsizlik yanlış uzunluk seçtirmemeli. → Görev 3

## Dosya yapısı

| Dosya (hepsi yeni) | Sorumluluk |
|---|---|
| `src/needfix/formats/bmp.py` | Başlığı okur, yapıyı çıkarır (`analyze`) |
| `src/needfix/formats/bmp_rows.py` | Piksel satırlarını izler, silinecek yerleri bulur |
| `src/needfix/formats/bmp_repair.py` | Başlığı onarır, bütün dosyayı birleştirir |
| `src/needfix/formats/gif.py` | Bölümleri okur, yapıyı çıkarır (`analyze`) |
| `src/needfix/formats/gif_lzw.py` | Kopyalanabilen durumu olan LZW çözücü |
| `src/needfix/formats/gif_grid.py` | Blok ızgarasında en az çöple açıklanan yolu bulur |
| `src/needfix/formats/gif_repair.py` | Kareleri ve bölümleri onarır, bütün dosyayı birleştirir |

Değişenler: `formats/__init__.py`, `cli.py`, `bench.py`, `messages.py`, `report.py`, `tools/fuzz_repair.py`, `README.md`, `README.tr.md`, tasarım belgesi.

---

### Task 1: BMP'nin yapısı ve `scan`

**Files:** Create `src/needfix/formats/bmp.py`; Modify `formats/__init__.py`, `messages.py`, `report.py`; Test `tests/test_bmp_structure.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True, slots=True)
class Info:
    start: int            # piksellerin başladığı yer
    width: int
    height: int           # her zaman pozitif
    top_down: bool
    depth: int            # 1, 4, 8, 16, 24, 32
    palette: bytes        # renk başına 4 bayt, yoksa boş
    readable: bool        # sıkıştırılmamış, bilinen başlık
    file_size: int        # başlığın söylediği dosya boyu
    stride: int           # property: satır başına bayt, 4'ün katı
    size: int             # property: stride * height

def read_info(data: bytes) -> Info | None
def analyze(data: bytes) -> Structure    # bölümler: signature, header, palette, pixels, trailing
```

- Sağlam sayılma koşulu: alanlar tutarlı ve `len(data) - (start + size)` 0 ile 3 arasında. Fazlası varsa `pixels` bölümünün `surplus` değeri fazlalıktır, ama nerede olduğu bilinmediği için dosya "bozuk" sayılır.

- [ ] **Step 1: Başarısız testleri yaz** — `test_healthy_files` (1, 4, 8, 16, 24, 32 bit; yukarıdan aşağı; `BITFIELDS`; 40, 108 ve 124 baytlık başlık; sonda 2 dolgu baytı: hepsi `healthy`), `test_regions_cover_the_file`, `test_surplus_is_told`, `test_compressed_files_are_only_recognised` (RLE8: `checked` False), `test_damaged_fields` (alanların her biri sırayla bozulunca `healthy` False, çökme yok), `test_scan_exit_codes`.
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. `messages.NOT_PROVEN` ve `NOTHING_FOUND` içindeki "JPEG'de" sözü dosyanın türüyle yazılır.
- [ ] **Step 5: Commit** — `feat: map the structure of BMP files`

### Task 2: BMP başlığının onarımı

**Files:** Create `src/needfix/formats/bmp_repair.py`; Test `tests/test_bmp_header.py`

**Interfaces:**
- Produces: `repair_header(data: bytes, deadline: float) -> HeaderFix`, `HeaderFix(edits: tuple[Edit, ...], info: Info | None, unsolved: tuple[Region, ...])`.
- Yöntem: başlık ve paletin her yerinde 1–64 baytlık silmeler denenir. Geçerli çözüm: `planes == 1`, bilinen `depth`, bilinen başlık boyu, `start` ile palet boyu tutar, `file_size` hesaplanan boydan 0–3 bayt fazladır ve gerçek dosya bundan kısa değildir. İlk 14 baytın üzerine yazılan sabit ya da hesaplanabilen alanları (imza, dosya boyu, `start`) geri yazılır. Birden çok çözümde en az bayt değiştiren, eşitse ilk satırları birbirine en iyi uyan seçilir.

- [ ] **Step 1: Başarısız testleri yaz** — `test_junk_anywhere_in_the_header` (300 rastgele yer, dört renk türü: `info` özgünle aynı), `test_overwritten_start` (ilk 10 baytın 1–4'ü değişmiş), `test_junk_in_the_palette` (palet çöpten sonra kayar: resmin parlaklığı en az %90 doğru), `test_header_and_pixels_are_damaged` (başlıkta 1, piksellerde 3 çöp), `test_nonsense_ends_in_time`.
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Commit** — `feat: repair BMP headers`

### Task 3: BMP satırlarını izleme

**Files:** Create `src/needfix/formats/bmp_rows.py`; Modify `bmp_repair.py`, `formats/__init__.py`; Test `tests/test_bmp_rows.py`, `tests/test_bmp_repair.py`

**Interfaces:**
- Consumes: `Info`, `repair_header`, `needfix.workers.Check`.
- Produces: `follow(data: bytes, info: Info, surplus: int, check: Check) -> Way | None`, `Way(deletions: Deletions, trailing: int, cost: float)`; yerler `data` içindeki piksellerin başından sayılır, `sum(uzunluklar) + trailing == surplus`.
- Produces: `bmp_repair.repair(data, deadline, jobs=1) -> RepairResult`.

Yöntem (denemede ölçülen biçimiyle):

1. Durum, o satıra kadar silinen toplam bayttır (0'dan fazlalığa kadar). Her durum için en ucuz yol tutulur; en çok 64 durum.
2. Bir satırın maliyeti, üstündeki satıra farkıdır (bayt başına en çok 40). Paletli resimde bayt yerine rengin parlaklığı kullanılır.
3. Satırın içinde bir yerde 1–64 bayt silinebilir. Yer, "buraya kadar eski kayma, buradan sonra yeni kayma" farkını en aza indiren noktadır. Bütün uzunluklar tek resimde topluca karşılaştırılır.
4. Her silmenin sabit bir bedeli vardır. Yolun sonunda kalan fazlalık `trailing` olabilir: hiç silme yapmayan yol en ucuzsa dosya sağlamdır, sonunda veri vardır.
5. Aynı satırdaki ikinci çöp için, yol bittikten sonra maliyeti hâlâ yüksek satırlarda iki parçaya bölme denenir.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("mode", ["L", "RGB", "P", "RGBX"])
def test_one_piece_comes_back_byte_for_byte(mode)          # 10 yer, en az 9'u bayt bayt aynı
@pytest.mark.parametrize("seed", range(4))
def test_three_pieces(seed)                                 # görünenin ≥ %95'i doğru, toplam tam
def test_hidden_data_behind_a_healthy_picture()             # 1, 40 ve 5000 bayt: yalnızca "trailing"
def test_padding_is_left_alone()                            # sonda 2 bayt: düzenleme yok, OPENS
def test_junk_and_hidden_data_together()                    # 2 çöp + sonda 300 bayt
def test_two_pieces_in_one_row_do_not_spoil_the_others()    # 4 çöp, ikisi aynı satırda: ≥ %90 doğru
@pytest.mark.parametrize("size", [(1, 1), (3, 2), (16, 16), (500, 3)])
def test_small_and_plain_pictures(size)                     # 1, 4, 8 bit ve tek renk: çökme yok, toplam tam
def test_top_down_pictures()
def test_budget_is_kept()                                   # 9000x9000, 0,5 sn: < 3 sn, KISMİ, in_time False
def test_opens_only_with_the_right_size()                   # silinenler fazlalığa eşit değilse OPENS değil
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Ölç** — fotoğraflar 24 bit ve paletli BMP'ye çevrilir, 1, 3 ve 10 çöp. Hedefler tutmalı; 1 megapikselde tek işlem ≤ 20 sn.
- [ ] **Step 6: Commit** — `feat: repair BMP files by following their rows`

### Task 4: GIF'in yapısı ve LZW

**Files:** Create `src/needfix/formats/gif.py`, `gif_lzw.py`; Modify `formats/__init__.py`, `messages.py`; Test `tests/test_gif_structure.py`, `tests/test_gif_lzw.py`

**Interfaces:**
- Produces:

```python
class Lzw:                                    # gif_lzw.py
    def __init__(self, code_size: int) -> None
    def copy(self) -> "Lzw"
    def feed(self, data: bytes) -> bytes      # üretilen pikseller; geçersiz kodda durur
    pixels: int; ended: bool; broken: bool

@dataclass(frozen=True, slots=True)
class Block:                                  # gif.py
    kind: str                                 # "header", "palette", "control", "extension", "picture", "end"
    offset: int; length: int
    healthy: bool

@dataclass(frozen=True, slots=True)
class Picture:
    data: int                                 # ilk uzunluk baytının yeri
    end: int                                  # kapanış 00'ının arkası
    width: int; height: int
    palette: bytes
    code_size: int
    interlaced: bool

def blocks(data: bytes) -> tuple[list[Block], list[Picture]]
def analyze(data: bytes) -> Structure
```

- Bir resim, yalnızca kodlar geçerli, piksel sayısı `width * height` ve bitiş kodu yerindeyse sağlamdır.

- [ ] **Step 1: Başarısız testleri yaz** — `test_decoder_agrees_with_pillow` (2–256 renk, gri, geçmeli, tek renk, 1×1), `test_copy_goes_on_alone`, `test_invalid_codes_stop_it`, `test_dictionary_that_stays_full` (temizleme kodunu geciktiren kodlayıcı), `test_healthy_files` (GIF87a, animasyon, yorum, yerel palet, sonda veri), `test_every_damaged_byte_ends_quietly` (Hypothesis), `test_hostile_files` (65535×65535, 10.000 kare, kapanmayan zincir: < 3 sn, < 200 MB).
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. 1 MB'lık GIF'te `analyze` ≤ 3 sn.
- [ ] **Step 5: Commit** — `feat: map the structure of GIF files`

### Task 5: Blok ızgarası

**Files:** Create `src/needfix/formats/gif_grid.py`; Test `tests/test_gif_grid.py`

**Interfaces:**
- Produces: `Cell(start: int, size: int, junk: int)` — bir bloğun içeriği nerede başlar, kaç bayt olmalı, içinde kaç bayt fazla var.
- Produces: `grid(data: bytes, start: int, check: Check, longest: int = 64) -> list[Grid]`, `Grid(cells: tuple[Cell, ...], end: int, pieces: int)` — en az çöple açıklanan en çok 5 yol, en iyisi önce.
- Kurallar: bloğun olağan boyu ilk uzunluk baytlarının çoğunluğundan bulunur (255'e sabitlenmez). Yol, ancak kapanış `00`'ının arkasında geçerli bir bölüm başlıyorsa ya da dosya bitiyorsa tamamlanır.

- [ ] **Step 1: Başarısız testleri yaz** — `test_healthy_grid`, `test_other_block_sizes` (254, 200, 100), `test_junk_is_put_into_the_right_block` (5 çöp, farklı bloklar: hepsinin bloğu ve uzunluğu doğru), `test_neighbouring_blocks`, `test_junk_in_front_of_a_length_byte`, `test_last_block`, `test_accidental_end` (veride rastlantıyla `00 3B` geçer), `test_uneven_blocks_are_refused`, `test_long_chains_end_in_time`.
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Commit** — `feat: find the blocks of a GIF picture that hold junk`

### Task 6: GIF'in onarımı

**Files:** Create `src/needfix/formats/gif_repair.py`; Modify `formats/__init__.py`; Test `tests/test_gif_repair.py`

**Interfaces:**
- Consumes: `Lzw`, `blocks`, `grid`, `needfix.workers.Team`.
- Produces: `repair(data: bytes, deadline: float, jobs: int = 1) -> RepairResult`.

Yöntem:

1. Bozuk bir blokta silmenin 256 olası yeri vardır. Her biri, bir sonraki bozuk bloğa kadar çözülür; geçersiz kod çıkan ya da çok piksel üreten elenir.
2. Kalanlar, piksellerin üst satıra (geçmeli resimde aynı geçişteki satıra) farkıyla sıralanır. En iyi 30 yol sürdürülür; maliyet bütün yol boyunca toplanır.
3. Resmin sonunda piksel sayısı tam ve bitiş kodu yerinde olan yollar öne geçer, aralarından toplam maliyeti en düşük olan seçilir. İkincisi ona çok yakınsa ve başka bir resim veriyorsa yer şüpheli diye listelenir.
4. Aynı blokta iki çöp varsa: uzunluk ikiye bölünür, ilk silmenin geçersiz kodu en geç veren yerleri tutulup ikinci silme aranır.
5. Başlık, bölümler ve palet: sabit alanlar ve bölüm uzunlukları tutana kadar 1–64 baytlık silmeler denenir. Paletteki çöpün yeri, resmin en düzgün göründüğü silmedir. Eksik bitiş `3B` eklenir, arkasındaki veri ayrılıp bildirilir.
6. Animasyonda kareler ayrı ayrı onarılır, süre kalan karelere bölünür. Onarılamayan kare olduğu gibi kalır ve bildirilir.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("seed", range(8))
def test_one_piece_comes_back(seed)                         # resim özgünle aynı, OPENS
def test_three_pieces_in_different_blocks()                 # resim özgünle aynı
def test_two_pieces_in_one_block()
def test_two_pieces_in_one_block_do_not_spoil_the_others()  # 4 çöp: öteki iki yer doğru silinmiş
@pytest.mark.parametrize("kind", ["interlaced", "grey", "two colours", "local palette", "gif87"])
def test_other_kinds(kind)
def test_every_picture_of_an_animation()                    # 4 kare, her birinde 1 çöp
def test_damaged_picture_in_an_animation_is_reported()
def test_junk_in_the_header_and_in_the_palette()
def test_missing_end_and_hidden_data()
def test_smoothest_picture_wins_if_the_count_is_right()     # sayısı tam iki çözümden doğru olanı
def test_opens_only_if_every_picture_is_complete()
def test_healthy_files_are_left_alone()                     # 60 üretilmiş dosya
def test_jobs_give_the_same_result()
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Ölç** — fotoğraflar ve kurulu programlardaki GIF'ler, 1, 3 ve 10 çöp. Hedefler tutmalı.
- [ ] **Step 6: Commit** — `feat: repair GIF files`

### Task 7: Komutlar, ölçüm ve belgeler

**Files:** Modify `cli.py`, `bench.py`, `messages.py`, `report.py`, `tools/fuzz_repair.py`, `README.md`, `README.tr.md`, tasarım belgesi (6, 11 ve 12. bölümler), `src/needfix/__init__.py`; Test `tests/test_repair_command.py`, `tests/test_bench.py`, `tests/test_ui.py`

**Interfaces:**
- Çıktı adları `.fixed.gif` ve `.fixed.bmp`. `needfix ui` GIF ve BMP'de `messages.no_screen` ile çıkar (çıkış 2).
- `bench --repair` göze görünen doğruluğu PNG dışındaki her tür için yazar. `iter_cases(..., convert: FileType | None = None, convert_size: int | None = None)`; komutta `--as {png,gif,bmp} --size PİKSEL`. Bugünkü `--as-png N`, `--as png --size N` ile aynı işi yapmayı sürdürür.
- `tools/fuzz_repair.py --type {png,jpeg,gif,bmp}`; VERIFIED görülürse WRONG sayılır.

- [ ] **Step 1: Başarısız testleri yaz** — `test_repair_writes_the_right_suffix` (gif, bmp), `test_repair_messages_name_the_type`, `test_ui_has_no_screen_for_gif_and_bmp`, `test_bench_converts_photos` (gif, bmp), `test_as_png_still_works`.
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Belgeler:** nasıl çalıştığı, ölçülen sayılar (seçim kümesiyle aynı dosyalar olduğu söylenir), bilinen sınırlar. Tasarım belgesinde faz tablosu 6a ve 6b olur.
- [ ] **Step 6: Commit** — `docs: describe the repair of GIF and BMP files`

## Kapanış

- [ ] GIF ve BMP için 20.000'er rastgele dosya: 0 çökme, 0 DOĞRULANDI, 0 süre aşımı. PNG ve JPEG'de sonuçlar v0.9.0 ile aynı (aynı dosyalarla düzenlemeler karşılaştırılır).
- [ ] En az 100 gerçek ve 200 üretilmiş sağlam GIF ve BMP'de 0 değişiklik.
- [ ] Bütün dal için tek bağımsız inceleme; önemli bulgular önce başarısız testle düzeltilir.
- [ ] Sürüm 0.10.0 → push → CI yeşil → rastgele denemelerin sonucu okunmuş → `v0.10.0` etiketi.
