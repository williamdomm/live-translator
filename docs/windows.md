# Cài đặt trên Windows (laptop GeForce 940MX)

Cùng một code chạy trên Windows và macOS. Khác biệt nằm ở profile `win-940mx` (tự chọn khi chạy trên Windows):
Hy-MT3-1.8B trên GPU, nhận dạng giọng nói trên CPU (live: Cohere Transcribe 2 Nano, batch: Whisper turbo), VieNeu fp32.

## 1. Công cụ

```powershell
winget install astral-sh.uv          # Python + quản lý gói (ffmpeg đi kèm app, không cần cài riêng)
```

**llama.cpp (`llama-server.exe`)**: tải bản phát hành Windows từ github.com/ggml-org/llama.cpp/releases,
giải nén và thêm thư mục vào PATH.

- 940MX là đời Maxwell (compute 5.0). CUDA 13 đã bỏ Maxwell: chọn bản build **CUDA 12.x**, hoặc bản **Vulkan**
  (chậm hơn một chút nhưng chỉ cần driver).
- Driver NVIDIA cho Maxwell đã sang nhánh legacy: dùng bản driver mới nhất còn hỗ trợ 940MX.
- Kiểm tra loại bộ nhớ của 940MX bằng GPU-Z: bản GDDR5 dịch nhanh gấp ~2 lần bản DDR3.

## 2. Cài app

```powershell
git clone https://github.com/williamdomm/live-translator.git
cd live-translator
uv sync --extra batch --extra live --extra live-windows --extra stt-cpu --extra stt-cohere --extra ocr-onnx --extra tts
```

## 3. Chế độ live

```powershell
uv run livetrans live --source audio --to text --target vi --download   # âm thanh hệ thống, cả tai nghe
uv run livetrans live --source screen --to text --target vi             # kéo chọn vùng phụ đề
```

Khi bật thuyết minh, app tạm hạ âm lượng các ứng dụng khác (pycaw) và bỏ qua phần âm thanh thu được trong lúc
chính nó đang đọc, để không tự dịch lại giọng mình.

## 4. Chế độ batch (cả video)

```powershell
uv run livetrans batch "D:\Phim" --to text --target vi --dry-run      # xem kế hoạch + thời gian ước tính
uv run livetrans batch "D:\Phim" --to text,speech --pick --download    # chọn video, cho phép tải model lần đầu
```

Lần đầu cần tải: Hy-MT3-1.8B Q4 (1,35 GB); Whisper turbo CT2 (1,6 GB, batch khi phim không có phụ đề chữ)
Cohere Transcribe 2 Nano (0,9 GB, live); VieNeu (~0,4 GB, khi có `speech`).

## Ước tính tốc độ trên 940MX (chưa đo)

| Việc | Tốc độ ước tính |
|---|---|
| Dịch | ~2–4 s/câu → phim 2 giờ (~1.500 câu): 1–1,7 giờ |
| Nhận dạng giọng nói (khi không có phụ đề) | ~bằng thời lượng phim (Whisper turbo int8, CPU 2 nhân) |
| Thuyết minh | ~0,5× thời lượng phim |

Chạy qua đêm là hợp lý. Dừng giữa chừng (Ctrl+C) rồi chạy lại cùng lệnh: app tiếp tục từ câu đã dịch cuối cùng.
