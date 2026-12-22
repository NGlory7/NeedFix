# NeedFix Ekranı (Faz 7) Uygulama Planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `needfix ui bozuk` komutu, otomatik onarımın takıldığı yerde kullanıcıya resimleri göstererek sorar ve çok glitch'li bir PNG'yi birlikte bitirir.

**Architecture:** Önce motorun resme bakan araması hızlandırılır, çünkü ekran bir soruyu ancak bu hızla saniyeler içinde hazırlayabilir. Onarım oturumu (`session.py`) web'i bilmeyen bir durum makinesidir: arar, sorar, karar alır, geri alır. Flask katmanı bu oturumu yalnızca bu bilgisayara açar, sayfa düz JavaScript'tir.

**Tech Stack:** Python 3.12+, Pillow, Flask 3.1+ (isteğe bağlı, `needfix[ui]`), düz HTML/CSS/JavaScript, pytest, Hypothesis.

**Spec:** [docs/superpowers/specs/2026-12-22-needfix-design.md](../specs/2026-12-22-needfix-design.md), 8 ve 10. bölümler. **Maket:** [2026-12-22-needfix-ekran.html](../mockups/2026-12-22-needfix-ekran.html)

## Deneme sonuçları

Plan yazılmadan önce tek kullanımlık betiklerle ölçüldü. "İnsan" yerine, doğru kare gösterildiyse onu seçen bir taklit kullanıldı; gerçek insan bundan daha kötü seçebilir. Bütün dosyalarda 10 çöp var.

| Soru | Windows ikonları (çoğu 5–15 KB) | Fotoğraflar (yaklaşık 100 KB) |
|---|---|---|
| Maketteki akış: araç yeri kendisi bulur, 6 kare gösterir | 24 dosyanın hiçbiri bitmedi | denenmedi |
| Bozulmanın başladığı satır biliniyorsa çöp, aranan yerde mi? | 70 denemenin 69'unda | 42'nin 39'unda (100 bayt geri); kalan üçü 76–327 bayt geride |
| O yerin ilk 6 karesinde doğru silme var mı? | %70–74 | aranan yerdeyse 39/39, bunların 33'ünde 1. sırada |
| v0.6.1 10 çöpü 60 saniyede, tek işlemle çözer mi? | 0/30 | 0/15 |
| Boşa giden hesap atlanınca otomatik arama 48 saniyede nereye gelir? | denenmedi | 9 dosyanın üçünde doğru 6 silme, üçünde 1–4, üçünde hiç |
| Bir tahmin ne kadar sürer? | 0,3–0,8 sn | tek başına 0,8 sn, bilgisayar yüklüyken 4–8 sn |

Fotoğraflar `C:/Windows/Web` altındaki JPEG'lerin 420 piksellik PNG'ye çevrilmiş hâlidir.

Bundan çıkanlar:

1. Şimdiye kadarki ölçümler küçük ikonlardaydı. 10 çöp orada her 500 bayta bir çöp demektir ve bazıları bitişik düşer. Fotoğraf boyundaki resimde tahmin çok daha güvenilirdir.
2. Fotoğraflarda sorun çoğunlukla yanlış tahmin değil, **hız**. Sürenin yarısı, geriye çok çöp kaldığında sonuç veremeyecek "son iki çöp" hesabına gidiyor.
3. İnsanın en değerli katkısı kare seçmekten önce **yeri göstermek**. Maketteki akışa bu eklenmeli.
4. Çok küçük ve çok glitch'li ikonlar ekranla da çoğu zaman bitmeyecek. Bu sınır belgelerde açık yazılır.

## Maketten ve tasarımdan farklar (onaya sunulur)

| Şimdiki | Öneri | Neden |
|---|---|---|
| Araç yeri bulur, kullanıcı yalnızca kare seçer | Kullanıcı resme tıklayıp "burada bozuluyor" da diyebilir; adaylar o yer için yeniden aranır | İkonlarda aracın kendi bulduğu yerle hiçbir dosya bitmedi |
| Faz 7 tek sürüm, v0.7.0 | 7a hızlı arama v0.7.0, 7b ekran v0.8.0; JPEG v0.9.0, GIF/BMP v0.10.0 | Hız tek başına da otomatik onarımı iyileştirir |
| Başarı yalnızca ikonlarda ölçülür | Fotoğraflarda da ölçülür ve ikisi ayrı yazılır | Tek tür dosya yanıltıcıydı |

## Global Constraints

- Önceki planların kısıtları geçerlidir: Python 3.12+, onarım için tek çalışma zamanı bağımlılığı Pillow, Türkçe metinler yalnızca `messages.py` içinde, kod ve commit mesajları İngilizce, commit'ler `main`'e.
- Flask yalnızca `needfix[ui]` ile gelir. Flask yokken öteki bütün komutlar çalışır, `ui` ise nasıl kurulacağını söyler (çıkış 2).
- Yanlış sonuca DOĞRULANDI denmesi: 0. Ekran sonucu yalnızca `png_repair.verify` ile belirler.
- Özgün dosya hiçbir koşulda değişmez. Kaydetme `write_output` ile yapılır, var olan dosyanın üzerine sormadan yazılmaz.
- Sunucu yalnızca `127.0.0.1` üzerinde dinler, rastgele kapı seçer, her istekte açılışta üretilen gizli anahtarı ve `Host` başlığını denetler.
- Sayfa dış ağdan hiçbir şey yüklemez.
- Belirli bir bayta veya desene özel kural yazılmaz.
- **Yayım sırası:** push → CI yeşil → rastgele denemelerin sonucu okunmuş → etiket. Aynı komutta ikisi yapılmaz.

**Tam denetim:** `$PY -m ruff check . && $PY -m ruff format --check . && $PY -m mypy && $PY -m pytest -q` (`PY=~/.venvs/needfix/Scripts/python.exe`)

## Review Focus

1. Başka bir web sitesinin açık ekrana istek göndermesi (DNS yönlendirme veya form): anahtarsız ve yanlış `Host`'lu her istek 403 almalı. → Görev 7
2. Kullanıcının arama sürerken karar vermesi, geri alması veya iki sekme açması: durum bozulmamalı, eski aramanın sonucu yeni duruma yazılmamalı. → Görev 5
3. Resim katmanının çalışmadığı dosya (geçmeli, 16 bit) veya hiç aday çıkmaması: boş ekran yerine elle seçme yolu açık kalmalı. → Görev 5 ve 8
4. Tarayıcı kapanınca veya Ctrl+C'de alt süreçlerin açık kalması: hiçbiri kalmamalı. → Görev 7
5. Klavye ve ekran okuyucu ile kullanım, dar pencere: her karar klavyeyle verilebilmeli, sayfa yana taşmamalı. → Görev 8

## Dosya yapısı

| Dosya | Sorumluluk |
|---|---|
| `src/needfix/formats/png_picture.py` | `judge_all`: çok denemeyi tek seferde değerlendirme |
| `src/needfix/formats/png_search.py` | Tahminin toplu ve bölünebilir hâli |
| `src/needfix/formats/png_many.py` | Arama sırası, satır ↔ konum çevirisi, aday isteme |
| `src/needfix/bench.py` | Fotoğrafları PNG'ye çevirerek ölçme |
| `src/needfix/session.py` (yeni) | Onarım oturumu. Web'i bilmez |
| `src/needfix/ui/__init__.py`, `app.py` (yeni) | Flask uygulaması ve güvenlik denetimi |
| `src/needfix/ui/static/{page.html,page.css,page.js}` (yeni) | Sayfa |
| `src/needfix/cli.py`, `messages.py` | `ui` komutu ve bütün metinler |

---

## Faz 7a: Hızlı arama (v0.7.0)

### Task 1: Fotoğraflarla ölçüm

Önce ölçü kurulur, yoksa sonraki görevlerin işe yarayıp yaramadığı görülmez.

**Files:** Modify `src/needfix/bench.py`, `cli.py`, `messages.py`, Test `tests/test_bench.py`

**Interfaces:**
- Produces: `iter_cases(..., as_png: int | None = None)` — verilirse klasördeki bütün görseller en uzun kenarı bu kadar piksel olan, tek IDAT'lı PNG'ye bellekte çevrilir ve onlar bozulur. Dosyalar değişmez.
- Produces: `run_repair_bench(cases, budget, jobs, search_jobs: int = 1)` — `search_jobs`, her onarımın kullandığı işlem sayısı.
- Komut: `needfix bench KLASÖR --repair --as-png 420 --search-jobs 8 --jobs 1`

- [ ] **Step 1: Başarısız testleri yaz** — `test_photos_are_measured_as_png` (klasörde yalnızca JPEG var, `as_png=100` ile vakalar PNG, en uzun kenar 100, tek IDAT, dosya değişmedi), `test_as_png_must_be_positive` (çıkış 2), `test_search_jobs_reach_the_repair` (sahte `repair` ile).
- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Başlangıç değerini ölç ve kaydet:** 10 çöp, 420 piksel, 8 fotoğraf × 3 tür, `--jobs 1 --search-jobs 8 --budget 60` (arka planda).
- [ ] **Step 6: Commit** — `feat: measure the repair on photos`

### Task 2: Denemeleri topluca değerlendirme

**Files:** Modify `src/needfix/formats/png_picture.py`, `png_search.py`, Test `tests/test_png_picture.py`, `tests/test_png_search.py`

**Interfaces:**
- Produces: `judge_all(attempts: Sequence[tuple[bytes, bytes]], layout: Layout) -> list[bytes]` — her `(satırlar, önceki satır)` için `judge` ile aynı sonuç. Denemeler, aralarına süzgeçsiz bir "önceki satır" konarak tek uzun resimde açılır; bir seferde en çok 2 MB.

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("bpp", [1, 2, 3, 4])
def test_judging_together_gives_the_same_values(bpp)      # 300 rastgele deneme, 0-3 satır, yarım satırlar
def test_nothing_to_judge()                                # [] ve boş satırlı denemeler
def test_wide_rows_stay_below_the_limit()                  # 5000 baytlık satır, tek resim ≤ 2 MB
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. `_Window.collect` ve `look` denemeleri toplar ve `judge_all` kullanır. Sabit bir kümede aday listesi eskisiyle birebir aynı olmalı: `test_guesses_do_not_change` eski sonucu testte `judge` ile tek tek hesaplar.
- [ ] **Step 5: Ölç:** 420 piksel genişlikte bir tahmin öncekinin yarısından kısa sürer.
- [ ] **Step 6: Commit** — `perf: judge many attempts at once`

### Task 3: Aramayı doğru sıraya koyma

**Files:** Modify `src/needfix/formats/png_many.py`, `png_repair.py`, `search.py`, Test `tests/test_png_many.py`

- "Son iki çöp" hesabı yalnızca kalan fazlalık 48 baytı (iki kısa çöp) aşmıyorsa hemen yapılır. Aşıyorsa aynı kuyruğa, maliyeti her fazla 24 bayt için 2 artan ayrı bir iş olarak konur.
- `_few_pieces` de aynı kurala uyar: fazlalık 48 baytı aşıyorsa yalnızca hataya en yakın pencereyi dener, kalanı kuyruğa bırakır.
- Alarm penceresi ikiye bölünür: önce `[yer − 350, yer + 150]`, sonra `[yer − 600, yer − 350]`.
- `jobs > 1` ise bir pencere, `jobs` parçaya bölünür. Gürültü modeli parçalar arasında aynı kalsın diye pencerenin tamamından seçilen 150 denemeyle bir kez hesaplanır ve parçalara verilir. Parçaların adayları tek listede puana göre sıralanır.

**Interfaces:**
- Consumes: `judge_all`.
- Produces: `guesses(picture, data, window, lengths, deadline, model: CalmModel | None = None) -> list[Guess]`, `noise_model(picture, data, window, lengths) -> CalmModel`.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_exact_search_waits_when_much_is_left()       # fazlalık 120: ilk iş find_deletions çağırmaz, kuyrukta vardır
def test_two_long_pieces_are_still_found()            # 60 + 60 bayt, tek IDAT: birebir
def test_split_window_gives_the_same_guesses()        # 1 ve 4 parçanın ilk 12 adayı aynı
@pytest.mark.parametrize("seed", [1, 2])
def test_six_pieces_in_a_photo_like_picture(seed)     # 400x260 yumuşak resim, birebir, VERIFIED
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Ölç:** 1, 2 ve 3 çöpte ikonlardaki oranlar düşmez (300/300, ≥ 297/300, ≥ 46/75).
- [ ] **Step 6: Commit** — `perf: do the promising work first`

### Task 4: Ölçüm ve v0.7.0

- [ ] **Step 1: Ölç:** Fotoğraflarda 3, 6 ve 10 çöp (8 dosya × 3 tür), ikonlarda 1–10 çöp. Hedef: fotoğraflarda 10 çöp ≥ %50, yanlış DOĞRULANDI 0. Tutmazsa en çok kaybedilen aşama ölçülür ve bir kez iyileştirilir; yine tutmazsa sonuç olduğu gibi yazılır.
- [ ] **Step 2: Rastgele deneme:** komşu parça hasarıyla en az 20.000 deneme, yanlış DOĞRULANDI 0. Betik `tools/` altına alınır ki kaybolmasın.
- [ ] **Step 3:** README'lerde ikon ve fotoğraf ölçümleri ayrı tablolar olur. Commit, push, CI yeşil, sonra v0.7.0.

---

## Faz 7b: Ekran (v0.8.0)

### Task 5: Onarım oturumu

**Files:** Create `src/needfix/session.py`, Modify `src/needfix/formats/png_many.py`, Test `tests/test_session.py`

**Interfaces:**
- Consumes: `repair`, `verify`, `ManyPieces`, `find_alarms`, `guesses`.
- Produces (`png_many.py`): `offset_of_row(deletions, row) -> int` ve `row_of_offset(deletions, offset) -> int`.
- Produces:

```python
class Phase(StrEnum): WORKING, ASKING, SOLVED, STUCK

@dataclass(frozen=True, slots=True)
class Cut: offset: int; length: int; by: str          # dosyadaki konum; "engine", "person", "checksum"

@dataclass(frozen=True, slots=True)
class View:                                           # sayfanın bir anda gördüğü her şey
    version: int; phase: Phase; cuts: tuple[Cut, ...]; choices: tuple[Cut, ...]
    broken_row: int | None; surplus: int; outcome: Outcome; checks: tuple[int, int]
    can_undo: bool; can_guess: bool

class Session:
    def __init__(self, data: bytes, budget: float, jobs: int) -> None: ...
    def start(self) -> None
    def view(self) -> View
    def cut(self, version: int, offset: int, length: int) -> None
    def look_at(self, version: int, row: int) -> None     # "burada bozuluyor"
    def put_back(self, version: int, index: int) -> None
    def undo(self, version: int) -> None
    def picture(self, extra: Cut | None = None) -> bytes  # PNG; açılamayan satırlar saydam
    def result(self) -> RepairResult
    def close(self) -> None
```

Davranış:

1. `start` arka planda normal onarımı çalıştırır (`budget`, varsayılan 20 sn). Doğrulanırsa `SOLVED`.
2. Doğrulanmazsa araç baştan başlayarak adım adım ilerler: bozulan yeri bulur, adayları hesaplar. Birinci adayın kazancı ikincinin en az dört katıysa kendisi siler (`engine`), değilse `ASKING`. Her silmeden sonra kalanı CRC ile bitirmeyi dener (`checksum`).
3. `look_at`, o satırdan 400 bayt gerisi ile 200 bayt ilerisi arasında 1–64 baytlık silmeleri arar.
4. Aday yoksa veya resim katmanı bu dosyada çalışmıyorsa `STUCK`; `cut` ve `put_back` yine çalışır.
5. Her değişiklik `version`'ı artırır. Eski sürümle gelen karar `StaleError` verir, eski aramanın sonucu atılır.
6. En çok 12 aday gösterilir; aynı uzunlukta ve yakın olanlar tek adaydır.

- [ ] **Step 1: Başarısız testleri yaz**

```python
def test_easy_file_is_solved_without_a_question()
def test_person_and_engine_finish_together()       # 8 çöp; doğru adayı seçen taklit insan → SOLVED, birebir
def test_looking_at_a_row_finds_the_junk_there()   # alarmsız bir yer: look_at'tan sonra doğru aday choices içinde
def test_undo_and_put_back_restore_the_view()
def test_old_version_is_refused()
def test_result_of_an_old_search_is_dropped()      # arama sürerken undo: eski adaylar görünmez
def test_wrong_cut_is_never_verified()
def test_interlaced_file_can_be_cut_by_hand()      # can_guess False, STUCK, doğru cut'lar → SOLVED
def test_picture_shows_only_rows_that_open()       # PNG, açılmayan satırlar saydam
def test_close_leaves_no_process()
@given(...) def test_any_order_of_actions_keeps_the_rules(...)   # rastgele eylemler: özgün veri aynı, VERIFIED ⇒ birebir
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir.
- [ ] **Step 5: Ölç:** taklit insanla fotoğraf ve ikonlarda 6 ve 10 çöp: biten dosya, soru sayısı, soru başına bekleme. Kendi kendine yanlış silme %2'yi aşarsa dört kat eşiği yükseltilir.
- [ ] **Step 6: Commit** — `feat: add a repair session that asks when unsure`

### Task 6: Metinler

**Files:** Modify `src/needfix/messages.py`, Test `tests/test_messages.py`

- Produces: `UI_TEXTS: dict[str, str]` — sayfadaki bütün metinler; içindeki yer tutucular `{length}`, `{row}` gibi adlandırılır. Kaynak: maketteki metinler. Eklenen: "Bozulma başka yerdeyse resimde başladığı satıra tıkla."

- [ ] Test: `page.js` ve `page.html` içinde `messages.py` dışında Türkçe metin yok (harf taramasıyla) ve kullanılan her anahtar tanımlı. Commit — `feat: add the texts of the repair screen`

### Task 7: Yerel sunucu

**Files:** Create `src/needfix/ui/__init__.py`, `src/needfix/ui/app.py`, Modify `src/needfix/cli.py`, `pyproject.toml`, Test `tests/test_ui.py`

**Interfaces:**
- Produces: `create_app(session: Session, token: str, save: Callable[[bytes, bool], Path]) -> Flask`, `serve(session, save, open_browser: bool) -> None`.
- Uçlar: `GET /` (anahtar adresin `#` kısmındadır, sunucu kaydına düşmez), `GET /static/...`, `GET /api/view`, `GET /api/bytes?start=&count=` (en çok 4096), `GET /api/picture?offset=&length=`, `POST /api/{cut,look,put-back,undo,save}`.
- Anahtar `X-NeedFix-Token` başlığında gelir ve `secrets.compare_digest` ile karşılaştırılır. Resimler `fetch` ile alınıp `blob:` olarak gösterilir.
- Yanıtlarda `Content-Security-Policy: default-src 'self'; img-src blob:`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`.
- Komut: `needfix ui DOSYA [-o ÇIKTI] [--budget 20] [--jobs N] [--no-browser]`

- [ ] **Step 1: Başarısız testleri yaz**

```python
@pytest.mark.parametrize("path", ALL_API_PATHS)
def test_requests_without_the_token_are_refused(path)          # 403
def test_other_host_names_are_refused()                        # Host: evil.example → 403
def test_posts_need_json()                                     # form gönderimi → 415
def test_view_cut_look_undo_and_save()                         # tam bir oturum, kaydedilen dosya birebir
def test_stale_and_bad_requests()                              # 409, 400; hata dökümü yok
def test_existing_file_is_not_overwritten_silently()           # 409 ve "üzerine yaz" seçeneği
def test_security_headers()
def test_ui_without_flask_explains_the_installation()          # çıkış 2
def test_interrupt_stops_server_and_workers()                  # çıkış 130, işlem kalmaz
```

- [ ] **Step 2–4:** Başarısız gör, uygula, geçir. CI `.[dev,ui]` kurar.
- [ ] **Step 5: Commit** — `feat: serve the repair screen to this computer only`

### Task 8: Sayfa

**Files:** Create `src/needfix/ui/static/page.html`, `page.css`, `page.js`, Test `tests/test_ui.py`

Görünüm ve davranış maketle aynıdır. Farklar:

- Veriyi sunucudan alır, resmi kendisi açmaz. `WORKING` iken saniyede bir `view` sorar.
- Resme tıklamak veya sarı işareti ok tuşlarıyla oynatmak `look` gönderir.
- Aday 6'dan çoksa "6 aday daha göster" düğmesi çıkar.
- `can_guess` kapalıysa adaylar yerine elle seçme açılır ve nedeni yazılır.
- Kaydetme sonucunda dosyanın tam yolu gösterilir.

- [ ] **Step 1:** Sayfanın dış adres içermediğini, paketle birlikte geldiğini (`importlib.resources`) ve her düğmenin adı olduğunu denetleyen testleri yaz, başarısız gör, uygula, geçir.
- [ ] **Step 2: Tarayıcıda elle dene:** gerçek sunucuda maketteki örnek, bir fotoğraf ve geçmeli bir resim; yalnızca klavyeyle bir tam onarım; 390 piksel genişlik; konsolda hata yok. Ekran görüntüleri kullanıcıya gönderilir.
- [ ] **Step 3: Commit** — `feat: add the repair screen`

### Task 9: Belgeler, inceleme ve v0.8.0

- [ ] **Step 1:** README'lere ekranın kurulumu, bir ekran görüntüsü (kendi çizdiğimiz resimle), ölçümler ve sınırlar eklenir.
- [ ] **Step 2:** Bağımsız inceleme (güvenlik dahil), bulguların tek turda düzeltilmesi.
- [ ] **Step 3:** Push, CI yeşil, rastgele denemeler okunmuş, sonra v0.8.0.

## Bittiğinde

- Tam denetim temiz, CI iki sistemde ve üç Python sürümünde yeşil.
- Kullanıcı kendi CTF dosyasına benzer bir dosyayı ekranda baştan sona onarabiliyor. Elinde özgün dosya varsa onunla denemesi istenir.
