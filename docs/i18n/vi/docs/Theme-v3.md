# Hướng dẫn dùng thử kiểu chữ trực quan

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [English](../../en/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Deutsch](../../de/docs/Theme-v3.md) · [Français](../../fr/docs/Theme-v3.md) · [Español](../../es/docs/Theme-v3.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v3.md) · [Italiano](../../it/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Türkçe](../../tr/docs/Theme-v3.md) · [Bahasa Indonesia](../../id/docs/Theme-v3.md) · [Polski](../../pl/docs/Theme-v3.md)

> Bản dịch máy. Xem bản gốc tiếng Trung.

Hãy sử dụng nó cùng nhau [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) và [Trình chỉnh sửa chủ đề 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Phiên bản chính thức. Vui lòng cập nhật các bản dựng dùng thử trước đó với cùng số phiên bản theo cách thủ công.

1. Nhập chủ đề vào trình chỉnh sửa hoặc bắt đầu từ cài đặt trước và đặt tên mới cho tác phẩm của bạn. Nhấp vào "Sắp chữ và điều khiển".
2. Chọn "Ưu tiên hiệu suất" hoặc "Giám sát cột kép" để nhanh chóng chuyển đổi bố cục tổng quan. Kéo hai thẻ giám sát để hoán đổi vị trí. Kéo đến một hàng thông tin thiết bị, chế độ hiệu suất hoặc card đồ họa và màn hình bên trong độc quyền sẽ hoán đổi toàn bộ hàng. Bạn cũng có thể chọn một thẻ và sử dụng các nút ở bên phải để di chuyển thẻ đó.
3. "Hàng đơn" sẽ di chuyển thẻ giám sát đã chọn sang hàng tiếp theo. Các hàng giám sát liền kề có thể được hợp nhất. Việc tách hàng có thể yêu cầu cuộn. Thanh trượt chiều rộng chỉ hợp lệ cho các card giám sát cạnh nhau. Cài đặt là tỷ lệ tương đối và chương trình chính sẽ giữ lại độ rộng tối thiểu của văn bản.
4. Điều chỉnh khoảng cách, công tắc và hình dạng điểm điều khiển đường cong. Hoàn tác giữ lại tới 30 bước cuối cùng. Hủy sẽ loại bỏ tất cả các sửa đổi trong hộp thoại này. "Mặc định" chỉ đặt lại cách sắp xếp và chiều rộng, đồng thời "Khôi phục tất cả" cũng đặt lại khoảng cách và điều khiển. Màu sắc phù hợp và hình minh họa không bị ảnh hưởng.
5. Nhấp vào Xong, sau đó nhấp vào "Xem trước toàn trang". Sơ đồ bên trái được sử dụng để điều chỉnh trình tự. Kích thước thực tế phụ thuộc vào cửa sổ mô phỏng độc lập. Kiểm tra quạt và cài đặt, tắt xem trước, xuất JSON. Nhập nó vào cài đặt của QDeck hỗ trợ → Kết hợp chủ đề và màu sắc.

## định dạng

Kế thừa [lớp v2](Theme-v2.md) và 2 nắp MiB. Chỉ nâng cấp lên phiên bản số nguyên 3 nếu có thay đổi về kiểu chữ hoặc giao diện điều khiển. bố cục.rows có 4–6 hàng không trống. Thiết bị, hiệu suất và đồ họa chiếm một hàng. CPU, gpu và bộ nhớ có thể được kết hợp. Mỗi phím xuất hiện một lần. bố cục.widths cung cấp số nguyên từ 2–5 cho mỗi phím trong số ba phím màn hình. Khoảng cách là 4–22 pixel logic, công tắc là 0 hình tròn, 1 hình vuông tròn và 2 đường khắc và điểm đánh dấu là 0 hình tròn, 1 hình vuông, 2 hình thoi và 3 bông tuyết. Từ chối các phím không xác định và thẻ bị thiếu. Sau khi khôi phục tất cả và hoàn thành, v2 được xuất theo lớp và v1 được xuất không có lớp.

Hiện tại chỉ có thẻ tổng quan mới hỗ trợ sắp chữ. Các trang khác duy trì cấu trúc ban đầu của chúng. Các nút công tắc và quạt được chương trình chính vẽ ra mà không thay đổi logic của chúng. Gói chủ đề không có bất kỳ khả năng chèn điều khiển, tập lệnh, tọa độ tuyệt đối hoặc khả năng tải tài nguyên bên ngoài nào.


## Biểu thức và trạng thái

Mở "Soạn thảo và điều khiển → Biểu tượng cảm xúc trạng thái" và trước tiên hãy chọn Office, Game, Furious, Bật hoặc Tắt. Nhấp vào "Nhập hình ảnh" để chọn tệp cục bộ hoặc chọn lớp ký tự hiện có từ menu thả xuống và nhấp vào "Sử dụng lại lớp". Sau khi thiết lập từng cái một, nhấp vào "Lưu biểu tượng cảm xúc → Xong → Xem trước toàn trang". Không cần phải tải lên web. Với kích thước nhỏ, bạn nên sử dụng hình đại diện lớn có nền trong suốt và giữ nguyên vị trí trung tâm trong mỗi tư thế.

- Chế độ hiệu suất hỗ trợ GIF PNG hoặc 1–6 khung hình, hiển thị 24 pixel logic, có khoảng thời gian vòng lặp thống nhất là 160 mili giây và không giữ lại độ trễ GIF gốc. Nó sẽ chỉ phát khi được chọn và hiển thị cũng như hoạt ảnh giao diện được bật. Hiển thị khung hình đầu tiên sau khi tắt hoạt ảnh.
- Switch chỉ hỗ trợ hình ảnh tĩnh, hiển thị 14 pixel logic. Sơ đồ trạng thái được ưu tiên hơn các bản khắc. Khi không có ảnh nào được đặt, hình dạng riêng của điều khiển sẽ được sử dụng.
- Tối đa 4 MiB cho mỗi tệp, 512 trên một mặt cho ảnh GIF và 2048 trên một mặt cho PNG. Những ảnh GIF quá dài cần phải được rút ngắn trước. Trình chỉnh sửa không cung cấp chức năng vẽ theo từng khung hình.
- bố cục.faces sử dụng PowerSaving, Game, HighPerformance, switch_on, switch_off làm phím. Giá trị là một mảng khung không trống, chỉ chuyển đổi một khung hình, Base64 tiêu chuẩn 48 × 48 RGBA8888 pixel trên mỗi khung hình. Chương trình chính chỉ đọc các pixel có độ dài cố định và không giải mã GIF.



## Thay thế biểu tượng và văn bản ẩn

Nhập "Sắp chữ và điều khiển → Biểu tượng và văn bản". Chọn "Biểu tượng gốc + trang trí bên phải", "Thay thế biểu tượng gốc bằng ký tự" hoặc "Chỉ sử dụng biểu tượng gốc" cho CPU, GPU và bộ nhớ tương ứng. Bạn có thể chọn ẩn tiêu đề và di chuột vào biểu tượng để xem tên. Hình ảnh thay thế sử dụng vùng tương ứng "Ký tự và Kết cấu", kích thước biểu tượng được giới hạn ở 24–42 pixel logic và độ mờ tối thiểu là 50%. Dự phòng các biểu tượng tích hợp nếu hình ảnh bị thiếu.

Kiểm tra Chỉ hiển thị các biểu tượng trong thanh bên để thu gọn thanh bên theo mặc định và vẫn mở rộng nó thông qua nút menu. Mẫu thanh bên có thể được thay đổi trong "Biểu tượng và cửa sổ bật lên". Khi chế độ hiệu suất chỉ hiển thị biểu thức, khung hình đầu tiên được hiển thị cho các mục không được chọn và văn bản được giữ lại cho các hình ảnh bị thiếu. Báo động, nhiệt độ, trạng thái, giá trị và hướng dẫn vận hành được giữ lại. Để đặt biểu tượng và văn bản, bạn cần nhấp vào Lưu Chế độ hiển thị và sau đó nhấp vào Hoàn tất.

bố cục.headers phải chứa cpu, gpu, bộ nhớ. 0, 1 và 2 lần lượt là các biểu tượng cạnh nhau, thay thế và gốc và việc thêm 3 có nghĩa là ẩn tiêu đề. nav_icons và mode_icons là các giá trị Boolean kiểm soát văn bản của thanh bên và nút hiệu suất. Chủ đề cũ vẫn không thay đổi.

## Lựa chọn

Cập nhật cả hai ứng dụng. Trong bố cục, chỉnh kiểu chọn cho điều hướng, cài đặt và nút phân đoạn. Chế độ quạt dùng biểu tượng hiệu năng. Với bản cũ, chọn kiểu mặc định và bỏ biểu tượng mới.

0 = Mặc định · 1 = Tô màu · 2 = Viền · 3 = Viên thuốc

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
