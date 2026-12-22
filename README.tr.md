# NeedFix

[English](README.md)

NeedFix, içine çöp bayt karışmış bir görsel dosyasını alır, türünü tanır,
hasarın yerini bulur ve onarır. Fikir, çöp baytların hex editöründe elle silinerek
çözüldüğü bir CTF sorusundan geldi.

**Durum:** geliştirme aşamasında. NeedFix, başlığı bozuk ve içine çöp karışmış PNG
dosyalarını onarır. Az çöpü kendi başına bulur, çok çöpte hangi silmenin doğru olduğunu
sana sorar.

![Onarım ekranı: solda yarısı açılmış resim, sağda aday silmeler, altta baytlar](docs/images/ekran.jpg)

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
| 0.5 | `repair`: az çöplü PNG'nin sağlama toplamlarıyla kanıtlanan onarımı |
| 0.6 | Çok çöplü PNG'nin resme bakarak onarımı |
| 0.7 | `ui`: belirsiz yerleri soran onarım ekranı; daha hızlı arama |
| 0.8 | JPEG onarımı |
| 0.9 | GIF ve BMP onarımı |

## Kurulum

Python 3.12 veya üstü gerekir.

```
pip install "needfix[ui] @ git+https://github.com/NGlory7/NeedFix"
```

Onarım ekranını kullanmayacaksan `needfix[ui]` yerine `needfix` yaz, o zaman Flask kurulmaz.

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

`needfix repair DOSYA`, bir PNG dosyasını onarır ve sonucu yeni bir dosyaya yazar:

```
> needfix repair bozuk
Tür     : PNG (imza 5/8, 3 bayt değişmiş veya eksik)
Silinen : 2 yerde 22 bayt (kesin 2)
Değişen : 3 yerde 3 bayt
Sonuç   : DOĞRULANDI, 4/4 sağlama toplamı tutuyor
Çıktı   : bozuk.fixed.png
```

| Sonuç | Anlamı | Çıkış kodu |
|---|---|---|
| DOĞRULANDI | Bütün sağlama toplamları tutuyor ve görsel açılıyor | 0 |
| AÇILIYOR | Görsel açılıyor, ama kanıtlanamayan bir şey var; örneğin bir parça atlandı | 0 |
| KISMİ | Görselin yalnızca bir kısmı açılıyor, çözülemeyen yerler listelenir | 1 |
| BAŞARISIZ | Görselin hiçbir kısmı açılmıyor, dosya yazılmaz | 3 |

Bir parçanın yanındaki uzun silme, hasarlı başka bir parçanın kalıntısını da götürebilir;
örneğin cevabı taşıyan bir metni. Böyle bir durumda NeedFix yeri bildirir ve sonuca
DOĞRULANDI demez.

Görselin bitişinden sonraki veri çıktıya alınmaz, ama bilerek saklanmış olabileceği
için yeri ve boyutu bildirilir. `--report R.json` her düzenlemeyi JSON olarak yazar,
`--budget 120` 60 saniyeden uzun aramaya izin verir, `--jobs 4` işlem sayısını sınırlar.

Bir parçadaki en fazla iki çöp yalnızca sağlama toplamıyla bulunur. Daha fazlasında
NeedFix görseli adım adım açar: çöpten sonra satırlar karıncalanır, bu yüzden görseli
sakinleştiren silmeler aranır. Sonucu görsel verisinin kendi sağlama toplamı kanıtlar.

Bilinen sınırlar:

- Bir parçada çok sayıda çöp varsa çoğu zaman tamamı çözülemez, aşağıdaki ölçüme bak. PNG
  dosyalarının çoğu bütün görseli tek parçada tutar.
- Birbirine birkaç yüz bayttan yakın iki çöp resme bakarak çoğu zaman bulunamaz, ekranda da.
- Geçmeli ve renk başına 16 bitlik görsellerde bir parçada ikiden çok çöp kendiliğinden
  çözülmez, ekranda elle silinebilir. 64 bayttan uzun çöpler ancak en fazla iki çöp
  kaldığında bulunur.
- Bir parçanın uzunluk, ad veya sağlama alanına çöp girmişse ve aynı parçada başka çöpler de
  varsa parça elle de çözülemeyebilir.

### Onarım ekranı

`needfix ui DOSYA`, onarımı tarayıcıda açar. NeedFix önce kendi başına dener (en fazla
20 saniye, `--budget` ile değişir). Kalan her çöp için resmin bozulduğu satırı gösterir,
sonuçlarıyla birlikte birkaç aday silme sunar ve sana sorar:

- Resmin düzgün devam ettiği kareyi seç ve sil. Çok belirgin olanları NeedFix kendisi siler.
- Bozulma aslında başka bir satırda başlıyorsa resimde o satıra tıkla, NeedFix orayı arar.
- Hiçbiri uymuyorsa baytları alttaki tablodan kendin seç.
- Yanlış silmeyi geri al ya da resmin yanındaki işaretinden yerine koy.

Son bir iki çöpü yine sağlama toplamı bulur ve sonucu kanıtlar. Geçmeli ve renk başına 16
bitlik resimlerde aday çıkmaz, orada yalnızca elle silinir. Her iş klavyeyle de yapılabilir.

Ekran yalnızca senin bilgisayarında çalışır: hiçbir şeyi internete göndermez, dışarıdan bir
şey yüklemez ve adresindeki gizli anahtar olmadan yanıt vermez. Özgün dosya değişmez; sonuç
sen kaydedince `<ad>.fixed.png` olarak yazılır. Kapatmak için komut penceresinde Ctrl+C'ye bas.

`needfix scan DOSYA`, bir PNG dosyasında hangi parçaların bozuk olduğunu ve
dosyadan anlaşılıyorsa kaç fazla bayt içerdiklerini gösterir:

```
> needfix scan bozuk
Tür      : PNG (imza 7/8, 1 bayt değişmiş veya eksik)
Parçalar : 1/3 sağlam

  0x00000000  imza        bozuk, fazlalık bilinmiyor
  0x00000008  IHDR        bozuk, baytlar değişmiş
  0x00000021  IDAT #1     bozuk, 74 fazla bayt

Önce bakılacak yerler (kanıt değil, ipucu):
  0x00006B83  17 bayt, 9B tekrarı
```

Bozuk parçalardaki tekrar eden baytlar ipucu olarak listelenir, kanıt sayılmaz.
`--report R.json` sonucu JSON olarak da yazar, `--type png` tür tanımayı atlar.
Çıkış kodu her şey sağlamsa 0, bozuksa veya denetlenemiyorsa 1, tür tanınmazsa 3
olur. JPEG, GIF ve BMP tanınır, ama yapıları henüz denetlenmez.

Bilinen sınırlar:

- Adı çöple ortadan bölünen parça `tanınmayan` olarak görünür. Ondan önceki parça da
  bozuksa ikisi tek parça sayılır ve fazlalık olduğundan büyük çıkar.
- Yalnızca başlık parçasının yeri ve sağlama toplamları denetlenir, görselin kendisi
  denetlenmez. Bir `IDAT` parçası tamamen silinmiş PNG hâlâ sağlam görünür.

`needfix corrupt DOSYA --seed N`, sağlam bir dosyayı bilerek bozar. Görsel
uzantısı olmayan `<ad>.corrupt` dosyasını ve yapılan her değişikliği kaydeden
`.truth.json` dosyasını yazar. Aynı sayı her zaman aynı hasarı üretir; `--header`
ilk 10 bayttan 1-4 tanesini de değiştirir.

`needfix bench KLASÖR`, klasördeki her görseli bozar (4-20 baytlık 10 ekleme ve
bozuk başlık, her çöp türüyle bir kez) ve kaçının hâlâ tanındığını gösterir.

`--repair` ile onarımı ölçer. `--count` eklenen çöp sayısını, `--limit` dosya sayısını
belirler.

### Ölçülen onarım başarısı

Tek bir Windows 11 bilgisayarında, `C:/Windows/SystemApps` altından rastgele seçilen
5 KB-2 MB arası 100 PNG, 2026-12-23, seed 1, bozuk başlık, 4-20 baytlık çöpler. Birebir
geri gelen dosyalar sayıldı:

| Dosya başına çöp | Rastgele bayt | Tek bayt tekrarı | Desen tekrarı | Yanlış doğrulanan |
|---|---|---|---|---|
| 1 | 100/100 | 100/100 | 100/100 | 0 |
| 2 | 100/100 | 100/100 | 100/100 | 0 |
| 3 | 18/25 | 14/25 | 16/25 | 0 |
| 4 | 4/10 | 7/10 | 4/10 | 0 |
| 6 | 3/10 | 3/10 | 1/10 | 0 |
| 10 | 1/10 | 1/10 | 1/10 | 0 |

Her dosyaya tek işlem ve 60 saniye verildi; `repair` en fazla 8 işlem kullanır. Aramanın
ayarları aynı klasördeki dosyalarla seçildi, bu yüzden başka görsellerde daha düşük oran
beklenmelidir.

Bu görsellerin çoğu küçük simgedir. Fotoğraflarda resme bakmak daha çok şey söyler. Aynı
bilgisayarda `C:/Windows/Web` altından 8 fotoğraf en çok 420 piksellik PNG'ye çevrildi
(yaklaşık 100 KB, tek parça; `bench --as-png 420`, seed 2, dosya başına 8 işlem ve 60 sn):

| Dosya başına çöp | Rastgele bayt | Tek bayt tekrarı | Desen tekrarı | Yanlış doğrulanan |
|---|---|---|---|---|
| 3 | 8/8 | 7/8 | 7/8 | 0 |
| 6 | 1/8 | 6/8 | 4/8 | 0 |
| 10 | 2/8 | 2/8 | 3/8 | 0 |

Onarım ekranı da aynı boyda 24 dosyayla denendi: 12 fotoğraf, ikişer rastgele hasar, dosya
başına 10 çöp. Düzgün devam eden kareyi hep seçen bir taklit kullanıcı 15 dosyayı bitirdi;
dosya başına ortalama 8 soru, soru başına yaklaşık 1 saniye bekleme. Takılanların çoğunda
iki çöpün arası 500 bayttan azdı.

### Ölçülen tanıma başarısı

Tek bir Windows 11 bilgisayarında, `C:/Windows/SystemApps` altındaki 5 KB-2 MB
arası görseller, 2026-12-22, seed 1:

| Tür | Dosya | Rastgele bayt | Tek bayt tekrarı | Desen tekrarı |
|---|---|---|---|---|
| PNG | 493 | 493/493 | 493/493 | 493/493 |
| JPEG | 20 | 20/20 | 20/20 | 20/20 |
| GIF | 8 | 8/8 | 8/8 | 8/8 |
| BMP | 1 | 1/1 | 1/1 | 1/1 |

Bu, onarımı değil tür tanımayı ölçer ve görseller tek kaynaktan gelir. ZIP, PDF,
MP3, simge ve benzeri dosyalar içlerindeki görselle karıştırılmaz, ama başında bütün
bir görsel bulunan, tanınmayan türde bir dosya karıştırılabilir.

## Geliştirme

```
pip install -e ".[dev,ui]"
ruff check . && ruff format --check . && mypy && pytest
```

Tasarım ve planlar [docs/superpowers](docs/superpowers) klasöründedir.

## Lisans

[MIT](LICENSE)
