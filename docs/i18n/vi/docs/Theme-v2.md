# Hướng dẫn tạo chủ đề lớp

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> Bản dịch máy. Xem bản gốc tiếng Trung.

[Mã nguồn QDeck 5.37](https://github.com/youjin304/QDeck) với [Mã nguồn Theme Editor 1.1.0](https://github.com/youjin304/QDeckThemeEditor) qdeck_theme_pack.py được chia sẻ. Phiên bản cũ hơn của chương trình trên trang tải xuống chỉ hỗ trợ v1.

1. Mở mẫu trong trình chỉnh sửa, điền tên và kiểm tra màu sáng và màu tối tương ứng. Cả hai chế độ đều dùng chung một bộ vật liệu trong suốt.
2. Nhập "Ký tự và họa tiết", chọn một khu vực và nhập PNG trong suốt. Hỗ trợ toàn bộ hình ảnh hoặc một trong ba bức ảnh có chiều rộng bằng nhau. Bạn nên chuẩn bị mỗi khung hình ở kích thước 320 × 320 pixel với khoảng 5% khoảng trắng ở tất cả các cạnh. Nhập tối đa 32 MiB, 4096 mỗi bên, tổng cộng 8 triệu pixel.
3. Điều chỉnh kích thước, căn chỉnh và độ mờ trong vùng và nhấp vào Xong. Các khu vực không có lớp sẽ tự động được thu gọn. Căn chỉnh trái và phải trong khu vực có chiều rộng cố định có thể có tác dụng tương tự. Lớp ốp lát chỉ điều chỉnh thời gian và độ trong suốt. Sử dụng "Biểu tượng và Cửa sổ bật lên" để thay thế các biểu tượng nhỏ và nên giữ lại các đường nét chức năng dễ nhận biết.
4. Đặt thư mục phiên bản di động QDeck 5.37 đáng tin cậy QDeck bên cạnh chương trình biên tập. Cần có QDeck.exe trong thư mục. Nhấp vào "Xem trước toàn trang" để chuyển giữa sáu trang, kiểm tra di chuột, nhấn và bật lên các cửa sổ. Bản xem trước được bắt đầu bằng --sim và một cấu hình tạm thời riêng biệt, giúp xóa thư mục tạm thời QDeckPreview-* sau khi đóng. Các thẻ nhỏ trong trình chỉnh sửa hiển thị màu sắc phù hợp và hình thu nhỏ, đồng thời bố cục cuối cùng sẽ được xem trước toàn trang.
5. Xuất JSON và nhập trong Cài đặt QDeck → Kết hợp chủ đề và màu sắc. Giữ tài sản dự án PNG gốc. Để sử dụng phiên bản cũ hơn, hãy xuất v1 sau khi xóa tất cả các lớp. Hình minh họa của bên thứ ba yêu cầu xác nhận ủy quyền riêng.

## Quy ước dữ liệu

v2 kế thừa tên, sáng, tối, biểu tượng và kiểu dáng của v1, đặt phiên bản thành số nguyên 2 và thêm đối tượng lớp. Các phím được giới hạn ở Rail, CPU, gpu, bộ nhớ, quạt, bàn phím, lịch sử, cài đặt, trợ giúp, cửa sổ bật lên và ô, lần lượt tương ứng với điều hướng, ba thẻ tổng quan, quạt, bàn phím, lịch sử, cài đặt, mô tả, hộp thông báo và ô nền. Mỗi mục phải chứa chính xác bốn trường sau.

|trường|hạn chế|
|---|---|
|image|160 × 160 RGBA8888, từng dòng bắt đầu từ phía trên bên trái, không có tiêu đề tệp, Base64 tiêu chuẩn, không thể trong suốt hoàn toàn|
|size|Số nguyên 20–200, đơn vị là pixel logic, bị giới hạn bởi không gian có sẵn của điều khiển|
|opacity|Số nguyên 1–100, xếp kề thực tế lên tới 13%|
|align|Số nguyên 0 bên trái, 1 ở giữa, 2 bên phải, bỏ qua xếp kề|

Tệp có thể lên tới 256 KiB cho v1 và 2 MiB cho v2. QPixmap được tạo trong bộ nhớ sau khi xác minh độ dài cố định pixel trần. Chủ đề không chấp nhận tập lệnh, đường dẫn bên ngoài hoặc QSS tùy chỉnh. Việc nhập không hợp lệ sẽ bị từ chối và các mục bị hỏng trong cấu hình sẽ bị bỏ qua. Tileless v2 sử dụng các mẫu chấm. Hiệu ứng lựa chọn điều hướng được kế thừa một cách linh hoạt và bộ đếm thời gian hoạt ảnh không được tạo cho các vật liệu tĩnh. Các nút hệ thống cửa sổ, bố cục tùy ý, lưới chín ô vuông và bản đồ theo từng tiểu bang vẫn chưa có sẵn.

Chương trình chính chuẩn bị các phần phụ thuộc theo kho tài liệu/phát triển và xây dựng.md và thực thi python -m PyInstaller qdeck_520.spec. Trình chỉnh sửa cài đặt require.txt theo README và thực thi python -m PyInstaller QDeckThemeEditor.spec. Chạy thử nghiệm python -m unittest Discover -s trên hai kho tương ứng.
