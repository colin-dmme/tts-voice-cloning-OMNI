# Kiểm chứng xuất mốc từng tiếng

Ngày kiểm tra: 2026-11-14. Thực hiện tại workspace, không thao tác cửa sổ app,
không commit/push hoặc can thiệp các job đang chạy.

## Đầu ra và hợp đồng

- Qt/Tkinter/Web: bật Xuất kèm SRT, chọn Thêm từng tiếng/từ; tooltip giải thích
  VI/EN, SRT bổ sung, JSON, CPU/model cache và giới hạn độ chính xác.
- MCP: `output.create_srt=true`, `output.srt_granularity="syllable"`.
- Giữ SRT đoạn; thêm `.syllables.srt` và `.timing.json`. JSON giữ văn bản gốc,
  lời đọc, cue cha, đoạn gốc và nguồn khi ghép. Hàng đợi/lịch sử/ZIP giữ sidecar.
- Merged, split và EPUB dùng timeline PCM hoàn tất; random chunk pauses được
  chốt một lần cho lưu/nối/căn mốc. Ghi đè audio loại bỏ mốc cũ. Bản điều phối
  nền phải quảng bá `subtitle_timing_protocol=1` trước khi nhận job chi tiết.

## Thử với model và audio thật

Môi trường thử có torch 2.7.1+cu126 và transformers 5.8.1; bộ căn chạy CPU.
Model tải vào `.hf_cache` trong project, không upload audio.

1. Lấy 16,208 giây đầu của file Piper đã xuất: 61 tiếng, `Quý` tại 0,26–0,38
   giây và `nữa.` tại 15,72–15,86 giây. Mọi mốc nằm trong audio.
2. Một cửa sổ 27,865 giây của cùng audio: 105 tiếng. Có mốc liên tục hai phía
   ranh giới suy luận 20 giây; `khi` tại 19,84–19,96 và `hơn` tại 20,02–20,14.
3. Yêu cầu mới qua MCP contract → shared settings → core → Piper thật, xuất MP3:
   `Tôi có 12 bức ảnh.\n\nBây giờ, chúng ta cùng bắt đầu.` tạo audio 4,939229 giây,
   2 cue đoạn và 13 cue tiếng. JSON giữ nguyên `12` trong nguồn, `mười hai` trong
   lời đọc. Các mốc đều nằm trong audio, giữ khoảng nghỉ giữa hai đoạn.
4. Kokoro tiếng Anh thật, voice af_heart, cùng Wav2Vec2 English: audio 3,946667
   giây, 13 từ; mọi mốc hợp lệ và nằm trong audio.

Mẫu lưu tại `outputs/validation/syllable-timing-2026-11-14/`:

- `sample.wav`, `sample.syllables.srt`, `sample.timing.json`: mẫu 61 tiếng.
- `stitching.syllables.srt`, `stitching.timing.json`: thử ranh giới 20 giây.
- `mcp-piper-demo.mp3`, `.srt`, `.syllables.srt`, `.timing.json`, `.result.json`:
  luồng MCP contract và TTS thật, gồm số và nghỉ đoạn.
- `english-demo.wav`, `.srt`, `.syllables.srt`, `.timing.json`, `.result.json`:
  luồng tiếng Anh thật.

## Kiểm thử và review

- Ma trận phát xạ CTC biết trước: khoảng lặng, âm lặp, đường căn không thể có,
  độ tin cậy thấp, bộ nhớ có giới hạn và hủy tác vụ.
- Thời gian sau paragraph pause, crossfade và pacing; split từ 0 và timeline
  tổng; giữ nguồn có số/cách đọc; mất model/căn chỉnh lỗi giữ audio/SRT đoạn.
- Chuẩn hóa ZeroTTS dùng đúng worker đang hoạt động, đúng tùy chọn và từng
  request; phân số 3/4, thập phân 3.14 và số 24. Không chuẩn hóa từ/số lần hai,
  không biến `<en>` hoặc control tag thành lời đọc.
- EPUB tiếp tục khi mất sidecar đã phát hành hoặc sidecar trong cache;
  supervisor kiểm tra hash và sự tồn tại của SRT/JSON chi tiết.
- Schema/persistence/UI offscreen/MCP protocol/queue/history/ZIP: đã chạy.
- Review độc lập đã kiểm tra lại các lỗi được phát hiện và xác nhận đã xử lý;
  xem `docs/superpowers/plans/2026-11-14-syllable-review.md`.
- Bộ test toàn dự án cuối: **868 passed, 338 subtests passed** trong 100,43 giây,
  chạy `.venv\Scripts\python.exe -m pytest -q --tb=short` với Qt offscreen.
- `compileall` và `git diff --check`: đạt.

## Phạm vi chứng minh

Các thử model thật xác minh suy luận thành công, số lượng đơn vị, quy tắc số và
giới hạn/độ liên tục của mốc. Chưa gán nhãn thủ công để đo sai số bắt đầu/kết
thúc, chưa nghe đánh giá khẩu hình và chưa thử trên phần mềm diễn hoạt. Mốc là
ước lượng CTC trên lưới 20 ms; không bảo đảm sai số 1 ms. Đây chưa phải âm vị.

Mở lại Studio và kết nối lại MCP để nạp mã mới. Với CPU/Colab có bộ điều phối
nền cũ, cần nạp lại bộ điều phối sau khi job đang chạy hoàn tất. App báo rõ
trước khi tạo job mới nếu bộ điều phối chưa hỗ trợ.

Đã kiểm tra bộ điều phối thật: không có job chạy/chờ; xác minh module, Python,
project directory/PYTHONPATH và data directory trước khi nạp lại tiến trình nền.
Bộ điều phối mới đang online và quảng bá `subtitle_timing_protocol=1`. Không
dừng job của người dùng; UI Studio và kết nối MCP vẫn cần mở lại để nạp form/schema.
