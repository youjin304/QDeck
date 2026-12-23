# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [English](en.md) · [日本語](ja.md) · [한국어](ko.md) · [Deutsch](de.md) · [Français](fr.md) · [Español](es.md) · [Português (Brasil)](pt-BR.md) · [Italiano](it.md) · [Русский](ru.md) · [Türkçe](tr.md) · [Tiếng Việt](vi.md) · [Polski](pl.md)

> Terjemahan mesin. Lihat naskah asli bahasa Mandarin.


Pilih bahasa antarmuka di "Pengaturan → Tampilan & Teks → Bahasa". Saat menyalin tampilan, daftar akan menampilkan kecepatan refresh sinyal, resolusi desktop, dan pembagian pengaturan kecepatan refresh masing-masing layar. Untuk menyesuaikan satu per satu, pilih ekstensi dengan Win + P.

Versi kode sumber saat ini adalah **QDeck 5.37**。[Tipografi, ikon dan emotikon status v3](id/docs/Theme-v3.md) · [Panduan Pembuatan dan Kompatibilitas Tema Lapisan](id/docs/Theme-v2.md) · Versi pada halaman download tunduk pada tanda Rilis.

**Konsol Pihak Ketiga Quanta Notebook · Windows x64**

Lihat suhu dan kecepatan kipas, edit kurva kipas, dan alihkan kecepatan performa. QDeck menampilkan opsi kartu grafis dan pencahayaan berdasarkan kemampuan firmware dan mendukung ekspor CSV dan laporan diagnostik.

[Unduh versi terbaru](https://github.com/youjin304/QDeck/releases/latest) · [Perbarui catatan](https://github.com/youjin304/QDeck/releases) · [Pertanyaan umpan balik](https://github.com/youjin304/QDeck/issues)

## penggunaan pertama kali

1. **Versi instalasi**lari `QDeckSetup.exe`, ikuti petunjuk untuk memilih lokasi instalasi.**Versi portabel**Dekompresi lengkap `portable.zip`, jalankan `QDeck.exe`。
2. Buka "Ikhtisar → Detail Perangkat" untuk melihat model, versi firmware, dan fungsi yang teridentifikasi. Defaultnya adalah read-only ketika dimulai untuk pertama kalinya, dan kipas dijadwalkan oleh mesin aslinya.
3. Jika Anda perlu mengambil alih kipas angin, pertama-tama keluar dari alat penyesuaian kecepatan lainnya, lalu buka "Kipas → Penjadwalan Kipas" dan pilih "Ikuti Kurva". Jika tidak bisa diaktifkan, cek hasil pengecekan di halaman ini.

Kedua distribusi tersebut mencakup Python, Qt, samplers dan `ec-probe`. Tidak perlu menginstal NBFC tambahan, menentukan jalur instalasi, atau melakukan pra-instal ControlCenter asli. Beberapa operasi memerlukan hak administrator.

Untuk versi terinstal, Anda dapat memeriksa dan menginstal pembaruan di "Pengaturan → Tentang QDeck". Untuk versi portabel, silakan keluar dari program baki dan unzip versi baru sepenuhnya.[Pemecahan masalah saat startup](id/docs/开机自启.md)

### Manajemen periferal dan keyboard

1. Buka "Periferal → Manajemen Keyboard". Mungkin terdapat beberapa antarmuka untuk keyboard yang sama, dan penerima mouse juga dapat disertakan dalam kandidat eksternal.
2. Klik "Nonaktifkan keyboard internal", pertahankan QDeck di latar depan, dan tekan F8 dengan keyboard eksternal dalam waktu 20 detik. Hanya keyboard eksternal yang dikenali yang dapat lolos verifikasi. Perangkat yang mendukung penonaktifan sementara akan menampilkan "Pulihkan keyboard internal".
3. Klik Pulihkan, atau cabut keyboard atau receiver yang baru diverifikasi. Ia akan tetap memantau setelah baki ditarik kembali, dan juga akan mencoba memulihkan saat keluar. Jika penerima masih online setelah keyboard nirkabel dimatikan, harap pulihkan secara manual. Harap simpan input normal ketika pengenalan perangkat tidak jelas dan sistem tidak mendukung penonaktifan. Jika pemulihan tidak dikonfirmasi, aktifkan keyboard di Pengelola Perangkat atau mulai ulang.
4. "Bersihkan selama 60 detik" menangguhkan semua input keyboard normal dan mouse masih dapat digunakan. Anda dapat mengklik "Akhiri Pembersihan" untuk melanjutkan terlebih dahulu. Beberapa kombinasi kunci keamanan sistem dan tombol Fn perangkat keras mungkin masih berfungsi.

5.36.8 Menambahkan entri filter eksperimental untuk keyboard internal 911X. Itu hanya dilengkapi dengan perangkat keras yang cocok dan lingkungan Intersepsi yang diinstal secara terpisah. Keyboard eksternal masih diperlukan untuk verifikasi. Paket instalasi tidak berisi driver. lihat [Ulasan Papan Ketik 911X](id/docs/911X键盘评估.md)。

### Topik

Impor file tema di "Pengaturan → Pencocokan Tema dan Warna". Untuk membuat dan berbagi tema, silakan gunakan yang independen [Editor tema QDeck](https://github.com/youjin304/QDeckThemeEditor). Lihat [Panduan pembuatan tema, contoh dan daftar ikon](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### membaca memori

Warna biru pada ikhtisar mewakili memori fisik dan kuning mewakili file halaman Windows. Lebar kedua bagian dialokasikan sesuai dengan kapasitasnya masing-masing, dan bagian yang lebih gelap dan lebih terang menunjukkan bekas dan sisa. Kedua item tersebut dihitung secara terpisah, dan penggunaan file halaman tidak sama dengan jumlah pengiriman sistem. Teal mewakili memori video khusus. Arahkan kursor ke label, bacaan, atau bilah warna untuk melihat detailnya.

### Pembacaan kurva

Garis biru dan hijau pada ikhtisar menunjukkan masing-masing 48 sampel suhu terbaru dari CPU dan GPU, dengan data terbaru di sisi kanan. Kedua grafik tersebut masing-masing diskalakan berdasarkan rentang suhu. Gerakkan mouse Anda ke atas grafik untuk melihat waktu pengambilan sampel, suhu, dan kecepatan kipas yang diukur. Halaman penggemar melayang untuk menampilkan persentase kecepatan target yang sesuai dengan suhu, dan nilai titik kontrol ditampilkan secara bersamaan saat menyeret.

Secara default, proses pengambilan sampel latar belakang meminta Windows untuk membersihkan set kerja setelah pengambilan sampel ketiga selesai. Frekuensi pengambilan sampel dan spesifikasi kartu grafis tetap tidak berubah, dan halaman memori dapat dimuat ulang sesuai kebutuhan. Jika Anda ingin mematikan perilaku ini, harap centang "Pertahankan set kerja saat proses pengambilan sampel dimulai" di "Pengaturan → Penggunaan Memori" dan mulai ulang.

### Antarmuka operasi cepat

tekan `Ctrl+K` Fungsi pencarian mendukung memasukkan "kartu grafis" atau `xk`, tekan Enter untuk membuka halaman. Jendela kecil ditetapkan pada piksel logis 1120 × 670, dan akan secara otomatis menyusut dan mempertahankan pengguliran ketika area kerja tidak mencukupi. tekan `F11` Untuk beralih ke layar penuh, tekan `Esc` Kembali ke jendela kecil. Anda dapat mematikan pembesaran navigasi secara terpisah di "Pengaturan → Tema dan Warna", atau mematikan animasi antarmuka.

## Fungsi apa yang dapat saya gunakan di komputer saya?

QDeck membaca SKU dan versi protokol yang dikembalikan oleh firmware Quanta, lalu menggabungkannya dengan fungsi penilaian konfigurasi merek. Merek yang berbeda mungkin menggunakan firmware yang sama, dan model dengan nama yang sama mungkin memiliki motherboard yang berbeda. Silakan lihat "Rincian Perangkat" dan hasil pembacaan ulang yang sebenarnya.

| Fungsi | Ruang lingkup dukungan |
| --- | --- |
| Suhu dan kecepatan | Pembacaan firmware digunakan terlebih dahulu. Pemantauan sistem tetap tersedia ketika kemampuan firmware tidak dapat dikonfirmasi. |
| Penyesuaian kecepatan kipas asli | Diakui `0x30–0x3F` Seri ini diaktifkan melalui pemeriksaan protokol dan hak kontrol, serta mendukung tata letak kipas ganda dan tiga kipas. |
| Daftarkan kontrol kecepatan | Cadangan saluran independen untuk beberapa firmware lama yang tidak memiliki antarmuka kontrol kecepatan asli. Ada file yang sesuai untuk Thor 911X dan Shenzhou S8, dan kontrol serta pengembalian S8 masih perlu diverifikasi oleh mesin sebenarnya. |
| Modus kinerja | Solusi daya Windows yang dapat diganti untuk kantor, bermain game, dan bersenang-senang. Tautan firmware harus diaktifkan secara terpisah dan lolos verifikasi. Batasan konsumsi daya dapat bervariasi antar platform. |
| Mode kartu grafis | Perangkat yang didukung dapat mendeteksi jalur yang tersedia di "Ikhtisar → Mode Grafik". Sebelum beralih, simpan pekerjaan Anda, keluar dari program yang menggunakan layar independen, dan putuskan sambungan monitor eksternal. Ikuti petunjuk untuk memulai ulang dan menguji ulang. |
| Periferal dan pencahayaan | Mendukung touchpad, kamera internal, dan tombol pintasan. Keyboard, logo, dan lampu belakang dikenali secara terpisah, dan kecerahan serta efek pencahayaan hanya digunakan untuk pratinjau. 911X dan S8 menonaktifkan kontrol lampu perangkat lunak. |

Deteksi mode kartu grafis akan memperbarui status firmware pada beberapa mesin dan hanya akan dijalankan setelah konfirmasi manual. Identifikasi model mesin dilakukan melalui perbandingan offline, dan tidak ada jaminan bahwa kontrol perangkat keras semua mesin dengan cetakan yang sama telah diverifikasi.

## Cara melaporkan masalah

- **model baru**　Ekspor paket adaptasi di "Ikhtisar → Detail Perangkat" dan tunjukkan merek, model lengkap, dan fungsi yang diharapkan.
- **Suhu atau kecepatan tidak normal**　Ekspor CSV ke "Riwayat" dan tunjukkan waktu kejadian dan tingkat kinerja pada saat itu. Bacaan yang tidak diambil akan dikosongkan.
- **batas waktu EC**　Lihat rekaman pengambilan sampel di dekat kejadian di "Ikhtisar → Diagnosis EC → Pemutaran Kontrol Suhu". Ekspor laporan di "Pengaturan → Data & Diagnostik".

Anda dapat memberikan masukan melalui "Pengaturan → Tentang QDeck → Hubungi Penulis". Sebelum mengirimkan terbitan publik, harap periksa nama pengguna dan jalur lokal di lampiran.

## Dokumentasi teknis

[Identifikasi Platform dan Protokol Firmware](id/docs/固件协议.md) · [kurva kipas](id/docs/风扇曲线设计.md) · [Tingkat kinerja](id/docs/逆向记录.md) · [Mengembangkan dan membangun](id/docs/开发与构建.md)

QDeck dilisensikan di bawah lisensi MIT. Untuk lisensi komponen pihak ketiga, lihat [LICENSE](../../LICENSE)。
