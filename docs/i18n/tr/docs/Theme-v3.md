# Görsel tipografi deneme kılavuzu

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [English](../../en/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Deutsch](../../de/docs/Theme-v3.md) · [Français](../../fr/docs/Theme-v3.md) · [Español](../../es/docs/Theme-v3.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v3.md) · [Italiano](../../it/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Bahasa Indonesia](../../id/docs/Theme-v3.md) · [Tiếng Việt](../../vi/docs/Theme-v3.md) · [Polski](../../pl/docs/Theme-v3.md)

> Makine çevirisi. Çince asıl metne bakın.

Lütfen birlikte kullanın [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) ve [Tema Düzenleyici 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Resmi versiyon. Lütfen önceki deneme sürümlerini aynı sürüm numarasıyla manuel olarak güncelleyin.

1. Düzenleyiciye bir temayı içe aktarın veya bir ön ayardan başlayın ve yaratımınıza yeni bir ad verin. "Dizgi ve Kontroller"e tıklayın.
2. Genel bakış düzenini hızlı bir şekilde değiştirmek için "Performans Önceliği" veya "Çift Sütun İzleme" seçeneğini seçin. Konumları değiştirmek için iki izleme kartını sürükleyin. Cihaz bilgilerinin, performans modunun veya grafik kartının ve dahili ekranın özel bir satırına sürüklemek tüm satırı değiştirecektir. Ayrıca bir kart seçebilir ve onu taşımak için sağdaki düğmeleri kullanabilirsiniz.
3. "Tek sıra" seçilen izleme kartını bir sonraki satıra taşıyacaktır. Bitişik izleme satırları birleştirilebilir. Satır bölme işlemi yuvarlanmayı gerektirebilir. Genişlik kaydırıcısı yalnızca yan yana izleme kartları için geçerlidir. Ayar göreceli bir orandır ve ana program metnin minimum genişliğini koruyacaktır.
4. Aralığı, anahtarları ve eğri kontrol noktası şekillerini ayarlayın. Geri al, son 30 adıma kadar tutar. İptal, bu iletişim kutusundaki tüm değişiklikleri iptal edecektir. "Varsayılan" yalnızca düzenlemeyi ve genişliği sıfırlar; "Tümünü Geri Yükle" ayrıca aralığı ve kontrolleri de sıfırlar. Renk uyumu ve resimler etkilenmez.
5. Bitti'yi ve ardından "Tam Sayfa Önizleme"yi tıklayın. Soldaki şematik diyagram sırayı ayarlamak için kullanılır. Gerçek boyut bağımsız simülasyon penceresine tabidir. Fanları ve ayarları kontrol edin, önizlemeyi kapatın, JSON'u dışa aktarın. Bunu destekleyen QDeck → Tema ve renk eşleştirme ayarlarına aktarın.

## Biçim

Devral [v2 katmanı](Theme-v2.md) ve 2 MiB sınırı. Yalnızca tipografide veya kontrol görünümünde değişiklik olması durumunda tamsayı sürüm 3'e yükseltin. Layout.rows'da 4-6 boş olmayan satır bulunur. Cihaz, performans ve grafikler bir satırda yer alır. CPU, GPU ve bellek birleştirilebilir. Her tuş bir kez görünür. order.widths, üç monitör tuşunun her biri için 2 ile 5 arasında tamsayılar verir. Boşluk 4-22 mantıksal pikseldir, anahtar 0 daire, 1 yuvarlak kare ve 2 oyulmuş çizgidir ve işaretleyici 0 daire, 1 kare, 2 elmas ve 3 kar tanesidir. Bilinmeyen anahtarları ve eksik kartları reddedin. Tümünü geri yükleyip tamamladıktan sonra, v2 katmanlarla, v1 ise katmanlar olmadan dışa aktarılır.

Şu anda yalnızca genel bakış kartları dizgiyi desteklemektedir. Diğer sayfalar orijinal yapısını koruyor. Switch ve fan düğümleri ana program tarafından mantıkları değiştirilmeden çizilir. Tema paketinde herhangi bir kontrol enjeksiyonu, komut dosyası oluşturma, mutlak koordinatlar veya harici kaynak yükleme özellikleri yoktur.


## İfadeler ve durum

"Dizgi ve Kontroller → Durum İfadeleri"ni açın ve önce Ofis, Oyun, Öfkeli, Açma veya Kapatma'yı seçin. Yerel bir dosya seçmek için "Görüntüyü İçe Aktar"ı tıklayın veya açılır menüden mevcut bir karakter katmanını seçip "Katmanı Yeniden Kullan"ı tıklayın. Tek tek ayarladıktan sonra "İfadeyi kaydet → Bitti → Tam sayfa önizleme" seçeneğine tıklayın. Web'e yüklemeye gerek yok. Küçük boyutlarda, şeffaf arka plana sahip büyük avatarların kullanılması ve her pozda aynı merkezin tutulması önerilir.

- Performans modu PNG'yi veya 1-6 kare GIF'i destekler, 24 mantıksal piksel görüntüler, 160 milisaniyelik tek tip döngü aralığına sahiptir ve orijinal GIF gecikmesini korumaz. Yalnızca seçildiğinde, görünür olduğunda ve arayüz animasyonu etkinleştirildiğinde oynatılacaktır. Animasyon kapatıldıktan sonraki ilk kareyi görüntüler.
- Anahtar yalnızca 14 mantıksal piksel görüntüleyen statik görüntüleri destekler. Durum diyagramları gravürlerden önceliklidir. Hiçbir resim ayarlanmadığında kontrolün kendi şekli kullanılır.
- Dosya başına maksimum 4 MiB, GIF'ler için bir tarafta 512 ve PNG'ler için bir tarafta 2048. Ekstra uzun GIF'lerin önceden kısaltılması gerekir. Düzenleyici, kare kare çizim işlevi sağlamaz.
- Layout.faces, anahtar olarak PowerSaving, Game, HighPerformance, switch_on, switch_off'u kullanır. Değer, yalnızca tek bir kareyi değiştiren, kare başına 48 × 48 RGBA8888 piksel standart Base64 olan, boş olmayan bir kare dizisidir. Ana program yalnızca sabit uzunluktaki pikselleri okur ve GIF'lerin kodunu çözmez.



## Simgeleri ve gizli metni değiştirin

"Dizgi ve Kontroller → Simgeler ve Metin" girin. CPU, GPU ve bellek için sırasıyla "Orijinal simge + sağ dekorasyon", "Orijinal simgeyi karakterle değiştir" veya "Yalnızca orijinal simgeyi kullan" seçeneğini seçin. Başlığı gizlemek için işaretleyebilir ve adı görüntülemek için simgenin üzerine gelebilirsiniz. Değiştirilen görselde "Karakter ve Doku"ya karşılık gelen alan kullanılır, simge boyutu 24-42 mantıksal pikselle sınırlıdır ve opaklık minimum %50'dir. Resim eksikse yerleşik simgelere geri dönüş.

Kenar çubuğunu varsayılan olarak daraltmak ve yine de menü düğmesi aracılığıyla genişletmek için Kenar çubuğunda yalnızca simgeleri göster seçeneğini işaretleyin. Kenar çubuğu düzeni "Simgeler ve Açılır Pencereler" bölümünden değiştirilebilir. Performans modu yalnızca ifadeleri görüntülediğinde, seçilmemiş öğeler için ilk çerçeve görüntülenir ve eksik görüntüler için metin korunur. Alarmlar, sıcaklıklar, durumlar, değerler ve çalıştırma talimatları korunur. Simgeleri ve metni ayarlamak için Görüntü Modunu Kaydet'e ve ardından Son'a tıklamanız gerekir.

düzen.başlıklar cpu, gpu, bellek içermelidir. 0, 1 ve 2 sırasıyla yan yana, yedek ve orijinal simgelerdir ve 3 eklemek başlığın gizlenmesi anlamına gelir. nav_icons ve mode_icons, kenar çubuğunu ve performans düğmesi metnini kontrol eden Boole değerleridir. Eski tema değişmeden kalır.

## Seçim

İki uygulamayı da güncelleyin. Düzen bölümünde gezinme, ayarlar ve bölümlü düğmelerin seçimini ayarlayın. Fan profilleri performans simgelerini kullanır. Eski sürümler için varsayılan stili seçin ve yeni simgeleri kaldırın.

0 = Varsayılan · 1 = Dolgu · 2 = Kenarlık · 3 = Kapsül

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
