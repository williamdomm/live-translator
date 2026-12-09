# Độ trễ

## Đo thật trên Mac M1 16GB (08/12/2026)

llama.cpp build 12977 (Metal), Hy-MT3-7B Q4_K_M, 48 câu thoại mẫu (`bench/data/mt_dialogue.jsonl`):

| Cấu hình | Chữ đầu tiên p50 / p90 | Đủ câu p50 / p90 |
|---|---|---|
| llama-server mặc định (4 slot), hướng dẫn ở cuối prompt | 1,59 / 1,63 s | 3,36 / 4,61 s |
| 1 slot + `--cache-reuse`, hướng dẫn cố định đưa lên đầu prompt | **0,83 / 1,09 s** | **2,76 / 4,35 s** |

- Sinh chữ ~10 token/s (gần giới hạn băng thông bộ nhớ M1 cho 4,4 GB trọng số); xử lý prompt ~110 token/s.
  Mỗi câu chỉ còn ~80 token prompt phải tính lại nhờ dùng lại KV cache.
- Whisper large-v3-turbo (MLX): video 20 s tiếng Anh nhận dạng gần như đúng từng chữ.
- VieNeu-TTS v3 Turbo int8 (CPU): RTF 0,2–0,3, âm thanh đầu tiên sau 0,1–0,35 s; nạp model lần đầu ~90 s.
- Batch end-to-end (phụ đề → dịch → thuyết minh → mkv): ~3,2 s/câu với 7B.

Hệ quả: với 7B trên M1 thường, một dòng dịch xong sau ~2,8 s — ổn cho batch và TTT, chậm cho STT live.
Hy-MT3-1.8B (sinh nhanh hơn ~4 lần) là ứng viên cho live nếu chấp nhận chất lượng thấp hơn; cần đo.

## Nhận dạng giọng nói nhanh hơn cho live (09/12/2026)

`livetrans bench stt --detect`, 67 đoạn (giọng đọc macOS cho en/vi/ja/zh + 8 đoạn giọng thật FLEURS từ repo
Cohere), tự nhận ngôn ngữ như chế độ live. Lỗi = WER (en, vi) / CER (ja, zh).

| Model | ms / đoạn (p50) | en | vi | ja | zh* | giọng thật |
|---|---|---|---|---|---|---|
| Whisper large-v3-turbo (MLX) | 2 581 | 2,8% | 8,0% | 6,2% | 20,0% | 10,3% |
| Whisper small (MLX) | 581 | 3,9% | 14,7% | 8,6% | 126,7% | 21,7% |
| **Cohere Transcribe 2 Nano (GPU Mac)** | **190** | 2,8% | **4,4%** | **4,3%** | 24,6% | **8,4%** |
| Cohere Transcribe 2 Nano (CPU, ước cho Windows) | 869 | 2,8% | 4,4% | 4,3% | 24,6% | 8,4% |

\* giọng tiếng Trung của macOS đọc kém nên cả hai model sai giống nhau; trên giọng thật Cohere ngang Whisper.
Đoạn giọng thật lấy từ repo của Cohere, có thể thiên vị cho Cohere.

Live trên phim (150 s Tears of Steel), bản dịch cuối sau khi nói xong p50 / max:

| STT + dịch | không bản nháp | có bản nháp (0,8 s) |
|---|---|---|
| Whisper turbo + Hy-MT3-1.8B | 4,3 / 7,4 s | 5,7 / 15,2 s |
| **Cohere Nano + Hy-MT3-1.8B** | 1,8 / 5,6 s | **1,4 / 6,9 s** — bản dịch đầu tiên 1,9 s sau khi *bắt đầu* nói |
| Cohere Nano + Hy-MT3-7B | 4,4 / 14,5 s | — |

Mặc định mới cho live: Cohere Nano (Mac: GPU, Windows: CPU) + Hy-MT3-1.8B; bản nháp bật trên Mac.

## Chế độ live đo thật trên M1 (09/12/2026)

`livetrans bench live` phát 150 s đầu của Tears of Steel theo thời gian thực qua đúng pipeline live
(Silero VAD → Whisper turbo MLX → dịch → overlay), mốc thời gian theo thời điểm âm thanh phát ra.

| Cấu hình | Bản dịch cuối sau khi nói xong p50 / max |
|---|---|
| Hy-MT3-7B (+ bản nháp 1.8B) | 32,5 / 66 s — tụt lại: Whisper và 7B tranh nhau một GPU |
| Hy-MT3-1.8B + bản nháp khi đang nói | 5,7 / 15,2 s |
| **Hy-MT3-1.8B, không bản nháp (mặc định live)** | **4,3 / 7,4 s** |

Phát hiện khi đo:
- Whisper turbo luôn xử lý khung 30 s: **~1,4 s mỗi câu dù câu chỉ 1–2 s**; chạy cùng lúc với model dịch thì
  cả hai chậm (dịch 0,75 → 5,2 s, Whisper 1,4 → 2,6 s).
- Hy-MT3-1.8B: chữ đầu 0,19 s, đủ câu 0,59 s (7B: 0,78 / 2,64 s) nhưng dịch kém hơn rõ (xưng hô chung chung,
  vài lỗi nghĩa) → batch vẫn dùng 7B.
- Speculative decoding không dùng được: 1.8B và 7B khác tokenizer (llama.cpp từ chối); n-gram speculation
  chậm hơn (2,69 / 2,92 s so với 2,64 s).
- Bản nháp khi đang nói không giúp với thoại phim ngắn (trung vị 1,3 s): câu đã xong trước khi có bản nháp.
- Gộp các câu đang chờ dịch thành một lượt (catch-up) kéo p50 từ 12,9 xuống 7,1 s với 7B.

Nút thắt còn lại cho live: thời gian nhận dạng giọng nói (Whisper 30 s window). Hướng tiếp: model nhận dạng
streaming (không đệm 30 s) cho live.

# Ngân sách độ trễ (ước tính ban đầu)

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
