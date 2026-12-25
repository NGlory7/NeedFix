# NeedFix

[English](README.md)

NeedFix, içine çöp bayt karışmış bir görsel dosyasını alır, türünü tanır,
hasarın yerini bulur ve onarır. Fikir, çöp baytların hex editöründe elle silinerek
çözüldüğü bir CTF sorusundan geldi.

**Durum:** geliştirme aşamasında. NeedFix, başlığı bozuk ve içine çöp karışmış PNG, JPEG, GIF
ve BMP dosyalarını onarır. Çöp çoksa hangi silmenin doğru olduğunu sana sorar.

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
| 0.8 | JPEG'in resme bakarak onarımı |
| 0.9 | JPEG için onarım ekranı |
| 0.10 | GIF ve BMP onarımı |
| 0.11 | GIF ve BMP için onarım ekranı |
| 0.12 | Klasör onarımı, gizlenmiş veri, dosya bırakılan başlangıç sayfası |
| 0.13 | Başı kaybolmuş dosyanın eskiden ne olduğu; PNG'de kendini tekrar eden çöp |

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
Kanıt : güçlü
İmza  : 8/8, araya 3 çöp bayt girmiş
İzler : IHDR, IDAT, IEND
Önerilen ad : bozuk.png
```

Araya giren 3 çöp bayt atlanınca imza tamdır; `İzler` satırı dosyanın geri
kalanında bulunan yapıları listeler. Çıkış kodu tür tanınırsa 0, tanınmazsa 3, dosya
okunamazsa 2 olur.

Uzantı yoksa ya da başka bir türe aitse doğru uzantılı bir ad da önerilir.

Dosyanın başı tamamen gitmişse, sonu ya da iç yapısı çoğu zaman bozulmadan önce ne olduğunu yine
de söyler:

```
> needfix identify bozuk
Tür   : kesin değil; bozulmadan önce büyük olasılıkla PNG'ydi
İzler : IEND
Not   : dosyanın başı yok ya da çok bozuk, onarılamayabilir
Önerilen ad : bozuk.png
```

`repair` böyle bir dosyayı da dener, ama sonucu yalnızca açılıyorsa yazar. Arşiv, belge ve düz
metin dosyaları kendi adlarıyla söylenir. Başlığı kalmamış bir BMP ise hiç iz bırakmaz.

`needfix repair DOSYA`, bir PNG, JPEG, GIF veya BMP dosyasını onarır ve sonucu yeni bir dosyaya
yazar:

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
| AÇILIYOR | Görsel açılıyor, ama kanıtlanamayan bir şey var; örneğin bir parça atlandı. JPEG, GIF ve BMP en fazla bunu alır | 0 |
| KISMİ | Görselin yalnızca bir kısmı açılıyor ya da yerinde; çözülemeyen yerler listelenir | 1 |
| BAŞARISIZ | Görselin hiçbir kısmı açılmıyor, dosya yazılmaz | 3 |

Çoğu program, yarısı sağlam bile olsa, `KISMİ` bir PNG, GIF ya da BMP'yi açmaz. Bu yüzden NeedFix böyle
bir sonucun yanına `<ad>.preview.png` de yazar: resmin açılan bölümü, kalanı saydam. Bu yalnızca
bakmak içindir, onarılmış dosya değildir.

Bir parçanın yanındaki uzun silme, hasarlı başka bir parçanın kalıntısını da götürebilir;
örneğin cevabı taşıyan bir metni. Böyle bir durumda NeedFix yeri bildirir ve sonuca
DOĞRULANDI demez.

Görselin bitişinden sonraki veri çıktıya alınmaz, ama bilerek saklanmış olabileceği
için yeri ve boyutu bildirilir. `--report R.json` her düzenlemeyi JSON olarak yazar,
`--budget 120` 60 saniyeden uzun aramaya izin verir, `--jobs 4` işlem sayısını sınırlar.

### PNG dosyaları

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

### JPEG dosyaları

JPEG'de sağlama toplamı yoktur; bu yüzden hiçbir onarım kanıtlanamaz ve hasarlı dosya da
çoğu zaman açılır: çöpten sonra resim devam eder ama kaymış ve rengi değişmiştir. NeedFix tam
olarak bundan yararlanır. Kaydırılınca ya da rengi değiştirilince üstündeki satıra daha iyi
uyan satırları arar, o yerin çevresindeki silmeleri dener ve resmi en iyi uyanı seçer.

```
> needfix repair bozuk
Tür     : JPEG (imza 9/10, 1 bayt değişmiş veya eksik)
Silinen : 5 yerde 76 bayt (kesin 1, olası 4)
Değişen : 1 yerde 1 bayt
Sonuç   : AÇILIYOR, ama her şeyi kanıtlayan bir sağlama toplamı yok
Çıktı   : bozuk.fixed.jpg
```

`AÇILIYOR`, dosyada resmin gerektirdiği kadar blok bulunduğu anlamına gelir. Eksik ya da fazla
blok varsa dosya açılsa bile sonuç `KISMİ` olur. Süre dolduysa ya da hasarlı bir dosyada
şüpheli yer kaldıysa da sonuç `KISMİ`dir. Sağlam görünen bir dosyadan çok açık bir iz olmadan
hiçbir şey silinmez; şüpheli yerler yalnızca listelenir.

Bilinen sınırlar:

- Resim yanlışken de blok sayısı rastlantıyla tutabilir. Bu yüzden onarılan resme ve şüpheli
  diye listelenen yerlere kendin de bak.
- Onarılan resim, her çöpün çevresindeki birkaç küçük blokta özgününden farklı olabilir.
  Dosya ancak bazen bayt bayt aynı hâliyle geri gelir.
- Resmi kaydırmayan ve rengini gözle görülür biçimde değiştirmeyen çöp bulunamaz.
- İlk satırdaki, düz renkli yerlerdeki ve satır başındaki çöpler zor fark edilir.
- Kademeli (progressive) JPEG'de yalnızca başlık onarılır, resim verisine dokunulmaz ve bu
  söylenir. Onarım ekranı da bu dosyalarda yardımcı olamaz.
- Birkaç blokta bir yeniden başlatma işareti olan dosyalarda karşılaştıracak az şey olduğu için
  onarım ekranı aday bulamaz. Baytlar yine elle seçilebilir.
- Başlıktaki tablolardan birine birden çok çöp girmişse o tablo çözülemez.

### GIF ve BMP dosyaları

İkisinde de sağlama toplamı yoktur, ama JPEG'den daha çok ipucu verirler. **BMP**'de resmin
boyu kaç bayt olması gerektiğini söyler. Çöpten sonra satırlar kayar ve bunu tam olarak tek bir
satır gösterir, çünkü üstündekine uymaz. NeedFix her yer ve her uzunluk için silmenin ne
kazandıracağını hesaplar; en çok kazandıran ve toplamı fazlalığa eşit olan silmeleri seçer.
Bozuk başlıktaki sayılar birbirinden yeniden hesaplanır.

**GIF**'te pikseller eşit uzunlukta bloklar hâlinde durur ve her bloğun başında uzunluğu yazar.
Bu yüzden bir sonraki uzunluğun yeri, çöpün hangi blokta ve kaç bayt olduğunu söyler. Bloğun
içinde silmelerin çoğu imkânsız kodlara yol açar. Kalanlardan, piksel sayısı tam ve resmi en
düzgün olan seçilir. Animasyonların bütün kareleri onarılır.

İkisinde de `AÇILIYOR`, resmin boyunun tam tuttuğu anlamına gelir. Yeri bulunamayan bayt kaldıysa
ya da bir kare atılmak zorunda kaldıysa sonuç `KISMİ` olur. Zaten sağlam olan dosyalara
dokunulmaz; yalnızca sonlarındaki fazla veri çıktıya alınmaz ve bildirilir.

Bilinen sınırlar:

- Resmin bir bölümü birkaç piksel kaymışken de boy tutabilir. Bu yüzden onarılan resme kendin
  de bak.
- Çöp ile resmin birbirine benzediği yerde silme bir iki bayt kayabilir. Bu neredeyse hiç
  görünmez, ama dosya o zaman bayt bayt aynı olmaz.
- GIF'in renklerinin arasına giren çöpün yeri zor bulunur, birkaç renk yanlış kalabilir. Onarım
  ekranında yanlış bir renge tıklarsan başka renkler önerilir.
- BMP olarak kaydedilmiş çizim ve ekran görüntülerinde, düz renkli bir yere giren birkaç bayt
  çöp neredeyse hiç iz bırakmaz. Böyle çöplerin yaklaşık üçte biri bulunamaz ya da yanlış yere
  konur.
- 64 bayttan uzun çöp BMP'de ancak resimde başka çöp yoksa, GIF'te ise hiç bulunamaz.
- Sıkıştırılmış BMP'lerde, OS/2'nin 12 baytlık başlığını taşıyanlarda ve blokları farklı
  uzunlukta olan GIF'lerde yalnızca başlık onarılır ya da hiçbir şey yapılamaz.

### Klasörler ve gizlenmiş veri

`needfix repair KLASÖR`, bir klasördeki bütün resimleri onarır (içindeki klasörlere girmez):

```
> needfix repair ctf
bozuk: PNG, DOĞRULANDI -> bozuk.fixed.png
ekran.dat: BMP, AÇILIYOR -> ekran.dat.fixed.bmp; arkasında bir ZIP arşivi (yazmak için: --extra)
kedi.jpg: JPEG, sağlam
notlar.txt: resim değil

Toplam: 2 dosya onarıldı, 1 sağlam, 1 resim değil
```

Sonucun adında dosyanın bütün adı durur, böylece `a.png` ile `a.dat` karışmaz. `-o` ile sonuçlar
başka bir klasöre yazılır. Daha önce onarılmış dosyalar `--force` eklenmedikçe atlanır; okunamayan
bir dosya ötekileri durdurmaz. `--report` bütün sonuçları tek bir JSON dosyasında toplar. Bu kez
bakılan bütün resimler açılıyorsa çıkış kodu 0, biri bile açılmıyorsa 1, klasörde hiç resim yoksa
3'tür.

Bir resmin arkasına bir şey gizlenmişse NeedFix ne olduğunu söyler: arşiv, belge, başka bir
resim, düz metin ya da türü bilinmeyen veri. `--extra` eklersen onu `<ad>.extra.zip` gibi ayrı
bir dosyaya da yazar; onarım ekranı bunu kaydettikten sonra sorar. Türü bilinmeyen, 65 bayttan
kısa veri çöp sayılır.

### Onarım ekranı

`needfix ui DOSYA`, bir dosyanın onarımını tarayıcıda açar. NeedFix önce kendi başına dener (en
fazla 20 saniye, `--budget` ile değişir). Kalan her çöp için resmin bozulduğu yeri gösterir,
sonuçlarıyla birlikte birkaç aday silme sunar ve sana sorar:

- Resmin düzgün devam ettiği kareyi seç ve sil.
- Bozulma aslında başka yerde başlıyorsa resimde oraya tıkla, NeedFix orayı arar.
- Hiçbiri uymuyorsa baytları alttaki tablodan kendin seç.
- Yanlış silmeyi geri al ya da resmin yanındaki işaretinden yerine koy.

Dosya adı yazmadan `needfix ui` çalıştırırsan, dosyanı bırakabileceğin ya da seçebileceğin bir
sayfa açılır. Tarayıcı böyle bir dosyanın hangi klasörden geldiğini söylemez, bu yüzden sonuç
indirme olarak kaydedilir. Onarımdan bu sayfaya "Başka dosya" düğmesiyle dönülür.

PNG'de çok belirgin olanları NeedFix kendisi siler; son bir iki çöpü yine sağlama toplamı bulur
ve sonucu kanıtlar. Geçmeli ve renk başına 16 bitlik resimlerde aday çıkmaz, orada yalnızca elle
silinir.

JPEG'de sonucu kanıtlayan bir şey yoktur. Çöpten sonra resim devam eder, ama birkaç blok kaymış
ya da rengi değişmiştir. Tam bunun başladığı noktaya tıkla ve adayları, resmin şimdiki hâlini
gösteren ilk kareyle karşılaştır. Kaç bloğun fazla ya da eksik olduğu sayfanın üstünde yazar.
Sayı tutunca NeedFix hâlâ bozuk bir yer görüp görmediğini sorar, çünkü bunu yalnızca sen
görebilirsin.

![Ekranda bir JPEG: işaretli nokta ve resmin şimdiki hâlinin yanında adaylar](docs/images/ekran-jpeg.jpg)

GIF ve BMP'de kaç baytın fazla olduğu bellidir ve NeedFix hepsine bir yer bulur. Bu yüzden resim
bütündür, ama bir bölümü kaymış ya da renkleri yanlış olabilir. Öyle bir yer görürsen oraya
tıkla. Her aday, silmelerin başka türlü paylaştırıldığı bütün bir çözümdür. Animasyonların
kareleri tek tek gösterilir; aralarında alttaki düğmelerle gezilir.

Her iş klavyeyle de yapılabilir.

Ekran yalnızca senin bilgisayarında çalışır: hiçbir şeyi internete göndermez, dışarıdan bir
şey yüklemez ve adresindeki gizli anahtar olmadan yanıt vermez. Özgün dosya değişmez; sonuç
sen kaydedince `<ad>.fixed.png` (ya da `.jpg`, `.gif`, `.bmp`) olarak yazılır. Kapatmak için
komut penceresinde Ctrl+C'ye bas.

`needfix scan DOSYA`, bir dosyanın hangi parçalarının bozuk olduğunu ve dosyadan anlaşılıyorsa
kaç fazla bayt içerdiklerini gösterir:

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
olur.

Bilinen sınırlar:

- Adı çöple ortadan bölünen parça `tanınmayan` olarak görünür. Ondan önceki parça da
  bozuksa ikisi tek parça sayılır ve fazlalık olduğundan büyük çıkar.
- Yalnızca başlık parçasının yeri ve sağlama toplamları denetlenir, görselin kendisi
  denetlenmez. Bir `IDAT` parçası tamamen silinmiş PNG hâlâ sağlam görünür.
- JPEG'de bölümler ve blok sayısı denetlenir. Yalnızca rengi değiştiren çöp burada fark
  edilmez, ama `repair` ona da bakar.
- GIF'te piksel sayısı, BMP'de dosyanın boyu denetlenir. Üzerine yazılmış baytlar fark edilmez.

`needfix corrupt DOSYA --seed N`, sağlam bir dosyayı bilerek bozar. Görsel
uzantısı olmayan `<ad>.corrupt` dosyasını ve yapılan her değişikliği kaydeden
`.truth.json` dosyasını yazar. Aynı sayı her zaman aynı hasarı üretir; `--header`
ilk 10 bayttan 1-4 tanesini de değiştirir.

`needfix bench KLASÖR`, klasördeki her görseli bozar (4-20 baytlık 10 ekleme ve
bozuk başlık, her çöp türüyle bir kez) ve kaçının hâlâ tanındığını gösterir.

`--repair` ile onarımı ölçer. `--count` eklenen çöp sayısını, `--limit` dosya sayısını
belirler. JPEG, GIF ve BMP dosyaları görünene göre de karşılaştırılır: kaç resmin en az %95'i
doğru. `--as gif --size 420` her görseli önce en çok 420 piksellik bir GIF'e çevirir; `png` ve
`bmp` de yazılabilir.

### Ölçülen onarım başarısı

Tek bir Windows 11 bilgisayarında, `C:/Windows/SystemApps` altından rastgele seçilen
5 KB-2 MB arası 100 PNG, 2026-12-23, seed 1, bozuk başlık, 4-20 baytlık çöpler. Birebir
geri gelen dosyalar sayıldı:

| Dosya başına çöp | Rastgele bayt | Tek bayt tekrarı | Desen tekrarı | Yanlış doğrulanan |
|---|---|---|---|---|
| 1 | 100/100 | 100/100 | 100/100 | 0 |
| 2 | 100/100 | 100/100 | 100/100 | 0 |
| 3 | 17/23 | 22/23 | 21/23 | 0 |
| 4 | 6/10 | 8/10 | 7/10 | 0 |
| 6 | 4/10 | 8/10 | 7/10 | 0 |
| 10 | 2/10 | 6/10 | 5/10 | 0 |

Kendini tekrar eden çöp, baytları ne olursa olsun, sıkıştırılmış veride doğal olarak neredeyse hiç
görülmez. Bu yüzden hepsi birden silinip denenir, kararı sağlama toplamı verir. 3 çöp ve üstünün
satırları bununla, 2026-12-25'te, daha az dosyayla yeniden ölçüldü.

Her dosyaya tek işlem ve 60 saniye verildi; `repair` en fazla 8 işlem kullanır. Aramanın
ayarları aynı klasördeki dosyalarla seçildi, bu yüzden başka görsellerde daha düşük oran
beklenmelidir.

Bu görsellerin çoğu küçük simgedir. Fotoğraflarda resme bakmak daha çok şey söyler. Aynı
bilgisayarda `C:/Windows/Web` altından 8 fotoğraf en çok 420 piksellik PNG'ye çevrildi
(yaklaşık 100 KB, tek parça; `bench --as-png 420`, seed 2, dosya başına 8 işlem ve 60 sn; tekrar
eden çöplerin birden denenmesinden önce ölçüldü):

| Dosya başına çöp | Rastgele bayt | Tek bayt tekrarı | Desen tekrarı | Yanlış doğrulanan |
|---|---|---|---|---|
| 3 | 8/8 | 7/8 | 7/8 | 0 |
| 6 | 1/8 | 6/8 | 4/8 | 0 |
| 10 | 2/8 | 2/8 | 3/8 | 0 |

Onarım ekranı da aynı boyda 24 dosyayla denendi: 12 fotoğraf, ikişer rastgele hasar, dosya
başına 10 çöp. Düzgün devam eden kareyi hep seçen bir taklit kullanıcı 15 dosyayı bitirdi;
dosya başına ortalama 8 soru, soru başına yaklaşık 1 saniye bekleme. Takılanların çoğunda
iki çöpün arası 500 bayttan azdı.

JPEG dosyaları nadiren bayt bayt geri geldiği için görünene göre değerlendirilir. En az %95'i
doğru olan resimler sayıldı: aynı bilgisayar, 2026-12-24, seed 1, bozuk başlık, 4-20 baytlık
çöpler, dosya başına 8 işlem ve 60 saniye. Her resim üç çöp türüyle birer kez bozuldu:

| Dosya başına çöp | 700 piksellik 17 fotoğraf | 20-500 KB'lık 12 başka JPEG | Olağan süre |
|---|---|---|---|
| 1 | 49/51 | 33/36 | 5-7 sn |
| 3 | 43/51 | 29/36 | 8-11 sn |
| 10 | 28/51 | 13/36 | 15 sn |

Kurulu programlardan alınan 275 sağlam JPEG'in hiçbiri değişmedi. Bu bozuk dosyaların onarımı
`AÇILIYOR` ile bittiğinde resim 122 denemenin 116'sında doğruydu (dosya başına tek işlem, en
çok 100 sn). Kurallar aynı kümelerdeki resimlerle seçildi, bu yüzden başka resimlerde daha
düşük oran beklenmelidir. Çizgili ya da küçük yazılı çizimler fotoğraflardan kötü sonuç verir:
tek çöplü birkaçı onarımdan sonra daha kötü göründü.

Onarım ekranıyla daha çok dosya kurtulur. Bir taklit kullanıcı ilk bozuk görünen yeri kabaca,
en çok üç kez gösterdi ve resmi en uzağa kadar düzelten adayı seçti (`tools/try_screen.py`,
2026-12-24, seed 1, önce 20 saniye otomatik, dosya başına 5 işlem):

| Dosyalar | Dosya başına çöp | Kendi başına doğru | Ekranla doğru | Dosya başına tıklama | Tıklamadan sonra bekleme |
|---|---|---|---|---|---|
| 20-500 KB'lık 12 JPEG | 3 | 27/36 | 34/36 | 0,8 | 2 sn |
| Aynı dosyalar | 10 | 10/36 | 31/36 | 2,9 | 2 sn |
| 700 piksellik 10 fotoğraf | 10 | 16/30 | 23/30 | 3,6 | 3 sn |

Bu kullanıcı özgün resmi biliyordu. Sen bilmeyeceğin için daha düşük oran bekle. Kalan
dosyaların çoğunda aynı satıra birkaç çöp düşmüştü.

GIF ve BMP de görünene göre değerlendirilir. 34 fotoğraf en çok 420 piksellik dosyalara
çevrildi (`bench --as`, 2026-12-25, seed 1, bozuk başlık, 4-20 baytlık çöpler, dosya başına 60
saniye). Gerçek dosyalar, kurulu programlardan 3-400 KB'lık 31 farklı
GIF'tir; çoğu küçük çizim ve animasyondur.

| Dosya başına çöp | BMP'ye çevrilen fotoğraflar | GIF'e çevrilen fotoğraflar | Gerçek GIF dosyaları |
|---|---|---|---|
| 1 | 101/102 | 102/102 | 88/93 |
| 3 | 101/102 | 101/102 | 78/93 |
| 10 | 93/102 | 90/102 | 49/93 |

Bir BMP en çok 4 saniye, bir GIF çoğunlukla 1-10 saniye sürdü; ikisi de tek işlemle.
`AÇILIYOR` ile biten 243 gerçek GIF'in 214'ü doğruydu. Sağlam 369 GIF ve 234 BMP'nin hiçbiri
değişmedi; yalnızca birinin sonundaki 9 fazla bayt silindi. Kurallar aynı görsellerle seçildi,
bu yüzden başka görsellerde daha düşük oran beklenmelidir.

Onarım ekranı bunlarla da denendi. Taklit bir kullanıcı, içinde çöp olan karelere baktı, yanlış
görünen ilk yeri kabaca gösterdi (dosya başına en çok üç kez) ve o çevrede en düzgün duran çözümü
seçti (`tools/try_screen.py --type gif`, 2026-12-25, seed 1, önce 20 saniye otomatik, dosya başına
tek işlem):

| Dosyalar | Dosya başına çöp | Kendi başına doğru | Ekranla doğru | Dosya başına tıklama | Tıklamadan sonra bekleme |
|---|---|---|---|---|---|
| 5-400 KB'lık 23 gerçek GIF | 3 | 64/69 | 68/69 | 0,1 | 1 sn |
| Aynı dosyalar | 10 | 48/69 | 51/69 | 0,7 | 1 sn |
| GIF'e çevrilen 34 fotoğraf | 10 | 89/102 | 90/102 | 0,4 | 3 sn |
| BMP'ye çevrilen 34 fotoğraf | 10 | 98/102 | 101/102 | 0,1 | 2 sn |

Az çöpte, gerçek GIF'lerde yanlış kalan çoğunlukla renklerdir ve ekranda hemen düzelir. Küçük bir
dosyada çok çöp varsa ekran da pek yardımcı olamaz.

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
