# Ölçümler

[English](measurements.md) · [Başa dön](../README.tr.md)

NeedFix ne sıklıkla başarıyor? Hepsi 25-26 Aralık 2026'da, 1.0.0 sürümünün koduyla, 20 iş
parçacıklı tek bir Windows 11 bilgisayarında ölçüldü. Kötü sonuçlar da iyiler gibi yazıldı.

**Nasıl ölçüldü.** Her sağlam görsel üç kez bozuldu, her çöp türüyle bir kez: rastgele baytlar, tek bir
baytın tekrarı ve kısa bir desenin tekrarı. Çöpler 4-20 baytlık parçalar hâlinde rastgele yerlere girdi, ilk
on bayttan 1-4 tanesinin de üstüne yazıldı. Sonra dosya hiç yardım almadan, en çok 60 saniyede onarıldı.
Bütün hasar bir sayıdan (seed) türetilir, bu yüzden `needfix bench` ile yeniden üretilebilir.

**İki görsel kümesi.** NeedFix yazılırken kuralları bazı görsellerle denendi; bu, onlardaki sonuçları biraz
fazla iyi gösterir. Bu yüzden ilk kez burada kullanılan ikinci bir küme var: aynı bilgisayardaki oyun ve
programlardan 100 PNG ve 30 JPEG. Senin dosyaların için ikinci küme daha çok şey söyler. GIF ve BMP'den
kullanılmamış dosya kalmamıştı, onun için bu kümedeki dosyalar çevrildi.

**Ölçümün bulduğu iki hata.** İkinci küme, GIF onarımında ilk kümenin göstermediği iki hatayı ortaya çıkardı:
resmin bitişine benzeyen bir yer bütün resmi gizleyebiliyordu ve süre dolunca bozuk bir ekran boyutu olduğu gibi
kalıyordu. İkisi de düzeltildi ve GIF tabloları yeniden ölçüldü. Ama JPEG'den çevrilen GIF'ler artık kullanılmamış
sayılmaz, bu yüzden GIF için bir de üçüncü küme var: ikinci kümedeki PNG'lerden çevrilen 30 dosya.

- [Hedefler](#hedefler)
- [PNG](#png), [JPEG](#jpeg), [GIF ve BMP](#gif-ve-bmp)
- [Başlıkta üstüne yazılmış baytlar](#başlıkta-üstüne-yazılmış-baytlar)
- [Onarım ekranıyla](#onarım-ekranıyla)
- [Türü tanıma](#türü-tanıma)
- [Sağlam dosyalar ve umutsuz dosyalar](#sağlam-dosyalar-ve-umutsuz-dosyalar)

## Hedefler

Bunlar tasarım belgesinde, ilgili bölüm yazılmadan önce ya da yazılırken kondu. İlk üçü tutmasaydı 1.0
sürümü çıkmayacaktı.

| Hedef | İstenen | Ölçülen | |
|---|---|---|---|
| Doğru olmayan sonuca DOĞRULANDI denmesi | 0 | 0 | tuttu |
| PNG, 1 çöp, dosya birebir geri gelir | %99 | 576'da 576 | tuttu |
| PNG, 2 çöp | %99 | 576'da 576 | tuttu |
| PNG, 3 çöp | %60 | 576'da 514 (%89) | tuttu |
| JPEG, 1 çöp, resmin %95'i doğru | %90 | 174'te 161 (%93) | tuttu |
| JPEG, 3 çöp | %75 | 174'te 137 (%79) | tuttu, ama ikinci kümede yalnızca 87'de 65 |
| JPEG, 10 çöp | %50 | 174'te 63 (%36) | **tutmadı**; fotoğraflarda 51'de 28 |
| BMP'ye çevrilmiş fotoğraf, 1 / 3 / 10 çöp | %95 / 85 / 40 | %99 / 99 / 91 | tuttu |
| GIF'e çevrilmiş fotoğraf, 1 / 3 / 10 çöp | %95 / 75 / 35 | %100 / 99 / 88 | tuttu |
| Gerçek GIF, 1 / 3 çöp | %90 / 55 | %99 / 94 | tuttu |
| Sağlam dosyanın değişmesi | 0 | 1.347'de 0 | tuttu; 4 dosyanın sonundaki fazla baytlar silindi |

## PNG

**Birebir** geri gelen dosyalar sayıldı, bunu sağlama toplamları kanıtlar. İlk küme,
`C:/Windows/SystemApps` altındaki 5 KB-2 MB arası PNG'lerden rastgele seçildi; çoğu simgedir. Dosya başına
tek işlem.

| Çöp sayısı | Küme | Rastgele bayt | Tek bayt tekrarı | Desen tekrarı |
|---|---|---|---|---|
| 1 | ilk | 92/92 | 92/92 | 92/92 |
|   | ikinci | 100/100 | 100/100 | 100/100 |
| 2 | ilk | 92/92 | 92/92 | 92/92 |
|   | ikinci | 100/100 | 100/100 | 100/100 |
| 3 | ilk | 68/92 | 87/92 | 80/92 |
|   | ikinci | 84/100 | 99/100 | 96/100 |
| 4 | ilk | 10/27 | 24/27 | 22/27 |
| 6 | ilk | 5/27 | 22/27 | 22/27 |
| 10 | ilk | 2/27 | 18/27 | 18/27 |
|   | ikinci | 3/30 | 25/30 | 22/30 |

Kendini tekrar eden çöp çok daha sık bulunur, çünkü sıkıştırılmış veri neredeyse hiç kendini tekrar etmez.
Baytların ne olduğu önemli değildir. Çok sayıda rastgele çöp nadiren tamamen çözülür, çünkü her birinin yeri
tek tek doğru olmalıdır.

`C:/Windows/Web` altından sekiz fotoğraf, en çok 420 piksellik PNG'ye çevrilmiş (yaklaşık 100 KB, tek parça,
seed 2, 8 işlem):

| Çöp sayısı | Rastgele bayt | Tek bayt tekrarı | Desen tekrarı |
|---|---|---|---|
| 3 | 8/8 | 8/8 | 7/8 |
| 6 | 1/8 | 8/8 | 8/8 |
| 10 | 2/8 | 8/8 | 7/8 |

Üç çöpe kadar dosyaların yarısı 0,1 saniyede bitti. On çöpte ilk kümenin yarısı 34 saniyeden uzun sürdü;
çözülemeyen dosyalar 60 saniyenin tamamını kullanır.

## JPEG

Bir JPEG nadiren birebir geri gelir, çünkü çöpün yanındaki birkaç küçük blok farklı kalır. Bu yüzden **resminin
en az %95'i doğru** olan dosyalar sayıldı; ayraç içinde bütün resimlerin ortalama ne kadarının doğru olduğu
yazıyor. Dosya başına 8 işlem.

| Çöp sayısı | 700 piksellik 17 fotoğraf | 20-500 KB'lık 12 başka dosya | İkinci küme, 29 dosya |
|---|---|---|---|
| 1 | 49/51 (%99) | 33/36 (%96) | 79/87 (%96) |
| 3 | 43/51 (%94) | 29/36 (%92) | 65/87 (%86) |
| 10 | 28/51 (%82) | 13/36 (%62) | 22/87 (%57) |

Dosyalar tek tek çalışınca bir çöplü 12 başka dosyanın yarısı 4 saniyede bitti. Tablodaki gibi ikisi aynı anda
çalışınca ortanca süre bir, üç ve on çöpte 6, 10 ve 15 saniyeydi.

Küçük bir dosyada on çöp olunca birkaçı aynı satıra düşer ve onları birbirinden ayıracak bir şey
kalmaz. Çizgili ya da küçük yazılı çizimler fotoğraflardan kötü sonuç verir.

Hangi sonuca güvenmeli? Bütün kümelerde bir çöpte 160 sonuç AÇILIYOR aldı ve 157'si doğruydu, üç çöpte 140'ın 135'i. On
çöpte bu ancak 76'nın 58'iydi. KISMİ alan 146 sonucun yalnızca 12'si doğruydu.

## GIF ve BMP

Burada da resminin en az %95'i doğru olan dosyalar sayıldı. Fotoğraflar ve ikinci küme en çok 420 piksellik
dosyalara çevrildi. Gerçek GIF'ler kurulu programlardandır, çoğu küçük çizim ve animasyondur. Dosya başına
tek işlem.

| Çöp sayısı | 34 fotoğraf, BMP | İkinci küme, BMP | 34 fotoğraf, GIF | İkinci küme, GIF | Üçüncü küme, GIF | 23 gerçek GIF |
|---|---|---|---|---|---|---|
| 1 | 101/102 (%100) | 88/90 (%100) | 102/102 (%100) | 90/90 (%100) | 90/90 (%100) | 68/69 (%98) |
| 3 | 101/102 (%100) | 88/90 (%99) | 101/102 (%99) | 88/90 (%98) | 86/90 (%95) | 65/69 (%97) |
| 10 | 93/102 (%99) | 76/90 (%94) | 90/102 (%90) | 76/90 (%87) | 63/90 (%78) | 48/69 (%78) |

On çöpte ortanca süre BMP'de 2, GIF'te kümeye göre 2-7 saniyeydi; daha az çöpte iki saniyenin altındaydı.
Çözülemeyen GIF'ler 60 saniyenin tamamını kullanabilir.

Hangi sonuca güvenmeli? AÇILIYOR alan GIF'lerden bir çöpte 351'in 350'si, üç çöpte 341'in 338'i, on çöpte 291'in
271'i doğruydu. BMP'de bunlar 187'nin hepsi, 190'ın 189'u ve 191'in 169'uydu.

## Başlıkta üstüne yazılmış baytlar

Burada hiçbir şey eklenmedi; piksellerin önündeki bir ya da iki baytın yerine başka bayt yazıldı, renkler dışında
herhangi bir yerde. Onarımdan sonra resminin en az %95'i doğru olan dosyalar sayıldı.

| Tür | 1 bayt, 0.13.0 sürümü | 1 bayt | 2 bayt | 1 bayt, NeedFix'in denemeleri için üretilmemiş dosyalar |
|---|---|---|---|---|
| PNG | 200/200 | 200/200 | 183/200 | 210/210 (ikinci küme) |
| BMP | 117/200 | 199/200 | 189/200 | |
| GIF | 77/200 | 178/200 | 157/200 | 143/161 (gerçek GIF'ler) |
| JPEG | 135/200 | 193/200 | 190/200 | **94/210** (ikinci küme) |

İlk üç sütun, Pillow'un en çok 300 piksel olarak kaydettiği 20 fotoğraftır. JPEG'de yanıltıcıdır: Pillow
standardın önerdiği tabloları kullanır, NeedFix de onları bilir. Birçok program ise her resim için kendi tablosunu
hesaplar. Böyle bir tabloda bir bayt yanlışsa orada ne yazdığını hiçbir şey söylemez: son sütunda onarılamayan 116
dosyanın 113'ünde yanlış bayt böyle bir tablodaydı. Başlığın öteki yerlerindeki 39 yanlış bayttan
36'sı düzeldi.

## Onarım ekranıyla

İnsanın yerine bir program geçti: yanlış olan ilk yeri aradı, orayı kabaca gösterdi ve çevresi en düzgün görünen
adayı seçti (`tools/try_screen.py`). Özgün resmi biliyordu. Sen bilmeyeceğin için daha düşük oran bekle. NeedFix
önce 20 saniye kendi başına denedi.

| Dosyalar | Çöp sayısı | Yardımsız doğru | Ekranla doğru | Dosya başına tıklama | Tıklamadan sonra bekleme |
|---|---|---|---|---|---|
| 12 fotoğraf, 420 piksellik PNG | 10 | 25/36 | 27/36 | 1,6 | 1,4 sn |
| 12 başka JPEG, 20-500 KB | 3 | 22/36 | 34/36 | 0,8 | 3,4 sn |
| Aynı JPEG'ler | 10 | 5/36 | 29/36 | 3,5 | 2,6 sn |
| 10 fotoğraf, 700 piksellik JPEG | 10 | 14/30 | 23/30 | 4,6 | 3,0 sn |
| 34 fotoğraf, 420 piksellik BMP | 10 | 98/102 | 101/102 | 0,1 | 4,7 sn |
| 34 fotoğraf, 420 piksellik GIF | 10 | 89/102 | 90/102 | 0,4 | 2,9 sn |
| 23 gerçek GIF | 3 | 64/69 | 68/69 | 0,1 | 0,7 sn |
| Aynı GIF'ler | 10 | 48/69 | 51/69 | 0,7 | 0,8 sn |

## Türü tanıma

`C:/Windows/SystemApps` altındaki 5 KB-2 MB arası bütün görseller, on çöp ve bozuk başlıkla:

| Tür | Rastgele bayt | Tek bayt tekrarı | Desen tekrarı |
|---|---|---|---|
| PNG | 493/493 | 493/493 | 493/493 |
| JPEG | 20/20 | 20/20 | 20/20 |
| GIF | 8/8 | 8/8 | 8/8 |
| BMP | 1/1 | 1/1 | 1/1 |

Resim olmayan 3.251 dosyanın (program, yazı tipi, arşiv, belge) hiçbiri resim sanılmadı.

## Sağlam dosyalar ve umutsuz dosyalar

Kurulu programlardan 1.347 sağlam dosya `repair` ile denendi: 602 PNG, 496 JPEG, 221 GIF ve 28 BMP. 1.343'ü bayt
bayt aynı kaldı. Dördünde resmin bitişinden sonra bir şey vardı; yalnızca o çıktıya alınmadı ve bildirildi.

Her türden 20.000 küçük dosya gelişigüzel bozuldu (`tools/fuzz_repair.py`): bir ile beş yerde, çoğu dosyanın
parçalarının başladığı yerlerin yakınında, baytlar eklendi, üstüne yazıldı ya da kesildi. Hiçbirinde NeedFix
çökmedi ve hiçbirine yanlışlıkla DOĞRULANDI denmedi.
