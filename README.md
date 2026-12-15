# AUTO XML Web

Ứng dụng Python + Streamlit hỗ trợ lấy XML gốc hóa đơn điện tử. Mở bằng trình duyệt trên điện thoại; không cần cài đặt trên PC.

## Triển khai
1. Đăng nhập https://share.streamlit.io/ bằng GitHub.
2. Create app → Yup, I have an app → chọn repository này, branch main, file app.py → Deploy.
3. Kho mã nguồn công khai theo lựa chọn của chủ kho. Để hạn chế người dùng ứng dụng, kiểm tra Settings → Sharing và chọn quyền truy cập riêng tư nếu cần. Không tải PDF thật lên GitHub.
4. Kiểm tra quy định công ty về việc xử lý hóa đơn trên hosting bên ngoài trước khi dùng.

## Sử dụng
Chọn PDF → Đọc hóa đơn → Bắt đầu tải tự động. Bot mở website chính thức, thử điền thông tin tra cứu và tìm chức năng tải XML. Nếu có CAPTCHA, người dùng đọc và nhập mã; bot không giải CAPTCHA hoặc vượt qua cơ chế bảo mật. Nếu không tải tự động được, mở link chính thức và tải thủ công, sau đó bổ sung XML/ZIP để đối chiếu. Tải ZIP kết quả, xóa phiên khi xong.

## Giới hạn
MISA, Viettel, Bkav, MobiFone; hỗ trợ PDF có văn bản, mẫu khác hoặc PDF ảnh cần kiểm tra. Không tạo XML từ PDF, không xác minh chữ ký số hay tình trạng pháp lý. Chỉ so khớp thông tin và giữ nguyên byte XML. Không lưu dữ liệu vào GitHub; dữ liệu được xử lý trong phiên trên máy chủ. Hosting có thể ghi log hạ tầng. Đây là bản thử nghiệm; chưa kiểm thử tải XML end-to-end trên cả bốn cổng hoặc trên Streamlit Cloud. Nếu Chromium không chạy, sử dụng link và bổ sung XML thủ công. Không có dữ liệu hóa đơn hoặc bí mật nào trong kho mã nguồn.

Hướng dẫn: https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy
