# livetrans

Dịch trực tiếp khi xem phim, chạy hoàn toàn local trên Mac M1 và Windows (940MX):

- lời nói → phụ đề dịch · lời nói → thuyết minh
- phụ đề trên hình → phụ đề dịch · phụ đề trên hình → thuyết minh
- Ngôn ngữ: Việt, Anh, Nhật, Trung. Bản dịch hiện bằng overlay đè lên video đang phát (web hay player trên máy).

Tài liệu: [kiến trúc](docs/architecture.md) · [ngân sách độ trễ](docs/latency.md) · [benchmark model](bench/README.md)

Model đang chọn (12/2026, theo số liệu công bố và đánh giá cộng đồng, chưa đo trên máy):

| | Mac M1 16GB | Windows 940MX |
|---|---|---|
| STT | Whisper large-v3-turbo (MLX) | Cohere Transcribe 2 Nano (GGUF Q4) |
| Dịch | Hy-MT3-7B Q4 (llama-server) | Hy-MT3-1.8B Q4, prompt rút gọn |
| Thuyết minh tiếng Việt | VieNeu-TTS v3 Turbo int8 | VieNeu-TTS v3 Turbo fp32 |
| Lọc nhạc nền | không dùng | không dùng |

Lý do từng lựa chọn ghi trong `src/livetrans/config.py`. Xem `uv run livetrans models` / `profiles`.

## Hai chế độ

**Pipeline (cả video)** — chạy trên macOS và Windows, cần ffmpeg:

```bash
livetrans batch <video hoặc thư mục>... --to text|speech|text,speech --target vi|en|ja|zh \
    [--pick | --select 1,3-5] [--source en] [--out DIR] [--glossary names.json] [--dry-run] [--download]
```

- Tự chọn nguồn tốt nhất: phụ đề chữ kèm theo (`phim.en.srt`) → phụ đề chữ trong video → âm thanh (Whisper).
  Đã có phụ đề đích (ví dụ tiếng Việt) thì dùng lại, không dịch.
- Dịch cả phim với ngữ cảnh hai chiều: các câu trước, **3 câu sau**, sổ tay tên riêng (Mac: lượt rút tên riêng
  trước khi dịch), ghép câu bị cắt đôi.
- Đầu ra: `phim.vi.srt`, giọng thuyết minh (tiếng gốc nhỏ lại khi có lời thuyết minh), và `phim.vi.mkv` chứa
  thêm track phụ đề / audio mới (giữ nguyên track gốc).
- Thuyết minh hiện chỉ có tiếng Việt; phụ đề thì cả 4 ngôn ngữ.
- Dừng giữa chừng rồi chạy lại: tiếp tục từ chỗ dừng (kết quả trung gian trong `phim.livetrans/`).

**Live** — dịch thứ đang phát (overlay / thuyết minh trực tiếp): `livetrans live`, đang làm.

Cài trên Windows: [docs/windows.md](docs/windows.md).

## Chạy thử khung (chưa cần model)

```bash
uv sync
uv run livetrans demo      # pipeline với plugin giả, in bảng độ trễ từng bước
uv run livetrans profiles  # model được chọn cho từng profile phần cứng
uv run pytest
```

## Trạng thái

- [x] Khung pipeline, interface plugin, đo độ trễ, profile phần cứng
- [x] Bộ benchmark model (dịch, STT, TTS, lọc giọng)
- [x] Quản lý ngữ cảnh: ghép câu bị cắt, ngữ cảnh theo khối, chuyển cảnh, xưng hô, sổ tay tên riêng, tóm tắt cảnh
- [ ] Chạy benchmark trên M1 và 940MX, chốt model
- [x] Chế độ pipeline (cả video, macOS + Windows): phụ đề / âm thanh → .srt, thuyết minh, .mkv; tiếp tục khi bị ngắt
- [ ] Chạy thử pipeline với model thật và ffmpeg
- [ ] MVP Mac: bắt âm thanh → lọc giọng → STT → dịch → overlay
- [ ] Thuyết minh (TTS + hạ tiếng gốc)
- [ ] OCR vùng phụ đề + extension trình duyệt
- [ ] Windows / profile 940MX
- [ ] Chế độ file trên máy (dịch trước, độ trễ 0)
