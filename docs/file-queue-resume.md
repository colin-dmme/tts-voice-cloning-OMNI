# Tiếp tục lượt file sau khi bị gián đoạn

Áp dụng từ **0.6.7** cho Qt và MCP. Mở lại ứng dụng sau khi nâng cấp;
kết nối lại MCP để nạp các tool mới.

## Thao tác trong Qt

1. Mở tab **Hàng đợi file**, chọn một dòng file.
2. Trong **Lượt đã lưu** ngay dưới bảng, chọn thời gian/trạng thái của lượt cần tiếp tục.
3. Kiểm tra bảng bên phải: đây là giọng, tốc độ, cách đọc, nhạc, phụ đề và
   thiết lập EPUB đã dùng. Nhãn nhóm CPU hiện các máy của lượt đó.
4. Bấm **Tiếp tục** cạnh danh sách lượt. Không cần mở Máy CPU hoặc Hàng đợi CPU.

Nếu lượt mới nhất đã hủy, chọn một lượt cũ đang **Cần xử lý**, **Tạm dừng**
hoặc **Gián đoạn**. Nút bị khóa sẽ có lý do ngay bên dưới.
Lượt CPU/Colab đang chạy có thể được gắn lại để theo dõi, không tạo job trùng.
Một lượt nhiều file sẽ tiếp tục các file còn thiếu trong cùng lượt.

## Giữ đúng giọng khi tiếp tục VieNeu v3

Mở **Lượt đã lưu** và kiểm tra [mã model cùng tên giọng](fixed-voice-packages.md#vieneu-v3-turbo).
Lượt dùng 3.6.4 hoặc 3.8.7 tiếp tục bằng chính bản đó sau khi cài Rust Q8.
Muốn so sánh Q8, tạo lượt mới và chọn thư mục kết quả riêng.

Với `vieneu_v3_turbo_rust_q8`, Colin kiểm tra bộ chạy, GGUF, từ điển, danh mục giọng
và thông số lấy mẫu. Khi bị báo thiếu hoặc sai tệp, khôi phục [đúng gói Q8](vieneu-engine.md#vieneu-v3-turbo-rust-q8).
Giữ nguyên EPUB và thư mục kết quả để dùng lại chương đã xong. Sau lỗi hoặc gián đoạn,
dùng **Tiếp tục** hoặc [`resume_file_run` trong MCP](mcp-server.md#rust-q8-mcp)
khi lượt đủ điều kiện. Lượt đã hủy cần tạo lại. Q8 chỉ dùng CPU cục bộ.

## Đổi CPU khi tiếp tục (từ 0.6.8)

Trong **Hàng đợi file**, chọn đúng lượt dùng **Nhóm CPU**, rồi bấm **Đổi máy CPU…**
cạnh nút Tiếp tục. Tích máy muốn dùng hoặc bấm **Chỉ CPU máy này**, chỉnh mức
**Tối đa máy cùng lúc**, rồi **Áp dụng cho lượt này**. Nếu lượt đang chờ/tạm dừng,
bấm Tiếp tục sau khi chọn. Lượt đang chạy sẽ áp dụng cho các đoạn cấp tiếp theo.

| Thiết lập | Có thể đổi khi tiếp tục? |
|---|---|
| Thêm/bớt máy trong nhóm CPU | Có, cùng broker và model/tần số phù hợp |
| Dùng/bỏ CPU máy này; chỉ dùng CPU máy này | Có, máy này cần cài đúng model của lượt cũ |
| Số máy chạy đồng thời | Có, từ 1 đến 16; giảm mức sẽ chờ đoạn đang làm hoàn tất |
| Giọng, model, tốc độ, pitch, tinh chỉnh giọng, preset phát âm | Giữ nguyên; muốn đổi hãy tạo lượt mới |
| Nội dung, lọc chữ Hán, khoảng chương, chia đoạn, nhạc và nhịp nghỉ | Giữ nguyên; muốn đổi hãy tạo lượt mới |
| Chuyển sang GPU/Colab hoặc model khác | Tạo lượt mới; nút đổi CPU chỉ thay máy trong lượt Nhóm CPU |

Đổi CPU không sửa payload âm thanh gốc, không đổi job ID hoặc xóa cache.
Máy bị bỏ sẽ làm xong đoạn đã nhận rồi ngừng nhận đoạn mới. Đoạn đã gửi trước
khi mất kết nối phải được đối soát trên broker ban đầu: tải kết quả đã xong,
chờ đoạn còn đang làm, chỉ giao lại sau khi xác nhận không còn tác vụ cũ.
Nếu broker chưa liên lạc được, giữ trạng thái chờ thay vì chạy trùng.

Lựa chọn chỉ áp dụng cho lượt đó. Máy chưa ghép hoặc bị vô hiệu hóa không được
nhận việc; máy mới sai phiên bản model không được ghép audio vào nhóm. Lựa chọn
CPU nằm ngoài snapshot giọng gốc; giao diện hiển thị máy có hiệu lực của lượt.
Thông báo **đang chờ áp dụng** sẽ hết khi bộ điều phối xác nhận revision mới.

Bộ điều phối bản cũ cần nạp mã mới. Ứng dụng chỉ tự nạp lại sau khi xác minh
điểm tạm dừng không còn đoạn đang thực thi. Nếu phải chờ quá lâu hoặc còn lượt
khác đang làm, báo chưa đổi được và giữ tiến độ. Không tự hủy lượt đang chạy.

Xem lượt cũ không thay mặc định cho lần tạo giọng mới. Rời tab Hàng đợi file
để trở lại thiết lập mới trước đó. Chỉnh tay thiết lập đang xem rồi dùng
**Chạy mục chọn** sẽ tạo lượt mới; **Tiếp tục** luôn dùng lại snapshot cũ.

## Sau mất điện hoặc tắt máy

CPU/Colab giữ tác vụ trong cơ sở dữ liệu cục bộ và giữ các đoạn đã xác minh.
Mở lại ứng dụng, chọn đúng lượt rồi Tiếp tục. Khi cần, bật lại máy phụ và
kết nối mạng. Chương EPUB local đã hoàn tất được dùng lại nếu checkpoint
và đầu ra còn hợp lệ; chương đang làm có thể phải chạy lại.

Không phải mọi định dạng local đều có checkpoint từng đoạn. TXT/MD/SRT local
có thể phải làm lại file đang dở; các file đã xong giữ nguyên kết quả.
Đây là khôi phục sau khi mở lại ứng dụng, không cam kết tự mở ứng dụng sau khi bật máy.

Giữ file nguồn, thư mục audio và checkpoint `.colin-epub`, thư mục dữ liệu
ColinTTS và `config/file_queue.sqlite3`. Đổi giọng, nguồn, mẫu clone hoặc preset
có thể làm cache không còn phù hợp. Khi phát hiện dữ liệu đã đổi, ứng dụng yêu
cầu tạo lượt mới để tránh trộn giọng/cách đọc. Lượt cũ từ trước 0.6.7 chỉ có thể
đối chiếu những dữ liệu đã được bản đó lưu.

Lượt **Đã hủy**, **Đang hủy** hoặc **Đã xong** không được tiếp tục. Lịch sử
cũ chỉ có snapshot thiết lập, thiếu dữ liệu xác minh, dùng để xem hoặc tạo lượt mới.
Nếu bộ điều phối báo còn dùng bộ lọc EPUB cũ, nạp lại bộ điều phối khi các
lượt đang chạy đã dừng; giao diện mới không gửi chế độ bỏ chữ Hán vào dịch vụ cũ.

## MCP

Gọi lần lượt:

```json
{"tool": "list_file_runs", "arguments": {"source_file": "C:/books/book.epub"}}
```

```json
{"tool": "get_file_run", "arguments": {"run_id": "<run_id từ danh sách>", "source_file": "C:/books/book.epub"}}
```

```json
{"tool": "resume_file_run", "arguments": {"run_id": "<run_id có can_resume=true>", "source_file": "C:/books/book.epub"}}
```

CPU/Colab trả cùng `job_id`; local trả job khôi phục mới. Dùng `get_job` theo dõi
đến trạng thái cuối. Gọi tiếp tục hai lần không tạo thêm tác vụ CPU/Colab hoặc
hai lượt khôi phục local đồng thời. Tool dùng snapshot gốc cục bộ, kể cả khi
kết quả xem thiết lập đã che URL chứa thông tin truy cập.

Đổi sang chỉ CPU máy này trong một lượt Nhóm CPU:

```json
{"tool": "cpu_job_configure", "arguments": {"job_id": "<cpu-job từ get_file_run>", "worker_profile_ids": [], "include_local": true, "max_workers": 1, "expected_revision": 0}}
```

Đọc revision hiện tại từ `get_job.cpu_execution` trước khi sửa. Thêm máy bằng
profile ID từ `cpu_worker_status`, không dùng tên hiển thị hoặc worker ID.
`expected_revision` tránh ghi đè lựa chọn vừa đổi ở một cửa sổ/client khác.
`get_job.cpu_execution.applied_revision` bằng `revision` xác nhận bộ điều phối đã
nạp lựa chọn; điều đó không có nghĩa các máy bị bỏ đã xong mọi đoạn cũ. Lượt
đang chờ vẫn cần `resume_file_run` để chạy tiếp. `get_file_run.editable_on_resume`
liệt kê các trường được phép đổi.
