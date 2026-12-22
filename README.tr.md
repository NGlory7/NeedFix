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

## Kullanım

`needfix identify DOSYA`, PNG, JPEG, GIF ve BMP dosyalarını uzantıya bakmadan,
başlıkları bozuk olsa bile tanır:

```
> needfix identify bozuk
Tür   : PNG
İmza  : 8/8, araya 3 çöp bayt girmiş
İzler : IHDR, IDAT, IEND
```

Araya giren 3 çöp bayt atlanınca imza tamdır; son satır dosyanın geri kalanında
bulunan yapıları listeler. Çıkış kodu tür tanınırsa 0, tanınmazsa 3, dosya
okunamazsa 2 olur.

`needfix scan DOSYA`, bir PNG dosyasında hangi parçaların bozuk olduğunu ve
dosyadan anlaşılıyorsa kaç fazla bayt içerdiklerini gösterir:

```
> needfix scan bozuk
Tür      : PNG (imza 7/8, 1 bayt değişmiş veya eksik)
Parçalar : 1/3 sağlam

  0x00000000  imza        bozuk, fazlalık bilinmiyor
  0x00000008  IHDR        bozuk, fazlalık bilinmiyor
  0x00000021  IDAT #1     bozuk, 74 fazla bayt

Önce bakılacak yerler (kanıt değil, ipucu):
  0x00006B83  17 bayt, 9B tekrarı
```

Bozuk parçalardaki tekrar eden baytlar ipucu olarak listelenir, kanıt sayılmaz.
`--report R.json` sonucu JSON olarak da yazar, `--type png` tür tanımayı atlar.
Çıkış kodu her şey sağlamsa 0, bozuksa veya denetlenemiyorsa 1, tür tanınmazsa 3
olur. JPEG, GIF ve BMP tanınır, ama yapıları henüz denetlenmez.

Bilinen sınır: Çöp bir parçanın adını ortadan bölerse o parça bir öncekinin
devamı sayılır ve bildirilen fazlalık olduğundan büyük çıkar.

`needfix corrupt DOSYA --seed N`, sağlam bir dosyayı bilerek bozar. Görsel
uzantısı olmayan `<ad>.corrupt` dosyasını ve yapılan her değişikliği kaydeden
`.truth.json` dosyasını yazar. Aynı sayı her zaman aynı hasarı üretir; `--header`
ilk 10 bayttan 1-4 tanesini de değiştirir.

`needfix bench KLASÖR`, klasördeki her görseli bozar (4-20 baytlık 10 ekleme ve
bozuk başlık, her çöp türüyle bir kez) ve kaçının hâlâ tanındığını gösterir.

### Ölçülen tanıma başarısı

Tek bir Windows 11 bilgisayarında, `C:/Windows/SystemApps` altındaki 5 KB-2 MB
arası görseller, 2026-12-22, seed 1:

| Tür | Dosya | Rastgele bayt | Tek bayt tekrarı | Desen tekrarı |
|---|---|---|---|---|
| PNG | 493 | 493/493 | 493/493 | 493/493 |
| JPEG | 20 | 20/20 | 20/20 | 20/20 |
| GIF | 8 | 8/8 | 8/8 | 7/8 |
| BMP | 1 | 1/1 | 1/1 | 1/1 |

Bu, onarımı değil tür tanımayı ölçer ve görseller tek kaynaktan gelir. Başında
bütün bir PNG bulunan simge veya arşiv dosyası PNG olarak bildirilir.

## Geliştirme

```
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
```

Tasarım ve planlar [docs/superpowers](docs/superpowers) klasöründedir.

## Lisans

[MIT](LICENSE)
