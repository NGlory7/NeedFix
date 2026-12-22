"""Every text shown to the user, in Turkish."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import median

from needfix.candidates import RepeatHint
from needfix.formats.base import Outcome, Region
from needfix.identify import FileType, Identification, SignatureMatch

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
FORCE_HELP = "var olan çıktı dosyasının üzerine yaz"
BENCH_HELP = "klasördeki görselleri bozup başarıyı ölçer"
BENCH_FOLDER_HELP = "sağlam görsellerin bulunduğu klasör; dosyalar değişmez"
BENCH_SEED_HELP = "aynı sayı her zaman aynı ölçümü üretir (varsayılan: %(default)s)"
BENCH_REPAIR_HELP = "türü tanımayı değil, onarımı ölç"
AS_PNG_HELP = "her türden görseli önce en çok bu boyda bir PNG'ye çevir; dosyalar değişmez"
SEARCH_JOBS_HELP = "her onarımın kullandığı işlem sayısı (varsayılan: %(default)s)"
LIMIT_HELP = "en fazla bu kadar dosya seç (varsayılan: hepsi)"
JOBS_HELP = "aynı anda çalışan işlem sayısı (varsayılan: %(default)s)"
SCAN_HELP = "hasarın dosyanın neresinde olduğunu gösterir, hiçbir şeyi değiştirmez"
TYPE_HELP = "türü kendin belirt, tanıma sonucu dikkate alınmaz"
REPORT_HELP = "sonucu JSON olarak da yaz"
REPAIR_HELP = "dosyayı onarır ve sonucu yeni bir dosyaya yazar; özgün dosya değişmez"
BUDGET_HELP = "en fazla bu kadar saniye ara (varsayılan: %(default)s)"

STRUCTURE_NOT_SUPPORTED = "Bu tür için ayrıntılı inceleme henüz yok."
INCOMPLETE = "PNG'nin zorunlu parçalarından biri eksik veya yanlış yerde."
INTERRUPTED = "İptal edildi."
HINTS_TITLE = "Önce bakılacak yerler (kanıt değil, ipucu):"

NEGATIVE_COUNT = "Çöp sayısı negatif olamaz."
BAD_LENGTH_RANGE = "Çöp uzunluğu en az 1 olmalı ve en az değeri en fazla değerini aşmamalı."
NO_JUNK_STYLE = "En az bir çöp türü seçilmeli."
BAD_BUDGET = "Süre sıfırdan büyük bir sayı olmalı."
NOT_POSITIVE = "Dosya, piksel ve işlem sayısı en az 1 olmalı."
SAME_OUTPUTS = "Çıktı ve rapor aynı dosya olamaz."
NOTHING_TO_REPAIR = "Onarılacak bir şey yok, dosya sağlam."
NO_CHANGE = "Dosyada düzeltilebilecek bir şey bulunamadı, çıktı yazılmadı."
UNSOLVED_TITLE = "Çözülemeyen yerler:"
TOO_MANY_INSERTIONS = "Dosya bu kadar çok çöp eklemek için çok küçük."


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


def cannot_repair(file_type: FileType) -> str:
    return f"{file_type.name} dosyaları henüz onarılamıyor."


def cannot_read(path: Path, error: OSError) -> str:
    return f"Dosya okunamadı: {path} ({_reason(error)})"


def cannot_write(path: Path, error: OSError) -> str:
    return f"Dosya yazılamadı: {path} ({_reason(error)})"


def no_folder(path: Path) -> str:
    return f"Çıktının yazılacağı klasör yok: {path}"


def would_overwrite_input(path: Path) -> str:
    return f"Çıktı, girdi dosyasının üzerine yazılamaz: {path}"


def already_exists(path: Path) -> str:
    return f"Dosya zaten var, üzerine yazmak için --force kullan: {path}"


def signature(match: SignatureMatch) -> str:
    parts = [f"{match.matched}/{match.expected}"]
    if match.inserted:
        parts.append(f"araya {match.inserted} çöp bayt girmiş")
    if match.changed:
        parts.append(f"{match.changed} bayt değişmiş veya eksik")
    return ", ".join(parts)


def identification(result: Identification) -> str:
    if result.container:
        return f"Tür    : tanınmadı\nBenzer : {result.container} dosyası, içinde bir görsel var"
    if result.best is None:
        closest = result.candidates[0]
        return f"Tür      : tanınmadı\nEn yakın : {closest.type.name} (%{closest.score * 100:.0f})"
    return (
        f"Tür   : {result.best.type.name}\n"
        f"İmza  : {signature(result.best.signature)}\n"
        f"İzler : {', '.join(result.best.clues) or 'yok'}"
    )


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
) -> str:
    title = f"Birebir geri gelen dosyalar ({insertions} çöp ve bozuk başlık)"
    return "\n".join(
        [
            *_table(title, exact),
            "",
            f"Yanlış doğrulanan : {falsely_verified}",
            f"Süre              : ortanca {median(seconds):.1f} sn, en uzun {max(seconds):.1f} sn",
        ]
    )


_LABELS = {"signature": "imza", "trailing": "dosya sonu", "unknown": "tanınmayan"}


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
    return "Sonuç   : " + _OUTCOMES[outcome].format(passed=passed, total=total)


def repair_unsolved(region: Region) -> str:
    label = _LABELS.get(region.label, region.label)
    return f"  0x{region.offset:08X}  {label:<10}  {region.length} bayt"


def repair_output(path: Path | None) -> str:
    return f"Çıktı   : {path or 'yazılmadı'}"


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
