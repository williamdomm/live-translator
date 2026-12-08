# Phát triển

```bash
uv sync --extra batch --extra bench --extra live --extra ocr-onnx   # đủ để chạy toàn bộ test
uv run pre-commit install                                           # ruff + mypy trước mỗi commit
uv run pytest                                                       # unit + integration (ffmpeg kèm sẵn)
uv run ruff check src tests && uv run ruff format src tests && uv run mypy
```

Quy ước:

- **Phân lớp**: `cli → application → domain ← adapters` (xem [docs/architecture.md](docs/architecture.md)).
  Logic mới nằm trong `domain`/`application` và nói chuyện với thư viện qua một port trong `domain/ports.py`.
- **Ưu tiên thư viện có sẵn**, được dùng rộng rãi; chỉ tự viết phần logic riêng của sản phẩm (ngữ cảnh, ghép câu,
  chọn nguồn, xếp lịch thuyết minh).
- Thư viện nặng hoặc theo nền tảng import **trong hàm** và khai báo trong một extra của `pyproject.toml`.
- Lỗi người dùng gặp được (thiếu công cụ, thiếu model, chưa hỗ trợ) ném lớp con của `livetrans.errors.LivetransError`;
  CLI in thông báo ngắn thay vì traceback.
- Test không cần model: dùng fake trong `livetrans.testing.fakes`. Test cần công cụ ngoài đánh dấu `integration`.
- Commit nhỏ, mô tả bằng tiếng Anh, CI phải xanh trên macOS và Windows.
