# Benchmark model

Đo trên chính máy chạy app: độ trễ, tốc độ so với thời gian thực (RTF), độ chính xác, và xuất bản dịch
cạnh nhau để chấm độ tự nhiên bằng mắt. Mỗi model chạy trong một tiến trình riêng.

## Chuẩn bị

```bash
uv sync --extra bench --extra tts --extra stt-mlx        # Mac; Windows: --extra stt-cpu thay cho stt-mlx
# Cohere Nano (chỉ để so sánh): thêm --extra stt-cohere (không cài cùng tts trong một môi trường)
# thêm --extra isolator nếu muốn thử bộ lọc giọng (không nằm trong profile)
brew install llama.cpp                                                  # Windows: tải bản CUDA/Vulkan
uv run livetrans models                                                 # danh sách model + dung lượng
```

Model **không bao giờ tự tải**: thêm `--download` khi bạn đồng ý tải (GGUF vào `models/`, còn lại vào cache Hugging Face).

## Chạy

```bash
uv run livetrans bench profile mac-m1 --download        # mọi model của profile + model so sánh
uv run livetrans bench mt hymt3-1.8b-q4,hymt3-7b-q4,qwen3-4b-q4
uv run livetrans bench mt hymt3-7b-q4 --no-context   # đo xem ngữ cảnh giúp được bao nhiêu
uv run livetrans bench stt whisper-turbo-mlx,cohere-nano
uv run livetrans bench tts vieneu-v3-turbo --precision int8
uv run livetrans bench report bench_results/<folder>     # dựng lại báo cáo
```

Kết quả nằm trong `bench_results/<thời gian>-<nền tảng>/`:
- `summary.md` — bảng số liệu cho từng model
- `mt_review.md` — các bản dịch đặt cạnh nhau theo từng cảnh, để chấm độ tự nhiên và xưng hô
- `*.jsonl` — từng dòng / từng clip, `*.meta.json` — thông tin máy, thời gian nạp, bộ nhớ

## Dữ liệu

- `data/mt_dialogue.jsonl` — thoại mẫu tự viết (Anh, Nhật, Trung → Việt; Việt → Anh), có cảnh kiểm tra xưng hô
  (vợ chồng, ông cháu, bạn học, vua tôi) và một cảnh mô phỏng lỗi OCR.
- `data/tts_lines_vi.txt` — câu thuyết minh tiếng Việt.
- `data/stt_clips.jsonl` — **bạn tự thêm** clip từ phim của bạn (không đưa vào repo). Cắt clip 2–6 s, mono 16 kHz:

```bash
ffmpeg -ss 00:12:34.5 -t 4 -i movie.mkv -vn -ac 1 -ar 16000 bench/data/clips/en_001.wav
```

  Rồi chép `stt_clips.example.jsonl` thành `stt_clips.jsonl` và điền câu đúng. Nên có 10–20 clip mỗi ngôn ngữ,
  gồm cả cảnh có nhạc nền để thấy bộ lọc giọng giúp được bao nhiêu (`--isolate`).
