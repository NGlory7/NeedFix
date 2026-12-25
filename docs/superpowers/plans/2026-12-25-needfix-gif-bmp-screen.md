# NeedFix Faz 6b: GIF ve BMP için Onarım Ekranı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `needfix ui` GIF ve BMP dosyalarını da açar; otomatik onarımın yanlış kaydırdığı yerleri kullanıcı resimde gösterip doğrusunu seçer.

**Architecture:** Ekranın ortak kısmı (`session.py`, sayfa) aynı kalır. İki tür için tek bir oturum sınıfı (`BitmapSession`) yazılır; türün bilgisi küçük bir "bulmaca" arayüzünün arkasındadır (`BmpPuzzle`, `GifPuzzle`). Kullanıcı bir yeri gösterince tek bir silme değil, *bütün bir çözüm* önerilir: o yerin başka türlü kaydığı, toplamı yine tutan en iyi çözümler.

**Tech Stack:** Python ≥ 3.12, Pillow, Flask (isteğe bağlı), düz JavaScript.

**Spec:** [tasarım belgesi](../specs/2026-12-22-needfix-design.md), 6 ve 8. bölümler

**Onay:** Kullanıcı 25 Aralık 2026 gecesi "en uygun olduğunu düşündüğün seçenekleri seçerek v12'ye" kadar tek başına ilerlenmesini istedi. Bu plan o yetkiyle yazıldı; aşağıdaki kararlar kullanıcıya sabah tek tek bildirilir.

## Neden bütün bir çözüm

GIF ve BMP'de fazla baytların toplamı baştan bellidir ve otomatik onarım hepsini her zaman dağıtır. Bir bölüm yanlış kaymışsa sorun tek bir silmede değil, iki komşu silmenin birbirini götürmesindedir: ilki 3 bayt fazla, ikincisi 3 bayt az silmiştir. Kullanıcıya bunları tek tek düzelttirmek yerine, gösterdiği yerin kaç bayt kaydığı sorulur. Kaymanın her olası değeri için en iyi çözüm hesaplanır ve resmi yan yana gösterilir.

## Global Constraints

- Sayfanın PNG ve JPEG davranışı değişmez; var olan bütün testler değişmeden geçer.
- Metinler yalnızca `messages.py`'de. Kod ve commit İngilizce, belgeler iki dilli.
- Hiçbir kural çöpün bayt değerine bakmaz.
- En fazla AÇILIYOR; ekran hiçbir zaman "doğrulandı" demez. Toplam tutunca CHECK evresi: "Resimde hâlâ bozuk bir yer var mı?"
- Bir sorunun hazırlanması 2 megapiksele kadar ortanca ≤ 3 sn.

## Review Focus

1. Animasyon: yalnızca bozuk karelerden biri gösterilirken ötekiler de bozuksa kullanıcı onlara ulaşabilmeli. → Görev 2 ve 4
2. Kullanıcının seçtiği silme sonraki hesaplarda kaybolmamalı, geri koyduğu yer yeniden önerilmemeli. → Görev 1–3
3. Elle fazla bayt silinince (toplam aşılınca) ekran çökmemeli, ne olduğunu söylemeli. → Görev 3
4. Alttan üste yazılan BMP'de tıklanan satır doğru yere çevrilmeli. → Görev 1
5. Hiç açılmayan ya da denetlenemeyen dosya (RLE, bozuk ızgara): ekran bunu söyleyip kaydetmeye izin vermeli. → Görev 3

## Görevler

### Task 1: BMP bulmacası

**Files:** Create `src/needfix/formats/bitmap_puzzle.py` (arayüz), `src/needfix/formats/bmp_puzzle.py`; Modify `bmp_rows.py`, `bmp_repair.py`; Test `tests/test_bmp_puzzle.py`

**Interfaces:**

```python
class Puzzle(Protocol):                       # bitmap_puzzle.py
    size: tuple[int, int]                     # gösterilen resmin boyu
    region: tuple[int, int]                   # elle silinebilecek yer: başlangıç, uzunluk
    surplus: int                              # o yerdeki fazla bayt sayısı
    frames: int                               # resim sayısı (BMP'de 1)

    def solve(self, fixed: Deletions, banned: Deletions, stopped: Stopped) -> Deletions
    def others(self, deletions: Deletions, fixed: Deletions, banned: Deletions,
               row: int, column: int, stopped: Stopped) -> list[Deletions]
    def fits(self, deletions: Deletions) -> bool
    def image(self, deletions: Deletions) -> Image.Image
    def row_of(self, offset: int, deletions: Deletions) -> int
    def file(self, deletions: Deletions) -> bytes
```

- Bütün silmeler hasarlı dosyadaki yerleriyle verilir.
- `fixed`: kullanıcının seçtiği silmeler, her çözümde bulunur. `banned`: kullanıcının geri koyduğu yerler; aynı uzunlukta ve en çok 2 bayt uzaktaki silme önerilmez.
- `others`: gösterilen yerin toplam kayması bugünkünden farklı olan çözümler, en iyisi önce, en çok 12.
- BMP'de kayma, o yere kadar silinen bayt sayısıdır. `bmp_rows` zincirleri soldan ve sağdan ayrı hesaplanır; her olası kayma için ikisinin toplamı en iyi olan alınır.

- [ ] Testler: `test_solution_is_that_of_the_repair`, `test_fixed_cuts_stay`, `test_banned_places_are_not_offered`, `test_others_hold_the_right_solution` (yanlış başlatılan çözümden, 6 tohum), `test_rows_of_both_directions`, `test_image_with_too_many_and_too_few_bytes`.
- [ ] Commit: `feat: look for other ways to repair a BMP file`

### Task 2: GIF bulmacası

**Files:** Create `src/needfix/formats/gif_puzzle.py`; Modify `gif_spans.py`, `gif_repair.py`, `gif_places.py`; Test `tests/test_gif_puzzle.py`

- Resim, kendi çözücümüzle boyanır; bozuk koddan sonrası boş kalır. Böylece açılmayan kare de görünür.
- Kayma, iki çöp arasındaki bölümün kaç piksel kaydığıdır. `gif_spans` kaydırmaları dener, en düzgün 12'si için silme yerleri aranır.
- `frames` ve `show(frame)`: önce ilk bozuk kare. Her karenin silmeleri ayrı tutulur.

- [ ] Testler: BMP'dekilerin karşılıkları, ayrıca `test_every_picture_of_an_animation_can_be_shown`, `test_broken_picture_is_painted_as_far_as_it_goes`.
- [ ] Commit: `feat: look for other ways to repair a GIF file`

### Task 3: Oturum

**Files:** Create `src/needfix/bitmap_session.py`; Modify `screens.py`, `session.py`, `messages.py`; Test `tests/test_bitmap_session.py`

- Akış: otomatik onarım → toplam tutuyorsa CHECK, tutmuyorsa STUCK → kullanıcı bir yere tıklar → ASKING, adaylar → seçim → CHECK.
- Elle silme ya da geri koyma sonrası kalan fazlalık `solve` ile yeniden dağıtılır. Toplam aşılırsa STUCK ve `messages.TOO_MANY_DELETED`.
- Sağlam dosyada otomatik onarım hiçbir şey silmemişse de CHECK.

- [ ] Testler: `test_auto_then_check`, `test_choice_replaces_the_solution`, `test_undo`, `test_put_back_and_no_return`, `test_by_hand`, `test_too_many_deleted`, `test_output_is_what_is_seen`, `test_unreadable_files`, `test_decisions_interrupt_the_search`.
- [ ] Commit: `feat: repair GIF and BMP files together with a person`

### Task 4: Sayfa

**Files:** Modify `ui/app.py`, `ui/static/page.js`, `ui/templates/page.html`, `ui/static/page.css`, `messages.py`; Test `tests/test_ui.py`

- Üstte PNG'deki gibi "{total} fazla bayttan {gone} tanesi silindi" ve ölçek. Soru, nokta, "Şimdiki hâli" karesi JPEG'deki gibi.
- Animasyonda resmin altında "Kare 2/12" ve önceki/sonraki düğmeleri.
- Türe özgü metinler: `check_about` ve `own_only` JPEG/PNG'den söz etmez.

- [ ] Tarayıcıda elle denenir: iki tür, animasyon, klavye, 375 piksel genişlik.
- [ ] Commit: `feat: show GIF and BMP files on the repair screen`

### Task 5: Ölçüm, belgeler, kapanış

- [ ] `tools/try_screen.py --type gif|bmp`: özgün resmi bilen taklit kullanıcı. Hedef: otomatik onarımda %95'e ulaşamayan dosyaların en az yarısı en çok 3 tıklamayla ulaşır.
- [ ] README'ler, tasarım belgesi, `needfix ui` ekran görüntüsü.
- [ ] Bağımsız inceleme (v0.10.0 ile birlikte), düzeltmeler, sürüm 0.11.0 → push → CI yeşil → etiket.
