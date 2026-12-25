# NeedFix Faz 9: Kolay Kullanım

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Komut yazmayı bilmeyen biri de dosyasını onarabilsin; bir klasör dolusu dosya tek komutla onarılsın; dosyanın arkasına gizlenmiş veri kaybolmasın.

**Architecture:** Üç bağımsız iş. Klasör onarımı `repair` komutunun üstünde ince bir döngüdür. Gizli veri, onarımın zaten bildirdiği "trailing" silmelerden çıkarılır. Başlangıç sayfası var olan sunucuya eklenir; dosya tarayıcıdan sunucuya yalnızca bu bilgisayarda gider.

**Tech Stack:** Python ≥ 3.12, Pillow, Flask (isteğe bağlı), düz JavaScript. Yeni bağımlılık yok.

**Spec:** [tasarım belgesi](../specs/2026-12-22-needfix-design.md), 7, 8 ve 10. bölümler

**Onay:** Kullanıcı 25 Aralık 2026 gecesi v0.12'ye kadar tek başına ilerlenmesini ve kararların kendisi adına verilmesini istedi. Kararlar sabah tek tek bildirilir.

## Global Constraints

- Var olan komutların davranışı ve çıkış kodları değişmez.
- Özgün dosyalar hiçbir zaman değişmez; var olan bir çıktının üstüne `--force` olmadan yazılmaz.
- Metinler yalnızca `messages.py`'de; kod ve commit İngilizce, belgeler iki dilli.
- Ekran yalnızca 127.0.0.1'de, gizli anahtarla çalışır. Dosya sınırı 50 MB.

## Review Focus

1. Klasörde onarılmış `*.fixed.*` ve `*.extra*` dosyaları ikinci çalıştırmada yeniden onarılmamalı. → Görev 1
2. Bir dosyadaki hata (okunamıyor, çok büyük, çıktı var) ötekileri durdurmamalı. → Görev 1
3. Gizli veri onarımın kendisini değiştirmemeli; çöp (4–64 bayt) gizli veri diye sunulmamalı. → Görev 2
4. Başlangıç sayfasında yanlış tür, boş dosya ve sınırdan büyük dosya anlaşılır bir mesaj vermeli, sunucu ayakta kalmalı. → Görev 3
5. Yeni dosya bırakılınca eski aramanın işlemleri kapanmalı. → Görev 3

## Görevler

### Task 1: Klasör onarımı

**Files:** Modify `src/needfix/cli.py`, `messages.py`; Create `src/needfix/folder.py`; Test `tests/test_folder.py`

- `needfix repair KLASÖR [-o KLASÖR2]`: klasörün içindeki (alt klasörler hariç) her dosya sırayla onarılır. Sağlam ve tanınmayan dosyalar atlanır. Dosya başına bir satır, sonda özet.
- `--report` klasörle birlikte verilirse bütün sonuçlar tek JSON listesine yazılır.
- Çıkış kodu: hepsi açılıyorsa 0, en az biri KISMİ ya da BAŞARISIZ ise 1, okunabilen resim yoksa 3.
- [ ] Testler: karışık klasör, ikinci çalıştırma, `-o`, var olan çıktı, boş klasör, rapor.
- [ ] Commit: `feat: repair all files of a folder`

### Task 2: Arkadaki gizli veri

**Files:** Create `src/needfix/extra.py`; Modify `cli.py`, `messages.py`, `report.py`; Test `tests/test_extra.py`

- Onarımın dosya sonunda bıraktığı en az 65 bayt (ya da bilinen bir imzayla başlayan daha kısa veri) "ek veri" sayılır. Türü imzasından söylenir: ZIP, RAR, 7z, PDF, gzip, resimler, düz metin.
- `needfix repair DOSYA --extra` bunu `<ad>.extra.<uzantı>` olarak yazar. Seçenek verilmezse yalnızca bir satır söylenir ve seçenek önerilir.
- [ ] Testler: her türün imzası, dört resim türünün arkasında ZIP, çöpün ek veri sayılmaması, üstüne yazmama.
- [ ] Commit: `feat: save what is hidden behind the end of a picture`

### Task 3: Başlangıç sayfası

**Files:** Modify `ui/app.py`, `cli.py`, `messages.py`; Create `ui/templates/start.html`, `ui/static/start.js`; Test `tests/test_ui.py`

- `needfix ui` dosyasız çalışınca "Bozuk dosyayı buraya bırak" sayfası açılır. Bırakılan dosya onarım ekranında açılır.
- Sonuç, tarayıcının indirmesi olarak kaydedilir, çünkü bırakılan dosyanın klasörü bilinmez.
- Onarım ekranında "Başka dosya" düğmesi başlangıca döner; önceki oturum kapanır.
- [ ] Testler: bırakma, yanlış tür, boş ve büyük dosya, ikinci dosya, anahtarsız istek, indirme adı.
- [ ] Tarayıcıda denenir (375 px, klavye).
- [ ] Commit: `feat: start the repair screen without a file`

### Task 4: Belgeler ve kapanış

- [ ] README'ler, tasarım belgesi, bağımsız inceleme, düzeltmeler, sürüm 0.12.0 → push → CI yeşil → etiket.
