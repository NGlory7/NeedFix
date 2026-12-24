# JPEG'in Onarım Ekranı (Faz 5b) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `needfix ui bozuk` komutu JPEG dosyalarında da çalışır: kullanıcı resmin kaydığı ya da renginin değiştiği noktaya tıklar, NeedFix orası için birkaç silme önerir, doğru görüneni kullanıcı seçer.

**Architecture:** Bugünkü oturum (`session.py`) PNG'ye ve sağlama toplamına bağlı. Türden bağımsız kısmı (sürüm, geçmiş, geri alma, iş parçacığı) ortak bir sınıfta kalır, PNG ve JPEG'in düşünme biçimi iki ayrı dosyaya ayrılır. JPEG oturumu, v0.8.0'daki aramayı kullanıcının gösterdiği yerde çalıştırır ve en iyi tek silme yerine en iyi altı farklı sonucu gösterir. Sayfa ve sunucu aynı kalır, birkaç alan eklenir.

**Tech Stack:** Python 3.12+, Pillow, Flask 3.1+ (isteğe bağlı, `needfix[ui]`), düz HTML/CSS/JavaScript, pytest, Hypothesis.

**Spec:** [docs/superpowers/specs/2026-12-22-needfix-design.md](../specs/2026-12-22-needfix-design.md), 6. bölümün JPEG kısmı, 8 ve 10. bölümler. **Maket:** [2026-12-22-needfix-ekran.html](../mockups/2026-12-22-needfix-ekran.html)

## Deneme sonuçları

Plan yazılmadan önce v0.8.0 koduyla ve tek kullanımlık betiklerle ölçüldü. Önce otomatik onarım çalıştı (dosya başına tek işlem; 10 çöpte 50–60 sn, 3 çöpte 30 sn). Sonra bir taklit kullanıcı, özgün resimle karşılaştırarak ilk bozuk noktayı gösterdi ve adaylar arasından resmi en uzağa kadar düzelteni seçti. Gerçek insan özgün resmi görmez, bu yüzden bundan kötü olabilir. Sayılar, blokların en az %95'i doğru renkte olan dosyalardır.

| Küme | Otomatik | Ekranla | Dosya başına soru |
|---|---|---|---|
| 12 gerçek JPEG × 3 çöp türü, 3 çöp | 21/36 | 35/36 | 0,6 |
| Aynı dosyalar, 10 çöp | 5/36 | 31/36 | 3,5 |
| 10 fotoğraf (700 piksel) × 3 çöp türü, 10 çöp | 11/30 | 19/30 | 6,1 |

| Soru | Cevap |
|---|---|
| Kullanıcı yalnızca **satırı** gösterirse? (10 çöp, 36 dosya) | 12 dosya biter |
| **Noktayı** kabaca gösterirse (genişliğin on ikide biri kadar şaşarak, tek deneme)? | 19 |
| Noktayı tam gösterirse, ya da kabaca ama üç kez deneyebilirse? | 24 |
| Buna ek olarak daha geriye de bakılır ve kısa ilerleme de kabul edilirse? | 31 |
| Doğru silme kaçıncı aday? (94 seçim) | 83'ünde birinci, hepsinde ilk beşte |
| Motorun en güçlü alarmı, kullanıcının gösterdiği ilk bozuk yer mi? | 127 denemenin 34'ünde; ilk altı alarma bakılırsa 95'inde |
| Tek işlemle bir sorunun hazırlanması | ortalama 4 sn, en çok 23 sn |
| 4000×2500 resimde önizleme | açma 0,03 sn, küçültüp gönderme 0,2 sn, silmeden sonra blokları yeniden okuma 0,06 sn |

Bundan çıkanlar:

1. JPEG'de ekran, PNG'dekinden çok daha etkili: çöpler birbirinden bağımsız çözüldüğü için bir yerde takılmak ötekileri engellemiyor.
2. Satır yetmiyor, **nokta** gerekiyor. Kayma satırın ortasında başlar.
3. Takılan dosyaların çoğunda aynı satıra iki üç çöp düşmüş ya da çöp, bozukluğun görüldüğü yerden bir iki satır önce.
4. Bir soru saniyeler içinde hazır olmalı: aramalar işlemlere dağıtılmalı ve ilk bulunanlar hemen gösterilmeli.

## Bugünkü ekrandan farklar (onaya sunulur)

| PNG ekranı | JPEG ekranı | Neden |
|---|---|---|
| Resim bir satırdan sonra hiç açılmaz, oraya tıklanır | Resmin tamamı görünür; kaymanın başladığı **noktaya** tıklanır | Satır bilgisi dosyaların üçte birini, nokta üçte ikisini bitiriyor |
| Üstte "142 fazla bayttan 60 tanesi silindi" yazar | "Resim 3 blok fazla", sonunda "Blok sayısı tutuyor" yazar | JPEG kaç bayt fazla olduğunu söylemez, kaç blok fazla olduğunu söyler |
| Kullanıcının kararından sonra açık olanları motor kendi siler | İlk otomatik denemeden sonra her silmeyi kullanıcı onaylar | Yanlış silmeyi yakalayacak sağlama toplamı yok |
| Bitince "Doğrulandı" der ve kapanır | "Blok sayısı tutuyor. Resimde hâlâ bozuk bir yer görüyor musun?" diye sorar; istersen kaydeder, istersen tıklayıp sürdürürsün | Sayı rastlantıyla da tutabiliyor, son sözü göz söyler |
| Aday kareleri satırın tamamını gösterir | Kareler gösterilen noktanın çevresini büyütür | Kayma birkaç bloktur, bütün satırda fark edilmez |

Yerleşim, renkler ve kısayollar onaylanan maketteki gibi kalır:

```
 foto (JPEG, 700 × 460)        Resim 3 blok fazla           [Geri al] [Bu hâliyle kaydet]
┌───────────────────────────────┬───────────────────────────────────────────────────────┐
│ ✂7                            │ Hangisi düzgün devam ediyor?                           │
│     resmin tamamı             │ Resim işaretli noktada kayıyor. Kareler orayı büyütür. │
│ ✂12          ⌖ burası         │ ┌─────────┐ ┌─────────┐ ┌─────────┐                    │
│     ▒▒▒▒▒▒ kaymış ▒▒▒▒▒▒      │ │ 9 sil  1│ │ 5 sil  2│ │ 14 sil 3│                    │
│                               │ └─────────┘ └─────────┘ └─────────┘                    │
│ Bozulma başka yerde           │ [Bu 9 baytı sil]  [Hiçbiri, kendim seçeceğim]          │
│ başlıyorsa oraya tıkla.       │                                                       │
├───────────────────────────────┴───────────────────────────────────────────────────────┤
│ Baytlar: seçili olanlar işaretli, elle de değiştirilebilir                             │
└───────────────────────────────────────────────────────────────────────────────────────┘
```

Kapsam dışı: kademeli (progressive) ve başlığı onarılamayan JPEG'de soru sorulmaz, ekran sonucu ve nedenini gösterir. Başlıktaki çöpler yalnızca otomatik aranır.

## Global Constraints

- Önceki planların kısıtları geçerlidir: Python 3.12+, onarım için tek çalışma zamanı bağımlılığı Pillow, Türkçe metinler yalnızca `messages.py` içinde, kod ve commit mesajları İngilizce, commit'ler `main`'e, commit e-postası noreply adresi.
- JPEG hiçbir zaman DOĞRULANDI almaz. AÇILIYOR yalnızca blok sayısı tam tutuyorsa verilir; sonucu yalnızca `jpeg_repair` belirler.
- PNG ekranının davranışı değişmez: `tests/test_session.py` ve `tests/test_ui.py` içindeki bugünkü beklentilerin hiçbiri gevşetilmez.
- `needfix repair` komutunun JPEG sonuçları değişmez (Görev 3'te aynı dosyalarla karşılaştırılır).
- Özgün dosya hiçbir koşulda değişmez. Var olan dosyanın üzerine sormadan yazılmaz.
- Sunucu yalnızca `127.0.0.1` üzerinde dinler; her istek anahtarı ve `Host` başlığını denetler. Sayfa dış ağdan hiçbir şey yüklemez.
- Belirli bir bayta veya desene özel kural yazılmaz.
- **Yayım sırası:** push → CI yeşil → rastgele denemelerin sonucu okunmuş → etiket. Aynı komutta ikisi yapılmaz.

**Hedefler** (taklit kullanıcı, dosya başına 8 işlem):

| Ölçüt | Hedef |
|---|---|
| Gerçek JPEG'ler, 3 çöp | ≥ %90 |
| Gerçek JPEG'ler, 10 çöp | ≥ %75 |
| Fotoğraflar, 10 çöp | ≥ %60 |
| Bir sorunun hazırlanması | ortanca ≤ 3 sn, en çok 10 sn |

**Tam denetim:** `$PY -m ruff check . && $PY -m ruff format --check . && $PY -m mypy && $PY -m pytest -q` (`PY=~/.venvs/needfix/Scripts/python.exe`)

## Review Focus

1. Blok sayısı tutan bir resimde kullanıcının yanlış silme yapması: ekran sayının artık tutmadığını hemen göstermeli, geri alma eski duruma tam dönmeli. → Görev 5
2. Karşılaştıracak bir şey olmayan yere tıklama (ilk satır, tek renkli alan, resmin sonu, hiç okunamayan bölüm): hata yerine "aday bulunamadı" ve elle seçme yolu. → Görev 2 ve 5
3. Yeniden başlatma işaretli dosyalar: arama yalnızca tıklanan bölümde yapılmalı, elle seçilen baytlar bir işaretin üzerinden geçemez. → Görev 3
4. Çok büyük resim (100 milyon piksele kadar) ve arka arkaya çok önizleme isteği: bellek dolmamalı, istekler sırayla işlenmeli. → Görev 4
5. Arama sürerken karar, geri alma, ikinci sekme ve kapatma: eski aramanın sonucu yeni duruma yazılmamalı, işlem kalmamalı. PNG'de var olan bu testler iki türde de koşmalı. → Görev 1 ve 5

## Dosya yapısı

Bugünkü `session.py` 736 satır; JPEG aynı dosyaya eklenirse iki ayrı düşünme biçimi iç içe geçer.

| Dosya | Sorumluluk |
|---|---|
| `src/needfix/session.py` | Türden bağımsız oturum: `View`, `Cut`, `Phase`, sürüm, geçmiş, geri alma, iş parçacığı |
| `src/needfix/png_session.py` (yeni) | PNG'nin bugünkü düşünme biçimi, taşınmış hâliyle |
| `src/needfix/jpeg_session.py` (yeni) | JPEG'in düşünme biçimi |
| `src/needfix/screens.py` (yeni) | Türe göre oturum açar |
| `src/needfix/formats/jpeg_search.py` | Bir yer için birden çok aday, bir noktanın çevresinde aranacak yerler |
| `src/needfix/formats/jpeg_repair.py` | `JpegPuzzle`: onarımın kullanıcıyla sürdürülebilen hâli |
| `src/needfix/formats/jpeg_painting.py` (yeni) | Resmin bir bölümünü istenen genişlikte verir |
| `src/needfix/ui/app.py`, `static/`, `templates/` | Nokta, kesit ve yeni alanlar |
| `src/needfix/cli.py`, `messages.py` | `ui` JPEG'i de açar; bütün metinler |
| `tools/try_screen.py` (yeni) | Taklit kullanıcıyla ölçüm; README'deki sayılar bununla tekrar üretilebilir |

---

### Task 1: Oturumu türden ayırma

Davranış değişmez, yalnızca kod taşınır.

**Files:** Modify `src/needfix/session.py`, `cli.py`, `ui/app.py`; Create `src/needfix/png_session.py`, `src/needfix/screens.py`; Test `tests/test_session.py`, `tests/test_ui.py`

**Interfaces:**
- Produces: `session.Session` (soyut). Genel metotlar bugünkü gibi: `start()`, `close()`, `wait(version, seconds) -> View`, `view() -> View`, `cut(version, offset, length)`, `look_at(version, row, column=None)`, `put_back(version, index)`, `undo(version)`, `picture(...) -> bytes`, `output() -> RepairResult`. Alt sınıfın dolduracağı metotlar: `_think(state, current)`, `_describe(state, version, undoable)`, `_accept_cut(state, offset, length)`, `_look(state, row, column)`, `_without_cut(state, cut)`, `_end()`.
- Produces: `png_session.PngSession(data, budget, jobs)`, `screens.open_session(file_type, data, budget, jobs) -> Session`, `screens.SCREENS: frozenset[FileType]`.
- `StaleError`, `BadActionError`, `View`, `Cut`, `By`, `Phase` `session.py` içinde kalır.

- [ ] **Step 1:** `tests/test_session.py` ve `tests/test_ui.py` içinde oturum `open_session(FileType.PNG, ...)` ile açılır. Yeni test: `test_every_screen_opens_its_session` (`SCREENS` içindeki her tür için `open_session` o türün sınıfını verir, `FileType.GIF` için `NeedFixError`).
- [ ] **Step 2:** Çalıştır. Beklenen: `ModuleNotFoundError: needfix.screens`.
- [ ] **Step 3:** Taşı. `_State` ikiye ayrılır: ortak alanlar (`phase`, `choices`, `error`) temel sınıfta, PNG'ye özgü olanlar `png_session._PngState` içinde.
- [ ] **Step 4:** Bütün testler geçer; test beklentilerinden hiçbiri değişmemiştir (`git diff tests/` yalnızca oturumun nasıl açıldığını gösterir).
- [ ] **Step 5: Commit** — `refactor: separate the session from the PNG search`

### Task 2: Bir nokta için birden çok aday

**Files:** Modify `src/needfix/formats/jpeg_search.py`; Test `tests/test_jpeg_search.py`

**Interfaces:**
- Produces: `Choice(offset: int, length: int, gain: float, shift: float | None)` — `offset`, `Finding` gibi görünen veride sayılır.
- Produces: `Judge.choices(spot: Spot, lengths: range = LENGTHS, most: int = 6) -> list[Choice]` — aynı resme götüren silmelerden (`_Search._way`) yalnızca en iyisi, kazanca göre sıralı. `Judge.__call__` ile ortak hesap tek yerde durur; `__call__` sonuçları değişmez.
- Produces: `around(view: Overview, unit: int, scales: Scales) -> list[tuple[Spot, range]]` — bu sırayla: noktanın kendisi, bir önceki pencere, noktada 25–72 baytlık çöpler, bir sonraki pencere, geriye doğru üç pencere daha. Yeniden başlatma işaretli dosyada bölümün dışına çıkmaz. Karşılaştıracak bir şey yoksa boş liste.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("seed", range(6))
def test_right_deletion_is_among_the_choices(seed)      # tek çöp: ilk altıdan biri sonrası >0.97 doğru
def test_choices_lead_to_different_pictures()            # hiçbir iki adayın _way değeri aynı değil
def test_judge_still_finds_the_same()                    # 20 yerde __call__ == choices(...)[0] (yer ve uzunluk)
@pytest.mark.parametrize("gap", [200, 450])
def test_first_of_two_pieces_in_one_row(gap)             # adaylardan biri ilk çöpü siler (±40 bayt)
def test_junk_two_rows_in_front_of_the_place()           # around(...) pencerelerinden biri çöpü kapsar
@pytest.mark.parametrize("unit", [0, 1, LAST])           # ilk satır ve resmin sonu
def test_places_where_nothing_can_be_compared(unit)      # hata yok, liste boş olabilir
def test_search_stays_inside_the_part()                  # yeniden başlatma işareti: her pencere tek bölümde
```

- [ ] **Step 2–4:** Başarısız gör (`AttributeError: choices`), uygula, geçir.
- [ ] **Step 5: Commit** — `feat: offer several deletions for a place in a JPEG picture`

### Task 3: Kullanıcıyla sürdürülebilen onarım

**Files:** Modify `src/needfix/formats/jpeg_repair.py`; Test `tests/test_jpeg_puzzle.py` (yeni)

**Interfaces:**
- Consumes: `Judge.choices`, `around`.
- Produces:

```python
@dataclass(frozen=True, slots=True)
class JpegPuzzle:
    data: bytes                 # bozuk dosya
    region: Region              # tarama, dosyadaki yeriyle
    clean: Unstuffed
    first: Overview             # hiçbir şey silinmemişken
    deletions: Deletions        # motorun buldukları, clean.data içinde
    doubts: Deletions
    header: tuple[Edit, ...]

    def view(self, deletions: Deletions) -> Overview
    def in_file(self, offset: int, length: int) -> tuple[int, int]
    def in_scan(self, offset: int, length: int) -> tuple[int, int] | None   # None: bir işaretin üzerinden geçiyor ya da taramanın dışında

def repair_with_puzzle(data, deadline, jobs=1, stopped=never) -> tuple[RepairResult, JpegPuzzle | None]
def repaired_so_far(puzzle: JpegPuzzle, deletions: Deletions) -> RepairResult
def exact_places(puzzle: JpegPuzzle, deletions: Deletions, deadline: float, jobs: int, stopped=never) -> Deletions
```

- `repair(data, deadline, jobs)` artık `repair_with_puzzle(...)[0]` döndürür. Kademeli, okunamayan veya başlığı onarılamayan dosyada puzzle `None` olur.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_repair_gives_the_same_result_with_and_without_a_puzzle()   # 12 bozuk dosya: düzenlemeler aynı
def test_puzzle_leads_to_the_same_file()              # repaired_so_far(p, p.deletions).data == repair(...).data
def test_places_in_the_file_and_in_the_scan_agree()   # FF 00 içeren 200 rastgele yer, gidiş dönüş
def test_piece_over_a_restart_marker_is_refused()     # in_scan(...) is None
def test_stopped_repair_ends_soon()                   # stopped True olunca < 2 sn
@pytest.mark.parametrize("kind", ["progressive", "no header", "empty scan"])
def test_files_without_a_puzzle(kind)                 # puzzle None, sonuç çökmeden döner
def test_wrong_deletions_are_never_called_open()      # rastgele silmeler: sayı tutmuyorsa OPENS değil
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. `tools/fuzz_repair.py --type jpeg --cases 2000` öncekiyle aynı dağılımı verir.
- [ ] **Step 5: Commit** — `feat: let a JPEG repair be continued by a person`

### Task 4: Resmin bir bölümünü çizme

**Files:** Create `src/needfix/formats/jpeg_painting.py`; Test `tests/test_jpeg_painting.py`

**Interfaces:**
- Produces: `paint(data: bytes, box: tuple[int, int, int, int], width: int) -> Image.Image` — onarılmış dosyanın `box` (sol, üst, sağ, alt) kesiti, `width` pikselden genişse küçültülmüş. Açılamayan resimde `NeedFixError(messages.NO_PICTURE)`; yarıda kalan taramada açılabilen kısım. `MAX_PIXELS` üstü reddedilir.

- [ ] **Step 1: Başarısız testleri yaz** — `test_part_of_a_picture` (kesit, Pillow'un açtığı resmin aynı kesitiyle eşit), `test_wide_picture_is_made_smaller`, `test_cut_off_scan_shows_what_there_is`, `test_every_mode` (gri, CMYK, 4:2:0), `test_box_outside_of_the_picture_is_moved_inside`, `test_huge_size_is_refused` (`ImageFile.LOAD_TRUNCATED_IMAGES` genel ayarı değişmemiş olmalı).
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. 4000×2500 resimde 480 piksellik kesit ≤ 0,3 sn.
- [ ] **Step 5: Commit** — `feat: paint a part of a JPEG picture`

### Task 5: JPEG oturumu

**Files:** Create `src/needfix/jpeg_session.py`, `tools/try_screen.py`; Modify `session.py`, `screens.py`; Test `tests/test_jpeg_session.py`, `tests/test_session.py`

**Interfaces:**
- Consumes: Task 1–4.
- Produces: `JpegSession`; `View` içinde üç yeni alan: `broken_column: int | None`, `units_over: float | None` (PNG'de `None`), `zoom: tuple[int, int, int, int] | None` (karelerin göstereceği kesit). `Phase.CHECK`: blok sayısı tutuyor, gözle bakılmalı; bu durumda da `look_at`, `cut`, `put_back` ve `undo` çalışır.
- Produces: `Session.picture(extra, top, rows, width, left=0, columns=None)`.

Akış:

1. `repair_with_puzzle` bütçe kadar kendi başına çalışır (varsayılan 20 sn).
2. Sayı tutuyorsa ve şüpheli yer yoksa `CHECK`. Yoksa motor, en çok kazanç veren alarmını sorar.
3. `look_at(satır, sütun)` tıklanan noktanın birimini bulur, `around` pencerelerini işlemlere dağıtır. İlk iki pencerenin adayları gelince gösterilir; ötekiler gelince liste, seçili aday değişmeden uzar.
4. Adaylar kazanca göre sıralanır, aynı resme götürenler birleştirilir, en çok 12 aday. Hiç aday yoksa `STUCK`; noktanın yakınında bir silme varsa metin onu geri koymayı önerir.
5. Kullanıcı silince sayı yeniden hesaplanır; motor kendiliğinden silmez, kalan en güçlü alarmı sorar.
6. `CHECK` durumunda motor arka planda `exact_places` ile silmeleri kesin yerlerine taşır. Yeni bir sürüm yalnızca bir silmenin yeri değiştiyse oluşur.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_easy_file_needs_no_question()                       # tek çöp: CHECK, units_over == 0
@pytest.mark.parametrize("seed", range(4))
def test_person_finishes_a_file_with_many_pieces(seed)       # 8 çöp, taklit kullanıcı, >0.95 doğru
def test_pointing_beside_the_place_still_helps()             # sütun genişliğin 1/12'si kadar yanlış
def test_wrong_cut_shows_at_once_and_can_be_undone()         # CHECK -> units_over != 0 -> undo -> aynı View
def test_pointing_at_a_plain_area_ends_in_stuck()            # hata yok, elle seçme açık
def test_cut_by_hand_over_a_restart_marker_is_refused()
def test_choices_grow_while_the_person_looks()               # ikinci sürümde ilk adaylar aynı sırada
def test_never_verified()                                    # her oturumda outcome != VERIFIED
def test_progressive_file_shows_its_result()                 # can_guess False, place None, resim var
```

  `tests/test_session.py` içindeki sürüm, geri alma, kapatma ve "her sırada eylem" (Hypothesis) testleri iki türle de koşar.
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Ölç** — `tools/try_screen.py KLASÖR --count 10 --limit 12 --jobs 8`: taklit kullanıcı oturumu yalnızca genel metotlarla kullanır, noktayı kabaca gösterir ve aynı yeri en çok üç kez dener. Hedefler tablosu tutmalı. Tutmazsa takılan yerler tek tek incelenir ve `around` pencereleri buna göre düzeltilir; hedef yine tutmazsa ulaşılan sayı belgelere olduğu gibi yazılır.
- [ ] **Step 6: Commit** — `feat: repair JPEG files together with a person`

### Task 6: Sunucu ve sayfa

**Files:** Modify `src/needfix/ui/app.py`, `static/page.js`, `static/page.css`, `templates/page.html`, `messages.py`; Test `tests/test_ui.py`

**Interfaces:**
- `/api/start`: `kind` gerçek tür olur. `/api/look`: `column` isteğe bağlı sayı. `/api/picture`: `left`, `columns` isteğe bağlı.
- `View.broken_column` varsa sayfa satır çizgisi yerine nokta işareti gösterir, tıklamada sütunu da gönderir; ok tuşları işareti bir birim taşır, Enter arar. `View.zoom` varsa aday kareleri o kesiti gösterir.
- Üstteki yazı `units_over` varsa ondan üretilir: `"units_over": "Resim {count} blok fazla"`, `"units_missing": "Resim {count} blok eksik"`, `"units_right": "Blok sayısı tutuyor"`. Çubuk JPEG'de gizlenir.
- `CHECK` metinleri: başlık `"Resimde hâlâ bozuk bir yer var mı?"`, açıklama `"Blok sayısı tutuyor, ama JPEG'de bunu kanıtlayan bir sağlama toplamı yok. Kayma ya da renk değişimi görüyorsan başladığı noktaya tıkla."`, düğme `"Yok, kaydet"`.

- [ ] **Step 1: Başarısız testleri yaz** — `test_a_whole_jpeg_repair` (başlat, sor, sil, `check`, kaydet; dosya adı `.fixed.jpg`), `test_look_needs_a_valid_column` (negatif, metin, resmin dışı: 400), `test_part_of_the_picture` (`left`/`columns`), bugünkü `test_every_text_is_defined_and_used` ve güvenlik testleri iki türle.
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Gerçek tarayıcıda dene** — üretilmiş bir resimle: baştan sona onarım, yalnızca klavyeyle onarım, 380 piksel genişlik (yana taşma yok), PNG ekranının değişmediği. Ekran görüntüsü alınır.
- [ ] **Step 6: Commit** — `feat: show JPEG files on the repair screen`

### Task 7: Komut, belgeler ve v0.9.0

**Files:** Modify `src/needfix/cli.py`, `messages.py`, `README.md`, `README.tr.md`, tasarım belgesi (8 ve 12. bölümler), `src/needfix/__init__.py`; Test `tests/test_ui.py`, `tests/test_cli.py`

- [ ] **Step 1: Başarısız testleri yaz** — `test_ui_opens_a_jpeg_file` (çıktı adı `.fixed.jpg`), `test_ui_refuses_other_files` GIF ve BMP ile sürer.
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. `messages.no_screen` yalnızca kullanılıyorsa kalır.
- [ ] **Step 5: Belgeler:** kullanım, ölçülen sayılar (taklit kullanıcıyla ölçüldüğü açıkça yazılır), bilinen sınırlar. Repo'ya telifli görsel konmaz; ekran görüntüsündeki resim üretilmiştir.
- [ ] **Step 6: Commit** — `docs: describe the repair screen for JPEG files`

## Kapanış

- [ ] `needfix repair` ölçümleri v0.8.0 ile aynı kümelerde tekrarlanır; hiçbiri belirgin biçimde kötüleşmemiştir. En az 200 sağlam dosyada 0 değişiklik, 20.000 rastgele dosyada 0 çökme.
- [ ] Bütün dal için tek bağımsız inceleme; önemli bulgular önce başarısız testle düzeltilir.
- [ ] Sürüm 0.9.0 → push → CI yeşil → rastgele denemelerin sonucu okunmuş → `v0.9.0` etiketi.
