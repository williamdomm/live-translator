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

## Chữ trong app (tiếng Anh / tiếng Việt)

Chữ người dùng thấy viết bằng tiếng Anh trong code, bọc trong `_()` (hoặc `ngettext()` khi có số nhiều) từ
`livetrans.i18n`; chèn biến bằng `.format(name=...)`, không dùng f-string bên trong `_()`. Bản tiếng Việt nằm
ở `src/livetrans/i18n/locales/vi/LC_MESSAGES/livetrans.po` (gettext chuẩn, Babel dịch sang dạng máy đọc
lúc chạy nên không cần bước build). Sau khi thêm hoặc sửa chữ:

```bash
uv run pybabel extract -F babel.cfg --no-location --sort-output --project=livetrans --omit-header \
    -o src/livetrans/i18n/locales/livetrans.pot src
uv run pybabel update -i src/livetrans/i18n/locales/livetrans.pot -d src/livetrans/i18n/locales -D livetrans \
    --no-fuzzy-matching --width 110
# rồi điền msgstr còn trống trong livetrans.po
```

Test `test_every_ui_string_has_a_vietnamese_translation_with_the_same_placeholders` báo chữ nào chưa dịch.
Dòng log kỹ thuật, help của lệnh và benchmark để tiếng Anh, không cần dịch.
