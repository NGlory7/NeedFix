# NeedFix

[English](README.md)

NeedFix, içine çöp bayt karışmış bir görsel dosyasını alır, türünü tanır ve
hasarın yerini bulur. Fikir, çöp baytların hex editöründe elle silinerek
çözüldüğü bir CTF sorusundan geldi.

**Durum:** geliştirme aşamasında. NeedFix henüz onarım yapmıyor.

## İlkeler

- Hiçbir bayt, değerine bakılarak çöp sayılmaz. Bir yer ancak silindiğinde
  dosyanın yapısı düzeliyorsa çöptür.
- Girdi dosyası hiçbir zaman değiştirilmez.
- Kanıtlanamayan sonuca "doğrulandı" denmez.

## Yol haritası

| Sürüm | İçerik |
|---|---|
| 0.1 | Proje iskeleti |
| 0.2 | `identify`: bozuk dosyanın türünü tanıma |
| 0.3 | `corrupt`, `bench`: tekrar üretilebilir hasar ve ölçüm |
| 0.4 | `scan`: PNG'deki hasarın haritası |
| 0.5 | PNG onarımı |
| 0.6 | JPEG onarımı |
| 0.7 | GIF ve BMP onarımı |
| 0.8 | Belirsiz yerler için onarım ekranı |

## Kurulum

Python 3.12 veya üstü gerekir.

```
pip install git+https://github.com/NGlory7/NeedFix
```

## Geliştirme

```
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
```

Tasarım ve planlar [docs/superpowers](docs/superpowers) klasöründedir.

## Lisans

[MIT](LICENSE)
