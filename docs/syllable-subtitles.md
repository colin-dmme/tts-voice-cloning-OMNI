# Phụ đề từng tiếng/từ cho diễn hoạt

Chọn mốc nhỏ để tự ghép thành cụm/cảnh khi làm video hoặc diễn hoạt. Audio vẫn
đọc liền mạch; app căn lời đọc với audio hoàn tất, không tạo TTS riêng từng tiếng
và không chia đều thời gian theo số ký tự.

## Bật trong Studio

Trong **Đầu ra** của Qt, **Tùy chọn xuất** của Tkinter hoặc phần đầu ra Web:

1. Bật **Xuất kèm SRT**.
2. Chọn **Theo đoạn + từng tiếng/từ** trong ô bên cạnh để xuất đồng thời cả hai bản SRT.
3. Tạo audio như thường lệ. Với EPUB, hộp nhập sách cũng có cùng lựa chọn.

**Chỉ theo đoạn** là mặc định. Lựa chọn được nhớ khi mở lại ứng dụng, đưa vào
snapshot lịch sử và thiết lập portable. Tắt SRT sẽ khóa ô lựa chọn và không chạy
căn chỉnh; app vẫn nhớ lựa chọn để dùng khi bật lại.

Tooltip trên ô lựa chọn giải thích đơn vị, các tệp xuất và lần tải model đầu.
Chỉ hỗ trợ tiếng Việt (`vi`) và tiếng Anh (`en`): tiếng Việt mỗi tiếng cách nhau
bằng khoảng trắng, tiếng Anh mỗi từ. Đây chưa phải mốc âm vị hay khẩu hình.

## Tệp nhận được

| Tệp | Nội dung |
| --- | --- |
| `tenfile.srt` | Phụ đề theo đoạn như trước |
| `tenfile.syllables.srt` | Mỗi cue là một tiếng tiếng Việt hoặc từ tiếng Anh |
| `tenfile.timing.json` | Đơn vị đã đọc, mốc bắt đầu/kết thúc, đoạn cha, văn bản nguồn và lời đọc, cùng thông tin phương pháp/model/độ phân giải |

Các quy tắc cách đọc được ghi theo lời thực sự đọc trong phần chi tiết. Với
tiếng Việt, số `12` có thể xuất thành `mười` và `hai`; JSON giữ văn bản nguồn
để đối chiếu. Khoảng nghỉ vẫn nằm trên timeline, giúp ghép nhiều tiếng thành
cụm mà không phải đo lại toàn bộ audio.

Một vài tiếng có thể không khớp đủ với model căn mốc. App vẫn hoàn tất audio và
phụ đề, đồng thời báo số tiếng cần rà soát. JSON phiên bản 2 giữ các tiếng này
với `status="unaligned"`, `start_seconds=null`, `end_seconds=null` và lý do;
SRT từng tiếng chỉ xuất các mốc đã căn được. SRT đoạn vẫn giữ đủ nội dung để
đối chiếu. App không đổi lời gốc theo kết quả nhận dạng và không tự chia đều
thời lượng cho tiếng chưa căn được.

Kết quả căn từng đoạn được lưu trong thư mục `.colin-subtitle-cache` cạnh đầu
ra, theo audio, lời đọc, ngôn ngữ và model. Nếu cần chạy tiếp sau lỗi kỹ thuật
hoặc hủy, các đoạn đã hoàn tất được dùng lại, kể cả khi tên đầu ra có hậu tố
mới. Nội dung hoặc audio đổi sẽ dùng cache khác.

Trong JSON, `parent_index` trỏ tới cue SRT đoạn; `source_unit_index` là đoạn gốc
trước khi chia chunk. `source_text` giữ nguyên đoạn gốc, còn `spoken_text` là
phần lời đọc đã chuẩn hóa trong cửa sổ đó. Khi ghép nhiều file/chương,
`part_index` phân biệt nguồn; `source_unit_index` giữ chỉ số cục bộ trong nguồn.

Tiếng Anh chưa tự chuyển số sang chữ trong bước căn chỉnh. Nếu model không có
chữ số cần dùng, hãy viết số bằng chữ trong văn bản; core sẽ báo rõ ký tự không
hỗ trợ thay vì tự tạo mốc ước lượng cho phần đó.

Chế độ tách có tệp chi tiết cho từng audio riêng, mốc bắt đầu từ 0; bản tổng có
mốc theo timeline tổng đã cộng các khoảng nghỉ. EPUB hỗ trợ xuất từng chương
hoặc sách ghép. Lịch sử, hàng đợi và gói ZIP Web giữ cả các tệp chi tiết. Nút SRT
mặc định tiếp tục chọn SRT đoạn; mở đường dẫn kết quả hoặc ZIP để dùng bản chi tiết.

## Cài đặt và lần chạy đầu

Trong môi trường Python của ứng dụng:

```powershell
.venv\Scripts\python.exe -m pip install -e ".[alignment]"
```

Khởi động lại Studio/MCP sau khi cài extra hoặc cập nhật mã. Căn chỉnh chạy trên
CPU với Wav2Vec2. Lần dùng đầu cần mạng để tải model vào cache Hugging Face cục bộ:

- Tiếng Việt: `nguyenvulebinh/wav2vec2-base-vietnamese-250h`.
- Tiếng Anh: `facebook/wav2vec2-base-960h`.

Tham khảo model card của [model tiếng Việt](https://huggingface.co/nguyenvulebinh/wav2vec2-base-vietnamese-250h)
(CC BY-NC 4.0) và [model tiếng Anh](https://huggingface.co/facebook/wav2vec2-base-960h)
để xem điều kiện sử dụng của model.

Các lần sau dùng cache đã tải. Audio được xử lý tại máy chạy căn chỉnh, không
upload audio lên dịch vụ căn chỉnh. Nhạc chuyển không được xem là lời đọc.

ZeroTTS có quy tắc đọc số riêng. Khi xuất chi tiết cho ZeroTTS, máy xuất kết quả
cần có worker ZeroTTS tương ứng để dùng đúng bộ chuẩn hóa đã đọc phân số, số thập
phân và chữ viết tắt. App báo rõ nếu thiếu worker, thay vì dùng quy tắc chung
có thể tạo lời đọc khác. Các model khác dùng văn bản đã chuẩn bị để gửi tới TTS;
bộ căn mốc không chạy lại bước chuẩn hóa từ/số.

Mốc là kết quả ước lượng căn chỉnh, phụ thuộc độ phân giải của model. Dù SRT hiển thị mili giây, đừng xem đó là
cam kết chính xác 1 ms. Nên xem/nghe thử những điểm cắt quan trọng trước khi dựng.
Nếu thiếu dependency, model không tải được, ngôn ngữ chưa hỗ trợ hoặc căn chỉnh
gặp lỗi kỹ thuật, app báo lỗi thay vì tự chia đều mốc. Audio và SRT đoạn đã lưu vẫn còn;
có thể dùng chúng trong thư mục đầu ra.

Đoạn nguyên khối quá dài có thể chạm giới hạn bộ nhớ căn chỉnh. Nếu gặp thông
báo này, chia nội dung thành các đoạn/chunk ngắn hơn theo hướng dẫn của lỗi.

Nếu dùng nhóm CPU hoặc Colab, bộ điều phối nền cũng cần nạp bản mới. App kiểm tra
khả năng này trước khi tạo job chi tiết; bản điều phối cũ sẽ báo cần khởi động
lại, thay vì nhận job rồi thiếu SRT/JSON. Chờ job đang chạy hoàn tất trước khi
khởi động lại bộ điều phối; khởi động lại Windows cũng nạp lại bộ điều phối.

## Gọi qua MCP

Gọi `get_generation_contract(model_id)` trước để xem `output_options_schema`,
`output_defaults` và `subtitle_note`. Ví dụ cho `start_text_generation`:

```json
{
  "request": {
    "idempotency_key": "demo-subtitles-001",
    "text": "Tôi có 12 bức ảnh để ghép thành một cảnh.",
    "model_id": "omnivoice_vietnamese",
    "output": {
      "stem": "demo-subtitles",
      "create_srt": true,
      "srt_granularity": "syllable"
    },
    "generation": {"language": "vi"}
  }
}
```

`start_file_generation` dùng cùng `output`, áp dụng cho TXT, Markdown, SRT và
EPUB. `srt_granularity` không thuộc `generation.advanced`. Theo dõi job bằng
`get_job`; kết quả giữ các trường:

- `srt_path` và `item_srt_paths`: SRT đoạn.
- `syllable_srt_path` và `timing_json_path`: tệp chi tiết của đầu ra tổng.
- `item_syllable_srt_paths` và `item_timing_json_paths`: tệp chi tiết theo audio lẻ/chương.
- `subtitle_alignment_status`: `not_requested`, `complete` hoặc `partial`.
- `subtitle_unaligned_token_count` và `subtitle_alignment_warnings`: số tiếng cần rà soát và cảnh báo.

`partial` là kết quả hoàn tất có lưu ý về chất lượng căn mốc; không phải yêu cầu
bấm Tiếp tục để nhận dạng lặp lại cùng tiếng. Thiếu dependency/model hoặc lỗi
audio/văn bản đầu vào vẫn cần được xử lý theo thông báo cụ thể.

Các trường đơn là `null`, danh sách là `[]` khi không có tệp tương ứng.
