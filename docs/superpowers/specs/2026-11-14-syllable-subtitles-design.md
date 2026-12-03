# Mốc phụ đề từng tiếng cho diễn hoạt

Người dùng đã chọn bổ sung mốc nhỏ nhất có ích để tự ghép thành cụm/cảnh, cùng tooltip rõ ràng và MCP. Giữ audio đọc liền mạch và SRT đoạn hiện tại; căn chỉnh hậu kỳ với lời đọc, không chia đều thời lượng theo ký tự và không tạo TTS riêng từng tiếng.

## Quyết định triển khai

- Core nhận `srt_granularity: Literal["segment", "syllable"]`, mặc định `segment`. Chỉ khi `output_srt=true` và chọn `syllable` mới chạy căn chỉnh.
- Vẫn xuất `{stem}.srt`; lựa chọn mới thêm `{stem}.syllables.srt` và `{stem}.timing.json`. JSON chứa tiếng/từ đã đọc, mốc bắt đầu/kết thúc, câu/đoạn cha, văn bản nguồn và lời đọc. Các khoảng nghỉ được giữ trên timeline. JSON công bố phương pháp, model và độ phân giải, không tuyên bố chính xác 1 ms.
- Căn chỉnh CTC trên CPU bằng Wav2Vec2; tiếng Việt dùng `nguyenvulebinh/wav2vec2-base-vietnamese-250h`, tiếng Anh dùng `facebook/wav2vec2-base-960h`. Model tải vào cache cục bộ lần đầu; không upload audio. Dùng torch/transformers/scipy qua extra `alignment`; import lazy để chế độ cũ không phụ thuộc các gói này.
- Đơn vị VI là tiếng cách nhau bằng khoảng trắng; EN là từ. Âm vị/khẩu hình nằm ngoài yêu cầu này. Chuẩn hóa số, dấu và quy tắc phát âm trước khi căn chỉnh; JSON giữ văn bản gốc ở cấp đoạn.
- Audio được căn sau bước ghép/ngắt nghỉ thực tế, trong các cửa sổ lời đọc để bỏ qua nhạc chuyển. Không nội suy thành mốc chính xác khi căn chỉnh thất bại. Lỗi dependency/ngôn ngữ/model cần rõ ràng; audio và SRT đoạn đã lưu không bị mất nếu bước căn chỉnh lỗi.
- Hỗ trợ merged, split (mốc file riêng từ 0 và mốc tổng có cộng nghỉ), EPUB chương và sách ghép. Cache EPUB phân biệt cấu hình mới và kiểm tra đủ artifact khi tiếp tục.
- Kết quả core có `syllable_srt_path`, `timing_json_path`, `item_syllable_srt_paths`, `item_timing_json_paths`; UI/hàng đợi/history/ZIP và remote artifact transfer phải giữ chúng.
- Qt, Tkinter, Gradio và MCP truyền cùng field. Lưu tùy chọn vào preferences; tooltip giải thích đơn vị, đầu ra, model tải lần đầu, CPU, giới hạn VI/EN và số được viết theo lời đọc. MCP nhận `output.srt_granularity` và contract discovery mô tả lựa chọn.

## Các cách đã cân nhắc

Giảm kích thước chunk thay đổi điểm nối TTS và không cho mốc từng tiếng. Chia đều thời gian theo số ký tự tạo mốc ước lượng không đáp ứng diễn hoạt. Căn chỉnh CTC với transcript có sẵn đáp ứng yêu cầu mà không cần cả pipeline nhận dạng/diarization của WhisperX.

## Kiểm chứng

Test thuật toán với ma trận phát xạ biết trước, âm lặp, khoảng lặng, từ không hỗ trợ, hủy; test luồng xuất mốc sau pacing/crossfade và split/EPUB; test round trip UI/MCP/result manifests. Chạy model thật trên một mẫu giọng đã xuất, đọc lại SRT/JSON và kiểm tra các mốc nằm trong audio. Không dùng computer use khi chưa được phép.
