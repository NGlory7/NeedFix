"""Every text shown to the user, in Turkish."""

from pathlib import Path

from needfix.identify import Identification, SignatureMatch

DESCRIPTION = "Bozuk görsel dosyalarının türünü tanır ve hasarın yerini bulur."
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

NEGATIVE_COUNT = "Çöp sayısı negatif olamaz."
BAD_LENGTH_RANGE = "Çöp uzunluğu en az 1 olmalı ve en az değeri en fazla değerini aşmamalı."
NO_JUNK_STYLE = "En az bir çöp türü seçilmeli."
TOO_MANY_INSERTIONS = "Dosya bu kadar çok çöp eklemek için çok küçük."


def error(problem: Exception) -> str:
    return f"Hata: {problem}"


def _reason(error: OSError) -> str:
    return error.strerror or type(error).__name__


def not_found(path: Path) -> str:
    return f"Dosya bulunamadı: {path}"


def is_a_folder(path: Path) -> str:
    return f"Bu bir klasör, dosya değil: {path}"


def is_empty(path: Path) -> str:
    return f"Dosya boş: {path}"


def too_large(path: Path, max_bytes: int) -> str:
    return f"Dosya {max_bytes / 1024 / 1024:g} MB sınırını aşıyor: {path}"


def cannot_read(path: Path, error: OSError) -> str:
    return f"Dosya okunamadı: {path} ({_reason(error)})"


def cannot_write(path: Path, error: OSError) -> str:
    return f"Dosya yazılamadı: {path} ({_reason(error)})"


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
