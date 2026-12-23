# JPEG Onarımı (Faz 5) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `needfix repair bozuk` ve `needfix scan bozuk` JPEG dosyalarında da çalışır: araya girmiş çöpleri bulur, siler, resmi yerine oturtur ve ne kadar emin olduğunu dürüstçe söyler.

**Architecture:** JPEG verisi bir çöpten sonra kendiliğinden yeniden hizalanır; geriye kaymış ve rengi değişmiş bir resim kalır. Bu yüzden çöpler birbirinden bağımsız aranır. Küçük bir çözücü her bloğun yerini ve ortalama rengini çıkarır, bir önceki satıra uymayan yerler olay olur. Her olay için binlerce silme blok ortalamalarıyla elenir, kalan en iyi yüzler tek bir yapay JPEG'e dizilip Pillow ile açılır ve kararı pikseller verir.

**Tech Stack:** Python 3.12+, Pillow, pytest, Hypothesis. Yeni bağımlılık yok.

**Spec:** [docs/superpowers/specs/2026-12-22-needfix-design.md](../specs/2026-12-22-needfix-design.md), 6, 10, 11 ve 12. bölümler.

## Deneme sonuçları

Plan yazılmadan önce tek kullanımlık betiklerle ölçüldü. Resimler `C:/Windows/Web` altındaki fotoğrafların en çok 700 piksellik, kalite 85 kopyalarıdır (5–57 KB); aralarında birkaç aynı resim var. "Doğru alan", 8×8 piksellik karelerden parlaklığı özgününden en çok 6/255 sapanların payıdır.

| Soru | Sonuç | Plana etkisi |
|---|---|---|
| Bu bilgisayardaki JPEG'ler nasıl? (2.222 dosya) | %96 düz (baseline), %4 kademeli; %3'ünde yeniden başlatma işareti var | Otomatik onarım düz JPEG için |
| Çöpten sonra veri yeniden hizalanıyor mu? | Evet. 10 çöplü dosyalarda neredeyse hepsi hizalandı; ortanca 90 bayt, yaklaşık 14 blok sonra | Çöpler tek tek ve sırasız aranabilir |
| Fazladan kaç blok olduğu bilinebilir mi? | Evet, hiçbir şey çözülmeden; denenen her dosyada en çok 1 birim hatayla | Sonuç için güçlü bir denetim |
| Yeri yaklaşık bilinen tek çöpte resim doğru yere oturuyor mu? | 108 denemenin 102'sinde; kalanların bir kısmı düz renkli yerler | Arama yöntemi güvenilir |
| Yalnızca blok ortalamalarıyla karar verilebilir mi? | Hayır, gerçek ve yanlış düzeltmenin puanı iç içe | Kararı pikseller verir |
| Başlık ne kadar risk altında? | Gerekli kısmı dosyanın yaklaşık %1'i. Huffman tabloları dosyaların yalnızca %10'unda standart | Standart tablo varsayılamaz, tablo kuralları denetlenir |

**Baştan sona, yeri bilinmeyen çöplerle** (dosya başına tek işlem, 50–400 saniye):

| Çöp | Dosya | Doğru alan, ortalama | %95'in üzerine çıkan |
|---|---|---|---|
| 1 | 21 | %65 → %96 | 20 |
| 3 | 22 | %54 → %93 | 17 |
| 10 | 21 | %29 → %70 | 7 |

Kabul edilen silmelerin çoğu gerçek çöpün birkaç bayt yakınındadır. Takılan dosyalarda çoğunlukla bir iki çöp bulunamamıştır ve resmin o noktadan sonrası bir iki blok kaymıştır; içeriği yine okunur.

**Tehlike:** Sağlam 13 dosyanın 2'sinde deneme kodu gereksiz yere silme yapardı. Bu yanlış silmelerde piksel farkı ancak 0,62–0,72 katına iniyor, gerçek çöplerde çoğunlukla 0,15–0,45 katına.

## Tasarımdan farklar (onaya sunulur)

| Şimdiki | Öneri | Neden |
|---|---|---|
| Ölçüt: 10 çöpte AÇILIYOR ≥ %60 | Ölçüt: resmin doğru alanı ≥ %95 olan dosyaların payı; ayrıca ortalama doğru alan | JPEG, resmi yanlışken de "açılır". Denemede blok sayısı tam tutan bir dosyanın yalnızca %33'ü doğruydu |
| AÇILIYOR = hatasız açılıyor | JPEG'de ek koşul: blok sayısı tam tutmalı ve uyumsuz satır kalmamalı, yoksa KISMİ | Aynı neden |
| Kademeli JPEG'in taraması ekrana bırakılır | Bu sürümde yalnızca başlığı onarılır, taramaya dokunulmaz ve bu söylenir | %4'lük bir grup için ayrı bir çözücü gerekir |
| Faz 5 tek parça, v0.8.0 | 5a otomatik onarım v0.8.0 (bu plan), 5b JPEG'in ekranı v0.9.0, GIF/BMP v0.10.0 | Otomatik sonuç ölçülmeden ekranın neyi sorması gerektiği bilinemez |

## Global Constraints

- Önceki planların kısıtları geçerlidir: Python 3.12+, tek çalışma zamanı bağımlılığı Pillow, girdi sınırı 50 MB, açılmış görsel sınırı 100 megapiksel, Türkçe metinler yalnızca `messages.py` içinde, kod ve commit mesajları İngilizce, commit'ler `main`'e.
- **JPEG hiçbir zaman DOĞRULANDI almaz.** Sağlam bir JPEG'in sonucu düzenlemesiz AÇILIYOR'dur, çıktı yazılmaz ve "sağlam görünüyor, JPEG'de bunu kanıtlayacak sağlama toplamı yok" denir.
- **Sağlam bir JPEG'den tek bayt silinmez.** Ölçümdeki hedef: 200 sağlam dosyada 0 düzenleme.
- Her silme `Evidence.PROBABLE` olur. `CERTAIN` yalnızca imza ve bölüm işaretleri gibi tek değeri olabilen baytlar içindir.
- Belirli bir bayta veya desene özel kural yazılmaz. JPEG'in kendi kuralı olan `FF 00` ve işaretler bunun dışındadır.
- Resmin bitişinden (`FF D9`) sonraki veri çıktıya alınmaz ama yeri ve boyu bildirilir.
- Çıktı adı verilmezse `<ad>.fixed.jpg`.
- `formats/` komut satırını ve ekranı bilmez. Arama süresi varsayılan 60 sn.
- **Yayım sırası:** push → CI yeşil → rastgele denemelerin sonucu okunmuş → etiket.

**Tam denetim:** `$PY -m ruff check . && $PY -m ruff format --check . && $PY -m mypy && $PY -m pytest -q` (`PY=~/.venvs/needfix/Scripts/python.exe`)

## Review Focus

1. Sağlam veya çok az hasarlı bir JPEG'in onarımla bozulması (keskin çapraz kenarlı, çizim gibi veya düz renkli resimler). → Görev 4, 8
2. Resmin bir kısmı kaymışken AÇILIYOR denmesi. → Görev 5
3. Kötü niyetli dosya: 65535×65535 boyut, 100 bin tablo, sonsuz tarama, bozuk Huffman tablosu; süre ve bellek sınırı tutmalı. → Görev 1, 2, 5
4. Exif içindeki küçük resim (dosyanın içinde ikinci bir `FF D8 … FF D9`) ve resmin arkasına saklanmış veri. → Görev 1
5. Gri, CMYK, 4:2:0/4:2:2/4:1:1 örneklemeli ve birden çok taramalı düz JPEG: ya doğru çalışmalı ya da desteklenmediği söylenmeli. → Görev 2

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `src/needfix/formats/jpeg.py` | Bölümler, çerçeve bilgisi, `analyze` |
| `src/needfix/formats/jpeg_scan.py` | Tablolar, blok çözücü, dosyanın baştan sona görünümü |
| `src/needfix/formats/jpeg_strips.py` | Birçok blok dizisini tek yapay JPEG olarak açma |
| `src/needfix/formats/jpeg_search.py` | Olaylar, silme adayları, piksellerle karar |
| `src/needfix/formats/jpeg_header.py` | Başlık ve tablo onarımı |
| `src/needfix/formats/jpeg_repair.py` | Bütün dosyanın onarımı ve sonucun değerlendirilmesi |
| `src/needfix/workers.py` | Değişir: oturumdaki işlem havuzu buraya taşınır (`Team`) |
| `src/needfix/bench.py`, `cli.py`, `messages.py`, `report.py`, `formats/__init__.py` | Değişir: JPEG'i de tanır |
| `tests/images.py` | Değişir: örnekleme, kalite ve yeniden başlatma seçenekli `jpeg_photo` |

---

### Task 1: Bölümler ve `scan`

**Files:** Create `src/needfix/formats/jpeg.py`, Modify `formats/__init__.py`, `messages.py`, Test `tests/test_jpeg_structure.py`

**Interfaces:**
- Produces:

```python
@dataclass(frozen=True, slots=True)
class Segment: marker: int; offset: int; content: bytes; surplus: int   # surplus 0 = sağlam

@dataclass(frozen=True, slots=True)
class Frame:                                     # SOF, DHT, DQT, SOS ve DRI'den
    width: int; height: int; components: tuple[Component, ...]; tables: dict[int, Table]
    interval: int; progressive: bool

def segments(data: bytes) -> tuple[list[Segment], int]      # ve taramanın başladığı yer
def end_of_image(data: bytes, start: int) -> int            # taramayı bitiren FF D9, ya da dosyanın sonu
def analyze(data: bytes) -> Structure
```

- Bir bölümün uzunluğu geçerli bir sonraki işarete götürmüyorsa en çok 64 bayt ilerideki ilk geçerli işaret aranır; fark `surplus` olur.
- `analyze` etiketleri: `signature`, `APP0`…, `DQT`, `SOF0`, `DHT`, `SOS`, `scan`, `EOI`, `trailing`. Tarama, blok sayısı tutuyorsa sağlamdır (Görev 2'den sonra bağlanır; o zamana dek `healthy=False`).

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("subsampling", [0, 1, 2])
def test_healthy_file_is_complete(subsampling)                 # bütün bölümler sağlam, complete
def test_regions_always_cover_the_file(seed)                   # rastgele hasar: boşluksuz, sırayla
def test_junk_in_a_segment_gives_its_surplus(marker, length)   # DQT, DHT, SOF: surplus == length
def test_thumbnail_in_exif_is_not_the_picture()                # APP1 içinde bütün bir JPEG
def test_data_behind_the_picture_is_trailing()
def test_hostile_sizes_and_many_segments_are_fast()            # 65535x65535, 100_000 bölüm < 2 sn
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Commit** — `feat: map the structure of JPEG files`

### Task 2: Blok çözücü

**Files:** Create `src/needfix/formats/jpeg_scan.py`, Test `tests/test_jpeg_scan.py`

**Interfaces:**
- Consumes: `Frame`.
- Produces:

```python
def unstuffed(raw: bytes) -> tuple[bytes, array[int]]        # FF 00 → FF; her baytın raw'daki yeri
class Blocks:                                                # (yer, tür) → sonraki yer ve DC farkı, bir kez hesaplanır
    def step(self, position: int, kind: int) -> tuple[int, int] | None
@dataclass
class Overview:                                              # veri baştan sona, imkânsız yerler atlanarak
    positions: list[int]; values: list[int]; sizes: list[float]; impossible: list[int]
    units_too_many: float; bits_left: int
def overview(frame: Frame, data: bytes) -> Overview
```

- 16 bitlik tek tablo aramasıyla kod, değer boyu ve atlama birlikte bulunur; AC değerleri hesaplanmaz. Hedef hız: en az 1 MB/sn.
- Desteklenmeyen düzen (kademeli, aritmetik, birden çok tarama, 12 bit) `NeedFixError` değil, `None` döndürür; üst katman bunu söyler.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize(("subsampling", "mode"), [(0, "RGB"), (1, "RGB"), (2, "RGB"), (0, "L"), (0, "CMYK")])
def test_counts_and_mean_colours_match_pillow(...)     # birim sayısı W*H; Y ortalaması Pillow'la en çok 1 farklı
def test_optimised_tables_work()
def test_data_falls_into_step_again_behind_junk(seed)  # son birimler özgünle aynı sırada
def test_surplus_of_units_is_known_without_repair(seed)
def test_bad_tables_and_endless_data_end(...)          # Hypothesis: çökme yok, süre sınırı var
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. `analyze` artık taramayı da denetler.
- [ ] **Step 5: Commit** — `feat: read the blocks of a JPEG scan`

### Task 3: Yapay JPEG ile toplu açma

**Files:** Create `src/needfix/formats/jpeg_strips.py`, Test `tests/test_jpeg_strips.py`

**Interfaces:**
- Consumes: `Frame`, `Blocks`.
- Produces: `Stretch(before: tuple[int, ...], bits: int, count: int, after: tuple[int, ...])`, `decode(frame, stretches, units) -> Image.Image` (yalnızca parlaklık; her dizi bir satır).

Her satır, önündeki DC değerlerini kuran ayrıntısız bir birimle başlar; satırlar arasında bit hizası korunur. O birim için gereken kod tabloda yoksa fark iki birime bölünür, o da olmazsa `None` döner ve karar blok ortalamalarına kalır.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_strips_equal_the_original_rows(subsampling)       # özgün resmin aynı satırlarıyla piksel piksel aynı
def test_many_rows_from_different_places(seed)
def test_missing_code_for_the_step_is_reported()           # iyileştirilmiş dar tablo → None
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Commit** — `feat: decode many stretches of blocks at once`

### Task 4: Olaylar ve karar

**Files:** Create `src/needfix/formats/jpeg_search.py`, Test `tests/test_jpeg_search.py`

**Interfaces:**
- Consumes: `Overview`, `Blocks`, `decode`.
- Produces:

```python
type State = tuple[int, int, tuple[int, ...]]                       # bit yeri, blok türü, DC değerleri

@dataclass(frozen=True, slots=True)
class Spot: unit: int; data: bytes; start: State; above: bytes     # kendi başına yeten küçük bir iş
@dataclass(frozen=True, slots=True)
class Finding: offset: int; length: int; before: float; after: float   # silmesiz ve silmeli piksel farkı
def spots(view: Overview, frame: Frame) -> list[Spot]              # en uyumsuz olan önce
def judge(spot: Spot, lengths: range = range(1, 25)) -> Finding | None
def accepted(finding: Finding, suspicious: bool) -> bool
```

Davranış:

1. Bir birimin maliyeti, W birim öncesinin alt bloklarından ve solundaki birimden farkıdır (ortalama ve blok boyu; ölçek dosyanın kendi ortancasından). Arkasındaki W birim uymayan, önündeki uyan yer olaydır. İmkânsız yerler her zaman olaydır.
2. Adaylar olayın 330 bayt gerisinden 130 bayt ilerisine kadar, 1–24 bayt. Hepsi aynı aralıkta ve bir tam satır boyunca değerlendirilir. Karşılaştırma yalnızca hasarın önündeki bloklarla yapılır.
3. Aynı devama varan adaylar tek gruptur. En iyi 200 grup `decode` ile açılır; puan, üst satırla ve komşu birimle piksel farkıdır (piksel başına en çok 40).
4. İlk satırdaki çöp için karşılaştırma, ikinci satırın hasarın soluna düşen kısmıyla yapılır.
5. Aralıkta ikinci bir çöp varsa değerlendirme oraya kadar kısalır; en az 8 birim gerekir.
6. Kabul: `after ≤ 0,8 × before`. Dosyada başka hiçbir hasar izi yoksa (`suspicious` değilse: birim sayısı tam, imkânsız yer yok, bölümler sağlam) `after ≤ 0,5 × before`.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("seed", range(6))
def test_one_piece_puts_the_picture_back_in_place(seed)       # sonraki birimler özgünle aynı yerde
def test_piece_in_the_first_row()
def test_two_pieces_within_one_row()                          # ikisi de ayrı ayrı bulunur
def test_flat_picture_is_left_alone()
@pytest.mark.parametrize("picture", ["photo", "drawing", "stripes", "flat"])
def test_nothing_is_accepted_in_a_healthy_file(picture)
def test_every_spot_stands_alone()                            # pickle'dan sonra aynı sonuç
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Ölç:** yeri bilinen tek çöpte en az 95/108 doğru yer (deneme kodu: 102/108).
- [ ] **Step 6: Commit** — `feat: find junk in a JPEG scan by looking at the picture`

### Task 5: Bütün dosyanın onarımı

**Files:** Create `src/needfix/formats/jpeg_repair.py`, Modify `workers.py`, `session.py`, `formats/__init__.py`, `cli.py`, `messages.py`, `bench.py`, Test `tests/test_jpeg_repair.py`, `tests/test_bench.py`, `tests/test_repair_command.py`

**Interfaces:**
- Consumes: her şey.
- Produces (`workers.py`): `Team(function, setup, jobs)` — `map(items, stopped) -> Iterator`, `close()`; havuz ölürse tek işlemle devam eder. `session._Helpers` bunu kullanır.
- Produces: `jpeg_repair.repair(data, deadline, jobs=1) -> RepairResult`, `rate(data) -> tuple[Outcome, int, int]`.

Davranış:

1. Her turda bütün olaylar paralel değerlendirilir. Kabul edilenler en güçlüden başlayarak, birbirinin aralığına girmeyenlerin hepsi aynı turda uygulanır. Yalnızca çevresi değişen olaylar yeniden hesaplanır.
2. Kabul edilecek olay kalmayınca veya süre bitince durur. Birim sayısı hâlâ tutmuyorsa eşik bir kez 0,9'a çekilir; bu turda yalnızca birim farkını sıfıra yaklaştıran silmeler alınır.
3. Silmeler özgün dosyadaki yerlerine çevrilir; `FF` ile `00` arasına girmiş çöp de doğru silinir.
4. Sonuç: başlık okunamıyorsa BAŞARISIZ. Birim sayısı tam, son birimden sonra 8'den az bit var, imkânsız yer ve kabul edilmemiş güçlü olay yoksa AÇILIYOR. Yoksa KISMİ ve uyumsuz yerler listelenir.
5. Sağlam dosyada düzenleme listesi boştur.
6. `bench --repair` JPEG'de "birebir" yanında doğru alanı da yazar: `%95 üzeri 17/22, ortalama %93`.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_healthy_files_are_not_changed(subsampling, quality)
@pytest.mark.parametrize("count", [1, 3])
def test_scattered_junk_is_removed(count)                       # doğru alan ≥ %95, sonuç AÇILIYOR
def test_result_does_not_depend_on_jobs()
def test_shifted_picture_is_only_partial()                      # bulunmamış bir çöp: AÇILIYOR değil
def test_jpeg_is_never_verified(data)                           # Hypothesis
def test_edits_lead_from_the_damaged_file_to_the_result()
def test_junk_between_ff_and_00()
def test_trailing_data_is_reported()
def test_progressive_scan_is_left_alone_and_said()
def test_hostile_files_respect_the_time_limit(kind)
def test_command_writes_a_jpg(tmp_path)                         # .fixed.jpg, çıkış kodu 0
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Commit** — `refactor: share the team of processes`, `feat: repair JPEG files`, `feat: measure how much of a JPEG is right`

### Task 6: Başlık onarımı

**Files:** Create `src/needfix/formats/jpeg_header.py`, Test `tests/test_jpeg_header.py`

**Interfaces:**
- Produces: `repair_header(data, deadline) -> HeaderFix(edits, frame, unsolved)`.

- İmza ve JFIF başlığı `identify`'ın hizalamasıyla geri gelir.
- Bir bölümde `surplus` kadar bayt fazlaysa o uzunluktaki her silme denenir. DHT: sayıların toplamı uzunluğu tutmalı, kod ağacı taşmamalı, semboller tekrarsız ve geçerli olmalı. DQT: 64 veya 128 değer, sıfır yok. SOF ve SOS: bileşen kimlikleri, örnekleme ve sabitler tutarlı olmalı.
- Kalan adaylardan, taramanın ilk 200 birimini imkânsıza düşmeden ve en sakin açan seçilir. DQT'de önce standart tablo ailesi (kalite 1–100), sonra resmin sakinliği karar verir.
- Resmi etkilemeyen bir bölüm (APPn, COM) çözülemezse bütünüyle silinir ve bildirilir.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("marker", ["DQT", "DHT", "SOF0", "SOS", "APP0"])
@pytest.mark.parametrize("seed", range(4))
def test_one_piece_in_a_segment(marker, seed)                  # resim özgünle aynı
@pytest.mark.parametrize("head", [...])                        # test_png_repair'deki gibi yedi imza hasarı
def test_signature_is_restored(head)
def test_damaged_comment_is_left_out_and_reported()
def test_missing_tables_end_quietly()
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Commit** — `feat: repair JPEG headers`

### Task 7: Tam yer ve yeniden başlatma işaretleri

**Files:** Modify `jpeg_search.py`, `jpeg_scan.py`, `jpeg_repair.py`, Test bunların testleri

- Aynı devama varan adaylar arasından, çöpün değdiği bloklar tam açılıp dört komşusuyla en iyi uyan seçilir. Beklenti: birebir geri gelen dosya sayısı artar; doğru alan düşmez.
- `RST0`–`RST7`: her aralık kendi başına bir taramadır, DC değerleri sıfırlanır, birim sayısı bilinir. Aralık içindeki olaylar yalnızca o aralıkta aranır. İçinde işarete benzeyen bir çöp aralık sırasını bozmamalıdır.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_the_exact_bytes_are_preferred(seed)                   # tek çöp, ayrıntılı resim: birebir
def test_restart_markers_limit_the_damage()                    # her aralıkta bir çöp → hepsi bulunur
def test_false_marker_inside_the_junk()
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. **Step 5: Commit** — `feat: choose the exact bytes`, `feat: support restart markers`

### Task 8: Ölçüm, inceleme ve v0.8.0

- [ ] **Step 1: Ölç** (`bench --repair`, 8 işlem, 60 sn): `C:/Windows/Web` fotoğraflarının 700 piksellik kopyaları ve bilgisayardaki gerçek JPEG'lerden 20–500 KB arası 24 dosya; 1, 3 ve 10 çöp. Hedefler:

| Çöp | %95'in üzerine çıkan dosya | Denemede |
|---|---|---|
| 1 | ≥ %90 | 20/21 |
| 3 | ≥ %75 | 17/22 |
| 10 | ≥ %50 | 7/21 |

  Tutmazsa en çok kaybedilen aşama ölçülür ve bir kez iyileştirilir; yine tutmazsa sonuç olduğu gibi yazılır.
- [ ] **Step 2: Sağlam dosyalar:** en az 200 gerçek JPEG'de 0 düzenleme. Tutmazsa kabul eşiği sıkılaştırılır; bu hedeften vazgeçilmez.
- [ ] **Step 3: Rastgele deneme:** `tools/fuzz_repair.py` JPEG de üretir; en az 20.000 küçük dosya, çökme 0, DOĞRULANDI 0, süre sınırını aşan 0.
- [ ] **Step 4:** Tasarımın 6, 11 ve 12. bölümleri bu plandaki onaylı farklara göre güncellenir. README'lere JPEG'in ölçümü, sınırları ve "kanıtlanamaz" açıklaması eklenir. `needfix ui` JPEG'de "ekran şimdilik yalnızca PNG" der.
- [ ] **Step 5:** Bağımsız inceleme, bulguların tek turda düzeltilmesi.
- [ ] **Step 6:** Push, CI yeşil, rastgele denemeler okunmuş, sonra v0.8.0.

## Bittiğinde

Sıradaki plan 5b: JPEG'in onarım ekranı. Kalan uyumsuz yerler kullanıcıya sorulur; ölçüm, hangi durumların kaldığını gösterecektir.
