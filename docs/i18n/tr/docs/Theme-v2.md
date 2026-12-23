# Katman teması oluşturma kılavuzu

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> Makine çevirisi. Çince asıl metne bakın.

[QDeck 5.37 kaynak kodu](https://github.com/youjin304/QDeck) ile [Tema Düzenleyicisi 1.1.0 kaynak kodu](https://github.com/youjin304/QDeckThemeEditor) qdeck_theme_pack.py paylaşıldı. İndirme sayfasındaki programın eski sürümü yalnızca v1'i desteklemektedir.

1. Şablonu düzenleyicide açın, adını girin ve sırasıyla açık ve koyu renkleri kontrol edin. Her iki mod da bir dizi şeffaf malzemeyi paylaşır.
2. "Karakterler ve Dokular" girin, bir alan seçin ve şeffaf bir PNG'yi içe aktarın. Resmin tamamını veya eşit genişlikte resimlerden oluşan üçlü bir parçayı destekler. Her karenin 320×320 piksel boyutunda, her tarafında yaklaşık %5 beyaz boşluk olacak şekilde hazırlanması tavsiye edilir. 32 MiB'ye kadar giriş, her tarafta 4096, toplam 8 milyon piksel.
3. Alanın boyutunu, hizalamasını ve opaklığını ayarlayın ve Bitti'ye tıklayın. Katmansız alanlar otomatik olarak daraltılır. Sabit genişlikte bir alanda sola ve sağa hizalama aynı etkiye sahip olabilir. Döşeme katmanı yalnızca dönemi ve şeffaflığı ayarlar. Küçük simgeleri değiştirmek için "Simgeler ve Açılır Pencereler"i kullanın; kolayca tanımlanabilen işlevsel ana hatların korunması önerilir.
4. Güvenilir QDeck 5.37 taşınabilir sürüm klasörü QDeck'i editör programının yanına yerleştirin. Dizinde QDeck.exe bulunmalıdır. Altı sayfa arasında geçiş yapmak, fareyle üzerine gelmeyi kontrol etmek, basmak ve açılır pencereleri açmak için "Tam Sayfa Önizleme"yi tıklayın. Önizleme --sim ile ve kapatıldıktan sonra QDeckPreview-* geçici dizinini temizleyen ayrı bir geçici konfigürasyonla başlatılır. Düzenleyicideki küçük kartlar, renk eşleşmesini ve küçük resimleri görüntüler ve son düzen, tam sayfa önizlemesine tabidir.
5. JSON'u dışa aktarın ve QDeck Ayarları → Tema ve Renk Eşleştirme'ye içe aktarın. Orijinal PNG proje varlıklarını koruyun. Daha eski bir sürümü kullanmak için tüm katmanları kaldırdıktan sonra v1'i dışa aktarın. Üçüncü taraf resimler ayrı bir yetkilendirme onayı gerektirir.

## Veri kuralı

v2, v1'in adını, açıklığını, koyuluğunu, simgelerini ve stilini devralır, sürümü 2 tamsayısına ayarlar ve bir katmanlar nesnesi ekler. Tuşlar ray, işlemci, gpu, bellek, fanlar, klavye, geçmiş, ayarlar, yardım, açılır pencere ve döşemeyle sınırlıdır; bunlar da navigasyona, üç genel bakış kartına, fanlara, klavyeye, geçmişe, ayarlara, açıklamaya, mesaj kutusuna ve arka plan döşemesine karşılık gelir. Her öğe tam olarak aşağıdaki dört alanı içermelidir.

|Alan|kısıtlama|
|---|---|
|image|160 × 160 RGBA8888, sol üstten başlayarak satır satır, dosya başlığı yok, standart Base64, tamamen şeffaf olamaz|
|size|Tamsayı 20–200, birim mantıksal pikseldir ve kontrolün kullanılabilir alanıyla sınırlıdır|
|opacity|Tamsayı 1–100, döşeme gerçek değeri %13'e kadar|
|align|Tamsayı 0 sol, 1 orta, 2 sağ, döşeme göz ardı edildi|

Dosyalar v1 için 256 KiB'ye ve v2 için 2 MiB'ye kadar olabilir. QPixmap, çıplak piksel sabit uzunluklu doğrulamanın ardından bellekte oluşturulur. Tema; komut dosyalarını, harici yolları veya özel QSS'yi kabul etmez. Geçersiz içe aktarmalar reddedilir ve yapılandırmadaki hasarlı öğeler atlanır. Döşemesiz v2 nokta desenlerini kullanır. Gezinme seçim efekti dinamik olarak devralınır ve animasyon zamanlayıcısı statik malzemeler için oluşturulmaz. Pencere sistemi düğmeleri, keyfi düzenler, dokuz kareli ızgara ve eyalet bazında haritalar henüz mevcut değil.

Ana program, depo docs/development ve Construction.md dosyasına göre bağımlılıkları hazırlar ve python -m PyInstaller qdeck_520.spec dosyasını çalıştırır. Düzenleyici, README'ye göre gereksinimleri.txt dosyasını yükler ve python -m PyInstaller QDeckThemeEditor.spec'i çalıştırır. Python -m Unittest Discover -s testlerini sırasıyla iki depoda çalıştırın.
