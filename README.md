# Bot dự đoán thi Metaculus

Bot tự lấy câu hỏi (ví dụ "giá X cuối tuần có trên Y không"), tìm thông tin, hỏi 3 AI khác hãng rồi nộp trung bình. Chạy trên GitHub, không cần bật máy ở nhà.

## Cách dễ nhất: treo trên máy

1. Tạo tài khoản và bot trên metaculus.com (Settings, My Forecasting Bots, Create Bot), chép token. Điền phiếu tham gia: https://forms.gle/aQdYMq9Pisrf1v7d8
2. Bấm đúp `TREO.bat`, dán token, chọn 1 để làm thử, ổn thì chọn 2 để treo.

Bot dùng tài khoản Claude đang đăng nhập trong CLI. Lúc canh câu hỏi không gọi AI. Mỗi câu gọi Claude 2 lần và trừ vào hạn mức gói. Máy phải bật, tắt máy là bot nghỉ. Mỗi dự đoán ghi vào `du_doan.jsonl`, mỗi ngày bot tự ghi điểm vào `bang_diem/`. Mặc định dùng Claude Opus; muốn đỡ tốn hạn mức thì gõ `set CLAUDE_MODEL=sonnet` trước khi mở. Đã chạy trên GitHub thì khỏi treo máy nữa.

## Cách khác: chạy trên GitHub, tắt máy vẫn chạy

Đã có repo thì bấm đúp `LEN_MANG.bat`, nó làm hết các bước 4 tới 6. Hoặc làm tay:

1. **Tài khoản Metaculus:** đăng ký ở metaculus.com, vào Settings, mục My Forecasting Bots, bấm Create Bot rồi chép token. Con bot tạo đầu tiên là con được nhận giải.
2. **Điền phiếu tham gia** (3 câu bắt buộc): https://forms.gle/aQdYMq9Pisrf1v7d8
3. **Não cho bot**, chọn một:
   - **Gói Claude (Pro trở lên), không tốn thêm tiền:** chạy `claude setup-token` trong cửa sổ lệnh, đăng nhập, chép token. Dùng được 1 năm. Bot xài chung hạn mức với bạn.
   - **OpenRouter, trả theo lần gọi:** tạo key ở https://openrouter.ai/keys và **đặt hạn mức 5 đô**.
4. **Đưa thư mục này lên một repo GitHub mới**, để công khai để số phút chạy không bị giới hạn. Key không nằm trong code nên không lộ.
5. Trong repo, vào Settings, Secrets and variables, Actions, thêm secret `METACULUS_TOKEN`, và `CLAUDE_CODE_OAUTH_TOKEN` hoặc `OPENROUTER_API_KEY`. Có cả hai thì bot dùng gói Claude.
6. Vào tab Actions, chạy lần lượt:
   - **1. Kiem tra**: miễn phí, xem key và nguồn số liệu có sống không.
   - **2. Lam thu**: làm 2 câu ở khu thử nghiệm.
   - **3. Thi that**: chỉ chạy sau khi thêm Variable `BAT` = `1`. Từ đó cứ 20 phút tự xem câu mới. Muốn tắt thì xóa `BAT`.

Không gửi key hay token qua chat.

## Tốn bao nhiêu

- **Gói Claude:** 0 đồng thêm, nhưng mỗi câu gọi Claude 2 lần và ăn vào hạn mức của bạn. Hết hạn mức thì bot dừng, lượt sau làm tiếp. Thấy ăn nhiều quá thì đặt `CLAUDE_MODEL` = `sonnet`.
- **OpenRouter:** ước tính 0,2 tới 0,3 đô mỗi câu với 3 AI, chưa đo thật. Rẻ hơn thì đặt `DOI_HINH` = `openrouter/google/gemini-helium`.

## Chỉnh được (Settings, Variables)

| Tên | Mặc định | Ý nghĩa |
|---|---|---|
| `BAT` | trống | bằng `1` thì bot mới thi thật |
| `GIAI` | `minibench` | để trống: MiniBench, xong rồi mới tới Animal Futures. `chi_minibench` là tắt Animal Futures. `mua` là giải lớn (300 tới 400 câu, tốn nhiều), `ca_hai` là cả hai |
| `TIEN_MOI_LUOT` | 3 | tối đa bao nhiêu đô mỗi lượt chạy |
| `SO_CAU` | 12 | tối đa bao nhiêu câu mỗi lượt |
| `CLAUDE_MODEL` | `opus` | model khi dùng gói Claude, `sonnet` thì đỡ tốn hạn mức |
| `DOI_HINH` | 3 AI | danh sách model OpenRouter, cách nhau dấu phẩy |

Có thể thêm secret `ASKNEWS_API_KEY` (tin tức, xin miễn phí cho người thi) để bot đọc thêm báo.

## Giải phụ: Animal Futures

[Giải 3.400 đô về động vật](https://www.metaculus.com/tournament/33016/), khoảng 20 câu, đa số có đáp án giữa năm 2027. Bot làm giải này sau khi MiniBench hết câu chờ: tối đa 3 câu mỗi lượt, 9 câu mỗi ngày, 15 phút mỗi lượt. Mỗi câu đoán một lần khi mới thấy, rồi làm lại sau 14 ngày (câu còn hơn 1 năm mới đóng thì 30 ngày). Chỉ chạy bằng gói Claude.

- **Tắt:** repo, Settings, Secrets and variables, Actions, Variables, thêm `GIAI` = `chi_minibench`. Xóa biến đó là bật lại.
- **Không tự đoán câu nào của giải này bằng tài khoản thường.** Mỗi người chỉ được vào một lần, hoặc bằng bot hoặc bằng người.
- Chỉnh số câu, số ngày ở đầu file `animal.py`.

## Luật cần nhớ

- Không tự tay sửa dự đoán, không xem trước câu đang mở rồi chỉnh bot theo câu đó.
- Mỗi người chỉ một bot được nhận giải.
- Thắng giải thì phải cho họ xem code và nộp giấy tờ thuế, danh tính.

## Sửa code

`bot_dung.py` là bot, `animal.py` là giải phụ, `nao_claude.py` gọi gói Claude, `so_lieu.py` lấy số liệu, `main.py` là bản mẫu của Metaculus (giữ nguyên). Sửa xong chạy `uv run python thu_nghiem.py`: máy chủ giả, không tốn tiền.

Dựa trên [metac-bot-template](https://github.com/Metaculus/metac-bot-template), giấy phép MIT.
