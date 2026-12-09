# livetrans

Dịch phim chạy hoàn toàn trên máy (macOS Apple Silicon và Windows), cho 4 ngôn ngữ Việt · Anh · Nhật · Trung.

| Chế độ | Đầu vào | Đầu ra |
|---|---|---|
| **live** | âm thanh hệ thống (kể cả khi đeo tai nghe) hoặc phụ đề trên màn hình (OCR) | phụ đề đè lên video và/hoặc thuyết minh |
| **batch** | file video hoặc thư mục video | `.srt` đã dịch, track thuyết minh, `.mkv` chứa track mới |

Model đang chọn (12/2026, theo số liệu công bố và đánh giá cộng đồng, chưa đo trên máy):

| | Mac M1 16GB | Windows 940MX |
|---|---|---|
| Nhận dạng giọng nói | live: Cohere Transcribe 2 Nano (GPU) · batch: Whisper turbo (MLX) | live: Cohere Nano (CPU) · batch: Whisper turbo (CTranslate2) |
| Dịch | batch: Hy-MT3-7B Q4 · live: Hy-MT3-1.8B Q4 (llama-server) | Hy-MT3-1.8B Q4, prompt rút gọn |
| Thuyết minh tiếng Việt | VieNeu-TTS v3 Turbo int8 | VieNeu-TTS v3 Turbo fp32 |
| OCR | Apple Vision | RapidOCR |

Tài liệu: [kiến trúc](docs/architecture.md) · [độ trễ](docs/latency.md) · [Windows](docs/windows.md) ·
[benchmark](bench/README.md) · [đóng góp](CONTRIBUTING.md)

## Cài đặt

Cần [uv](https://docs.astral.sh/uv/) và `llama-server` của llama.cpp trên PATH
(macOS: `brew install llama.cpp`; Windows: xem [docs/windows.md](docs/windows.md)). ffmpeg đi kèm qua
imageio-ffmpeg, không cần cài riêng.

```bash
# macOS
uv sync --extra batch --extra live --extra live-macos --extra stt-mlx --extra stt-cohere --extra ocr-macos --extra tts
# Windows
uv sync --extra batch --extra live --extra live-windows --extra stt-cpu --extra stt-cohere --extra ocr-onnx --extra tts
```

Model tải về lần đầu khi thêm `--download` (GGUF vào thư mục dữ liệu của hệ điều hành, đổi bằng
`LIVETRANS_MODELS_DIR`; model khác vào cache Hugging Face). `uv run livetrans models` liệt kê dung lượng.

## Dùng

**Giao diện** — chạy `livetrans` không kèm tham số (hoặc `livetrans ui`) để mở giao diện trong terminal:
chọn video bằng cây thư mục, xem kế hoạch, chạy có thanh tiến độ và nút dừng; bật/tắt dịch trực tiếp;
xem và tải model (kiểm tra dung lượng ổ đĩa trước khi tải). Dùng được cả chuột lẫn phím.

```bash
uv run livetrans
```

![Trang chủ](docs/images/tui-home.svg)
![Dịch video](docs/images/tui-batch.svg)

**Dòng lệnh** — mọi việc trong giao diện đều làm được bằng lệnh:

```bash
# Live: nghe âm thanh hệ thống, hiện phụ đề tiếng Việt
uv run livetrans live --source audio --to text --target vi --download
# Live: đọc phụ đề trên màn hình (kéo chọn vùng), thuyết minh tiếng Việt
uv run livetrans live --source screen --to speech --target vi

# Batch: xem kế hoạch + ước tính thời gian, rồi chạy
uv run livetrans batch ~/Movies --to text,speech --target vi --dry-run
uv run livetrans batch ~/Movies --to text,speech --target vi --pick --download
```

- Batch tự chọn nguồn tốt nhất: phụ đề chữ kèm theo (`phim.en.srt`) → phụ đề chữ trong video → âm thanh.
  Đã có phụ đề đích thì dùng lại. Dịch có ngữ cảnh hai chiều (câu trước + 3 câu sau), ghép câu bị cắt đôi,
  `--scene-detect` để reset ngữ cảnh đúng chỗ chuyển cảnh. Dừng giữa chừng rồi chạy lại: tiếp tục từ chỗ dừng.
- Thuyết minh hiện chỉ có tiếng Việt; phụ đề có cả 4 ngôn ngữ.
- **Nơi lưu kết quả**: mặc định cạnh mỗi video (`phim.vi.srt`, `phim.vi.mkv` = bản sao phim kèm track
  tiếng Việt, và thư mục làm việc `phim.livetrans/`). Chọn thư mục khác ở ô "Save results to" trên màn
  hình batch (app nhớ cho lần sau), `--out <thư mục>` khi chạy lệnh, hoặc
  `uv run livetrans config --batch-out <thư mục>` (`--batch-out ""` để quay lại cạnh video).
- **Văn phong**: `--style natural` (mặc định) · `uncensored` (phóng khoáng, giữ nguyên chửi thề và cảm xúc)
  · `clean` (lịch sự, làm nhẹ từ tục). Xem [docs/style.md](docs/style.md).
- **Ngôn ngữ của app**: tiếng Anh (mặc định) hoặc tiếng Việt. Đổi ở màn hình chính (phím `g`) hoặc
  `uv run livetrans config --ui-language vi`.

## Trạng thái

- [x] Khung pipeline, ports & adapters, profile phần cứng, catalog model
- [x] Quản lý ngữ cảnh: ghép câu, ngữ cảnh theo khối, chuyển cảnh, xưng hô, sổ tay tên riêng, tóm tắt cảnh
- [x] Batch (macOS + Windows): phụ đề / âm thanh → .srt, thuyết minh, .mkv; tiếp tục khi bị ngắt
- [x] Live: âm thanh hệ thống (Windows WASAPI, macOS ScreenCaptureKit) / OCR màn hình → overlay, thuyết minh
- [x] Benchmark model; CI (ruff, mypy, pytest trên macOS + Windows)
- [x] Giao diện terminal (Textual): dịch video, dịch trực tiếp, quản lý model; tiếng Anh / tiếng Việt
- [x] Văn phong dịch: tự nhiên / phóng khoáng (giữ chửi thề) / lịch sự
- [x] Tối ưu RAM: batch đỉnh 4,96 → 3,28 GB, live 3,42 → 2,98 GB ([docs/memory.md](docs/memory.md))
- [x] Chạy thật trên M1: Hy-MT3-7B, Whisper turbo, VieNeu (số đo trong docs/latency.md)
- [ ] Chạy thật trên 940MX; chạy thật chế độ live
- [ ] Thuyết minh Anh/Nhật/Trung; Cohere Nano GGUF; extension trình duyệt cho phim có DRM
