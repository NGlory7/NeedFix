# NeedFix

[English](README.md)

NeedFix, başlığı bozulmuş ve içine çöp bayt karışmış PNG, JPEG, GIF ve BMP dosyalarını onarır. Dosyanın
türünü tanır, çöpü bulup siler ve resmi geri getirir. Çöp çoksa resmi gösterip sana sorar.

Fikir, çöp baytların hex editöründe elle silinerek çözüldüğü bir CTF sorusundan geldi.

![Onarım ekranı: solda çoğu açılmış resim, sağda aday silmeler, altta baytlar](docs/images/ekran.jpg)

- Hiçbir bayt, değerine bakılarak çöp sayılmaz. Bir yer ancak silindiğinde dosyanın yapısı ya da resim
  düzeliyorsa çöptür.
- Girdi dosyası hiçbir zaman değiştirilmez.
- Kanıtlanamayan sonuca "doğrulandı" denmez.

## Kurulum

Python 3.12 veya üstü gerekir. Windows'ta:

```
py -m pip install "needfix[ui] @ https://github.com/NGlory7/NeedFix/archive/refs/heads/main.zip"
```

Linux ve macOS'te `py` yerine `python3` yaz. Sistem kurmayı reddederse bir sanal ortam (venv) kullan. Onarım
ekranını kullanmayacaksan `needfix[ui]` yerine `needfix` yaz, o zaman Flask kurulmaz.

Kurulumdan sonra terminal `needfix` komutunu bulamazsa yerine `py -m needfix` yaz, örneğin
`py -m needfix repair bozuk`.

## Bir dosyayı onar

```
> needfix repair bozuk
Tür     : PNG (imza 5/8, 3 bayt değişmiş veya eksik)
Silinen : 2 yerde 22 bayt (kesin 2)
Değişen : 3 yerde 3 bayt
Sonuç   : DOĞRULANDI, 4/4 sağlama toplamı tutuyor
Çıktı   : bozuk.fixed.png
```

Dosyanın uzantısı olması gerekmez. Burada 2 yerden 22 bayt silinmiş, başlığın 3 baytı düzeltilmiş ve 4
sağlama toplamının hepsi sonucu kanıtlamış. Sonuç bunlardan biri olur:

| Sonuç | Anlamı |
|---|---|
| DOĞRULANDI | Bütün sağlama toplamları tutuyor ve görsel açılıyor |
| AÇILIYOR | Görsel açılıyor, ama doğru olduğunu kanıtlayan bir şey yok. JPEG, GIF ve BMP en fazla bunu alır, bu yüzden resme kendin de bak |
| KISMİ | Görselin yalnızca bir bölümü kurtuldu. Kalan yerler listelenir, kurtulan bölümü `<ad>.preview.png` gösterir |
| BAŞARISIZ | Görselin hiçbir kısmı açılmıyor, dosya yazılmaz |

## Kendin seç

```
> needfix ui bozuk
```

Onarımı tarayıcıda açar. Resmin bozulduğu yeri gösterir ve birkaç silmeyi sonuçlarıyla birlikte önerir:
resmin düzgün devam ettiği kareyi seçersin. Başka bir yeri gösterebilir, baytları elle seçebilir, her şeyi
geri alabilirsin. Dosya adı yazmazsan dosyanı sayfaya bırakabilirsin. Ekran yalnızca senin bilgisayarında
çalışır, internete hiçbir şey göndermez.

## Bütün komutlar

| Komut | Ne yapar |
|---|---|
| `needfix identify DOSYA` | Dosyanın ne olduğunu ya da bozulmadan önce ne olduğunu ve doğru uzantılı adını söyler |
| `needfix scan DOSYA` | Bozuk parçaları ve kaç fazla bayt içerdiklerini listeler |
| `needfix repair DOSYA` | Bir dosyayı onarır. `--extra` resmin arkasına gizleneni de kaydeder |
| `needfix repair KLASÖR` | Bir klasördeki bütün resimleri onarır |
| `needfix ui [DOSYA]` | Onarım ekranını açar |
| `needfix corrupt DOSYA --seed N` | Bunları denemek için sağlam bir dosyayı bilerek bozar |
| `needfix bench KLASÖR` | Türün, `--repair` ile de onarımın ne sıklıkla başarıldığını ölçer |

Bütün seçenekler, çıkış kodları ve JSON raporları [kılavuzda](docs/guide.tr.md) anlatılır. Bunlar 1.0
sürümünden sonra ancak yeni bir ana sürümle değişir.

## Ne sıklıkla başarıyor

Sağlam görsellerin başlığı bozuldu, rastgele yerlerine 4-20 baytlık çöpler eklendi ve dosyalar hiç yardım
almadan onarıldı. PNG birebir geri geldiyse, ötekiler resmin en az %95'i doğruysa sayıldı:

| Tür | 1 çöp | 3 çöp | 10 çöp |
|---|---|---|---|
| PNG | 300/300 | 279/300 (%93) | 50/90 (%56) |
| JPEG | 79/87 (%91) | 65/87 (%75) | 22/87 (%25) |
| GIF | 90/90 | 86/90 (%96) | 63/90 (%70) |
| BMP | 88/90 (%98) | 88/90 (%98) | 76/90 (%84) |

Bunlar, NeedFix yazılırken hiç kullanılmamış görsellerin sonuçlarıdır. GIF ve BMP dosyaları JPEG ve
PNG'lerden çevrildi. Doğru olmayan hiçbir sonuca DOĞRULANDI denmedi.

- 10 çöplü PNG'de çöpün ne olduğu önemlidir: rastgele baytlarda 30 dosyanın yalnızca 3'ü, kendini tekrar eden
  çöpte 60 dosyanın 47'si geri geldi.
- Onarım ekranı en çok, çok çöplü JPEG'lerde işe yarar: 12 başka dosyayla yapılan 10 çöplü 36 denemede 5
  yerine 29 doğru sonuç çıktı. Orada seçimi doğru resmi bilen bir program yaptı, bu yüzden daha azını bekle.

Bütün ölçümler [measurements.tr.md](docs/measurements.tr.md) dosyasında.

## Sınırları

- Küçük bir dosyada çok çöp varsa ikisi çoğu zaman birbirinden ayırt edilemeyecek kadar yakındır, ekranda
  da. Fotoğraflar, çizim ve simgelerden daha iyi sonuç verir.
- **Kademeli** (progressive) JPEG'in ve sıkıştırılmış BMP'nin resmi onarılmaz, yalnızca başlığı onarılır.
- Başlıktaki bir baytın üstüne yazılmışsa NeedFix onu dosyanın geri kalanından hesaplar. Birçok JPEG'in
  yalnızca kendi resmi için taşıdığı tablolarda bu mümkün değildir.
- Doğrulanmamış bir sonuç birkaç piksel kaymış ya da birkaç rengi yanlış olabilir.

Her türün ayrıntıları [kılavuzda](docs/guide.tr.md).

## Geliştirme

```
pip install -e ".[dev,ui]"
ruff check . && ruff format --check . && mypy && pytest
```

Hangi sürümde neyin değiştiği [CHANGELOG.md](CHANGELOG.md) dosyasında, tasarım ve planlar
[docs/superpowers](docs/superpowers) klasöründedir.

## Lisans

[MIT](LICENSE)
