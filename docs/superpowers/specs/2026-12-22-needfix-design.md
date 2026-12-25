# NeedFix: Tasarım Belgesi

- **Tarih:** 2026-12-22
- **Durum:** Onaylandı (2026-12-22), bütün fazları v1.0.0 ile tamamlandı (2026-12-26)
- **Kapsam:** v1.0

## 1. Amaç

NeedFix, içine çöp bayt karışmış ve başlığı bozulmuş bir görsel dosyasını alır, türünü tanır, çöpü ayıklar ve çalışan dosyayı geri verir.

Fikir bir CTF sorusundan geldi: uzantısız bir dosyanın içine her yere fazladan `00` dizileri ve anlamsız baytlar serpiştirilmişti, başlığı da bozuktu. Çözüm, baştaki hex çiftlerinden türü tahmin etmek, fazlalıkları gözle bulup hex editöründe tek tek silmek ve başlığı elle düzeltmekti. Sonunda bir görsel çıktı. NeedFix bu elle yapılan işi otomatikleştirir, kararsız kaldığı yerde de aynı işi kolaylaştıran bir ekran sunar.

**Kim için:** Önce proje sahibi (CTF çözerken), sonra benzer soruları çözen herkes. Proje aynı zamanda herkese açık bir portföy çalışmasıdır. (Portföy kısmı bizim yorumumuz.)

## 2. Hedefler

1. Uzantısız ve başlığı bozuk bir dosyanın türünü tanımak.
2. Araya eklenmiş çöp baytları bulup silmek.
3. Bozuk başlığı onarmak.
4. Sonucun doğruluğunu dosyanın kendi yapısıyla kanıtlamak ve ne kadar emin olduğunu açıkça söylemek.
5. Emin olunamayan yerleri ekranda kullanıcıya sormak.
6. Başarıyı ölçülebilir kılmak: bilinen bir orijinali bozup onararak yüzde vermek.

### Hedef olmayanlar (v1)

- ZIP, DOCX, PDF ve diğer formatlar
- Hex veya base64 metin girdisi (CTF dosyası ham bayttı)
- Dosya içinden gömülü başka dosya ayıklama (binwalk'un işi)
- Steganografi, şifre kırma
- Üzerine yazılmış görsel verisini geri getirme (bilgi kaybolmuştur)
- İnternete açık servis; araç yalnızca yerelde çalışır

### Teknik olarak çalışsa bile başarısızlık sayılacaklar

- Yanlış bir sonuca "DOĞRULANDI" demek
- Orijinal dosyayı değiştirmek
- Neyi neden sildiğini söylemeden silmek

## 3. Bozulma modeli

| Bozulma | v1'de |
|---|---|
| Araya eklenmiş çöp baytlar, hangi baytlar olursa olsun | Otomatik denenir, çözülemeyen yer ekrana bırakılır |
| Başlıktaki sabit baytların bozulması veya silinmesi | Otomatik |
| Başlıktaki sayıların üstüne yazılması (boy, uzunluklar) | Otomatik, ama ancak dosyanın geri kalanı o sayıyla çelişiyorsa. JPEG'in kendine özel tabloları ve GIF'in birkaç alanı geri getirilemez |
| Gövdede üzerine yazma, dosya sonunun kesilmesi | Onarılmaz, raporlanır |

Bunlar aynı dosyada birlikte bulunabilir.

**Temel ilke:** Motor bir baytı değerine bakarak çöp saymaz. Belirli bir bayta veya desene özel kural yoktur. Bir yer, silindiğinde dosyanın yapısı düzeliyorsa çöptür. Göze çarpan tekrarlar yalnızca aramaya nereden başlanacağını belirler, silme gerekçesi olmaz.

## 4. Fizibilite ölçümleri

Bir Windows 11 kurulumundaki sağlam sistem görsellerinde tek kullanımlık bir betikle ölçüldü. Tek kaynaktan gelen küçük bir örneklemdir, genel bir istatistik değildir.

| Soru | Sonuç | Tasarıma etkisi |
|---|---|---|
| Çöp, baytın değerinden anlaşılır mı? | Hayır. En şüpheli görünen `00` bile 473/473 sağlam dosyada var | Değere göre silme kuralı yazılmaz |
| Bir PNG parçasına eklenen **tek** rastgele blok, yalnızca CRC ile bulunabilir mi? | 192/192 birebir geri geldi, saf Python'da 0,47 sn/MB | Bu durum çöpün ne olduğu bilinmeden kesin çözülür |
| Eklenen çöp, açma sırasında ne kadar sonra fark edilir? | 150/150 fark edildi. zlib + satır filtresi: medyan 189, %90 için 3685 bayt sonra | Hata yerinden geriye doğru dar bir pencerede arama yapılabilir |

CRC denemesi 200 KB altındaki parçalarda, 1–40 baytlık rastgele eklemelerle yapıldı. Fark edilme denemesinde sıkıştırılmış verisi 3–150 KB olan dosyaların ilk yarısına bir `00` dizisi veya `EF BF BD` deseni eklendi.

**Sonradan denendi (Faz 4 öncesi):** Aynı sıkıştırılmış veride iki ekleme yalnızca CRC ile çözüldü (364/364). Üç eklemede yaklaşık yarısı, on eklemede hiçbiri çözülmedi (0/7, küçük örneklem). Ayrıntılar [PNG onarım planında](../plans/2026-12-22-needfix-png-repair.md). Bu yüzden 9, 11 ve 12. bölümler 2026-12-22'de kullanıcının onayıyla değiştirildi.

## 5. Yaklaşımlar

### Çöpü bulma yöntemi

| Yaklaşım | Artı | Eksi |
|---|---|---|
| Desen silme | Basit, hızlı | Sağlam veriyi de siler (bölüm 4) |
| **Yapı güdümlü arama (seçildi)** | Sonucu kanıtlar, hangi silmenin doğru olduğunu ayırt eder | Her format için ayrı kod ister |
| Gömülü dosya ayıklama | Hazır araçlar var | Araya karışmış çöpü temizlemez |

### Kullanım biçimi

| Yaklaşım | Artı | Eksi |
|---|---|---|
| A) Sadece otomatik | En sade | Emin olamadığı yerde takılır |
| B) Sadece ekran | CTF'teki deneyime en yakın | Çok glitch varsa yorucu |
| **C) Otomatik + ekran (kullanıcı seçti)** | Kolay kısmı araç, zor kısmı insan çözer | Daha uzun sürer |

C'de önce otomatik motor biter, ekran onun üstüne eklenir. Ekran hiç yapılmasa bile elde çalışan bir araç kalır.

## 6. Nasıl çalışır

```
bozuk dosya
   │
   ▼
tür tanıma ──► başlık onarımı ──► aday bulma ──► arama ──► doğrulama ──► rapor + temiz dosya
                                                   │
                                                   └─ emin değil ──► ekran (kullanıcı karar verir)
```

### Düzenleme listesi

Motor dosyayı doğrudan değiştirmez, bir **düzenleme listesi** üretir. Temiz dosya, orijinalin üstüne bu liste uygulanarak yazılır. Rapor, geri alma ve ekran da aynı listeyi kullanır.

Her düzenlemede şunlar bulunur:

- **Tür:** sil / değiştir / ekle. Değiştirme ve ekleme yalnızca formatın bilinen sabitleri veya hesaplanabilen alanları (CRC, uzunluk) için kullanılır.
- **Konum ve uzunluk:** her zaman *orijinal* dosyadaki konuma göre
- **Gerekçe:** neden şüpheli bulunduğu
- **Kanıt düzeyi:** `kesin` (sağlama toplamı tuttu), `olası` (yapı ilerledi ama sağlama yok), `belirsiz`
- **Durum:** uygulandı / önerildi / reddedildi

`kesin` ve `olası` otomatik uygulanır, `belirsiz` yalnızca önerilir. `olası` olanlar raporda ve ekranda ayrıca işaretlenir ve geri alınabilir. Sağlama toplamı olmayan formatlarda (JPEG gibi) bu gereklidir, yoksa hiçbir silme otomatik yapılamazdı.

### Sonuç düzeyleri

| Sonuç | Anlamı | Çıkış kodu |
|---|---|---|
| DOĞRULANDI | Formatın bütün sağlama toplamları tutuyor ve görsel baştan sona açılıyor | 0 |
| AÇILIYOR | Görsel baştan sona hatasız açılıyor, ama doğruluğu kanıtlayacak sağlama toplamı yok | 0 |
| KISMİ | Görselin bir kısmı açılıyor veya belirsiz yerler kaldı | 1 |
| BAŞARISIZ | Tür tanınmadı veya hiçbir kısım açılmadı | 3 |

Kullanım ve dosya hataları 2 döndürür. JPEG, GIF ve BMP genel bir sağlama toplamı taşımadığı için en fazla AÇILIYOR alabilir. PNG'de bir CRC yeniden hesaplanıp yazıldıysa sonuç da en fazla AÇILIYOR olur; tek istisna, veriyi zlib'in kendi sağlaması (Adler-32) doğrulayan IDAT'tır.

### Tür tanıma

İki kanıt birleştirilip formatlar puanlanır:

1. **Bulanık imza:** Dosyanın başı, araya bayt girmiş veya bayt değişmiş olabileceği varsayılarak bilinen imzalarla hizalanır.
2. **Yapı izleri:** Dosyanın tamamında formata özgü işaretler aranır (PNG'de `IHDR`/`IDAT`/`IEND`, JPEG'de `JFIF`/`Exif` ve tablo işaretleri, GIF'te blok yapısı, BMP'de başlık alanlarının tutarlılığı). Başlık tamamen yok olsa bile bu izler tür tanımayı sağlar.

Eşiğin altında kalırsa araç tahmin uydurmaz, "tanınmadı" der. Dosya bilinen başka bir türse (ZIP, PDF, düz metin...) onu söyler. Kullanıcı `--type` ile türü zorlayabilir.

Başı kalmamış dosyada "bozulmadan önce neydi" sorusuna, sondaki ve içerideki izlerden bir tahmin verilir (PNG'nin bitiş parçası, JPEG'in resim verisinin hemen önündeki tabloları; GIF'te eşit uzunluklu bloklar ve doğru bitiş tanımaya yeter). Tahmin tanıma sayılmaz: `identify` yine 3 döndürür, `repair` dener ama yalnızca açılan sonucu yazar (kullanıcının 2026-12-25'teki isteğiyle eklendi; resim olmayan 3.251 dosyada yanlış alarm yok).

### PNG

1. Parça adları bulanık aranır, parça sınırları çıkarılır.
2. Uzunluk alanı sağlamsa **parçadaki fazlalık tam olarak bilinir:** gerçek uzunluk − yazan uzunluk.
3. Fazlalık yoksa ve CRC tutuyorsa parça temizdir.
4. Tek ekleme varsayımı denenir: CRC baştan ileri, sondan geri yürütülür ve buluştukları yer eklemenin yeridir. İçerik bilinmese de çalışır.
5. Tutmazsa parçada birden çok ekleme vardır. IDAT adım adım açılır, hata çıkınca hatadan önceki pencerede farklı konum ve uzunluklarda silmeler denenir. Denemeler çöpün içeriğine bakmaz.
6. En iyi birkaç yol birlikte sürdürülür. Satır filtresi baytları (0–4) yanlış yolları eler, silinen toplamın bilinen fazlalığa eşit olması, CRC ve Adler-32 doğru yolu kanıtlar.
7. IHDR bozuksa boyutlar CRC'ye göre aranır.
8. Bunların hepsinden önce, kendini tekrar eden yerler (1–3 baytlık bir birimin art arda gelmesi) birlikte silinip denenir. Toplamları bilinen fazlalığa eşitse ve CRC tutuyorsa kabul edilir. Baytların ne olduğuna bakılmaz; tekrar tek başına kanıt sayılmaz. Yalnızca birkaç bayt artıyorsa kalanı 4. adım arar ve sonuç ancak DOĞRULANDI ise alınır.

### JPEG

JPEG verisi bir çöpten sonra kendiliğinden yeniden hizalanır. Geriye birkaç blok kaymış ve rengi değişmiş bir resim kalır. Bu yüzden çöpler tek tek, birbirinden bağımsız aranır.

1. **Başlık:** İki sağlam bölüm arasında kalan bozuk yer bir bütün olarak ele alınır. Hangi silmeden sonra kurallara uyan bölümler olarak okunabildiği aranır; kuralların açık bıraktığını taramayı okumayı denemek belirler. Resim için gerekmeyen ve onarılamayan bölüm silinir ve bildirilir.
2. **Blok çözücü:** Küçük bir Huffman çözücü her bloğun yerini ve ortalama rengini bulur. Yerleşik kütüphaneler hatanın yerini vermediği için bu gerekli. Resmin kaç blok olması gerektiği bilindiğinden, fazla veya eksik blok sayısı da bilinir.
3. **Hasarın yeri:** Bir satır, üstteki satıra birkaç blok kaydırılınca ya da rengi sabit bir miktar değiştirilince belirgin biçimde daha iyi uyuyorsa orada çöp vardır.
4. **Karar:** O yerdeki binlerce silme blokların ortalama renkleriyle elenir. Kalan en iyi iki yüz silmenin resmi tek bir yapay JPEG'e dizilip Pillow ile açılır ve kararı pikseller verir. Doğru silme, çevresindeki kırık blokları da azaltır.
5. **Sonraki turlar:** Şüpheli yerlerin iki yanına, daha uzun çöplere, eski silmelerin daha iyi yerlerine ve kalan tek kaymayı düzelten yere bakılır. En sonda her silme, en az bloğu bozduğu yere taşınır. Blok sayısı bir kez tutunca yalnızca sayıyı bozmayan ve kırık blokları gideren silmeler kabul edilir; arama sayıyı doğrudan uzaklaştırdıysa geri dönülür ve daha dikkatli yeniden aranır.
6. **Sağlam görünen dosya:** Blok sayısı tutan bir dosyada çok daha kesin kanıt istenir ve sonuçta sayı yine tutmazsa dosya olduğu gibi bırakılır. Emin olunamayan yerler yalnızca bildirilir. Taramada arkasında `00` olmayan bir `FF` (işaretler ve önlerindeki dolgu baytları dışında) kural dışıdır, bu yüzden çöp kanıtı sayılır.

Kapsam: düz (baseline, SOF0/SOF1), 8 bit, tek taramalı JPEG; yeniden başlatma işaretleri desteklenir. Kademeli JPEG'de yalnızca başlık onarılır, taramaya dokunulmaz ve bu söylenir.

AÇILIYOR için blok sayısı tam tutmalıdır, yoksa sonuç KISMİ'dir: JPEG resmi yanlışken de "açılır". Süre dolduysa ya da başka hasarı da olan bir dosyada şüpheli yer kaldıysa sonuç yine KISMİ'dir.

### GIF ve BMP

- **GIF:** Resmin verisi eşit uzunlukta bloklar hâlinde durur. Bir sonraki uzunluk baytının yeri, çöpün hangi blokta ve kaç bayt olduğunu söyler. Bloğun içindeki yer LZW ile bulunur: silmelerin çoğu imkânsız kod üretir. Kalanlar baştan sona sırayla denenir ve her adımda, bir sonraki çöpe kadarki resmin bütününün üst satırlara uyumuna göre sıralanır; en iyi birkaç yol sürdürülür (2026-12-25'te, planda yazan demet aramasının yerine; daha doğru ve beş kat hızlı çıktı). Animasyonda kareler tek tek onarılır. Ekranın boyu ancak başlıkta başka bozulma varsa ya da karelerle çelişiyorsa değişir.
- **BMP:** Sıkıştırma olmadığı için fazlalığın toplamı bilinir. Bir çöpün izi, tam olarak arkasındaki tek satır boyunda görülür ve öteki çöplerden bağımsızdır. Bu yüzden her yer ve uzunluk için kazanç hesaplanır, toplamı fazlalığa eşit olan en kazançlı silme kümesi seçilir (2026-12-25'te, planda yazan satır satır izlemenin yerine; daha doğru ve hızlı çıktı). Başlıktaki sayılar birbirinden yeniden hesaplanır.
- **Üstüne yazılmış başlık sayıları** (v1.0.0): Boy, en, derinlik gibi bir sayı ancak dosyanın kendisi ona karşı tanıklık ediyorsa değiştirilir. BMP'de sayılar ve dosya boyu birbirini denetler; GIF'te resmin kodları tam o kadar piksel verip bitmelidir; JPEG'de bölümlerin kalıbı, standardın tabloları ve taramadaki blok sayısı kullanılır, ayrıca düzeltmeden sonra bütün başlık kusursuz okunmalıdır. Hatasız görünen bir JPEG başlığı, tarama onunla okunabiliyorsa hiç değiştirilmez: sağlam dosyaların çoğu bir yönüyle olağandışıdır (ör. Photoshop'un CMYK dosyaları). Tek yerde yazan şeyler bilinemez: GIF'in tek başına yanlış ekran boyu ve satır düzeni, tabloların numaraları, resmin son blokların neresinde bittiği.
- **AÇILIYOR** için GIF'te bütün karelerin piksel sayısı tam ve bitiş kodu yerinde, BMP'de dosyanın boyu tam olmalıdır. Yeri bulunamayan bayt kalırsa ya da bir kare atılırsa sonuç KISMİ olur. BMP'nin sonunda 64 bayttan uzun fazlalık varsa ve resim onsuz tamsa, bu gizli veri sayılır ve resme dokunulmaz. Sıkıştırılmış (RLE) BMP ve 12 baytlık OS/2 başlığı kapsam dışıdır; blokları eşit uzunlukta olmayan GIF onarılamaz.

## 7. Komutlar

| Komut | İşi |
|---|---|
| `needfix identify DOSYA` | Türü ve kanıtlarını gösterir |
| `needfix scan DOSYA` | Şüpheli yerleri listeler, hiçbir şey yazmaz |
| `needfix repair DOSYA [-o ÇIKTI] [--type T] [--report R.json]` | Onarır ve raporlar |
| `needfix repair KLASÖR [-o KLASÖR2]` | Klasördeki bütün resimleri onarır (v0.12.0) |
| `needfix repair ... --extra` | Resmin arkasına gizlenmiş veriyi ayrı dosyaya yazar (v0.12.0) |
| `needfix ui [DOSYA]` | Onarım ekranını açar; dosya verilmezse bırakılacak bir sayfa gösterir (v0.12.0) |
| `needfix corrupt DOSYA --seed N ...` | Sağlam dosyayı bilerek bozar, ne yaptığını kaydeder |
| `needfix bench KLASÖR` | Bozar, onarır, başarı yüzdesini verir |

```
> needfix repair bozuk
Tür     : PNG (imza 8/8, araya 3 çöp bayt girmiş)
Silinen : 41 yerde 512 bayt (kesin 41)
Sonuç   : DOĞRULANDI, 12/12 parçanın CRC'si tutuyor
Çıktı   : bozuk.fixed.png
```

Çıktı adı verilmezse `<ad>.fixed.<doğru uzantı>` kullanılır. Var olan dosyanın üzerine yalnızca `--force` ile yazılır, girdinin üzerine hiçbir koşulda yazılmaz. KISMİ sonuçta da dosya yazılır ve durum açıkça belirtilir. Öteki programlar böyle bir PNG ya da GIF'i çoğunlukla açmaz; bu yüzden açılan bölüm `<ad>.preview.png` olarak da yazılır (denenen 50 dosyanın 50'sinde açıldı).

**Klasör:** Alt klasörlere girilmez. `*.fixed.*` ve `*.extra.*` adlı dosyalar atlanır; çıktısı zaten olan dosya `--force` olmadan yeniden onarılmaz. Bir dosyadaki sorun ötekileri durdurmaz. Sonucun adında dosyanın bütün adı durur (`a.png.fixed.png`), böylece iki dosya aynı çıktıyı paylaşmaz. Rapor, bu klasörlerde yalnızca `.json` adıyla yazılabilir ve bir resmin yerini alamaz.

**Gizli veri:** Onarımın dosya sonunda bıraktığı veri, bilinen bir imzayla ya da okunabilir metinle başlıyorsa veya 64 bayttan uzunsa "ek veri" sayılır. Onarımın sonucunu değiştirmez; yalnız sağlam bir BMP'nin arkasında bilinen bir dosya varsa resimden şüphe edilmez.

## 8. Ekran

`needfix ui` yerel bir sunucu başlatıp tarayıcıyı açar.

Görünüm, tıklanabilir bir maketle 2026-12-22'de onaylandı: [2026-12-22-needfix-ekran.html](../mockups/2026-12-22-needfix-ekran.html). Ortada resim durur. Araç takılınca **"Hangisi düzgün devam ediyor?"** diye sorar ve birkaç silmenin sonucunu yan yana küçük resimler olarak gösterir. Altta hex bulunur, kullanıcı baytları orada kendisi de seçebilir. Resmin solundaki işaretler silinen yerleri gösterir, tıklanınca o baytlar geri konabilir.

- Uygulanan, belirsiz ve reddedilen yerler hem renk hem işaretle ayrılır.
- Her kararda önizleme ve sonuç düzeyi güncellenir. Dosya yarım açılıyorsa açılan kısmı gösterilir.
- Kullanıcı motorun işaretlemediği baytları da seçip silebilir.
- Her adım geri alınabilir.
- Kullanıcı kararından sonra motor kalan belirsizleri yeniden dener.
- Resimde bozulmanın başladığı satıra tıklanınca motor adayları orada arar (planla birlikte onaylandı).

JPEG'de ekran şöyle değişir (2026-12-24'te planla birlikte onaylandı):

- Resmin tamamı görünür; satıra değil, kaymanın ya da renk değişiminin başladığı noktaya tıklanır. Kareler o noktanın çevresini büyütür, ilk kare resmin şimdiki hâlidir.
- Fazla bayt sayısı bilinmediği için üstte fazla ya da eksik blok sayısı yazar.
- İlk denemesinden sonra motor kendiliğinden silmez, çünkü yanlış silmeyi yakalayacak bir sağlama toplamı yok.
- Blok sayısı tutunca ekran "Resimde hâlâ bozuk bir yer var mı?" diye sorar; son sözü kullanıcı söyler.

GIF ve BMP'de ekran şöyle değişir (2026-12-25'te kullanıcının "en uygun bulduğunu seç" yetkisiyle kararlaştırıldı):

- Fazla baytların toplamı bilindiği için adaylar tek bir silme değil, bütün bir çözümdür. Kullanıcı bozuk yeri gösterir; orayı başka türlü kaydıran çözümler yan yana gelir.
- Seçilen çözümün gösterilen yere kadarki kısmı kesinleşir, arkası yeniden aranır.
- GIF'in renk tablosuna çöp girmişse, gösterilen pikselin rengini değiştiren tablolar da aday olur. Gerçek GIF'lerde otomatik onarımın yanlışlarının çoğu buydu.
- Otomatik arama bir blokta tıkanırsa soruyu kendisi sorar.
- Animasyonun kareleri tek tek gösterilir; önce ilk bozuk kare açılır.

Uygulama sırasında öğrenilenler:

- JPEG'de çöpler birbirinden bağımsız çözülür, bu yüzden ekran PNG'dekinden daha etkilidir. Aynı satırda birkaç çöp varsa doğru silmeyi yalnızca noktanın hemen arkasındaki 16 bloğa bakan ayrı bir arama bulur.
- İkiz silmeler (birkaç bayt kaymış, resimde aynı görünen) en sonda CRC ile seçilir. Birbirine yakın iki çöpün yerine yapılmış tek bir kaba silme de en sonda CRC'nin bulduğu iki kesin parçayla değiştirilir.
- Küçük bir parçada CRC rastlantıyla da tutabilir. Bir çözüm ancak arkasındaki sağlam veri de açılıyorsa kabul edilir, kullanıcı onu geri alabilir.
- Birbirine birkaç yüz bayttan yakın iki çöp, resme bakarak çoğu zaman bulunamıyor. Denenen "iki adım ileri bakma" yanlış silmelere yol açtığı için alınmadı. Denenmemiş bir fikir: zlib verisi 10-30 KB'lık bloklardan oluşur ve her bloğun başı tanınabilir. Böylece çözülemeyen bir yerin arkasından devam edilip orası en sona bırakılabilir.

## 9. Mimari

```
src/needfix/
  cli.py            komutlar, kullanıcıya görünen metinler
  identify.py       bulanık imza + yapı izleri
  preview.py        KISMİ sonucun açılan bölümü
  edits.py          düzenleme listesi ve uygulanması
  candidates.py     formattan bağımsız şüpheli bölge bulma
  search.py         birleşim ve pencere araması, süre bütçesi
  report.py         terminal ve JSON raporu
  formats/          png.py, jpeg.py, gif.py, bmp.py (ortak arayüz)
  corrupt.py        bilerek bozma
  bench.py          başarı ölçümü
  ui/               yerel sunucu ve sayfa
tests/
```

Her format aynı arayüzü sağlar: başlığı onar, yapıyı çıkar, aday dizisini değerlendir, sonucu doğrula. `search.py` formatı bilmez, `formats/` komut satırını ve ekranı bilmez.

**Teknoloji:** Python 3.12+. Onarım mantığı standart kütüphaneyle yazılır. Pillow zorunlu bağımlılıktır, bağımsız son doğrulama, önizleme ve PNG aramasında resmin sakinliğini ölçmek için kullanılır. Flask yalnızca ekran içindir ve isteğe bağlı kurulur (`needfix[ui]`). Sayfa düz JavaScript'tir, derleme adımı yoktur.

## 10. Hata durumları ve güvenlik

Girdi güvenilmeyen dosyadır.

- Dosya sınırı 50 MB, açılmış görsel sınırı 100 megapikseldir; ikisi de sabittir. Böylece küçük bir dosyanın belleği doldurması önlenir.
- Aramanın süre bütçesi vardır (varsayılan 60 sn, `--budget`). Süre dolunca eldeki en iyi sonuç KISMİ olarak döner.
- Bozuk girdi hiçbir zaman Python hata dökümü üretmez, anlaşılır bir mesaj verir.
- Ekran yalnızca `127.0.0.1` üzerinde çalışır, açılışta üretilen gizli bir anahtar ister ve `Host` başlığını denetler. Böylece başka bir web sitesi araca erişemez.
- Başlangıç sayfasına bırakılan dosya yalnızca bu sunucuya gider ve diske yazılmaz. Her dosyanın ekranda bir numarası vardır; eski dosyayı gösteren bir sekme yenisini değiştiremez.

## 11. Test ve başarı ölçütleri

- **Birim testleri:** Her modül için, testler koddan önce yazılır.
- **Özellik testleri:** Rastgele bozulmalarla "motor çökmez", "girdi değişmez", "yanlış sonuca DOĞRULANDI denmez".
- **Test görselleri:** Testler sırasında kodla üretilir. Repo'ya telifli görsel konmaz.
- **CI:** Windows ve Linux, Python 3.12–3.14; ruff, mypy, pytest. Testler hızlı tutulur, `bench` ayrı çalışır.

| Ölçüt | Hedef |
|---|---|
| Yanlış sonuca DOĞRULANDI denmesi | 0 |
| PNG, parça başına tek ekleme, birebir geri gelme | ≥ %99 |
| PNG, aynı IDAT'ta 2 ekleme, birebir geri gelme | ≥ %99 |
| PNG, aynı IDAT'ta 3 ekleme, birebir geri gelme | ≥ %60 |
| PNG, 10 dağınık ekleme, birebir geri gelme | Hedef yok; Faz 4'te ölçülen 0/30 |
| Sağlam JPEG'in değiştirilmesi | 0 (en az 200 dosyada) |
| Düz JPEG, 1 dağınık ekleme, resmin en az %95'i doğru | ≥ %90 |
| Düz JPEG, 3 dağınık ekleme, resmin en az %95'i doğru | ≥ %75 |
| Düz JPEG, 10 dağınık ekleme, resmin en az %95'i doğru | ≥ %50 |
| BMP'ye çevrilmiş fotoğraf, 1 / 3 / 10 ekleme, resmin en az %95'i doğru | ≥ %95 / %85 / %40 |
| GIF'e çevrilmiş fotoğraf, 1 / 3 / 10 ekleme, resmin en az %95'i doğru | ≥ %95 / %75 / %35 |
| Gerçek GIF, 1 / 3 ekleme, resmin en az %95'i doğru | ≥ %90 / %55 |
| Sağlam GIF ve BMP'nin değiştirilmesi | 0 |

**Ölçüm profili:** En az 100 görsel, 5 KB–2 MB arası. Eklemeler 4–20 bayt, konumları dosya genelinde rastgele, seed sabit; böylece sonuçlar tekrar üretilebilir. İçerikler karışıktır: rastgele baytlar, herhangi bir baytın tekrarı ve tekrar eden desenler. Sonuçlar içerik türüne göre ayrı da raporlanır, böylece motorun tek bir çöp türüne göre ayarlanıp ayarlanmadığı görülür.

İlk ikisi vazgeçilmezdir. Ötekiler tahmindir; ölçümden sonra gerekçesiyle güncellenebilir.

**Faz 4 sonunda ölçülen** (dosya başına tek işlem, 60 sn): dosyada 1 ekleme 300/300, 2 ekleme 297/300, 3 ekleme 46/75, 4 ekleme 14/30, 6 ekleme 3/30, 10 ekleme 0/30; yanlış DOĞRULANDI 0. Başlangıçtaki "10 eklemede %80" hedefinden vazgeçildi: her eklemenin yeri resimden tahmin ediliyor ve tahminler ancak hepsi doğru olunca kanıtlanabiliyor, bu yüzden başarı her eklemeyle katlanarak düşüyor. Kalan yerler ekranda (Faz 7) kullanıcıya sorulacak.

**Faz 5a sonunda ölçülen** (dosya başına 8 işlem, 60 sn; 700 piksellik 17 fotoğraf ve 20–500 KB'lık 12 başka JPEG, üç çöp türü, bozuk başlık): 1 ekleme 82/87 (%94), 3 ekleme 72/87 (%83), 10 ekleme 41/87 (%47; fotoğraflarda %55, ötekilerde %36). 10 eklemedeki %50 hedefi bu yüzden yalnızca fotoğraflarda tuttu, büyük olasılıkla küçük dosyalarda çöpler birbirine çok yakın düştüğü için. 275 sağlam dosyanın hiçbiri değişmedi. 20.000 rastgele bozuk dosyada çökme, süre aşımı ve DOĞRULANDI yok.

**Faz 5b sonunda ölçülen** (özgün resmi bilen taklit kullanıcı, `tools/try_screen.py`; önce 20 sn otomatik, dosya başına 5 işlem): 12 gerçek JPEG × 3 çöp türünde 3 eklemede 27/36 → 34/36, 10 eklemede 10/36 → 31/36; 10 fotoğraf × 3 çöp türünde 10 eklemede 16/30 → 23/30. Bir sorunun hazırlanması ortanca 1,5–2,6 sn, en çok 5,9 sn. 254 sağlam dosyada değişiklik yok, 20.000 rastgele dosyada çökme yok; `needfix repair` JPEG'de v0.8.0 ile aynı sonuçları verir.

**Faz 6a sonunda ölçülen** (dosya başına tek işlem, 60 sn; en çok 420 piksele küçültülmüş 34 fotoğraf ve kurulu programlardan 31 farklı gerçek GIF, üç çöp türü, bozuk başlık): BMP'ye çevrilmiş fotoğraflarda 1 / 3 / 10 eklemede 101 / 101 / 93 (102'de), GIF'e çevrilmişlerde 102 / 101 / 87 (102'de), gerçek GIF'lerde 88 / 78 / 48 (93'te). Bütün hedefler aşıldı. `AÇILIYOR` ile biten 241 gerçek GIF'in 213'ü doğruydu. 369 sağlam GIF ve 234 sağlam BMP'de tek değişiklik, birinin sonundaki 9 fazla baytın silinmesi. 40.000 rastgele bozuk dosyada çökme, süre aşımı ve DOĞRULANDI yok. Bağımsız incelemenin bulduğu 11 önemli hata sürümden önce, her biri testiyle düzeltildi.

**Faz 6b sonunda ölçülen** (özgün resmi bilen taklit kullanıcı, `tools/try_screen.py`; önce 20 sn otomatik, dosya başına tek işlem, en çok üç tıklama): 23 gerçek GIF × 3 çöp türünde 3 eklemede 64/69 → 68/69, 10 eklemede 48/69 → 51/69; 34 fotoğraf × 3 çöp türünde 10 eklemede GIF 89/102 → 90/102, BMP 98/102 → 101/102. Bir sorunun hazırlanması ortanca 1–3 sn, en çok 20 sn (süre ancak hiçbir aday bulunamazsa uzar). Otomatik onarım da iyileşti: 10 eklemede GIF fotoğraflar 87 → 90, gerçek GIF'ler 48 → 49. 40.000 rastgele bozuk dosyada ve ekranda atılan 10.000 rastgele adımda hata yok. Bağımsız incelemenin bulduğu 8 hata sürümden önce testiyle düzeltildi.

**Faz 9 sonunda:** Bağımsız incelemenin bulduğu 7 önemli hatanın hepsi (en ağırı: `--report --force` bir girdiyi ezebiliyordu) ve küçüklerin çoğu sürümden önce testiyle düzeltildi. 150.000 rastgele çöp parçasının 30'u yanlışlıkla düz metin sanıldı.

**Faz 10 sonunda:** Başından 20 bayt kesilmiş 400 JPEG'in 385'i, 400 PNG'nin hepsi tanındı; resim olmayan 3.251 dosyanın hiçbiri resim sanılmadı. JPEG'in ilk dört baytı büyük sıkıştırılmış verilerde rastgele çıktığı için, dosyanın içinde bütün bir JPEG olduğu ancak ilk parçasını başka bir parça izliyorsa kabul edilir.

**Faz 8 sonunda ölçülen** (bütün türler tek sürümle, ayrıntılar [ölçümler belgesinde](../../measurements.tr.md)): Yanlış DOĞRULANDI 0; PNG'de 1 ve 2 eklemede 576/576, 3 eklemede 514/576. Yukarıdaki hedeflerden yalnızca biri tutmadı: 10 eklemeli JPEG, 63/174 (%36; fotoğraflarda 28/51). Bu kez kuralları seçerken hiç kullanılmamış görseller de ölçüldü ve iki şey gösterdi. GIF'te iki hata çıktı, düzeltildi ve GIF yeniden ölçüldü. Kendine özel tablo taşıyan JPEG'lerde o tablolara yazılmış yanlış bir bayt düzelmiyor (gerçek dosyalarda 94/210, Pillow'un ürettiklerinde 193/200); bu, 1.0.0'da bilinen bir sınır olarak kaldı. Bağımsız incelemenin bulduğu 7 önemli hata sürümden önce testiyle düzeltildi.

## 12. Fazlar

Her faz küçük commit'lerden oluşur, testleri geçmiş hâlde biter, etiketlenir ve GitHub'a gönderilir.

| Faz | İçerik | Etiket |
|---|---|---|
| 0 | İskelet, CI, README, lisans | v0.1.0 |
| 1 | Tür tanıma, `identify` | v0.2.0 |
| 2 | `corrupt` ve ölçüm altyapısı | v0.3.0 |
| 3 | Düzenleme listesi, aday bulma, rapor, `scan` | v0.4.0 |
| 4a | PNG'nin kesin onarımı, `repair`, ilk `bench` sonucu | v0.5.0 |
| 4b | PNG'de resme bakarak çok sayıda çöpü ayıklama | v0.6.0 |
| 7 | Hızlı arama ve ekran, `ui` (kullanıcının kararıyla öne alındı) | v0.7.0 |
| 5a | JPEG'in otomatik onarımı | v0.8.0 |
| 5b | JPEG'in onarım ekranı | v0.9.0 |
| 6a | GIF ve BMP'nin otomatik onarımı | v0.10.0 |
| 6b | GIF ve BMP için onarım ekranı | v0.11.0 |
| 9 | Kolay kullanım (kullanıcının 25 Aralık'taki isteğiyle eklendi) | v0.12.0 |
| 10 | Başı kaybolmuş dosyanın türü, PNG'de kendini tekrar eden çöp | v0.13.0 |
| 8 | Başlıkta üstüne yazılmış sayılar, belgeler, ölçüm sonuçları, sürüm | v1.0.0 |

## 13. Riskler

| Risk | Önlem |
|---|---|
| Tek büyük IDAT içinde çok sayıda ekleme olunca arama patlayabilir | Faz 4'te önce bu denenir. Yetmezse otomatik kısım daraltılır, kalanı ekrana bırakılır |
| JPEG'de yanlış silme de "açılan" görsel üretebilir | Blok sayısı denetimi, sonuç en fazla AÇILIYOR, ekranda önizleme |
| Saf Python JPEG'de yavaş kalabilir | Süre bütçesi, ara noktalardan devam; yetmezse kritik kısım için derlenmiş modül değerlendirilir |
| Klasör OneDrive içinde, `.git` kilitlenebilir | Sorun çıkarsa repo OneDrive dışına taşınır |

## 14. Kararlar

**Kullanıcının kararları:** NeedFix repo'sunda çalışmak, düzenli commit'lerle ilerlemek, otomatik + ekran.

**Söylenip itiraz gelmeyenler:** Python, önce görseller (PNG, JPEG, GIF, BMP), noreply e-posta, bu klasörde çalışmak.

**Bizim önerimiz, tasarımla birlikte onaylandı:**

- Kullanıcıya görünen metinler Türkçe ve tek yerde toplanır, İngilizce sonradan eklenebilir.
- Kod ve commit mesajları İngilizce (`feat:`, `fix:`, `test:`), README iki dilde.
- Lisans MIT.
- Commit'ler doğrudan `main`'e atılır, push her faz sonunda yapılır.

**Geliştiriciye bırakılanlar:** Puanlama ağırlıkları ve eşikler, aramanın iç veri yapıları, JSON raporun alan adları, ekranın uç noktaları, test araçlarının ayarları.
