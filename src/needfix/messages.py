"""Every text shown to the user, in Turkish."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import median

from needfix.candidates import RepeatHint
from needfix.formats.base import Outcome, Region
from needfix.identify import Candidate, FileType, Identification, SignatureMatch

DESCRIPTION = "Bozuk görsel dosyalarının türünü tanır, hasarın yerini bulur ve onarır."
COMMAND_HELP = "çalıştırılacak komut"
FILE_HELP = "incelenecek dosya"
IDENTIFY_HELP = "dosyanın türünü ve kanıtlarını gösterir"
CORRUPT_HELP = "sağlam bir dosyayı bilerek bozar ve ne yaptığını kaydeder"
HEALTHY_FILE_HELP = "bozulacak sağlam dosya; bu dosya değişmez"
SEED_HELP = "aynı sayı her zaman aynı hasarı üretir"
COUNT_HELP = "eklenecek çöp sayısı (varsayılan: %(default)s)"
MIN_HELP = "bir çöpün en az bayt sayısı (varsayılan: %(default)s)"
MAX_HELP = "bir çöpün en fazla bayt sayısı (varsayılan: %(default)s)"
HEADER_HELP = "ilk 10 bayttan 1-4 tanesini de değiştir"
OUTPUT_HELP = "çıktı dosyası"
FILE_OR_FOLDER_HELP = "incelenecek dosya ya da içindeki bütün resimler onarılacak klasör"
OUTPUT_OR_FOLDER_HELP = "çıktı dosyası; klasör onarılıyorsa çıktıların yazılacağı klasör"
EXTRA_HELP = "resmin arkasına gizlenmiş veri varsa onu da ayrı bir dosyaya yaz"
FORCE_HELP = "var olan çıktı dosyasının üzerine yaz"
BENCH_HELP = "klasördeki görselleri bozup başarıyı ölçer"
BENCH_FOLDER_HELP = "sağlam görsellerin bulunduğu klasör; dosyalar değişmez"
BENCH_SEED_HELP = "aynı sayı her zaman aynı ölçümü üretir (varsayılan: %(default)s)"
BENCH_REPAIR_HELP = "türü tanımayı değil, onarımı ölç"
AS_HELP = "her türden görseli önce bu türe çevir; dosyalar değişmez"
SIZE_HELP = "--as ile çevrilen görselin en uzun kenarı (varsayılan: %(default)s)"
AS_PNG_HELP = "--as png --size PİKSEL ile aynı"
SEARCH_JOBS_HELP = "her onarımın kullandığı işlem sayısı (varsayılan: %(default)s)"
LIMIT_HELP = "en fazla bu kadar dosya seç (varsayılan: hepsi)"
JOBS_HELP = "aynı anda çalışan işlem sayısı (varsayılan: %(default)s)"
SCAN_HELP = "hasarın dosyanın neresinde olduğunu gösterir, hiçbir şeyi değiştirmez"
TYPE_HELP = "türü kendin belirt, tanıma sonucu dikkate alınmaz"
REPORT_HELP = "sonucu JSON olarak da yaz"
REPAIR_HELP = "dosyayı onarır ve sonucu yeni bir dosyaya yazar; özgün dosya değişmez"
BUDGET_HELP = "en fazla bu kadar saniye ara (varsayılan: %(default)s)"

INCOMPLETE = "Dosyanın zorunlu parçalarından biri eksik veya yanlış yerde."
INTERRUPTED = "İptal edildi."
HINTS_TITLE = "Önce bakılacak yerler (kanıt değil, ipucu):"

NEGATIVE_COUNT = "Çöp sayısı negatif olamaz."
BAD_LENGTH_RANGE = "Çöp uzunluğu en az 1 olmalı ve en az değeri en fazla değerini aşmamalı."
NO_JUNK_STYLE = "En az bir çöp türü seçilmeli."
BAD_BUDGET = "Süre sıfırdan büyük bir sayı olmalı."
NOT_POSITIVE = "Dosya, piksel ve işlem sayısı en az 1 olmalı."
SAME_OUTPUTS = "Çıktı ve rapor aynı dosya olamaz."
FOLDER_NO_PICTURE = "resim değil"
FOLDER_DONE = "daha önce onarılmış, yeniden onarmak için: --force"
OUTPUT_STAYS = "Onarılmış resim zaten vardı, değiştirilmedi. Yeniden yazmak için: --force"
BAD_REPORT_NAME = (
    "Rapor, resimlerin ya da çıktıların durduğu klasöre yalnızca .json uzantısıyla yazılabilir ve "
    "bir resmin yerini alamaz."
)
TYPE_NEEDS_A_FILE = "--type tek bir dosya içindir, klasörle birlikte kullanılamaz."
NOTHING_TO_REPAIR = "Onarılacak bir şey yok, dosya sağlam."
NO_CHANGE = "Dosyada düzeltilebilecek bir şey bulunamadı, çıktı yazılmadı."
UNSOLVED_TITLE = "Çözülemeyen yerler:"
SUSPICIOUS_TITLE = "Şüpheli yerler (burada çöp olabilir, ama resmin kendisi de böyle olabilir):"
TIME_IS_UP = (
    "Not     : süre doldu, şüpheli yerlerin hepsine bakılamadı. --budget ile daha uzun süre "
    "verebilirsin."
)
NOT_NOW = "Arama sürerken bu yapılamaz."
NOTHING_TO_CUT = "Bu dosyada elle silinebilecek bir yer kalmadı."
OUTSIDE_OF_THE_CHUNK = "Seçilen baytlar bozuk bölümün dışında."
OUTSIDE_OF_THE_SCAN = (
    "Seçilen baytlar silinemez: resim verisinin dışındalar ya da bir yeniden başlatma "
    "işaretine denk geliyorlar."
)
ALREADY_CUT = "Bu baytlar zaten silinmiş."
CANNOT_GUESS = "Bu tür bir resimde NeedFix aday bulamaz, baytları elle seçebilirsin."
OUTSIDE_OF_THE_PICTURE = "Orası resmin dışında."
OUTSIDE_OF_THE_PIXELS = "Seçilen baytlar silinemez: resim verisinin dışındalar."
NO_SUCH_PICTURE = "Bu dosyada öyle bir kare yok."
NO_OTHER_WAY = (
    "Burası için başka bir çözüm bulunamadı. Bozuk görünen başka bir yere tıkla ya da baytları "
    "kendin seç."
)
NOTHING_ELSE = (
    "Bu baytlar geri konsa da yine aynıları silinmek zorunda, başka bir çözüm yok. Yanlış olan "
    "başka bir silme olabilir."
)
NOT_YET = (
    "Bu resim büyük ve arama bitmeden süre doldu. Bir daha tıkla ya da baytları kendin seç. "
    "Daha uzun süre vermek için: needfix ui --budget SANİYE"
)
CANNOT_PUT_BACK = "Bu baytlar geri konamaz, bitmiş bir bölümde duruyorlar."
NOTHING_TO_UNDO = "Geri alınacak bir şey yok."
NO_PICTURE = "Bu dosyadan henüz resim çıkmıyor."
TOO_LARGE_TO_SHOW = "Resim önizleme için çok büyük."
UNEXPECTED = "Beklenmeyen bir hata oldu. Dosyan değişmedi."
TOO_MANY_INSERTIONS = "Dosya bu kadar çok çöp eklemek için çok küçük."


UI_HELP = "dosyayı tarayıcıda, sana sorarak onarır; ekranı yalnızca bu bilgisayar açabilir"
UI_BUDGET_HELP = "sormadan önce kendi başına en fazla bu kadar saniye ara (varsayılan: %(default)s)"
NO_BROWSER_HELP = "tarayıcıyı açma, yalnızca adresi yaz"
UI_NOT_INSTALLED = 'Ekran için Flask gerekli. Kurmak için: python -m pip install "flask>=3.1"'
UI_FILE_HELP = "onarılacak dosya; yazılmazsa dosya açılan sayfaya bırakılır"
OUTPUT_NEEDS_A_FILE = "-o yalnızca komutta bir dosya verilince kullanılabilir."
STALE = "Ekran bu arada değişti, bir daha dene."
OTHER_FILE = "Ekranda artık başka bir dosya var. Devam etmek için sayfayı yenile."
DROPPED_EMPTY = "Bu dosya boş."
DROPPED_UNKNOWN = (
    "Bu dosyada PNG, JPEG, GIF ya da BMP izi yok. Başı çok bozuksa türünü sen söyleyebilirsin: "
    "needfix repair DOSYA --type png"
)
NAMELESS = "adsız"
EXISTS = "Bu adda bir dosya zaten var."


def serving(address: str) -> str:
    return f"Onarım ekranı: {address}\nKapatmak için Ctrl+C."


UI_TEXTS = {
    "title": "{name} - NeedFix",
    "kind": "{kind}",
    "kind_size": "{kind}, {width} × {height}",
    "left_unknown": "Fazla bayt sayısı henüz bilinmiyor",
    "left_none": "Fazla bayt sayısı henüz bilinmiyor",
    "left": "{total} fazla bayttan {gone} tanesi silindi",
    "left_all": "{total} fazla baytın hepsi silindi",
    "left_too_many": "{total} fazla bayt var, ama {gone} bayt silindi",
    "units_unknown": "Blok sayısı henüz bilinmiyor",
    "units_over": "Resim {count} blok fazla",
    "units_missing": "Resim {count} blok eksik",
    "units_right": "Blok sayısı tutuyor",
    "units_unreadable": "Resimde okunamayan bloklar var",
    "undo": "Geri al",
    "save": "Kaydet",
    "save_as_is": "Bu hâliyle kaydet",
    "picture": "Resim",
    "bytes": "Baytlar",
    "choices": "Adaylar",
    # over the picture
    "cut_label": "✂ {length}",
    "proven_label": "✓ {length}",
    "cut_title": "{length} bayt silindi, {place}",
    "broken_title": "Resmin bozulmaya başladığı satır",
    "broken_spot": "Resmin bozulmaya başladığı nokta",
    "point_somewhere": "Bozuk bir yeri ok tuşlarıyla göster",
    "row": "{row}. satır",
    "spot": "{row}. satır, {column}. sütun",
    "page": "Kare {number} / {count}",
    "page_before": "Önceki kare",
    "page_behind": "Sonraki kare",
    "marked": "Çöp bulunan kareler",
    "marked_right": "{number}. kare, onarıldı",
    "marked_wrong": "{number}. kare, hâlâ bozuk",
    "check_others": "Bu karedeki fazla baytların hepsi silindi, ama {number}. kare hâlâ bozuk.",
    "go_to_page": "{number}. kareye git",
    "caption_now": "Şimdiye kadarki silmelerle resim böyle görünüyor.",
    "caption_trial": "Önizleme: {length} bayt silinirse resim böyle görünür.",
    "caption_cut": "{length} bayt silinmişti. Aşağıda gösteriliyor.",
    "caption_done": "Resmin tamamı açılıyor.",
    "caption_point": "{row}. satırdan aramak için tıkla.",
    "caption_spot": "Bozulma burada başlıyorsa tıkla.",
    "no_picture": "Bu dosyadan henüz resim çıkmıyor.",
    # while the engine works
    "working_first": "NeedFix dosyayı kendi başına onarmayı deniyor",
    "working": "NeedFix kalan yerleri arıyor",
    "working_row": "NeedFix {row}. satırın çevresini arıyor",
    "working_spot": "NeedFix işaretli noktanın çevresini arıyor",
    # a question
    "ask": "Hangisi düzgün devam ediyor?",
    "ask_about": "Resim {row}. satırda bozuluyor. Her kare, NeedFix'in bulduğu bir silmenin "
    "sonucunu o satırın çevresinde gösterir.",
    "ask_about_spot": "Resim işaretli noktada kayıyor ya da rengi değişiyor. Her kare, NeedFix'in "
    "bulduğu bir silmeden sonra orayı büyüterek gösterir.",
    "ask_elsewhere": "Bozulma başka yerdeyse resimde başladığı satıra tıkla.",
    "ask_elsewhere_spot": "Bozulma başka yerde başlıyorsa resimde tam başladığı noktaya tıkla.",
    "ask_unsure": "Adayların hiçbiri belirgin değil. Bir önceki silme yanlış olabilir, onu geri "
    "al. Ya da resmin gerçekten bozulmaya başladığı satıra tıkla.",
    "ask_unsure_spot": "Adayların hiçbiri belirgin değil. Bozulmanın tam başladığı noktaya tıkla. "
    "Yakında yanlış bir silme varsa onu geri koymak da işe yarayabilir.",
    "now": "Şimdiki hâli",
    "choice": "{length} bayt sil",
    "choice_title": "{number}. aday: {length} bayt sil, {place}",
    "more": "{count} aday daha göster",
    "delete": "Bu {length} baytı sil",
    "delete_none": "Sil",
    "none_fits": "Hiçbiri, kendim seçeceğim",
    "keys": "Klavyeyle: 1-9 seçer, Enter siler, Ctrl+Z geri alır.",
    "keys_spot": "Klavyeyle: 1-9 seçer, 0 şimdiki hâlini gösterir, Enter siler, Ctrl+Z geri alır.",
    # choosing by hand
    "own": "Silinecek baytları kendin seç",
    "own_about": "Aşağıdaki baytların üzerinde sürükle, sonra başlangıcı ve uzunluğu tek tek "
    "ayarla. Resim her değişiklikte yenilenir.",
    "own_only": "NeedFix geçmeli ve 16 bitlik resimlerde aday bulamıyor. Son iki çöpü yine "
    "sağlama toplamından kendisi bulur.",
    "delete_own": "Seçilen {length} baytı sil",
    "back_to_choices": "Adaylara dön",
    "back_to_picture": "Vazgeç, resimde göstereceğim",
    # no way on
    "stuck": "NeedFix buradan sonra ilerleyemedi",
    "stuck_about": "Resim hâlâ bozuk. Son silme yanlış olabilir, ya da bozulma başka bir yerde "
    "başlıyordur.",
    "stuck_about_spot": "Bu noktanın çevresinde işe yarayan bir silme bulunamadı. Bozulmanın tam "
    "başladığı noktaya tıkla. Yakında yanlış bir silme varsa soldaki işaretinden geri koy.",
    "undo_last": "Son silmeyi geri al",
    "go_on": "Kendim devam edeceğim",
    "hopeless": "Bu dosyada elle silinebilecek bir yer yok",
    "hopeless_about": "Fazla bayt kalmamış, baytların üzerine yazılmış ya da başlık okunamıyor. "
    "Açılan kısmı kaydedebilirsin.",
    # everything fits, but nothing proves it
    "check": "Resimde hâlâ bozuk bir yer var mı?",
    "check_about": "Blok sayısı tutuyor, ama JPEG'de bunu kanıtlayan bir sağlama toplamı yok. "
    "Kayma ya da renk değişimi görüyorsan başladığı noktaya tıkla.",
    "check_doubt": "NeedFix'in emin olamadığı bir yer resimde işaretli. Resmin kendisi de öyle "
    "olabilir. Sana da bozuk görünüyorsa oraya tıkla.",
    "check_save": "Yok, kaydet",
    "check_point": "Klavyeyle: soldaki soru işaretini ok tuşlarıyla taşı, Enter orayı arar.",
    # the end
    "opens": "Resmin tamamı açılıyor",
    "opens_about": "Ama dosyanın tamamı kanıtlanamadı: resmin dışındaki bir parça onarılamadı ya "
    "da atlandı. Hangisi olduğunu needfix repair yazar.",
    "unchecked": "Resim verisi denetlenemiyor",
    "unchecked_about": "Bu, resmi birkaç geçişte açan (kademeli) ya da az rastlanan bir JPEG. "
    "NeedFix böyle dosyaların yalnızca başlığını onarabilir. Resimde bozuk bir yer varsa burada "
    "düzeltilemez.",
    "done": "Doğrulandı",
    "done_about": "Resim baştan sona açılıyor ve {total} sağlama toplamının {passed} tanesi de "
    "tutuyor.",
    "by_engine": "NeedFix buldu",
    "by_person": "sen seçtin",
    "by_checksum": "sağlama buldu",
    "log_entry": "{length} bayt, {place}",
    "save_clean": "Temiz dosyayı kaydet",
    "original_stays": "Özgün dosya değişmez.",
    # saving
    "saved": "Kaydedildi: {path}",
    "saved_partial": "Kaydedildi, ama resim doğrulanmadı: {path}",
    "saved_check": "Kaydedildi: {path}",
    "downloads": "İndirilenler klasörü, {name}",
    "save_extra": "Arkadaki veriyi kaydet",
    "may_not_open": "Başka programlar bu dosyayı açmayabilir.",
    "save_preview": "Görünen bölümü resim olarak kaydet",
    "another": "Başka dosya",
    "leave_unsaved": "Bu dosyayı henüz kaydetmedin.",
    "leave": "Kaydetmeden geç",
    "overwrite": "Üzerine yaz",
    "cancel": "Vazgeç",
    # the bytes
    "hex_deleted": "Silinen {length} bayt, {place}",
    "hex_chosen": "Silinecek {length} bayt, {place}",
    "start": "Başlangıç",
    "start_down": "Başlangıcı bir bayt geri al",
    "start_up": "Başlangıcı bir bayt ileri al",
    "length": "Uzunluk",
    "length_down": "Bir bayt kısalt",
    "length_up": "Bir bayt uzat",
    "earlier": "Önceki baytlar",
    "later": "Sonraki baytlar",
    "put_back": "Bu baytları geri koy",
    # trouble
    "lost": "NeedFix'e ulaşılamıyor. Program kapandıysa komutu yeniden çalıştır.",
    "no_key": "Bu adres eksik. Ekranı, komutun yazdığı adresle aç.",
}
"""Every text of the repair screen. Words in braces are filled in by the page."""

START_TEXTS = {
    "title": "NeedFix",
    "drop": "Bozuk dosyayı buraya bırak",
    "drop_now": "Bırakabilirsin",
    "pick": "Dosya seç",
    "opening": "Dosya açılıyor",
    "about": "PNG, JPEG, GIF ve BMP onarılır. Uzantısı yanlış ya da eksik olabilir.",
    "stays_here": "Dosya bu bilgisayardan çıkmaz ve özgünü değişmez. En fazla 50 MB.",
    "unreadable": "Bu okunamadı. Klasör bırakılamaz; dosya taşındıysa yeniden seç.",
    "one_only": "Aynı anda tek dosya onarılabilir. Bir klasör için: needfix repair KLASÖR",
    "lost": UI_TEXTS["lost"],
    "no_key": UI_TEXTS["no_key"],
}
"""The texts of the page on which a file can be dropped."""

_BITMAP_TEXTS = {
    "left_none": "Fazla bayt yok",
    "point_somewhere": "Bozuk bir yeri ok tuşlarıyla göster",
    "caption_trial": "Önizleme: bu seçimle resim böyle görünür.",
    "caption_spot": "Burası bozuksa tıkla.",
    "working_spot": "NeedFix işaretli yer için başka çözümler arıyor",
    "ask": "Hangisinde resim düzgün?",
    "ask_about_spot": "Her kare, fazla baytların başka türlü paylaştırıldığı bir çözümü, "
    "işaretli yeri büyüterek gösterir. Kaymamış ve renkleri doğru olanı seç.",
    "ask_elsewhere_spot": "Resimde bozuk görünen başka bir yer varsa oraya tıkla.",
    "choice": "{number}. çözüm",
    "choice_title": "{number}. çözüm: {length} bayt, {place}",
    "more": "{count} çözüm daha göster",
    "delete": "Bu çözümü seç",
    "delete_none": "Seç",
    "keys_spot": "Klavyeyle: 1-9 seçer, 0 şimdiki hâlini gösterir, Enter onaylar, Ctrl+Z geri "
    "alır.",
    "stuck_about_spot": "Fazla baytların hepsine uygun bir yer bulunamadı. Bozulmanın başladığı "
    "yere tıkla ya da silinecek baytları kendin seç.",
    "check_about": "Fazla baytların hepsi silindi ve resmin boyu tutuyor. Ama yerlerini kanıtlayan "
    "bir sağlama toplamı yok. Kaymış ya da rengi bozuk bir yer görüyorsan oraya tıkla.",
}
_UNCHECKED = {
    "GIF": "Bu GIF'in resim verisi okunamadı, NeedFix yalnızca başka bölümlerini onarabildi. "
    "Resimde bozuk bir yer varsa burada düzeltilemez.",
    "BMP": "Bu, sıkıştırılmış ya da az rastlanan bir BMP. NeedFix böyle dosyaların yalnızca "
    "başlığını onarabilir. Resimde bozuk bir yer varsa burada düzeltilemez.",
}


def ui_texts(kind: str) -> dict[str, str]:
    """The texts of the repair screen for a type of file."""
    texts = UI_TEXTS | (_BITMAP_TEXTS if kind in ("GIF", "BMP") else {})
    if kind in _UNCHECKED:
        texts["unchecked_about"] = _UNCHECKED[kind]
    return texts


def waiting(name: str, seconds: int) -> str:
    return f"{name} onarılıyor, {seconds} sn (durdurmak için Ctrl+C)"


def error(problem: Exception) -> str:
    return f"Hata: {problem}"


def _reason(error: OSError) -> str:
    return error.strerror or type(error).__name__


def not_found(path: Path) -> str:
    return f"Dosya bulunamadı: {path}"


def is_a_folder(path: Path) -> str:
    return f"Bu bir klasör, dosya değil: {path}"


def not_a_folder(path: Path) -> str:
    return f"Klasör bulunamadı: {path}"


def no_images(path: Path) -> str:
    return f"Klasörde ölçüme uygun görsel yok (5 KB - 2 MB, PNG/JPEG/GIF/BMP): {path}"


def is_empty(path: Path) -> str:
    return f"Dosya boş: {path}"


def too_large(path: Path, max_bytes: int) -> str:
    return f"Dosya {max_bytes / 1024 / 1024:g} MB sınırını aşıyor: {path}"


def too_much_junk(max_bytes: int) -> str:
    return f"Eklenecek çöp toplamı {max_bytes / 1024 / 1024:g} MB sınırını aşıyor."


def too_many_pixels(width: int, height: int, limit: int) -> str:
    return (
        f"Görsel çok büyük: {width}x{height}. Sınır {limit // 1_000_000} megapiksel; "
        "böylece küçük bir dosya belleği dolduramaz."
    )


def too_many_deleted(gone: int, surplus: int) -> str:
    return (
        f"Resimde {surplus} fazla bayt var, ama {gone} bayt silinmiş oldu. Yanlış olanı soldaki "
        "işaretinden geri koy ya da son silmeyi geri al."
    )


def cannot_read(path: Path, error: OSError) -> str:
    return f"Dosya okunamadı: {path} ({_reason(error)})"


def cannot_write(path: Path, error: OSError) -> str:
    return f"Dosya yazılamadı: {path} ({_reason(error)})"


def no_folder(path: Path) -> str:
    return f"Çıktının yazılacağı klasör yok: {path}"


def would_overwrite_input(path: Path) -> str:
    return f"Çıktı, girdi dosyasının üzerine yazılamaz: {path}"


def dropped_too_large(limit: int) -> str:
    return f"Bu dosya çok büyük. Sınır {limit // (1024 * 1024)} MB."


def already_exists(path: Path) -> str:
    return f"Dosya zaten var, üzerine yazmak için --force kullan: {path}"


def signature(match: SignatureMatch) -> str:
    parts = [f"{match.matched}/{match.expected}"]
    if match.inserted:
        parts.append(f"araya {match.inserted} çöp bayt girmiş")
    if match.changed:
        parts.append(f"{match.changed} bayt değişmiş veya eksik")
    return ", ".join(parts)


_WAS = {
    FileType.PNG: "PNG'ydi",
    FileType.JPEG: "JPEG'di",
    FileType.GIF: "GIF'ti",
    FileType.BMP: "BMP'ydi",
}


def identification(result: Identification, better_name: str | None = None) -> str:
    """The type and what speaks for it. The better name has the right extension."""
    name = f"\nÖnerilen ad : {better_name}" if better_name else ""
    if result.container:
        return f"Tür    : tanınmadı\nBenzer : {result.container} dosyası, içinde bir görsel var"
    if result.other:
        what = _EXTRAS.get(result.other, f"{result.other} dosyası")
        return f"Tür    : tanınmadı, onarılabilecek bir resim değil\nBenzer : {what}"
    if result.guess:
        return (
            f"Tür   : kesin değil; bozulmadan önce büyük olasılıkla {_WAS[result.guess.type]}\n"
            f"İzler : {', '.join(result.guess.clues)}\n"
            f"Not   : dosyanın başı yok ya da çok bozuk, onarılamayabilir{name}"
        )
    if result.best is None:
        return "Tür   : tanınmadı, bilinen hiçbir resim türünün izi yok"
    return (
        f"Tür   : {result.best.type.name}\n"
        f"Kanıt : {_strength(result.best)}\n"
        f"İmza  : {signature(result.best.signature)}\n"
        f"İzler : {', '.join(result.best.clues) or 'yok'}{name}"
    )


def _strength(found: Candidate) -> str:
    return "çok güçlü" if found.is_whole else "güçlü" if found.score >= 0.6 else "orta"


def corrupted(output: Path, truth: Path, insertions: int, junk: int, changed: int) -> str:
    return (
        f"Eklenen : {insertions} yerde {junk} çöp bayt\n"
        f"Başlık  : {changed} bayt değiştirildi\n"
        f"Çıktı   : {output}\n"
        f"Kayıt   : {truth}"
    )


_JUNK_STYLES = {"random": "rastgele", "repeated-byte": "tek bayt", "pattern": "desen"}


def _table(title: str, results: Mapping[tuple[str, str], tuple[int, int]]) -> list[str]:
    lines = [
        title,
        "",
        "Tür   " + "".join(f"{label:>18}" for label in _JUNK_STYLES.values()),
    ]
    for file_type in FileType:
        cells = [results.get((file_type, style), (0, 0)) for style in _JUNK_STYLES]
        if any(total for _, total in cells):
            shown = (f"{hits}/{total} (%{100 * hits / total:.1f})" for hits, total in cells)
            lines.append(f"{file_type.name:<6}" + "".join(f"{cell:>18}" for cell in shown))
    return lines


def bench(recognised: Mapping[tuple[str, str], tuple[int, int]], insertions: int) -> str:
    title = f"Tür tanıma başarısı ({insertions} çöp ve bozuk başlık)"
    return "\n".join(_table(title, recognised))


def repair_bench(
    exact: Mapping[tuple[str, str], tuple[int, int]],
    insertions: int,
    falsely_verified: int,
    seconds: Sequence[float],
    pictures: tuple[int, int, float] | None = None,
) -> str:
    """`pictures` holds how many pictures without checksums are nearly right, how many there
    are, and the mean share that is right."""
    title = f"Birebir geri gelen dosyalar ({insertions} çöp ve bozuk başlık)"
    return "\n".join(
        [
            *_table(title, exact),
            "",
            *(
                [
                    f"Resmin %95'i doğru : {pictures[0]}/{pictures[1]}, "
                    f"ortalama %{100 * pictures[2]:.0f}"
                ]
                if pictures
                else []
            ),
            f"Yanlış doğrulanan : {falsely_verified}",
            f"Süre              : ortanca {median(seconds):.1f} sn, en uzun {max(seconds):.1f} sn",
        ]
    )


_LABELS = {
    "signature": "imza",
    "trailing": "dosya sonu",
    "unknown": "tanınmayan",
    "scan": "resim",
    "header": "başlık",
    "palette": "renkler",
    "pixels": "resim",
    "rest": "ek veri",
    "control": "kare ayarı",
    "extension": "ek bölüm",
    "picture": "resim",
    "end": "bitiş",
}


_OUTCOMES = {
    Outcome.VERIFIED: "DOĞRULANDI, {passed}/{total} sağlama toplamı tutuyor",
    Outcome.OPENS: "AÇILIYOR, ama her şeyi kanıtlayan bir sağlama toplamı yok",
    Outcome.PARTIAL: "KISMİ, görselin yalnızca bir kısmı açılıyor ({passed}/{total} sağlama)",
    Outcome.FAILED: "BAŞARISIZ, görselin hiçbir kısmı açılamadı",
}


def repair_type(file_type: FileType, match: SignatureMatch) -> str:
    return f"Tür     : {file_type.name} (imza {signature(match)})"


def repair_deleted(places: int, size: int, certain: int, probable: int) -> str:
    evidence = [f"kesin {certain}"] if certain else []
    if probable:
        evidence.append(f"olası {probable}")
    return f"Silinen : {places} yerde {size} bayt ({', '.join(evidence)})"


def repair_changed(places: int, size: int) -> str:
    return f"Değişen : {places} yerde {size} bayt"


def repair_added(places: int, size: int) -> str:
    return f"Eklenen : {places} yerde {size} bayt"


def repair_trailing(offset: int, size: int) -> str:
    return f"Fazlası : dosyanın sonunda {size} bayt daha var (0x{offset:08X}), çıktıya alınmadı"


def repair_left_out(offset: int, size: int) -> str:
    return (
        f"Atlanan : {size} bayt (0x{offset:08X}), onarılamayan bir parça olabilir, çıktıya alınmadı"
    )


def repair_outcome(outcome: Outcome, passed: int, total: int) -> str:
    if outcome is Outcome.PARTIAL and not total:
        return "Sonuç   : KISMİ, resmin bir bölümü kaymış, rengi değişmiş ya da bozuk olabilir"
    return "Sonuç   : " + _OUTCOMES[outcome].format(passed=passed, total=total)


_EXTRAS = {
    "zip": "bir ZIP arşivi",
    "rar": "bir RAR arşivi",
    "7z": "bir 7z arşivi",
    "gz": "bir gzip dosyası",
    "bz2": "bir bzip2 dosyası",
    "xz": "bir xz dosyası",
    "pdf": "bir PDF belgesi",
    "png": "bir PNG resmi",
    "jpg": "bir JPEG resmi",
    "gif": "bir GIF resmi",
    "ogg": "bir OGG ses dosyası",
    "mp3": "bir MP3 ses dosyası",
    "elf": "bir Linux programı",
    "sqlite": "bir SQLite veritabanı",
    "bmp": "bir BMP resmi",
    "txt": "düz metin",
    "bin": "türü bilinmeyen veri",
}


def extra_found(suffix: str, size: int, output: Path | None) -> str:
    what = f"Ek veri : resmin arkasında {_EXTRAS[suffix]} var"
    if output:
        return f"{what}, şuraya yazıldı: {output}"
    return f"{what} ({size} bayt). Ayrı bir dosyaya yazmak için: --extra"


_SHORT_OUTCOMES = {
    Outcome.VERIFIED: "DOĞRULANDI",
    Outcome.OPENS: "AÇILIYOR",
    Outcome.PARTIAL: "KISMİ",
    Outcome.FAILED: "BAŞARISIZ",
}


def preview_written(output: Path) -> str:
    return f"Önizleme: {output} (yalnızca açılan bölüm, her programda açılır)"


def preview_stays(output: Path) -> str:
    return f"Önizleme: {output} zaten var, değiştirilmedi. Yeniden yazmak için: --force"


def folder_preview(output: Path) -> str:
    return f"; açılan bölümü: {output.name}"


def extra_on_page(suffix: str) -> str:
    return f"Resmin arkasında {_EXTRAS[suffix]} de var."


def folder_healthy(file_type: FileType) -> str:
    return f"{file_type.name}, sağlam"


def folder_repaired(file_type: FileType, outcome: Outcome, output: Path | None) -> str:
    text = f"{file_type.name}, {_SHORT_OUTCOMES[outcome]}"
    return f"{text} -> {output.name}" if output else text


def folder_extra(suffix: str, output: Path | None) -> str:
    where = f" -> {output.name}" if output else " (yazmak için: --extra)"
    return f"; arkasında {_EXTRAS[suffix]}{where}"


def folder_summary(
    repaired: int, healthy: int, done: int, failed: int, problems: int, own: int, others: int
) -> str:
    counts = (
        (healthy, "sağlam"),
        (done, "daha önce onarılmış"),
        (failed, "onarılamadı"),
        (problems, "okunamadı ya da yazılamadı"),
        (own, "NeedFix çıktısı atlandı"),
        (others, "resim değil"),
    )
    parts = [f"{count} {what}" for count, what in counts if count]
    return "\nToplam: " + ", ".join([f"{repaired} dosya onarıldı", *parts])


def repair_unsolved(region: Region) -> str:
    label = _LABELS.get(region.label, region.label)
    return f"  0x{region.offset:08X}  {label:<10}  {region.length} bayt"


def repair_output(path: Path | None) -> str:
    return f"Çıktı   : {path or 'yazılmadı'}"


_IN = {FileType.JPEG: "JPEG'de", FileType.GIF: "GIF'te", FileType.BMP: "BMP'de"}
_OF = {FileType.JPEG: "JPEG'in", FileType.GIF: "GIF'in", FileType.BMP: "BMP'nin"}
_FITS = {
    FileType.JPEG: "Bölümler ve blok sayısı tutuyor.",
    FileType.GIF: "Bölümler ve piksel sayısı tutuyor.",
    FileType.BMP: "Başlık ve dosyanın boyu tutuyor.",
}


def not_proven(file_type: FileType) -> str:
    text = f"{_FITS[file_type]} {_IN[file_type]} sağlama toplamı olmadığı için resmin kendisi "
    if file_type is FileType.JPEG:
        return text + "kanıtlanamaz; renk ve kayma izlerine 'needfix repair' bakar."
    return text + "kanıtlanamaz."


def nothing_found(file_type: FileType) -> str:
    return (
        f"Onarılacak bir şey bulunamadı, dosya sağlam görünüyor. {_IN[file_type]} sağlama "
        "toplamı olmadığı için bu kanıtlanamaz."
    )


def not_checked(file_type: FileType) -> str:
    return f"Bu tür bir {_OF[file_type]} resim verisi denetlenemiyor, yalnızca başlığına bakıldı."


def scan_type(file_type: FileType, match: SignatureMatch) -> str:
    return f"Tür      : {file_type.name} (imza {signature(match)})"


def scan_chunks(healthy: int, total: int) -> str:
    return f"Parçalar : {healthy}/{total} sağlam"


def scan_region(region: Region) -> str:
    if region.surplus is None:
        problem = "bozuk, fazlalık bilinmiyor"
    elif region.surplus == 0:
        problem = "bozuk, baytlar değişmiş"
    else:
        problem = f"bozuk, {region.surplus} fazla bayt"
    return f"  0x{region.offset:08X}  {_LABELS.get(region.label, region.label):<10}  {problem}"


def scan_hint(hint: RepeatHint) -> str:
    return f"  0x{hint.offset:08X}  {hint.length} bayt, {hint.unit.hex(' ').upper()} tekrarı"
