# Cài đặt trên Windows (laptop GeForce 940MX)

Cùng một code chạy trên Windows và macOS. Khác biệt nằm ở profile `win-940mx` (tự chọn khi chạy trên Windows):
Hy-MT3-1.8B trên GPU, Whisper turbo / Cohere Nano trên CPU, VieNeu fp32.

## 1. Công cụ

```powershell
winget install astral-sh.uv          # Python + quản lý gói
winget install Gyan.FFmpeg           # ffmpeg + ffprobe (bắt buộc cho chế độ pipeline)
```

**llama.cpp (`llama-server.exe`)**: tải bản phát hành Windows từ github.com/ggml-org/llama.cpp/releases,
giải nén và thêm thư mục vào PATH.

- 940MX là đời Maxwell (compute 5.0). CUDA 13 đã bỏ Maxwell: chọn bản build **CUDA 12.x**, hoặc bản **Vulkan**
  (chậm hơn một chút nhưng chỉ cần driver).
- Driver NVIDIA cho Maxwell đã sang nhánh legacy: dùng bản driver mới nhất còn hỗ trợ 940MX.
- Kiểm tra loại bộ nhớ của 940MX bằng GPU-Z: bản GDDR5 dịch nhanh gấp ~2 lần bản DDR3.

## 2. Cài app

```powershell
git clone <repo> live-translator
cd live-translator
uv sync --extra batch --extra stt-cpu --extra tts
```

## 3. Chạy chế độ pipeline (cả video)

```powershell
uv run livetrans batch "D:\Phim" --to text --target vi --dry-run      # xem kế hoạch + thời gian ước tính
uv run livetrans batch "D:\Phim" --to text,speech --pick --download    # chọn video, cho phép tải model lần đầu
```

Lần đầu cần tải khoảng 3,4 GB model: Hy-MT3-1.8B Q4 (1,35 GB), Whisper turbo CT2 (1,6 GB, chỉ khi phim
không có phụ đề dạng chữ), VieNeu (~0,4 GB, chỉ khi có `speech`).

## Ước tính tốc độ trên 940MX (chưa đo)

| Việc | Tốc độ ước tính |
|---|---|
| Dịch | ~2–4 s/câu → phim 2 giờ (~1.500 câu): 1–1,7 giờ |
| Nhận dạng giọng nói (khi không có phụ đề) | ~bằng thời lượng phim (Whisper turbo int8, CPU 2 nhân) |
| Thuyết minh | ~0,5× thời lượng phim |

Chạy qua đêm là hợp lý. Dừng giữa chừng (Ctrl+C) rồi chạy lại cùng lệnh: app tiếp tục từ câu đã dịch cuối cùng.
