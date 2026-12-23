# Panduan uji coba tipografi visual

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [English](../../en/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Deutsch](../../de/docs/Theme-v3.md) · [Français](../../fr/docs/Theme-v3.md) · [Español](../../es/docs/Theme-v3.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v3.md) · [Italiano](../../it/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Türkçe](../../tr/docs/Theme-v3.md) · [Tiếng Việt](../../vi/docs/Theme-v3.md) · [Polski](../../pl/docs/Theme-v3.md)

> Terjemahan mesin. Lihat naskah asli bahasa Mandarin.

Silakan gunakan bersama-sama [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) dan [Editor Tema 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Versi resmi. Harap perbarui versi uji coba sebelumnya dengan nomor versi yang sama secara manual.

1. Impor tema di editor atau mulai dari preset dan beri nama baru pada kreasi Anda. Klik "Pengaturan Huruf dan Kontrol".
2. Pilih "Prioritas Kinerja" atau "Pemantauan Kolom Ganda" untuk mengganti tata letak ikhtisar dengan cepat. Seret kedua kartu pemantauan untuk bertukar posisi. Menyeret ke baris eksklusif informasi perangkat, mode kinerja, atau kartu grafis dan layar internal akan menukar seluruh baris. Anda juga dapat memilih kartu dan menggunakan tombol di sebelah kanan untuk memindahkannya.
3. "Baris tunggal" akan memindahkan kartu pemantauan yang dipilih ke baris berikutnya. Baris pemantauan yang berdekatan dapat digabungkan. Pemisahan baris mungkin memerlukan penggulungan. Penggeser lebar hanya berlaku untuk kartu pemantauan yang berdampingan. Pengaturannya adalah rasio relatif, dan program utama akan mempertahankan lebar minimum teks.
4. Sesuaikan jarak, sakelar, dan bentuk titik kontrol kurva. Undo mempertahankan hingga 30 langkah terakhir. Batal akan membuang semua modifikasi di kotak dialog ini. "Default" hanya mengatur ulang pengaturan dan lebar, dan "Pulihkan Semua" juga mengatur ulang jarak dan kontrol. Pencocokan warna dan ilustrasi tidak terpengaruh.
5. Klik Selesai, lalu klik "Pratinjau Halaman Penuh". Diagram skematik di sebelah kiri digunakan untuk mengatur urutan. Ukuran sebenarnya bergantung pada jendela simulasi independen. Periksa kipas dan pengaturan, matikan pratinjau, ekspor JSON. Impor ke pengaturan QDeck pendukung → Pencocokan tema dan warna.

## Format

Mewarisi [lapisan v2](Theme-v2.md) dan tutup 2 MiB. Hanya upgrade ke versi integer 3 jika ada perubahan pada tipografi atau tampilan kontrol. layout.rows memiliki 4–6 baris yang tidak kosong. Perangkat, kinerja, dan grafik menempati satu baris. CPU, GPU, dan memori dapat digabungkan. Setiap kunci muncul satu kali. layout.widths memberikan bilangan bulat dari 2–5 untuk masing-masing dari tiga tombol monitor. Jaraknya adalah 4–22 piksel logis, saklarnya adalah 0 lingkaran, 1 persegi bulat, dan 2 garis berukir, dan penandanya adalah 0 lingkaran, 1 persegi, 2 berlian, dan 3 kepingan salju. Tolak kunci yang tidak diketahui dan kartu yang hilang. Setelah memulihkan semua dan menyelesaikan, v2 diekspor dengan lapisan dan v1 diekspor tanpa lapisan.

Saat ini hanya kartu ikhtisar yang mendukung pengaturan huruf. Halaman lain mempertahankan struktur aslinya. Node saklar dan kipas digambar oleh program utama tanpa mengubah logikanya. Paket tema tidak memiliki injeksi kontrol, skrip, koordinat absolut, atau kemampuan memuat sumber daya eksternal.


## Ekspresi dan status

Buka "Pengaturan Huruf dan Kontrol → Status Emotikon" dan pertama-tama pilih Office, Game, Furious, Switch On atau Switch Off. Klik "Impor Gambar" untuk memilih file lokal, atau pilih lapisan karakter yang ada dari menu tarik-turun dan klik "Gunakan Kembali Lapisan". Setelah mengatur satu per satu, klik "Simpan emotikon → Selesai → Pratinjau halaman penuh". Tidak perlu mengunggah ke web. Dalam ukuran kecil, disarankan untuk menggunakan avatar besar dengan latar belakang transparan, dan menjaga pusat yang sama di setiap pose.

- Mode performa mendukung PNG atau GIF 1–6 bingkai, menampilkan 24 piksel logis, memiliki interval loop seragam 160 milidetik, dan tidak mempertahankan penundaan GIF asli. Itu hanya akan diputar ketika dipilih dan terlihat dan animasi antarmuka diaktifkan. Menampilkan frame pertama setelah mematikan animasi.
- Sakelar hanya mendukung gambar statis, menampilkan 14 piksel logis. Diagram keadaan lebih diutamakan daripada ukiran. Jika tidak ada gambar yang disetel, bentuk kontrolnya sendiri akan digunakan.
- Maksimum 4 MiB per file, 512 sisi untuk GIF dan 2048 sisi untuk PNG. GIF ekstra panjang perlu dipersingkat terlebih dahulu. Editor tidak menyediakan fungsionalitas menggambar bingkai demi bingkai.
- layout.faces menggunakan PowerSaving, Game, HighPerformance, switch_on, switch_off sebagai kunci. Nilai adalah susunan bingkai yang tidak kosong, hanya mengganti satu bingkai, Base64 standar 48 × 48 RGBA8888 piksel per bingkai. Program utama hanya membaca piksel dengan panjang tetap dan tidak memecahkan kode GIF.



## Ganti ikon dan teks tersembunyi

Masukkan "Pengaturan Huruf dan Kontrol → Ikon dan Teks". Pilih "Ikon asli + hiasan kanan", "Ganti ikon asli dengan karakter" atau "Gunakan ikon asli saja" untuk masing-masing CPU, GPU, dan memori. Anda dapat mencentang untuk menyembunyikan judul dan mengarahkan ikon untuk melihat nama. Gambar pengganti menggunakan area yang sesuai "Karakter dan Tekstur", ukuran ikon dibatasi hingga 24–42 piksel logis, dan opacity minimum 50%. Penggantian ke ikon bawaan jika gambar tidak ada.

Centang Tampilkan hanya ikon di sidebar untuk menutup sidebar secara default dan tetap memperluasnya melalui tombol menu. Pola sidebar dapat diubah di "Ikon dan Pop-up". Ketika mode performa hanya menampilkan ekspresi, bingkai pertama ditampilkan untuk item yang tidak dipilih, dan teks dipertahankan untuk gambar yang hilang. Alarm, suhu, status, nilai, dan instruksi pengoperasian dipertahankan. Untuk mengatur ikon dan teks, Anda perlu mengklik Simpan Mode Tampilan lalu klik Selesai.

layout.headers harus berisi cpu, GPU, memori. 0, 1, dan 2 masing-masing merupakan ikon bersebelahan, pengganti, dan asli, dan menambahkan 3 berarti menyembunyikan judul. nav_icons dan mode_icons adalah nilai Boolean yang mengontrol teks sidebar dan tombol kinerja. Tema lama tetap tidak berubah.

## Pilihan

Perbarui kedua aplikasi. Di tata letak, atur sorotan navigasi, pengaturan, dan tombol bersegmen. Profil kipas memakai ikon performa. Untuk versi lama, gunakan gaya bawaan dan hapus ikon baru.

0 = Bawaan · 1 = Isian · 2 = Garis tepi · 3 = Kapsul

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
