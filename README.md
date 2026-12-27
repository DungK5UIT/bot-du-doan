# Bot dự đoán thi Metaculus

Bot tự lấy câu hỏi (ví dụ "giá X cuối tuần có trên Y không"), tìm thông tin, hỏi 3 AI khác hãng rồi nộp trung bình. Chạy trên GitHub, không cần bật máy ở nhà.

## Bạn cần làm (khoảng 20 phút)

1. **Tài khoản Metaculus:** đăng ký ở metaculus.com, vào Settings, mục My Forecasting Bots, bấm Create Bot rồi chép token. Con bot tạo đầu tiên là con được nhận giải.
2. **Điền phiếu tham gia** (3 câu bắt buộc): https://forms.gle/aQdYMq9Pisrf1v7d8
3. **Tiền gọi AI:** tạo key ở https://openrouter.ai/keys, nạp ít thôi. Lúc tạo key **đặt hạn mức 5 đô**, đây là cái chặn tiền chắc nhất.
4. **Đưa thư mục này lên một repo GitHub mới**, để công khai để số phút chạy không bị giới hạn. Key không nằm trong code nên không lộ.
5. Trong repo, vào Settings, Secrets and variables, Actions, thêm hai secret: `METACULUS_TOKEN` và `OPENROUTER_API_KEY`.
6. Vào tab Actions, chạy lần lượt:
   - **1. Kiem tra**: miễn phí, xem key và nguồn số liệu có sống không.
   - **2. Lam thu**: làm 2 câu ở khu thử nghiệm, tốn dưới 1 đô.
   - **3. Thi that**: chỉ chạy sau khi thêm Variable `BAT` = `1`. Từ đó cứ 20 phút tự xem câu mới. Muốn tắt thì xóa `BAT`.

Không gửi key hay token qua chat.

## Tốn bao nhiêu

Ước tính 0,2 tới 0,3 đô mỗi câu, chưa đo thật. MiniBench khoảng 60 câu mỗi đợt, tức 12 tới 18 đô một đợt. Bước 2 sẽ in ra số tiền tính theo số chữ thật, lấy đó mà tính lại.

Muốn rẻ hơn, thêm Variable `DOI_HINH` = `openrouter/google/gemini-helium` để chỉ hỏi một AI.

## Chỉnh được (Settings, Variables)

| Tên | Mặc định | Ý nghĩa |
|---|---|---|
| `BAT` | trống | bằng `1` thì bot mới thi thật |
| `GIAI` | `minibench` | `mua` là giải lớn (300 tới 400 câu, tốn nhiều), `ca_hai` là cả hai |
| `TIEN_MOI_LUOT` | 3 | tối đa bao nhiêu đô mỗi lượt chạy |
| `SO_CAU` | 12 | tối đa bao nhiêu câu mỗi lượt |
| `DOI_HINH` | 3 AI | danh sách model OpenRouter, cách nhau dấu phẩy |

Có thể thêm secret `ASKNEWS_API_KEY` (tin tức, xin miễn phí cho người thi) để bot đọc thêm báo.

## Luật cần nhớ

- Không tự tay sửa dự đoán, không xem trước câu đang mở rồi chỉnh bot theo câu đó.
- Mỗi người chỉ một bot được nhận giải.
- Thắng giải thì phải cho họ xem code và nộp giấy tờ thuế, danh tính.

## Sửa code

`bot_dung.py` là bot, `so_lieu.py` lấy số liệu, `main.py` là bản mẫu của Metaculus (giữ nguyên). Sửa xong chạy `uv run python thu_nghiem.py`: máy chủ giả, không tốn tiền.

Dựa trên [metac-bot-template](https://github.com/Metaculus/metac-bot-template), giấy phép MIT.
