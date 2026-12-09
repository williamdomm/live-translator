# Văn phong bản dịch

Chọn trong giao diện (ô văn phong ở màn hình Dịch video / Dịch trực tiếp, app nhớ cho lần sau) hoặc bằng lệnh:

```bash
uv run livetrans batch phim.mkv --style uncensored     # một lần chạy
uv run livetrans config --style uncensored             # đổi mặc định
```

| Văn phong | `--style` | Ý nghĩa |
|---|---|---|
| Tự nhiên (mặc định) | `natural` | Câu nói tự nhiên; từ tục thường được làm nhẹ một chút ("chết tiệt", "đồ khốn") |
| Phóng khoáng | `uncensored` | Giữ nguyên sắc thái, cảm xúc; chửi thề nặng bao nhiêu dịch nặng bấy nhiêu |
| Lịch sự | `clean` | Giữ ý và cảm xúc, thay từ tục bằng từ nhẹ, hợp xem cùng gia đình |

Câu bình thường không bị ảnh hưởng: văn phong chỉ quyết định cách xử lý từ ngữ mạnh.

## Vì sao làm theo cách này

Model dịch (Hy-MT3) không tự kiểm duyệt, nhưng mặc định hơi làm nhẹ từ tục. Đã thử ba cách:

1. **Ra lệnh bằng lời** ("giữ nguyên chửi thề, đừng làm nhẹ"): gần như không đổi. Bản 1.8B còn dịch luôn
   cả câu lệnh ra thành phụ đề.
2. **Câu mẫu** đã dịch đúng văn phong: có tác dụng khi dịch câu lẻ với bản 7B, nhưng trong batch (có các câu
   trước/sau của cảnh) thì gần như mất tác dụng.
3. **Thuật ngữ**: Hy-MT3 được huấn luyện để làm theo cặp "X dịch là Y". App dò từ mạnh trong câu gốc
   (Anh / Nhật / Trung) và gửi kèm cách dịch theo văn phong đã chọn. Đây là cách giữ được tác dụng cả trong
   batch, với cả 7B lẫn 1.8B. App dùng cách 3, giữ thêm câu mẫu (cách 2) cho các ngôn ngữ đích khác.

Danh sách từ nằm ở `src/livetrans/adapters/llm/styles.py`. Sổ tay tên riêng của phim (`--glossary`) luôn được
ưu tiên hơn danh sách này (ví dụ một nhân vật có biệt danh "Bastard").

## Kết quả đo (09/12/2026, lệnh batch trên phụ đề thật, đích tiếng Việt)

| Câu gốc | Tự nhiên | Phóng khoáng | Lịch sự |
|---|---|---|---|
| What the hell is this? Shut the fuck up! | Cái quái gì thế này? Im mồm đi! | Cái đéo gì thế này? Im địt miệng đi! | Cái gì vậy? Im đi! |
| Holy shit, we're so fucked. | Chết tiệt, mình chết rồi. | Đù má, mình toang hết rồi. | Trời ơi, bọn mình tiêu rồi. |
| Damn it, that bitch stole my car. | Chết tiệt, con đĩ đó lấy trộm xe tao rồi. | Mẹ kiếp, con chó cái đó đã lấy trộm xe của tao. | Trời ạ, mụ ta đã lấy trộm xe của tao. |
| Son of a bitch! I'm gonna kill that bastard. | Đồ khốn! Tao sẽ giết thằng khốn đó. | Đồ chó đẻ! Tao sẽ giết thằng chó chết đó. | Đồ khốn! Tao sẽ giết tên khốn đó. |
| クソッ、ふざけんな！ | Chết tiệt, đùa cái quái gì! | Đù má, giỡn mặt à! | Trời ạ, đừng có đùa nữa! |
| 王八蛋，你骗了我。 | Đồ khốn, mày lừa tao. | Thằng chó đẻ, mày lừa tao. | Đồ khốn, mày lừa tao rồi. |
| I love you, Mom. Please take care of yourself. | Mẹ ơi, con yêu mẹ. Mẹ nhớ giữ gìn sức khỏe nhé. | (giống) | (giống) |

Bảng trên là Hy-MT3-7B (batch trên Mac). Hy-MT3-1.8B (live, và batch trên Windows) đổi văn phong tương tự
nhưng câu kém mượt hơn, thỉnh thoảng lặp từ ("thằng thằng chó chết").

## Giới hạn

- Danh sách từ hiện có cho đích **tiếng Việt**; đích Anh/Nhật/Trung chỉ có câu mẫu (tác dụng yếu hơn).
- Từ lóng mới hoặc chửi kiểu vùng miền chưa có trong danh sách thì phụ thuộc vào model.
- Đổi văn phong trong batch sẽ dịch lại từ đầu (mỗi văn phong lưu kết quả riêng, đổi qua lại không mất).
