# Kılavuz

[English](guide.md) · [Başa dön](../README.tr.md)

Her komutun ne yaptığı, sonuçlarının ne anlama geldiği ve nerede yetersiz kaldığı. Ne sıklıkla
başardığı [measurements.tr.md](measurements.tr.md) dosyasındadır.

- [Türü tanıma](#türü-tanıma)
- [Onarma](#onarma): [PNG](#png-dosyaları), [JPEG](#jpeg-dosyaları),
  [GIF ve BMP](#gif-ve-bmp-dosyaları), [klasörler ve gizlenmiş veri](#klasörler-ve-gizlenmiş-veri)
- [Onarım ekranı](#onarım-ekranı)
- [Hasarı görme](#hasarı-görme)
- [Dosya bozma ve ölçme](#dosya-bozma-ve-ölçme)
- [JSON raporları](#json-raporları)

## Türü tanıma

`needfix identify DOSYA`, PNG, JPEG, GIF ve BMP dosyalarını uzantıya bakmadan, başlıkları bozuk olsa
bile tanır:

```
> needfix identify bozuk
Tür   : PNG
Kanıt : güçlü
İmza  : 8/8, araya 3 çöp bayt girmiş
İzler : IHDR, IDAT, IEND
Önerilen ad : bozuk.png
```

Araya giren 3 çöp bayt atlanınca imza tamdır; `İzler` satırı dosyanın geri kalanında bulunan yapıları
listeler. Uzantı yoksa ya da başka bir türe aitse doğru uzantılı bir ad da önerilir. Çıkış kodu tür
tanınırsa 0, tanınmazsa 3, dosya okunamazsa 2 olur.

Dosyanın başı tamamen gitmişse, sonu ya da iç yapısı çoğu zaman bozulmadan önce ne olduğunu yine de
söyler:

```
> needfix identify bozuk
Tür   : kesin değil; bozulmadan önce büyük olasılıkla PNG'ydi
İzler : IEND
Not   : dosyanın başı yok ya da çok bozuk, onarılamayabilir
Önerilen ad : bozuk.png
```

`repair` böyle bir dosyayı da dener, ama sonucu yalnızca açılıyorsa yazar. Arşiv, belge ve düz metin
dosyaları kendi adlarıyla söylenir. Başlığı kalmamış bir BMP ise hiç iz bırakmaz.

Başında bütün bir görsel bulunan, tanınmayan türde bir dosya o görselle karıştırılabilir.

## Onarma

`needfix repair DOSYA`, onarılmış resmi yeni bir dosyaya yazar:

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

Çoğu program, yarısı sağlam bile olsa, `KISMİ` bir PNG, GIF ya da BMP'yi açmaz. Bu yüzden NeedFix
böyle bir sonucun yanına `<ad>.preview.png` de yazar: resmin açılan bölümü, kalanı saydam. Bu
yalnızca bakmak içindir, onarılmış dosya değildir.

Tek sorun araya giren çöp olmayabilir. Başlıktaki bir baytın, örneğin genişliğin bir baytının
**üstüne yazılmışsa** NeedFix onu dosyanın geri kalanından yeniden hesaplar, ama ancak dosyanın geri
kalanı o sayıyla çelişiyorsa. Yalnızca alışılmadık olan dosyalara dokunulmaz.

Görselin bitişinden sonraki veri çıktıya alınmaz, ama bilerek saklanmış olabileceği için yeri ve
boyutu bildirilir. 50 MB'tan büyük dosyalar ve 100 megapikselden büyük resimler reddedilir.

| Seçenek | Anlamı |
|---|---|
| `-o ÇIKTI` | sonuç için başka bir ad ya da klasör |
| `--extra` | resmin arkasına gizleneni ayrı bir dosyaya yaz |
| `--budget 120` | 60 yerine en çok 120 saniye ara |
| `--jobs 4` | 8 yerine en çok 4 işlem kullan |
| `--type png` | türü tahmin etme |
| `--report R.json` | [her düzenlemeyi JSON olarak](#json-raporları) yaz |
| `--force` | var olan dosyaların üstüne yaz |

### PNG dosyaları

Bir parçadaki en fazla iki çöp yalnızca sağlama toplamıyla bulunur. Daha fazlasında NeedFix görseli
adım adım açar: çöpten sonra satırlar karıncalanır, bu yüzden görseli sakinleştiren silmeler aranır.
Kendini tekrar eden çöp, baytları ne olursa olsun, sıkıştırılmış veride doğal olarak neredeyse hiç
görülmez; bu yüzden daha önce hepsi birden silinip denenir. Sonucu görsel verisinin kendi sağlama
toplamı kanıtlar.

Bir parçanın yanındaki uzun silme, hasarlı başka bir parçanın kalıntısını da götürebilir; örneğin
cevabı taşıyan bir metni. Böyle bir durumda NeedFix yeri bildirir ve sonuca DOĞRULANDI demez.

Bilinen sınırlar:

- Bir parçada çok sayıda çöp varsa çoğu zaman tamamı çözülemez. PNG dosyalarının çoğu bütün görseli
  tek parçada tutar.
- Birbirine birkaç yüz bayttan yakın iki çöp resme bakarak çoğu zaman bulunamaz, ekranda da.
- Geçmeli ve renk başına 16 bitlik görsellerde bir parçada ikiden çok çöp kendiliğinden çözülmez,
  ekranda elle silinebilir. 64 bayttan uzun çöpler ancak en fazla iki çöp kaldığında bulunur.
- Bir parçanın uzunluk, ad veya sağlama alanına çöp girmişse ve aynı parçada başka çöpler de varsa
  parça elle de çözülemeyebilir.

### JPEG dosyaları

JPEG'de sağlama toplamı yoktur; bu yüzden hiçbir onarım kanıtlanamaz ve hasarlı dosya da çoğu zaman
açılır: çöpten sonra resim devam eder ama kaymış ve rengi değişmiştir. NeedFix tam olarak bundan
yararlanır. Kaydırılınca ya da rengi değiştirilince üstündeki satıra daha iyi uyan satırları arar, o
yerin çevresindeki silmeleri dener ve resmi en iyi uyanı seçer.

```
> needfix repair bozuk
Tür     : JPEG (imza 9/10, 1 bayt değişmiş veya eksik)
Silinen : 5 yerde 76 bayt (kesin 1, olası 4)
Değişen : 1 yerde 1 bayt
Sonuç   : AÇILIYOR, ama her şeyi kanıtlayan bir sağlama toplamı yok
Çıktı   : bozuk.fixed.jpg
```

`AÇILIYOR`, dosyada resmin gerektirdiği kadar blok bulunduğu anlamına gelir. Eksik ya da fazla blok
varsa dosya açılsa bile sonuç `KISMİ` olur. Süre dolduysa ya da hasarlı bir dosyada şüpheli yer
kaldıysa da sonuç `KISMİ`dir. Sağlam görünen bir dosyadan çok açık bir iz olmadan hiçbir şey
silinmez; şüpheli yerler yalnızca listelenir.

Bilinen sınırlar:

- Resim yanlışken de blok sayısı rastlantıyla tutabilir. Bu yüzden onarılan resme ve şüpheli diye
  listelenen yerlere kendin de bak.
- Onarılan resim, her çöpün çevresindeki birkaç küçük blokta özgününden farklı olabilir. Dosya ancak
  bazen bayt bayt aynı hâliyle geri gelir.
- Resmi kaydırmayan ve rengini gözle görülür biçimde değiştirmeyen çöp bulunamaz.
- İlk satırdaki, düz renkli yerlerdeki ve satır başındaki çöpler zor fark edilir.
- **Başlıktaki tablolardan** birinde üstüne yazılmış bir bayt, ancak dosya standardın önerdiği tabloları
  kullanıyorsa düzeltilir. Birçok kamera ve program her resim için kendi tablosunu hesaplar ve orada ne
  yazdığını dosyadaki hiçbir şey söylemez.
- Bu tablolardan birine birden çok çöp girmişse o tablo çözülemez.
- Kademeli (progressive) JPEG'de yalnızca başlık onarılır, resim verisine dokunulmaz ve bu söylenir.
  Onarım ekranı da bu dosyalarda yardımcı olamaz.
- Birkaç blokta bir yeniden başlatma işareti olan dosyalarda karşılaştıracak az şey olduğu için onarım
  ekranı aday bulamaz. Baytlar yine elle seçilebilir.

### GIF ve BMP dosyaları

İkisinde de sağlama toplamı yoktur, ama JPEG'den daha çok ipucu verirler. **BMP**'de resmin boyu kaç
bayt olması gerektiğini söyler. Çöpten sonra satırlar kayar ve bunu tam olarak tek bir satır gösterir,
çünkü üstündekine uymaz. NeedFix her yer ve her uzunluk için silmenin ne kazandıracağını hesaplar; en
çok kazandıran ve toplamı fazlalığa eşit olan silmeleri seçer. Bozuk başlıktaki sayılar birbirinden
yeniden hesaplanır.

**GIF**'te pikseller eşit uzunlukta bloklar hâlinde durur ve her bloğun başında uzunluğu yazar. Bu
yüzden bir sonraki uzunluğun yeri, çöpün hangi blokta ve kaç bayt olduğunu söyler. Bloğun içinde
silmelerin çoğu imkânsız kodlara yol açar. Kalanlardan, piksel sayısı tam ve resmi en düzgün olan
seçilir. Animasyonların bütün kareleri onarılır.

İkisinde de `AÇILIYOR`, resmin boyunun tam tuttuğu anlamına gelir. Yeri bulunamayan bayt kaldıysa ya da
bir kare atılmak zorunda kaldıysa sonuç `KISMİ` olur. Zaten sağlam olan dosyalara dokunulmaz; yalnızca
sonlarındaki fazla veri çıktıya alınmaz ve bildirilir.

Bilinen sınırlar:

- Resmin bir bölümü birkaç piksel kaymışken de boy tutabilir. Bu yüzden onarılan resme kendin de bak.
- Çöp ile resmin birbirine benzediği yerde silme bir iki bayt kayabilir. Bu neredeyse hiç görünmez, ama
  dosya o zaman bayt bayt aynı olmaz.
- GIF'in renklerinin arasına giren çöpün yeri zor bulunur, birkaç renk yanlış kalabilir. Onarım
  ekranında yanlış bir renge tıklarsan başka renkler önerilir.
- BMP olarak kaydedilmiş çizim ve ekran görüntülerinde, düz renkli bir yere giren birkaç bayt çöp
  neredeyse hiç iz bırakmaz. Böyle çöplerin yaklaşık üçte biri bulunamaz ya da yanlış yere konur.
- 64 bayttan uzun çöp BMP'de ancak resimde başka çöp yoksa, GIF'te ise hiç bulunamaz.
- Sıkıştırılmış BMP'lerde, OS/2'nin 12 baytlık başlığını taşıyanlarda ve blokları farklı uzunlukta olan
  GIF'lerde yalnızca başlık onarılır ya da hiçbir şey yapılamaz.
- GIF başlığındaki bazı sayılar üstlerine yazılmışsa bilinemez; örneğin büyük bir ekrandaki küçük bir
  resmin yeri.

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

Sonucun adında dosyanın bütün adı durur, böylece `a.png` ile `a.dat` karışmaz. `-o` ile sonuçlar başka
bir klasöre yazılır. Daha önce onarılmış dosyalar `--force` eklenmedikçe atlanır; okunamayan bir dosya
ötekileri durdurmaz. `--report` bütün sonuçları tek bir JSON dosyasında toplar. Bu kez bakılan bütün
resimler açılıyorsa çıkış kodu 0, biri bile açılmıyorsa 1, klasörde hiç resim yoksa 3'tür.

Bir resmin arkasına bir şey gizlenmişse NeedFix ne olduğunu söyler: arşiv, belge, başka bir resim, düz
metin ya da türü bilinmeyen veri. `--extra` eklersen onu `<ad>.extra.zip` gibi ayrı bir dosyaya da
yazar; onarım ekranı bunu kaydettikten sonra sorar. Türü bilinmeyen, 65 bayttan kısa veri çöp sayılır.

## Onarım ekranı

`needfix ui DOSYA`, bir dosyanın onarımını tarayıcıda açar. NeedFix önce kendi başına dener (en fazla 20
saniye, `--budget` ile değişir). Kalan her çöp için resmin bozulduğu yeri gösterir, sonuçlarıyla birlikte
birkaç aday silme sunar ve sana sorar:

- Resmin düzgün devam ettiği kareyi seç ve sil.
- Bozulma aslında başka yerde başlıyorsa resimde oraya tıkla, NeedFix orayı arar.
- Hiçbiri uymuyorsa baytları alttaki tablodan kendin seç.
- Yanlış silmeyi geri al ya da resmin yanındaki işaretinden yerine koy.

Dosya adı yazmadan `needfix ui` çalıştırırsan, dosyanı bırakabileceğin ya da seçebileceğin bir sayfa
açılır. Tarayıcı böyle bir dosyanın hangi klasörden geldiğini söylemez, bu yüzden sonuç indirme olarak
kaydedilir. Onarımdan bu sayfaya "Başka dosya" düğmesiyle dönülür.

**PNG**'de çok belirgin olanları NeedFix kendisi siler; son bir iki çöpü yine sağlama toplamı bulur ve
sonucu kanıtlar. Geçmeli ve renk başına 16 bitlik resimlerde aday çıkmaz, orada yalnızca elle silinir.

**JPEG**'de sonucu kanıtlayan bir şey yoktur. Çöpten sonra resim devam eder, ama birkaç blok kaymış ya da
rengi değişmiştir. Tam bunun başladığı noktaya tıkla ve adayları, resmin şimdiki hâlini gösteren ilk
kareyle karşılaştır. Kaç bloğun fazla ya da eksik olduğu sayfanın üstünde yazar. Sayı tutunca NeedFix hâlâ
bozuk bir yer görüp görmediğini sorar, çünkü bunu yalnızca sen görebilirsin.

![Ekranda bir JPEG: işaretli nokta ve resmin şimdiki hâlinin yanında adaylar](images/ekran-jpeg.jpg)

**GIF ve BMP**'de kaç baytın fazla olduğu bellidir ve NeedFix hepsine bir yer bulur. Bu yüzden resim
bütündür, ama bir bölümü kaymış ya da renkleri yanlış olabilir. Öyle bir yer görürsen oraya tıkla. Her
aday, silmelerin başka türlü paylaştırıldığı bütün bir çözümdür. Animasyonların kareleri tek tek
gösterilir; aralarında alttaki düğmelerle gezilir.

Her iş klavyeyle de yapılabilir.

Ekran yalnızca senin bilgisayarında çalışır. Hiçbir şeyi internete göndermez, dışarıdan bir şey yüklemez.
Adresinde gizli bir anahtar vardır: bilgisayarındaki başka programlar anahtar olmadan yalnızca boş bir
sayfa görür, dosyayla ilgili hiçbir şey alamaz. Özgün dosya değişmez; sonuç sen kaydedince
`<ad>.fixed.png` (ya da `.jpg`, `.gif`, `.bmp`) olarak yazılır. Kapatmak için komut penceresinde Ctrl+C'ye
bas.

## Hasarı görme

`needfix scan DOSYA`, bir dosyanın hangi parçalarının bozuk olduğunu ve dosyadan anlaşılıyorsa kaç fazla
bayt içerdiklerini gösterir:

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

Bozuk parçalardaki tekrar eden baytlar ipucu olarak listelenir, kanıt sayılmaz. `--report R.json` sonucu
JSON olarak da yazar, `--type png` tür tanımayı atlar. Çıkış kodu her şey sağlamsa 0, bozuksa veya
denetlenemiyorsa 1, tür tanınmazsa 3 olur.

Bilinen sınırlar:

- Adı çöple ortadan bölünen parça `tanınmayan` olarak görünür. Ondan önceki parça da bozuksa ikisi tek
  parça sayılır ve fazlalık olduğundan büyük çıkar.
- Yalnızca başlık parçasının yeri ve sağlama toplamları denetlenir, görselin kendisi denetlenmez. Bir
  `IDAT` parçası tamamen silinmiş PNG hâlâ sağlam görünür.
- JPEG'de bölümler ve blok sayısı denetlenir. Yalnızca rengi değiştiren çöp burada fark edilmez, ama
  `repair` ona da bakar.
- GIF'te piksel sayısı, BMP'de dosyanın boyu denetlenir. Üzerine yazılmış baytlar fark edilmez.

## Dosya bozma ve ölçme

`needfix corrupt DOSYA --seed N`, sağlam bir dosyayı bilerek bozar. Görsel uzantısı olmayan `<ad>.corrupt`
dosyasını ve yapılan her değişikliği kaydeden `.truth.json` dosyasını yazar. Aynı sayı her zaman aynı
hasarı üretir; `--header` ilk 10 bayttan 1-4 tanesini de değiştirir.

`needfix bench KLASÖR`, klasördeki her görseli bozar (4-20 baytlık 10 ekleme ve bozuk başlık, her çöp
türüyle bir kez) ve kaçının hâlâ tanındığını gösterir.

`--repair` ile onarımı ölçer. `--count` eklenen çöp sayısını, `--limit` dosya sayısını belirler. JPEG, GIF ve
BMP dosyaları görünene göre de karşılaştırılır: kaç resmin en az %95'i doğru. `--as gif --size 420` her
görseli önce en çok 420 piksellik bir GIF'e çevirir; `png` ve `bmp` de yazılabilir.

## JSON raporları

`--report R.json`, komutun bulduklarını yazar. Her raporda bir `version` vardır, şu an 1. NeedFix'in aynı ana
sürümü içinde alan eklenebilir, ama hiçbirinin adı değişmez, hiçbiri kalkmaz ya da başka bir anlam almaz.
Bütün yerler **bozuk** dosyanın başından sayılır; `data` ve `unit` hex olarak yazılır.

**`repair`**

| Alan | Anlamı |
|---|---|
| `type` | `png`, `jpeg`, `gif`, `bmp`; dosya hiçbiri değilse `null`. O zaman yalnızca `version` ve `type` bulunur |
| `outcome` | `verified` (DOĞRULANDI), `opens` (AÇILIYOR), `partial` (KISMİ) ya da `failed` (BAŞARISIZ) |
| `checks_passed`, `checks_total` | Kaç sağlama toplamı tutuyor ve kaç tane var |
| `in_time` | Arama süresi dolduğu için bittiyse `false` |
| `checked` | NeedFix her parçanın içine bakamadıysa `false`; örneğin kademeli JPEG'de |
| `output`, `preview` | Yazılan dosyalar ya da `null` |
| `edits` | Her değişiklik: `kind` (`delete`, `insert` ya da `replace`), `offset`, `length`, `data` (yeni baytlar), `reason`, `evidence` (`certain` ya da `probable`), `state` |
| `unsolved` | Hâlâ bozuk olan yerler: `label`, `offset`, `length` |
| `extra` | Resmin arkasına gizlenen: `offset`, `length`, `type`, `output`; yoksa `null` |

Klasör onarımında rapor, her dosya için bir öğe içeren bir listedir. Bu öğelerde ayrıca `file`, `problem`
(dosyanın neden okunamadığı ya da `null`) ve `done` (daha önce onarıldığı için atlandıysa `true`) bulunur.

**`scan`**

| Alan | Anlamı |
|---|---|
| `type` | Yukarıdaki gibi |
| `signature` | Beklenen (`expected`) ve tutan (`matched`) bayt sayısı, araya giren (`inserted`) ve değişen (`changed`) baytlar |
| `complete` | Biçimin gerektirdiği her parça var mı |
| `checked` | NeedFix her parçanın içine bakabildi mi |
| `regions` | Dosyanın her parçası: `label`, `offset`, `length`, `healthy`, `surplus` (fazla bayt, bilinmiyorsa `null`) |
| `hints` | Bozuk parçalarda kendini tekrar eden baytlar: `offset`, `length`, `unit` |

**`corrupt`** kullanılan sayıyı (`seed`), özgün dosyanın adını (`source`), bütün eklemeleri (`insertions`: bozuk
dosyadaki `offset`, `length`, `style`) ve başlıktaki değişiklikleri (`header_changes`: `offset`, `original`)
yazar.
