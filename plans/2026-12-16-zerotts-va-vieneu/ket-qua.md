# Colin TTS Studio 0.7.0 · Kết quả cập nhật tại máy

**Ngày 16/12/2026 · Windows · CPU Intel Core i9-10900 · 64 GiB RAM**

## Chọn giọng cho từng bộ truyện

| Trường hợp | Cách chọn |
|---|---|
| Truyện đang đọc | Chọn đúng tệp và **Lượt đã lưu**. Tiếp tục bằng chính mô hình và giọng trước đó. |
| Truyện đã dùng VieNeu v3.6.4 | Giữ **VieNeu v3 Turbo 3.6.4**. Một số giọng cùng tên ở bản mới có dữ liệu khác. |
| Nghe mẫu | Trong Studio, chọn ZeroTTS, lọc theo tên, giới tính hoặc thể loại. Nhấp đúp hoặc bấm **Nghe giọng mẫu**. Bấm **Dùng giọng này** khi muốn áp dụng. |
| Thử Mai Chi mới | Chọn **ZeroTTS ONNX INT8** rồi chọn **Mai Chi (09/2026)**. Mã mới là `maichi_20260915`. Mã `maichi` vẫn là giọng cũ. |
| Thử giọng VieNeu mới | Chọn **VieNeu v3 Turbo 3.8.7**. Bản này có thêm Thiền Tâm Đức và Adam bựa. |

Hai lựa chọn mới chạy cục bộ và cần chọn chủ động. Việc chuyển từ FP32 sang INT8 có thể làm khác cách đọc dù dữ liệu người nói giống nhau. Giữ cả mã mô hình, giọng, nhịp nghỉ và thiết lập lấy mẫu cho những bộ cần liền giọng.

## Những gì được giữ nguyên

- Đã so với bản sao trước cập nhật. Cả năm khai báo cũ trong danh mục khớp từng trường và SHA-256 của 201 tệp giọng, mẫu, thông tin liên quan đều khớp. Tám giọng ZeroTTS và 23 giọng VieNeu 3.6.4 giữ nguyên mã.
- Thử đọc một đoạn bằng giọng Mai Chi với cùng seed trên mã nguồn `b693db2` và mã đã sửa cách ghi WAV. Tệp trước và sau trùng từng byte trên ONNX FP32 và trên GGUF Q8_0. Phép thử này chỉ xác nhận trường hợp đã đo.
- Các lượt cũ giữ nguyên dữ liệu và cách so sánh đầu vào. Hàng đợi Qt sao chép thiết lập trước khi khởi chạy. Lượt cục bộ mới dùng giọng cố định có lưu dấu kiểm tra dữ liệu giọng nếu đã cài. Khi tiếp tục, sai hoặc thiếu phiên bản sẽ có thông báo. Khôi phục đúng tệp gốc rồi tiếp tục, hoặc chọn giọng khác cho một lượt mới.
- Hai môi trường VieNeu độc lập. Chỉ khi chọn 3.8.7 mới có ánh xạ Minh Quân → Hải Đăng, Mạnh Dũng → Quốc Tuấn, Anh Khôi → Thiện Minh. Đã sinh âm thanh cho toàn bộ 23 và 25 giọng, thử batch của cả hai bản, thử bí danh và mẫu tham chiếu trên 3.8.7. Phiên bản mới nạp bộ khử nhiễu khi cần mẫu tham chiếu.

## Đo trên 864 câu đọc

Mỗi mô hình đọc 12 câu trên tám giọng gốc, thực hiện ba lượt sau khi nạp. Mỗi lượt có thêm một câu khởi động được đo riêng. Đo bộ nhớ của tiến trình tổng hợp cùng tiến trình con. RTF là số giây xử lý chia cho số giây âm thanh. Tải CPU thay đổi do chạy thử truyện dài cùng lúc, nên các số đo phù hợp để tham khảo trên máy này.

| Mô hình | Giây khởi động và đọc câu đầu, khoảng đo | RTF ba lượt | RTF gộp | RAM đỉnh | Mẫu PCM chạm biên |
|---|---:|---|---:|---:|---:|
| ONNX FP32 | 9,73–22,06 | 2,38 / 2,04 / 3,06 | 2,49 | 1.209 MiB | 38 |
| GGUF Q8_0 | 3,87–4,14 | 0,63 / 0,48 / 1,39 | 0,84 | 597 MiB | 19 |
| ONNX INT8 | 5,54–8,92 | 0,50 / 0,52 / 0,93 | 0,65 | 691 MiB | 14 |

INT8 dùng ít hơn khoảng 43% RAM đỉnh so với FP32 ở phép thử ngắn. Tất cả WAV đều có tín hiệu mono 48 kHz. Kiểm tra bằng nhận dạng lời nói cục bộ và nghe chọn mẫu cho thấy cần chú ý âm đầu, tên riêng, chữ số và từ tiếng Anh. Số mẫu PCM chạm biên đếm các giá trị cực đại hoặc cực tiểu, không phải số câu lỗi.

## Thử hai chương tự tạo

Dữ liệu thử tách biệt với truyện của người dùng. Mỗi chương có 174 đoạn, mỗi đoạn hai câu. Mỗi tiến trình dùng hai luồng mô hình và hai luồng giải mã, chạy song song. Đây là kết quả toàn chương **trước khi sửa lỗi bỏ câu**.

| Giọng INT8 | Độ dài WAV | SRT theo đoạn | Tiếng căn được | RAM đỉnh tiến trình tổng hợp |
|---|---:|---:|---:|---:|
| Mai Chi gốc | 18 phút 22,84 giây | 174/174 | 4.011/4.013 | 797 MiB |
| Gia Huy | 19 phút 57,64 giây | 174/174 | 3.911/4.010 | 807 MiB |

Hai chương có đủ văn bản trong SRT theo đoạn, các mốc tăng dần, không chồng lấn, điểm cuối khớp WAV và khoảng nghỉ giữa đoạn là 0,6 giây. RAM đỉnh của tiến trình ứng dụng thử, gồm cả căn phụ đề trên CPU, lần lượt khoảng 1.585 và 1.657 MiB.

**Lỗi đã xác nhận bằng nghe.** Khi nhiều câu nằm trong cùng một lần sinh, Gia Huy dừng sớm ở các đoạn 13, 18, 91, 129, 138 và 140. Mai Chi có hai mốc thiếu độ tin cậy, từ “Huy” ở đoạn 72 và “bà” ở đoạn 82. Tên “Huy” nghe chưa rõ. Vì phụ đề theo đoạn bám văn bản, chỉ đếm số dòng phụ đề sẽ bỏ sót loại lỗi này.

**Sau khi sửa riêng INT8**, mỗi câu được gửi riêng cho mô hình rồi ghép vào đúng đoạn. Đã kiểm tra toàn bộ 348 đoạn thành 696 câu và đối chiếu chữ sau khi chuẩn hóa. Đã sinh lại 8 đoạn Gia Huy và 4 đoạn Mai Chi, gồm các đoạn bị cảnh báo và đoạn đầu, cuối. Cả 6 đoạn Gia Huy đã đọc đủ khi nghe lại. Đã căn được 187/187 và 96/96 tiếng trong hai nhóm thử lại. Chưa sinh lại toàn bộ hai chương sau sửa và chưa nghe thủ công từng câu trong cả hai chương. Giữ nhãn **thử nghiệm**.

## Kiểm tra vận hành và giới hạn

- **989 kiểm thử và 338 kiểm thử con đều đạt** sau bản sửa tách câu. Đã kiểm tra hai tệp khóa phụ thuộc bằng `uv lock --check --offline`, phiên bản gói cài trên máy và cú pháp kịch bản đóng gói Windows.
- Đã thử hủy sau đoạn đầu trên INT8 và Q8_0. Đã sửa lỗi Windows còn giữ tệp tạm khi kết thúc tiến trình. Lượt đã hủy giữ trạng thái đã hủy. Lượt gián đoạn thử riêng dùng lại đúng giọng đã lưu dù lựa chọn hiện tại đã đổi.
- Đã kiểm tra chế độ tách tệp với ba WAV, ba bộ phụ đề từng tiếng và JSON thời gian, cùng SRT chung có ba đoạn. Mô phỏng thiếu dung lượng ở thư mục tạm và thư mục đích. Kiểm tra lỗi SHA-256 và lỗi thử WAV trước khi cài.
- MCP khởi động mới báo 0.7.0, nhận đủ 41 mục nghe thử ZeroTTS tính cả các mô hình trùng giọng. Không có mô hình lưu trong RAM sau khi liệt kê. Qt được kiểm tra ở chế độ không hiển thị. Đã thử truyền đúng đường dẫn của cả 41 mẫu đến hàm mở tệp giả lập. Chưa thử phát qua ứng dụng nghe nhạc mặc định của Windows.
- Trên phiên MCP đang kết nối, đã gọi `start_text_generation` và `get_job` cho [cùng hai câu tiếng Việt](../../docs/mcp-server.md#chon-giong-070). Mai Chi (09/2026) trên INT8 tạo 3,44 giây, Thiền Tâm Đức trên VieNeu 3.8.7 tạo 4,24 giây. Cả hai đọc đủ hai câu khi nghe lại và xuất WAV, SRT đoạn, SRT từng tiếng cùng JSON thời gian. Số tiếng thiếu mốc là 0 ở cả hai lượt.
- Chưa đo GPU, thu nhỏ cửa sổ, bản đóng gói portable hay máy từ xa. Hai lựa chọn mới không được đưa vào nhóm CPU hoặc Colab. VieNeu tiếp tục dùng CPU ONNX FP32 trên máy này.
- Để quay lại lựa chọn cũ, mở lượt đã lưu hoặc chọn đúng mã cũ. Không cần gỡ môi trường mới. Nếu phiên Studio hoặc MCP đã mở từ trước, hãy mở lại sau khi lượt hiện tại hoàn tất.

Xem [kế hoạch và nguồn đối chiếu](plan.md), [danh mục mô hình](../../config/models.yaml), [danh sách SHA-256](../../config/zerotts_int8.json) và [bộ câu đo](../../scripts/benchmark_zerotts.py).
