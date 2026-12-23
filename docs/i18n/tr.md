# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [English](en.md) · [日本語](ja.md) · [한국어](ko.md) · [Deutsch](de.md) · [Français](fr.md) · [Español](es.md) · [Português (Brasil)](pt-BR.md) · [Italiano](it.md) · [Русский](ru.md) · [Bahasa Indonesia](id.md) · [Tiếng Việt](vi.md) · [Polski](pl.md)

> Makine çevirisi. Çince asıl metne bakın.


"Ayarlar → Ekran ve Metin → Dil" bölümünde arayüz dilini seçin. Bir ekranı kopyalarken, listede sırasıyla her ekranın sinyal yenileme hızı, masaüstü çözünürlüğü ve yenileme hızı ayarı paylaşımı görüntülenir. Bireysel olarak ayarlamak için uzantıyı Win + P ile seçin.

Geçerli kaynak kodu sürümü: **QDeck 5.37**。[Tipografi, simgeler ve durum ifadeleri v3](tr/docs/Theme-v3.md) · [Katman Teması Oluşturma ve Uyumluluk Kılavuzu](tr/docs/Theme-v2.md) · İndirme sayfasındaki sürüm Sürüm işaretine tabidir.

**Quanta Notebook Üçüncü Taraf Konsolu · Windows x64**

Sıcaklığı ve fan hızını görüntüleyin, fan eğrilerini düzenleyin ve performans viteslerini değiştirin. QDeck, grafik kartı ve aydınlatma seçeneklerini ürün yazılımı yeteneklerine göre görüntüler ve CSV'nin ve teşhis raporlarının dışa aktarılmasını destekler.

[En son sürümü indirin](https://github.com/youjin304/QDeck/releases/latest) · [Kaydı güncelle](https://github.com/youjin304/QDeck/releases) · [Geri bildirim sorusu](https://github.com/youjin304/QDeck/issues)

## ilk kez kullanım

1. **Kurulum sürümü**koşmak `QDeckSetup.exe`, kurulum konumunu seçmek için talimatları izleyin.**Taşınabilir versiyon**Komple dekompresyon `portable.zip`, çalıştır `QDeck.exe`。
2. Modeli, donanım yazılımı sürümünü ve tanımlanan işlevleri görüntülemek için "Genel Bakış → Cihaz Ayrıntıları"nı açın. İlk kez başlatıldığında varsayılan salt okunurdur ve fanlar orijinal makine tarafından programlanır.
3. Fanı devralmanız gerekiyorsa, önce diğer hız ayarlama araçlarından çıkın, ardından "Fan → Fan Planlama" seçeneğine gidin ve "Eğriyi Takip Et" seçeneğini seçin. Etkinleştirilemiyorsa bu sayfadaki kontrol sonuçlarını kontrol edin.

Her iki dağıtım da Python, Qt, örnekleyiciler ve `ec-probe`. Ek bir NBFC kurmanıza, bir kurulum yolu belirtmenize veya orijinal ControlCenter'ı önceden kurmanıza gerek yoktur. Bazı işlemler yönetici ayrıcalıkları gerektirir.

Kurulu sürüm için güncellemeleri "Ayarlar → QDeck Hakkında" kısmından kontrol edip yükleyebilirsiniz. Taşınabilir sürüm için lütfen tepsi programından çıkın ve yeni sürümün sıkıştırmasını tamamen açın.[Başlangıçta sorun giderme](tr/docs/开机自启.md)

### Çevre birimi ve klavye yönetimi

1. "Çevre Birimleri → Klavye Yönetimi"ni açın. Aynı klavye için birden fazla arayüz olabileceği gibi, harici adaylar arasında fare alıcısı da yer alabiliyor.
2. "Yerleşik klavyeyi devre dışı bırak" seçeneğini tıklayın, QDeck'i ön planda tutun ve 20 saniye içinde harici bir klavyeyle F8 tuşuna basın. Yalnızca tanınan harici klavyeler doğrulamayı geçebilir. Geçici devre dışı bırakmayı destekleyen cihazlarda "Yerleşik klavyeyi geri yükle" mesajı görüntülenir.
3. Geri Yükle'ye tıklayın veya yeni doğrulanan klavyenin veya alıcının fişini çekin. Tepsiyi geri çektikten sonra da izlemeye devam edecek ve çıkarken de geri yüklemeye çalışacaktır. Kablosuz klavye kapatıldıktan sonra alıcı hala çevrimiçiyse lütfen manuel olarak geri yükleyin. Cihaz tanıma net olmadığında ve sistem devre dışı bırakmayı desteklemediğinde lütfen normal girişi koruyun. Kurtarma işlemi onaylanmazsa Aygıt Yöneticisi'nde klavyeyi etkinleştirin veya yeniden başlatın.
4. "60 saniye boyunca temizle", tüm normal klavye girişini askıya alır ve fare hâlâ kullanılabilir. Önceden devam etmek için "Temizliği Sonlandır"ı tıklayabilirsiniz. Bazı sistem güvenlik anahtarı birleşimleri ve donanım Fn tuşları çalışmaya devam edebilir.

5.36.8 911X yerleşik klavye için deneysel filtre girişi eklendi. Yalnızca eşleşen donanım ve ayrı olarak kurulmuş bir Interception ortamı ile sağlanır. Doğrulama için yine de harici bir klavye gereklidir. Kurulum paketi sürücüleri içermiyor. görmek [911X Klavye İncelemesi](tr/docs/911X键盘评估.md)。

### Konu

Tema dosyasını "Ayarlar → Tema ve Renk Eşleştirme" bölümünden içe aktarın. Tema oluşturmak ve paylaşmak için lütfen bağımsız bir [QDeck tema düzenleyicisi](https://github.com/youjin304/QDeckThemeEditor). Bkz. [Tema oluşturma kılavuzu, örnekler ve simge listesi](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### hafıza okuma

Genel bakışta mavi, fiziksel belleği, sarı ise Windows sayfa dosyasını temsil eder. İki bölümün genişliği kapasitelerine göre tahsis edilmiş olup, koyu ve açık bölümler kullanılan ve kalanları göstermektedir. İki öğe ayrı ayrı hesaplanır ve sayfa dosyası kullanımı sistem gönderim miktarına eşit değildir. Deniz mavisi özel video belleğini temsil eder. Ayrıntıları görmek için etiketin, okumanın veya renk çubuğunun üzerine gelin.

### Eğri okuma

Genel bakışın mavi ve yeşil çizgileri sırasıyla CPU ve GPU'nun en son 48 sıcaklık örneğini gösterir ve en son veriler sağ taraftadır. Her iki grafiğin her biri sıcaklık aralığına göre ölçeklendirilmiştir. Örnekleme süresini, sıcaklığı ve ölçülen fan hızını görüntülemek için farenizi grafiğin üzerine getirin. Fan sayfası, sıcaklığa karşılık gelen hedef hız yüzdesini görüntülemek için gezinir ve sürükleme sırasında aynı anda kontrol noktası değeri görüntülenir.

Varsayılan olarak, arka planda örnekleme işlemi, Windows'tan üçüncü örnekleme tamamlandıktan sonra çalışma kümesini temizlemesini ister. Örnekleme frekansı ve grafik kartı özellikleri değişmeden kalır ve gerektiğinde bellek sayfaları yeniden yüklenebilir. Bu davranışı kapatmak istiyorsanız lütfen "Ayarlar → Bellek Kullanımı" bölümünde "Örnekleme işlemi başlatıldığında çalışma setini koru" seçeneğini işaretleyin ve yeniden başlatın.

### Arayüz hızlı çalışma

basın `Ctrl+K` Arama işlevi "grafik kartı" veya "grafik kartı" girilmesini destekler `xk`, sayfayı açmak için Enter tuşuna basın. Küçük pencere 1120 × 670 mantıksal piksele sabitlenmiştir ve çalışma alanı yetersiz olduğunda otomatik olarak küçülür ve kaydırmayı korur. basın `F11` Tam ekrana geçmek için tuşuna basın. `Esc` Küçük pencereye dönün. Gezinme büyütmeyi "Ayarlar → Tema ve Renk Rengi" bölümünde ayrı olarak kapatabilir veya arayüz animasyonlarını kapatabilirsiniz.

## Bilgisayarımda hangi işlevleri kullanabilirim?

QDeck, Quanta ürün yazılımı tarafından döndürülen SKU'yu ve protokol sürümünü okur ve ardından bunu marka yapılandırma değerlendirme işleviyle birleştirir. Farklı markalar aynı ürün yazılımını kullanabilir ve aynı adı taşıyan modellerin anakartları farklı olabilir. Lütfen "Cihaz Ayrıntıları"na ve gerçek tekrarlama sonuçlarına bakın.

| İşlev | Destek kapsamı |
| --- | --- |
| Sıcaklık ve hız | İlk olarak bellenim okumaları kullanılır. Ürün yazılımı yetenekleri doğrulanamadığında sistem izleme kullanılabilir durumda kalır. |
| Orijinal fan hızı ayarı | Tanındı `0x30–0x3F` Seri, protokol ve kontrol hakları kontrolleriyle etkinleştirilir ve çift fanlı ve üç fanlı düzenleri destekler. |
| Hız kontrolünü kaydedin | Orijinal hız kontrol arayüzüne sahip olmayan bazı eski donanım yazılımları için bağımsız kanalları ayırın. Thor 911X ve Shenzhou S8 için karşılık gelen dosyalar mevcut ve S8'in kontrolü ve geri dönüşünün yine de gerçek makine tarafından doğrulanması gerekiyor. |
| Performans modu | Ofis, oyun ve çılgınlık için değiştirilebilir Windows güç çözümleri. Ürün yazılımı bağlantısının ayrı olarak etkinleştirilmesi ve doğrulamayı geçmesi gerekir. Güç tüketimi sınırları platformlar arasında değişiklik gösterebilir. |
| Grafik kartı modu | Desteklenen cihazlar "Genel Bakış → Grafik Modu"nda mevcut yolları tespit edebilir. Geçiş yapmadan önce çalışmanızı kaydedin, bağımsız ekranı kullanan programdan çıkın ve harici monitörün bağlantısını kesin. Yeniden başlatmak ve yeniden test etmek için talimatları izleyin. |
| Çevre birimleri ve aydınlatma | Dokunmatik yüzeyi, dahili kamerayı ve kısayol tuşlarını destekler. Klavye, logo ve arka lambalar bağımsız olarak tanınır ve parlaklık ve ışık efektleri yalnızca önizleme amacıyla kullanılır. 911X ve S8, yazılım ışık kontrolünü devre dışı bırakır. |

Grafik kartı modu tespiti, bazı makinelerde donanım yazılımı durumunu güncelleyecek ve yalnızca manuel onay sonrasında gerçekleştirilecektir. Makine modeli tanımlaması çevrimdışı karşılaştırma yoluyla yapılır ve aynı kalıba sahip tüm makinelerin donanım kontrollerinin doğrulandığı garantisi yoktur.

## Bir sorun nasıl bildirilir?

- **yeni model**　Uyarlama paketini "Genel Bakış → Cihaz Ayrıntıları" bölümünde dışa aktarın ve markayı, tam modeli ve beklenen işlevleri belirtin.
- **Anormal sıcaklık veya hız**　CSV'yi "Geçmiş"e aktarın ve oluşma zamanını ve o andaki performans düzeyini belirtin. Alınmayan okumalar boş bırakılacaktır.
- **EC zaman aşımı**　"Genel Bakış → EC Tanısı → Sıcaklık Kontrolü Oynatma" bölümünde olayın yakınındaki örnekleme kayıtlarını görüntüleyin. Raporu "Ayarlar → Veri ve Teşhis" bölümünde dışa aktarın.

"Ayarlar → QDeck Hakkında → Yazarla İletişime Geçin" yoluyla geri bildirimde bulunabilirsiniz. Herkese açık bir sorun göndermeden önce lütfen ekteki kullanıcı adını ve yerel yolu kontrol edin.

## Teknik dokümantasyon

[Platform Tanımlama ve Firmware Protokolü](tr/docs/固件协议.md) · [fan eğrisi](tr/docs/风扇曲线设计.md) · [Performans düzeyi](tr/docs/逆向记录.md) · [Geliştirin ve inşa edin](tr/docs/开发与构建.md)

QDeck, MIT lisansı altında lisanslanmıştır. Üçüncü taraf bileşen lisanslaması için bkz. [LICENSE](../../LICENSE)。
