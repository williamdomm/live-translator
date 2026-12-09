# Bộ nhớ (RAM)

Đo bằng "physical footprint" (cột Memory của Activity Monitor) của app và mọi tiến trình con, lấy mẫu mỗi
0,25 s, trên Mac M1 16 GB (09/12/2026).

| Lượt chạy | Trước | Sau |
|---|---|---|
| Batch 2 video × 3 phút (nhận dạng giọng → dịch 7B → thuyết minh), đỉnh | 4,96 GB | **3,28 GB** |
| Live 150 s (Cohere Nano + Hy-MT3-1.8B), đỉnh | 3,42 GB | **2,98 GB** |
| Server dịch 7B (batch) | 1,2–1,5 GB | 0,41–0,50 GB |
| Server dịch 1.8B (live) | 0,72 GB | 0,29 GB |
| Nhận dạng giọng nói batch, file 37 phút (Whisper turbo), đỉnh | 4,42 GB | **3,15 GB**, phẳng suốt file |

Tốc độ không đổi (live: bản dịch cuối 1,29 s sau câu thoại so với 1,27 s; batch ~2,5 s/câu như trước).

## Đã làm

1. **Khung ngữ cảnh của model dịch vừa đủ.** llama-server giữ chỗ bộ nhớ đệm (KV cache) cho cả khung ngay từ
   đầu: 7B tốn 128 KB mỗi token, nên khung 8 192 token chiếm 1,07 GB trong khi câu lệnh dài nhất đo được là
   517 token. Giờ khung là 4 096 (`llm_ctx` trong profile), bản nháp live 2 048.
2. **Bộ nhớ đệm dạng q8_0 trên Mac** (`kv_cache_type`): một nửa dung lượng, cần flash attention của Metal.
   Windows (940MX) để mặc định vì chưa kiểm chứng flash attention trên GPU Maxwell; riêng bước 1 đã giảm một
   nửa VRAM dành cho bộ nhớ đệm của 1.8B (0,54 → 0,27 GB), quan trọng với card 2 GB.
3. **Batch chỉ giữ một nhóm model nặng một lúc**: nhận dạng giọng nói, dịch, hoặc thuyết minh. Gọi nhóm này
   thì nhả các nhóm kia. Trước đây model thuyết minh chạy cùng server dịch, rồi còn nằm lại suốt video sau
   (cạnh Whisper). Nạp lại server dịch mất ~5 s mỗi video; trọng số vẫn nằm trong bộ đệm file của hệ điều hành.
4. **Track thuyết minh ghi thẳng ra đĩa từng câu** thay vì dựng cả track trong RAM: ở 48 kHz, phim 2 giờ là
   1,4 GB float32 (gấp đôi lúc nối mảng). Câu nào to quá ngưỡng chỉ câu đó bị giảm âm lượng.

5. **Nhận dạng giọng nói batch đọc file theo đoạn ~10 phút** (`adapters/stt/pieces.py`). Trước đây Whisper
   đọc cả file và tính phổ mel cho cả phim (phim 2 giờ: ~0,8 GB). Chỗ cắt nằm giữa khoảng lặng dài nhất
   trong phút cuối của đoạn. Cắt vào nửa giây yên lặng nhất thì có lúc rơi sát trước câu thoại và Whisper
   nghe sai từ đầu tiên ("Tom, there she is" → "Done. There she is"). Ngôn ngữ nhận ở đoạn đầu được giữ
   cho các đoạn sau. Trên Mac còn phải dọn bộ nhớ tạm của MLX sau mỗi đoạn: không dọn thì nó tăng
   ~0,5 GB mỗi đoạn (3,0 → 4,4 GB). Đo trên phim lặp thành 37 phút: lúc cao nhất 4,42 → 3,15 GB và giữ
   phẳng, nên phim càng dài càng lợi. Kết quả nhận dạng quanh các chỗ cắt khớp với cách đọc cả file.
6. **Lọc câu ghi công Whisper tự bịa** ("Transcribed by…", "Subtitles by…", "Thanks for watching"),
   thường xuất hiện trên đoạn nhạc hoặc khoảng lặng.

## Còn lại

- Sau khi nhả model thuyết minh, app còn giữ ~0,5 GB: thư viện đã nạp (onnxruntime và các thư viện đi kèm), không
  trả lại được khi app còn chạy. Đã thử trả bộ nhớ cho hệ điều hành (`malloc_zone_pressure_relief`): không có tác dụng.
- Chế độ live nạp mọi thứ một lần cho cả phiên (cần phản hồi ngay); tắt live là trả hết bộ nhớ.
