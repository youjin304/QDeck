# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [English](en.md) · [日本語](ja.md) · [한국어](ko.md) · [Deutsch](de.md) · [Français](fr.md) · [Español](es.md) · [Português (Brasil)](pt-BR.md) · [Italiano](it.md) · [Русский](ru.md) · [Türkçe](tr.md) · [Bahasa Indonesia](id.md) · [Polski](pl.md)

> Bản dịch máy. Xem bản gốc tiếng Trung.


Chọn ngôn ngữ giao diện trong "Cài đặt → Hiển thị & Văn bản → Ngôn ngữ". Khi sao chép một màn hình, danh sách sẽ hiển thị tốc độ làm mới tín hiệu, độ phân giải màn hình và chia sẻ cài đặt tốc độ làm mới của từng màn hình. Để điều chỉnh riêng lẻ bạn chọn tiện ích mở rộng bằng Win + P.

Phiên bản mã nguồn hiện tại là **QDeck 5.37**。[Kiểu chữ, biểu tượng và biểu tượng cảm xúc trạng thái v3](vi/docs/Theme-v3.md) · [Hướng dẫn tạo và tương thích chủ đề lớp](vi/docs/Theme-v2.md) · Phiên bản trên trang tải xuống phải tuân theo Dấu phát hành.

**Bảng điều khiển của bên thứ ba Quanta Notebook · Windows x64**

Xem nhiệt độ và tốc độ quạt, chỉnh sửa đường cong quạt và chuyển đổi bánh răng hiệu suất. QDeck hiển thị các tùy chọn card đồ họa và ánh sáng theo khả năng của phần sụn và hỗ trợ xuất báo cáo chẩn đoán và CSV.

[Tải xuống phiên bản mới nhất](https://github.com/youjin304/QDeck/releases/latest) · [Cập nhật bản ghi](https://github.com/youjin304/QDeck/releases) · [Câu hỏi phản hồi](https://github.com/youjin304/QDeck/issues)

## lần đầu sử dụng

1. **Phiên bản cài đặt**chạy `QDeckSetup.exe`, hãy làm theo lời nhắc để chọn vị trí cài đặt.**Phiên bản di động**Giải nén hoàn toàn `portable.zip`, chạy `QDeck.exe`。
2. Mở "Tổng quan → Chi tiết thiết bị" để xem kiểu máy, phiên bản chương trình cơ sở và các chức năng đã xác định. Mặc định là chỉ đọc khi khởi động lần đầu tiên và các quạt được lên lịch theo máy ban đầu.
3. Nếu bạn cần điều khiển quạt, trước tiên hãy thoát các công cụ điều chỉnh tốc độ khác, sau đó vào "Quạt → Lập lịch quạt" và chọn "Theo đường cong". Nếu nó không thể được kích hoạt, hãy kiểm tra kết quả kiểm tra trên trang này.

Cả hai bản phân phối đều bao gồm Python, Qt, samplers và `ec-probe`. Không cần cài đặt thêm NBFC, chỉ định đường dẫn cài đặt hoặc cài đặt sẵn ControlCenter gốc. Một số hoạt động yêu cầu đặc quyền của quản trị viên.

Đối với phiên bản đã cài đặt, bạn có thể kiểm tra và cài đặt các bản cập nhật trong "Cài đặt → Giới thiệu về QDeck". Đối với phiên bản di động, vui lòng thoát khỏi chương trình khay và giải nén hoàn toàn phiên bản mới.[Khắc phục sự cố khi khởi động](vi/docs/开机自启.md)

### Quản lý thiết bị ngoại vi và bàn phím

1. Mở "Thiết bị ngoại vi → Quản lý bàn phím". Có thể có nhiều giao diện cho cùng một bàn phím và bộ thu chuột cũng có thể được đưa vào các ứng cử viên bên ngoài.
2. Nhấp vào "Tắt bàn phím tích hợp", giữ QDeck ở nền trước và nhấn F8 bằng bàn phím ngoài trong vòng 20 giây. Chỉ bàn phím bên ngoài được công nhận mới có thể vượt qua xác minh. Các thiết bị hỗ trợ tắt tạm thời sẽ hiển thị "Khôi phục bàn phím tích hợp".
3. Nhấp vào Khôi phục hoặc rút phích cắm bàn phím hoặc bộ thu mới được xác minh. Nó vẫn sẽ theo dõi sau khi rút khay lại và cũng sẽ cố gắng khôi phục khi thoát ra. Nếu đầu thu vẫn trực tuyến sau khi tắt bàn phím không dây, vui lòng khôi phục thủ công. Vui lòng giữ nguyên đầu vào bình thường khi nhận dạng thiết bị không rõ ràng và hệ thống không hỗ trợ tắt. Nếu quá trình khôi phục không được xác nhận, hãy bật bàn phím trong Trình quản lý Thiết bị hoặc khởi động lại.
4. "Làm sạch trong 60 giây" sẽ tạm dừng tất cả hoạt động nhập bàn phím thông thường và chuột vẫn có thể được sử dụng. Bạn có thể nhấp vào "Kết thúc dọn dẹp" để tiếp tục trước. Một số tổ hợp phím bảo mật hệ thống và phím Fn phần cứng có thể vẫn hoạt động.

5.36.8 Đã thêm mục nhập bộ lọc thử nghiệm cho bàn phím tích hợp 911X. Nó chỉ được cung cấp phần cứng phù hợp và môi trường Đánh chặn được cài đặt riêng. Vẫn cần có bàn phím ngoài để xác minh. Gói cài đặt không chứa trình điều khiển. xem [Đánh giá bàn phím 911X](vi/docs/911X键盘评估.md)。

### chủ đề

Nhập tệp chủ đề trong "Cài đặt → Chủ đề và Phối màu". Để tạo và chia sẻ chủ đề, vui lòng sử dụng một công cụ độc lập [Trình chỉnh sửa chủ đề QDeck](https://github.com/youjin304/QDeckThemeEditor). Xem [Hướng dẫn tạo chủ đề, ví dụ và danh sách biểu tượng](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### đọc bộ nhớ

Màu xanh lam trong phần tổng quan tượng trưng cho bộ nhớ vật lý và màu hổ phách tượng trưng cho tệp trang Windows. Chiều rộng của hai phần được phân bổ theo dung lượng tương ứng, phần tối hơn và sáng hơn cho biết đã sử dụng và còn lại. Hai mục này được tính riêng và mức sử dụng tệp trang không bằng số lượng hệ thống gửi. Teal đại diện cho bộ nhớ video chuyên dụng. Di chuột qua nhãn, đọc hoặc thanh màu để xem chi tiết.

### Đọc đường cong

Các đường màu xanh lam và xanh lục của phần tổng quan lần lượt hiển thị 48 mẫu nhiệt độ mới nhất của CPU và GPU, với dữ liệu mới nhất ở đầu bên phải. Cả hai biểu đồ đều được chia tỷ lệ theo phạm vi nhiệt độ. Di chuyển chuột qua biểu đồ để xem thời gian lấy mẫu, nhiệt độ và tốc độ quạt đo được. Trang fan hâm mộ di chuyển để hiển thị phần trăm tốc độ mục tiêu tương ứng với nhiệt độ và giá trị điểm kiểm soát được hiển thị đồng thời khi kéo.

Theo mặc định, quy trình lấy mẫu nền yêu cầu Windows dọn dẹp bộ làm việc sau khi hoàn thành lần lấy mẫu thứ ba. Tần số lấy mẫu và thông số kỹ thuật của card đồ họa không thay đổi và các trang bộ nhớ có thể được tải lại khi cần. Nếu bạn muốn tắt hành vi này, vui lòng chọn "Bảo toàn bộ công việc khi quá trình lấy mẫu được bắt đầu" trong "Cài đặt → Sử dụng bộ nhớ" và khởi động lại.

### Giao diện thao tác nhanh

nhấn `Ctrl+K` Chức năng tìm kiếm hỗ trợ nhập "card đồ họa" hoặc `xk`, nhấn Enter để mở trang. Cửa sổ nhỏ được cố định ở độ phân giải logic 1120 × 670 và sẽ tự động thu nhỏ và tiếp tục cuộn khi vùng làm việc không đủ. nhấn `F11` Để chuyển sang chế độ toàn màn hình, nhấn `Esc` Quay trở lại cửa sổ nhỏ. Bạn có thể tắt riêng tính năng phóng to điều hướng trong "Cài đặt → Chủ đề và Màu sắc" hoặc tắt hoạt ảnh giao diện.

## Tôi có thể sử dụng những chức năng nào trên máy tính của mình?

QDeck đọc SKU và phiên bản giao thức được phần mềm Quanta trả về, sau đó kết hợp nó với chức năng đánh giá cấu hình thương hiệu. Các thương hiệu khác nhau có thể sử dụng cùng một chương trình cơ sở và các mẫu có cùng tên có thể có bo mạch chủ khác nhau. Vui lòng tham khảo "Chi tiết thiết bị" và kết quả đọc lại thực tế.

| chức năng | Phạm vi hỗ trợ |
| --- | --- |
| Nhiệt độ và tốc độ | Việc đọc phần sụn được sử dụng đầu tiên. Giám sát hệ thống vẫn khả dụng khi không thể xác nhận khả năng của phần sụn. |
| Điều chỉnh tốc độ quạt gốc | Được công nhận `0x30–0x3F` Sê-ri này được kích hoạt bằng cách kiểm tra quyền kiểm soát và giao thức, đồng thời hỗ trợ bố cục quạt kép và ba quạt. |
| Đăng ký kiểm soát tốc độ | Dành riêng các kênh độc lập cho một số chương trình cơ sở cũ thiếu giao diện điều khiển tốc độ gốc. Có các tệp tương ứng cho Thor 911X và Thần Châu S8, việc điều khiển và trả lại S8 vẫn cần được xác minh bằng máy thực tế. |
| Chế độ hiệu suất | Giải pháp nguồn Windows có thể chuyển đổi dành cho văn phòng, chơi game và giải trí khác. Liên kết phần sụn cần được kích hoạt riêng và vượt qua xác minh. Giới hạn tiêu thụ điện năng có thể khác nhau giữa các nền tảng. |
| Chế độ card đồ họa | Các thiết bị được hỗ trợ có thể phát hiện các đường dẫn khả dụng trong "Tổng quan → Chế độ đồ họa". Trước khi chuyển đổi, hãy lưu công việc của bạn, thoát khỏi chương trình sử dụng màn hình độc lập và ngắt kết nối màn hình ngoài. Làm theo lời nhắc để khởi động lại và kiểm tra lại. |
| Thiết bị ngoại vi và ánh sáng | Hỗ trợ bàn di chuột, camera tích hợp và phím tắt. Bàn phím, logo và đèn hậu được nhận dạng độc lập và hiệu ứng độ sáng và ánh sáng chỉ được sử dụng để xem trước. 911X và S8 vô hiệu hóa phần mềm điều khiển ánh sáng. |

Tính năng phát hiện chế độ card đồ họa sẽ cập nhật trạng thái chương trình cơ sở trên một số máy và sẽ chỉ được thực thi sau khi xác nhận thủ công. Việc nhận dạng kiểu máy được thực hiện thông qua so sánh ngoại tuyến và không có gì đảm bảo rằng các điều khiển phần cứng của tất cả các máy có cùng khuôn đã được xác minh.

## Cách báo cáo sự cố

- **mẫu mới**　Xuất gói thích ứng trong "Tổng quan → Chi tiết thiết bị" và cho biết nhãn hiệu, kiểu máy hoàn chỉnh và các chức năng mong đợi.
- **Nhiệt độ hoặc tốc độ bất thường**　Xuất CSV trong "Lịch sử" và cho biết thời gian xảy ra cũng như mức hiệu suất tại thời điểm đó. Các bài đọc không được thực hiện sẽ được để trống.
- **Thời gian chờ EC**　Xem hồ sơ lấy mẫu gần sự kiện trong "Tổng quan → Chẩn đoán EC → Phát lại kiểm soát nhiệt độ". Xuất báo cáo trong "Cài đặt → Dữ liệu & Chẩn đoán".

Bạn có thể cung cấp phản hồi thông qua "Cài đặt → Giới thiệu về QDeck → Liên hệ với tác giả". Trước khi gửi vấn đề công khai, vui lòng kiểm tra tên người dùng và đường dẫn cục bộ trong tệp đính kèm.

## Tài liệu kỹ thuật

[Nhận dạng nền tảng và giao thức phần sụn](vi/docs/固件协议.md) · [đường cong quạt](vi/docs/风扇曲线设计.md) · [Mức hiệu suất](vi/docs/逆向记录.md) · [Phát triển và xây dựng](vi/docs/开发与构建.md)

QDeck được cấp phép theo giấy phép MIT. Để biết cấp phép thành phần của bên thứ ba, hãy xem [LICENSE](../../LICENSE)。
