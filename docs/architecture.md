# Kiến trúc

```
            ┌──────────────── nguồn ────────────────┐
 loa/tai nghe ─► AudioSource (loopback, trừ tiếng app) ─► VAD ─► SpeechRecognizer ─┐
 màn hình ─────► TextSource (OCR vùng phụ đề | extension | file phụ đề) ─────────┤
                                                                                    ▼
                                                     Pipeline (asyncio, cache, ngữ cảnh)
                                                                                    │ Translator (LLM, stream token)
                                              ┌─────────────────────────────────────┴───────────┐
                                              ▼                                                 ▼
                                    TextSink: overlay                         SpeechSink: TTS + hạ tiếng gốc
```

4 chế độ = {audio, screen} × {text, speech}. Mỗi khối là một adapter sau một *port* trong `domain/ports.py`.

## Phân lớp (ports & adapters)

```
cli/            Typer: parse tham số, in kết quả — không chứa logic
tui/            Textual: giao diện terminal (gọi application, chạy live trong tiến trình con)
application/    use case: live (pipeline, VAD segmenter, OCR source, voice-over), batch (job, dịch, dub), bench
domain/         thuần Python, không I/O: kiểu dữ liệu, ngữ cảnh, ports (Protocol), đo độ trễ
adapters/       mọi thư viện / API hệ điều hành: llm, stt, tts, vad, capture, ocr, overlay, media, ducking
config/         settings (env LIVETRANS_*), catalog model, profile phần cứng
testing/        fake cho test, không cần model
```

Quy tắc phụ thuộc: `cli → application → domain ← adapters`; `domain` không import gì ngoài thư viện chuẩn và
numpy. Import thư viện nặng / theo nền tảng đặt trong hàm (lazy) để máy chỉ cần cài extra mình dùng.

## Ngữ cảnh giữa các câu (`domain/context.py`)

| Tầng | Làm gì | Mac M1 | 940MX |
|---|---|---|---|
| Ghép câu (`SentenceMerger`) | Câu bị cắt qua 2 dòng ("…that..." + "...I was…", "，", "、", từ nối cuối dòng) được gộp rồi mới dịch; chờ tối đa 1,2 s | có | có |
| Ngữ cảnh ngắn hạn | Các câu trước của cảnh + bản dịch, gửi theo khối (tăng tới max rồi cắt về min) để giữ KV cache | 8–16 câu | 6–12 câu |
| Chuyển cảnh | Im lặng > 10 s (hoặc gọi `new_scene()`) → xóa ngữ cảnh ngắn hạn, giữ sổ tay | có | có |
| Xưng hô | Ghi lại anh/em, cậu/tớ, bệ hạ/thần… đã dùng trong cảnh (theo người nói nếu STT có nhãn) | có | không đưa vào prompt (1.8B) |
| Sổ tay tên riêng | Bảng người dùng nhập + tên tự rút ra (LLM phụ, chỉ nhận cặp thật sự có trong câu); bản đầu tiên thắng | có | chỉ bảng người dùng |
| Tóm tắt cảnh | LLM phụ viết 1–2 câu mỗi 20 câu, chạy nền | có | không |

Prompt xếp từ ổn định nhất tới hay đổi nhất: sổ tay → tóm tắt → các câu trước → xưng hô → câu cần dịch.
Giới hạn đã biết: tên đứng đầu câu tiếng Anh không được đoán là tên riêng; tiếng Trung không có bộ đoán tên rẻ
nên mọi câu ≥ 4 chữ Hán đều được gửi cho LLM phụ.

## Thư viện dùng cho từng việc

| Việc | Thư viện |
|---|---|
| CLI, giao diện terminal, hiển thị, log | Typer, Textual, Rich |
| Cấu hình, kiểm tra dữ liệu | pydantic, pydantic-settings, platformdirs |
| Gọi LLM (llama-server) | openai SDK (API tương thích OpenAI), httpx, tenacity |
| Tải model | huggingface_hub |
| Đọc/ghi video | PyAV (probe), imageio-ffmpeg (ffmpeg kèm sẵn, không cần cài) |
| Phụ đề | pysubs2 (SRT/ASS/VTT), charset-normalizer (đoán mã hoá) |
| Chuyển cảnh (batch) | PySceneDetect |
| VAD | pysilero-vad (Silero, không cần PyTorch) |
| Nhận dạng giọng nói | mlx-whisper (Mac), faster-whisper (Windows) |
| Âm thanh hệ thống | SoundCard (WASAPI loopback, Windows), ScreenCaptureKit qua PyObjC (macOS) |
| Resample | soxr |
| Chụp màn hình, phát hiện đổi phụ đề | mss, ImageHash |
| OCR | ocrmac (Apple Vision), RapidOCR (ONNX) |
| Overlay | PySide6 + qasync (asyncio trong vòng lặp Qt) |
| Phát âm thanh, hạ âm lượng app khác | sounddevice, pycaw (Windows) |
| Benchmark | jiwer (WER/CER), sacrebleu (chrF), psutil |
| Chất lượng code | ruff, mypy, pytest, pre-commit, GitHub Actions (macOS + Windows) |

## Ràng buộc nền tảng quan trọng

- Bắt tiếng hệ thống (kể cả tai nghe) **và không tự nghe lại thuyết minh**: macOS dùng
  `excludesCurrentProcessAudio` của ScreenCaptureKit; Windows (SoundCard loopback) chặn bằng `EchoGate` — bỏ
  phần âm thanh thu được trong lúc app đang đọc thuyết minh.
- Overlay phải bị loại khỏi ảnh chụp để OCR không đọc lại bản dịch: `WDA_EXCLUDEFROMCAPTURE` / `SCContentFilter`.
- Video có DRM thường bị chụp thành màu đen → dùng extension trình duyệt để lấy phụ đề dạng chữ.
- Giấy phép: NLLB và MMS-TTS là CC-BY-NC (không thương mại).
