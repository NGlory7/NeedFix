"""Every text shown to the user, in Turkish."""

from pathlib import Path

DESCRIPTION = "Bozuk görsel dosyalarının türünü tanır ve hasarın yerini bulur."
COMMAND_HELP = "çalıştırılacak komut"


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
