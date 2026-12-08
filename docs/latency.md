# Ngân sách độ trễ (ước tính — sẽ đo lại bằng `LatencyTracker` khi có plugin thật)

Số liệu dưới đây là ước tính kỹ thuật dựa trên tốc độ điển hình của từng model trên phần cứng mục tiêu,
chưa phải số đo trên máy của dự án.

## Chế độ TTT: phụ đề trên màn hình → phụ đề dịch (overlay)

Tính từ lúc dòng phụ đề gốc **xuất hiện** trên màn hình.

| Bước | Mac M1 | Windows 940MX |
|---|---|---|
| Chờ lần chụp kế tiếp (10 fps vùng phụ đề) | 0–100 ms | 0–100 ms |
| Chờ 1 khung ổn định (tránh đọc lúc phụ đề đang fade-in) | ~100 ms | ~100 ms |
| OCR vùng phụ đề | 30–80 ms (Apple Vision) | 150–400 ms (RapidOCR CPU) |
| Dịch — **chữ đầu tiên** hiện ra (stream token) | 100–250 ms (Qwen3-4B, MLX) | 250–400 ms (Qwen3-1.7B, 940MX) |
| Dịch — **hết câu** (~20 token) | 0,5–0,9 s | 1,0–1,5 s |
| Vẽ overlay | ~16 ms | ~16 ms |
| **Tổng: chữ đầu tiên** | **~0,3–0,5 s** | **~0,6–1,0 s** |
| **Tổng: đủ câu** | **~0,7–1,2 s** | **~1,3–2,2 s** |

Một dòng phụ đề thường ở trên màn hình 1,5–6 s, nên bản dịch hiện kịp trong phần lớn thời gian của dòng đó.

**Đọc phụ đề qua extension trình duyệt** (YouTube, Netflix…): không cần chụp màn hình hay OCR, nên bớt được 0,2–0,5 s.
Hơn nữa extension có thể đọc **trước** các dòng phụ đề sắp tới (danh sách cue / file phụ đề) và dịch sẵn,
nên **độ trễ = 0** và thời gian hiện khớp tuyệt đối. Với file trên máy có phụ đề nhúng thì cũng vậy.

## Chế độ STT: lời nói → phụ đề dịch (overlay)

Tính từ lúc nhân vật **nói xong** câu.

| Bước | Mac M1 | Windows 940MX |
|---|---|---|
| VAD xác nhận hết câu (chờ khoảng lặng) | 250–400 ms | 250–400 ms |
| STT câu 2–4 s | 0,3–0,6 s (whisper-large-v3-turbo, MLX) | 0,1–0,2 s (SenseVoice, zh/ja/en) · 0,8–1,5 s (PhoWhisper/whisper-small int8, vi) |
| Dịch — chữ đầu tiên / hết câu | 0,1–0,25 s / 0,5–0,9 s | 0,25–0,4 s / 1,0–1,5 s |
| **Tổng: chữ đầu tiên** | **~0,7–1,2 s** | **~0,7–1,0 s** (zh/ja/en) · **~1,4–2,3 s** (vi) |
| **Tổng: đủ câu** | **~1,1–1,9 s** | **~1,4–2,1 s** (zh/ja/en) · **~2,1–3,4 s** (vi) |

Lưu ý:
- So với lúc nhân vật **bắt đầu** nói thì cộng thêm độ dài câu (1–4 s). Cảm giác giống phụ đề trực tiếp trên TV:
  dòng dịch hiện ra khi nhân vật đã nói xong, thường lúc họ đang nói câu kế tiếp.
- Có thể chạy **chế độ trễ thấp**: dịch lại phần đã nghe được mỗi ~0,7 s (whisper-streaming / LocalAgreement),
  bám sát lời nói khoảng ~1 s, nhưng chữ sẽ **nhảy/sửa** liên tục và văn phong kém hơn vì thiếu hết câu.
  Đề xuất mặc định: theo câu (ổn định, tự nhiên); bật trễ thấp như một tuỳ chọn.
- Nếu chỉ cần **phụ đề cùng ngôn ngữ** (STT không dịch), bỏ bước dịch: ~0,6–1,0 s sau khi nói xong.
- Nhạc nền lớn / nhiều người nói chồng nhau làm STT chậm và sai hơn; số trên là cho thoại rõ.

## Các kỹ thuật giữ độ trễ thấp (đã có chỗ trong kiến trúc)

1. **Stream token** dịch thẳng lên overlay (`Pipeline.stream_partial_mt`) — người xem thấy chữ đầu sau ~0,2–0,4 s.
2. **Prompt cache** cho LLM: system prompt + ngữ cảnh các câu trước được giữ trong KV cache, mỗi câu mới chỉ phải
   prefill vài chục token.
3. **Chia phần cứng để chạy song song**: Windows chạy STT trên CPU, LLM trên 940MX; câu N đang dịch thì câu N+1 đã nhận dạng.
4. **Cache theo nội dung** — OCR đọc lại cùng một dòng nhiều lần không tốn lần dịch thứ hai (`Pipeline._cache`).
5. Model luôn được nạp sẵn (warm), không nạp lại giữa các câu.
