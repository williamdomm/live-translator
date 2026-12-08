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

4 chế độ = {audio, subtitle} × {text, speech}. Mỗi khối là một plugin theo `core/interfaces.py`.

## Ngữ cảnh giữa các câu (`core/context.py`)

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

## Thư mục

| Đường dẫn | Nội dung |
|---|---|
| `src/livetrans/core/` | kiểu dữ liệu, interface plugin, orchestrator, đo độ trễ |
| `src/livetrans/config.py` | chế độ và profile phần cứng (`mac-m1`, `win-940mx`) |
| `src/livetrans/plugins/capture/` | WASAPI process loopback (Win), Core Audio Process Tap / ScreenCaptureKit (Mac), chụp vùng màn hình |
| `src/livetrans/plugins/ocr/` | Apple Vision, RapidOCR, Windows.Media.Ocr |
| `src/livetrans/plugins/audio/` | Inworld Voice Isolator — để thử, không nằm trong profile (chậm trên CPU, không khử vang) |
| `src/livetrans/plugins/stt/` | Silero VAD + Whisper large-v3-turbo (Mac, MLX) / Cohere Transcribe 2 Nano (940MX) |
| `src/livetrans/plugins/mt/` | Hy-MT3 / Qwen3 qua `llama-server` (llama.cpp), prompt ngữ cảnh + xưng hô + bảng tên riêng |
| `src/livetrans/plugins/tts/` | VieNeu-TTS v3 Turbo (Việt), Kokoro (Anh/Nhật/Trung) |
| `src/livetrans/plugins/overlay/` | cửa sổ PySide6 trong suốt, click xuyên, luôn nằm trên, loại khỏi ảnh chụp |
| `src/livetrans/models.py` | danh sách model ứng viên, nguồn tải, dung lượng, giấy phép |
| `src/livetrans/bench/` | benchmark: độ trễ, RTF, WER/CER, chrF, bảng so sánh bản dịch |
| `src/livetrans/plugins/dummy.py` | plugin giả không cần model, dùng cho test |

## Ràng buộc nền tảng quan trọng

- Bắt tiếng hệ thống (kể cả tai nghe) **và loại tiếng của chính app**: Windows
  `PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE`; macOS `excludesCurrentProcessAudio` (ScreenCaptureKit)
  hoặc Process Tap (14.2+, có thể tắt tiếng gốc để tự trộn lại khi thuyết minh).
- Overlay phải bị loại khỏi ảnh chụp để OCR không đọc lại bản dịch: `WDA_EXCLUDEFROMCAPTURE` / `SCContentFilter`.
- Video có DRM thường bị chụp thành màu đen → dùng extension trình duyệt để lấy phụ đề dạng chữ.
- Giấy phép: NLLB và MMS-TTS là CC-BY-NC (không thương mại).
