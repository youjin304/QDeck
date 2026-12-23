# Panduan pembuatan tema lapisan

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> Terjemahan mesin. Lihat naskah asli bahasa Mandarin.

[Kode sumber QDeck 5.37](https://github.com/youjin304/QDeck) dengan [Kode sumber Editor Tema 1.1.0](https://github.com/youjin304/QDeckThemeEditor) Qdeck_theme_pack.py yang dibagikan. Versi program yang lebih lama di halaman unduh hanya mendukung v1.

1. Buka template di editor, isi nama, dan centang masing-masing warna terang dan gelap. Kedua mode berbagi satu set bahan transparan.
2. Masukkan "Karakter dan Tekstur", pilih area, dan impor PNG transparan. Mendukung keseluruhan gambar atau salah satu triptych gambar dengan lebar yang sama. Disarankan untuk menyiapkan setiap frame pada ukuran 320 × 320 piksel dengan sekitar 5% ruang kosong di semua sisi. Input hingga 32 MiB, 4096 per sisi, total 8 juta piksel.
3. Sesuaikan ukuran, perataan dan opacity dalam area dan klik Selesai. Area tanpa lapisan secara otomatis diciutkan. Perataan kiri dan kanan dalam area dengan lebar tetap mungkin memiliki efek yang sama. Lapisan ubin hanya mengatur periode dan transparansi. Gunakan "Ikon dan Pop-up" untuk menggantikan ikon kecil, dan disarankan untuk mempertahankan garis fungsional yang mudah diidentifikasi.
4. Tempatkan folder QDeck versi portabel QDeck 5.37 yang tepercaya di sebelah program editor. Seharusnya ada QDeck.exe di direktori. Klik "Pratinjau Halaman Penuh" untuk beralih di antara enam halaman, periksa arahkan kursor, tekan dan jendela pop-up. Pratinjau dimulai dengan --sim dan konfigurasi sementara terpisah, yang membersihkan direktori sementara QDeckPreview-* setelah ditutup. Kartu kecil di editor menampilkan pencocokan warna dan gambar mini, dan tata letak akhir dapat dilihat pratinjau satu halaman penuh.
5. Ekspor JSON dan impor di Pengaturan QDeck → Pencocokan Tema dan Warna. Simpan aset proyek PNG asli. Untuk menggunakan versi yang lebih lama, ekspor v1 setelah menghapus semua lapisan. Ilustrasi pihak ketiga memerlukan konfirmasi otorisasi terpisah.

## Konvensi data

v2 mewarisi nama, terang, gelap, ikon, dan gaya v1, menetapkan versi ke bilangan bulat 2 dan menambahkan objek lapisan. Tombolnya terbatas pada rel, cpu, GPU, memori, kipas, keyboard, riwayat, pengaturan, bantuan, popup, dan ubin, yang pada gilirannya berhubungan dengan navigasi, tiga kartu ikhtisar, kipas, keyboard, riwayat, pengaturan, deskripsi, kotak pesan, dan ubin latar belakang. Setiap item harus berisi empat bidang berikut.

|Bidang|kendala|
|---|---|
|image|160 × 160 RGBA8888, baris demi baris dimulai dari kiri atas, tidak ada header file, standar Base64, tidak dapat sepenuhnya transparan|
|size|Bilangan bulat 20–200, satuannya adalah piksel logis, dibatasi oleh ruang kontrol yang tersedia|
|opacity|Bilangan bulat 1–100, menyusun aktual hingga 13%|
|align|Bilangan bulat 0 kiri, 1 tengah, 2 kanan, ubin diabaikan|

File dapat berukuran hingga 256 KiB untuk v1 dan 2 MiB untuk v2. QPixmap dihasilkan di memori setelah verifikasi piksel dengan panjang tetap. Tema tidak menerima skrip, jalur eksternal, atau QSS khusus. Impor yang tidak valid ditolak dan item yang rusak dalam konfigurasi dilewati. V2 tanpa ubin menggunakan pola titik. Efek pemilihan navigasi diwarisi secara dinamis, dan pengatur waktu animasi tidak dibuat untuk materi statis. Tombol sistem jendela, tata letak sewenang-wenang, kisi sembilan persegi, dan peta negara bagian belum tersedia.

Program utama menyiapkan dependensi sesuai dengan dokumen/pengembangan gudang dan konstruksi.md dan mengeksekusi python -m PyInstaller qdeck_520.spec. Editor menginstal persyaratan.txt menurut README dan menjalankan python -m PyInstaller QDeckThemeEditor.spec. Jalankan python -m unittest discover -s test di dua gudang masing-masing.
