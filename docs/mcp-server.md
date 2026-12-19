# Colin Studio TTS MCP server

`colin_studio_tts_mcp` là adapter MCP cục bộ cho Colin TTS Studio. Server dùng
stdio, trả về dữ liệu JSON có cấu trúc và không chứa thuật toán provider hay
logic giao diện.

Đọc [cách gọi VieNeu Rust Q8](#rust-q8-mcp) để thử một đoạn văn hoặc chương EPUB.
Với truyện đang làm, [tiếp tục lượt đã lưu](file-queue-resume.md) để giữ phiên bản giọng.

## Kiến trúc

```text
MCP client / Desktop Coworker
        |
        v
colin_studio_tts_mcp
  - kiểm tra input và đường dẫn
  - SQLite job + progress/cancel/retry
        |
        v
AppController -> SafetyGate -> TtsService -> engine/worker
                         |
                         +-> khóa liên tiến trình dùng chung GUI/MCP
```

MCP gọi cùng `AppController`, `GenerationSettings`, model registry,
generation form, voice library và `TtsService` mà desktop app sử dụng.
Vì vậy capability, provider options, license, GPU safety, output naming,
split/merged, audio format và SRT không bị triển khai lại trong MCP hoặc GUI.

Cấu hình bảo vệ GPU được dùng chung qua `config/gpu_safety.json`. Nếu file
này chưa tồn tại, Core tự đọc ngưỡng đang có trong `config/ui_qt.json` (hoặc
`config/ui_tkinter.json`) để tương thích với bản cũ. Lần lưu tiếp theo từ GUI
sẽ tạo file dùng chung. Giá trị GPU gửi rõ trong `generation.advanced` của
một request MCP vẫn được ưu tiên cho riêng request đó.

## Cài và chạy

Yêu cầu Python 3.10–3.13 và `uv`.

```powershell
uv sync --frozen --inexact --extra mcp
uv run --no-sync colin-studio-tts-mcp
```

stdout được dành riêng cho MCP framing; log Python đi ra stderr.

## Đăng ký Desktop Coworker

Cấu hình upstream trên Windows:

```json
{
  "id": "colin-studio-tts",
  "name": "Colin Studio TTS",
  "enabled": true,
  "transport": "stdio",
  "command": "C:\\Coder\\tts-voice-cloning-OMNI\\.venv\\Scripts\\python.exe",
  "args": [
    "-m",
    "colin_studio_tts_mcp.server"
  ],
  "env": {},
  "cwd": "C:\\Coder\\tts-voice-cloning-OMNI",
  "tool_prefix": "tts",
  "expose": "all",
  "tools": [],
  "idle_timeout_sec": 3600
}
```

Chạy `uv sync --frozen --inexact --extra mcp` trước khi kết nối để giữ các thư viện tùy chọn đã cài.
Khởi chạy bằng module Python tránh giữ khóa console launcher `.exe` trên Windows
khi nhiều phiên MCP cũ còn mở trong lúc nâng phiên bản. Nạp lại riêng upstream
`colin-studio-tts` để thấy version và tool mới; không cần mở lại các dịch vụ khác.

Desktop Coworker sẽ công bố tool dưới dạng `tts__health`,
`tts__list_models`, v.v. Trong protocol của server, tên gốc không có prefix.

## Tool

| Tool | Mục đích |
|---|---|
| `health` | Kiểm tra server, version, DB job và model đang resident |
| `list_models` | Tìm model, lọc provider hoặc chỉ model đã cài |
| `get_generation_contract` | Đọc khả năng của model, nguồn giọng, giọng cố định và tham số. Rust Q8 trả thêm `runtime_targets` và `sampling_limits` |
| `list_voices` | Liệt kê giọng cố định, Profile và voice design. Tìm mẫu ZeroTTS theo tên, giới tính và thể loại |
| `start_text_generation` | Tạo job nền từ văn bản |
| `start_file_generation` | Tạo job nền từ 1–100 file TXT/MD/SRT/EPUB; cấu hình sách qua `generation.epub` |
| `list_file_runs` | Các lượt đã lưu của một file, thiết lập và lý do có/không thể tiếp tục |
| `get_file_run` | Đọc snapshot thiết lập của lượt file; `source_file` chọn file trong lượt nhiều file |
| `resume_file_run` | Tiếp tục theo snapshot cũ: CPU/Colab giữ job ID, local tạo lượt khôi phục dùng checkpoint |
| `inspect_epub` | Xem trước EPUB và khoảng chương, không nạp model/sinh giọng |
| `preview_epub_reading` | So sánh bản gốc/bản đọc/thay đổi, đếm nguồn/URL và chỉ vị trí chữ Hán |
| `export_epub_reading` | Xuất TXT bản đọc, JSON báo cáo và nguồn MD theo bộ lọc, không tạo audio |
| `list_chapter_music` | Mô tả/tag nhạc, lọc theme/tag và danh sách chủ đề |
| `preview_chapter_music` | WAV nghe thử vừa nhịp hoặc `duration_mode=full_track` phát trọn bản, không gọi API |
| `import_chapter_music` | Thêm file nhạc riêng, trim/normalize và lấy tối đa 30 giây |
| `update_chapter_music_metadata` | Cập nhật tên/mô tả/chủ đề/tag, giữ nguyên audio và provenance |
| `list_chapter_music_presets` | Đọc các preset phối nhiều nhóm/bài, mô tả và danh sách loại trừ |
| `save_chapter_music_preset` | Tạo/cập nhật toàn bộ lựa chọn của preset cục bộ |
| `delete_chapter_music_preset` | Xóa preset, giữ nguyên file nhạc |
| `resolve_chapter_music_selection` | Xem tập bài thực sau hợp nhóm/bài, bỏ trùng và loại trừ |
| `plan_epub_music` | Xem trước từng nhịp, random theo nhóm/tập chọn/preset hoặc agent chỉ định |
| `plan_narrative_pacing` | Xem trước vị trí theme/nhạc chuyển theo cue SRT, không render |
| `pace_existing_audio` | Xếp nhịp lại audio + SRT đã có: nghỉ theo tầng, nhạc giao thoa, SRT/chapters mới |
| `describe_reading_rhythm` | Nhịp đọc cho một model: mỗi tầng nghỉ do model hay app làm, bị giới hạn hay không áp dụng, kèm lý do và tùy chọn riêng (giống nhãn trong Qt Studio). `get_generation_contract` cũng có khối `rhythm`; kết quả job có `rhythm_plan` |
| `get_job` | Đọc trạng thái, tiến độ, lỗi và kết quả |
| `list_jobs` | Đọc lịch sử job gần nhất |
| `cancel_job` | Hủy an toàn job queued/running |
| `retry_job` | Local tạo job mới theo payload cũ; CPU/Colab tiếp tục cùng job chưa kết thúc |
| `colab_status` | Xem tài khoản, quyền Google, runtime và hàng đợi Colab tự động |
| `colab_configure` | Lưu tùy chọn Colab và import tệp OAuth Desktop |
| `colab_auth_start` | Tạo liên kết Google cho lần cấp quyền và chờ callback |
| `colab_auth_status` | Xem kết quả cấp quyền Google |
| `colab_control` | Tạm dừng, tiếp tục, hủy job hoặc trả runtime do Studio cấp |
| `cpu_worker_status` | Xem máy đã ghép, model đang công bố, trạng thái và hàng đợi CPU |
| `cpu_worker_control` | Ngừng nhận việc, tiếp tục, dừng máy hoặc bật tắt tham gia nhóm chia tải |
| `cpu_job_control` | Tạm dừng, tiếp tục hoặc hủy job CPU |
| `cpu_job_configure` | Đổi máy/số máy của riêng lượt file Nhóm CPU, giữ payload giọng và checkpoint |

Khi bật Colab tự động, `generation.runtime_target="remote"` dùng hàng đợi chung
với Qt trong package [colin_colab_remote](C:/Coder/tts-voice-cloning-OMNI/src/colin_colab_remote/README.md).
Hai tool `start_*` nhận `idempotency_key` tùy chọn cho job Colab managed. Giữ
cùng khóa và yêu cầu để tra lại job sau khi mất phản hồi. Job có tiền tố `colab-`.
Trạng thái `waiting` giữ tiến độ và nêu `error_code` cần xử lý, dùng
`colab_control(action="resume", job_id=...)` hoặc `retry_job` để tiếp tục job đó.
Runtime và audio có trạng thái riêng, xem `colab_status` để xác nhận trả máy.

Với [CPU máy khác](C:/Coder/tts-voice-cloning-OMNI/src/colin_remote_compute/README.md), lấy `worker_profile_id` và model từ `cpu_worker_status`, rồi truyền lựa chọn đích trong `generation` của tool `start_*`.

```json
{
  "runtime_target": "remote",
  "remote_compute": {
    "kind": "existing_worker",
    "worker_profile_id": "<profile ID của máy đã ghép>",
    "backend": "cpu"
  }
}
```

Job CPU có tiền tố `cpu-job-`. Dùng `get_job` để theo dõi và `cpu_job_control(action="resume", job_id=...)` để tiếp tục sau khi xử lý lỗi. Có thể truyền `idempotency_key` vào tool `start_*` để tra lại yêu cầu sau khi mất kết nối.

Từ **0.6.7**, ưu tiên `list_file_runs(source_file="C:/books/book.epub")`, rồi
`get_file_run(run_id=..., source_file=...)` để kiểm tra giọng và thiết lập cũ.
Chỉ gọi `resume_file_run(run_id=..., source_file=...)` khi `can_resume=true`;
lưu `job_id` trả về và theo dõi bằng `get_job`. Tool không dùng thiết lập Studio
hiện tại. `source_file` phải là đường dẫn tuyệt đối; cần chỉ rõ khi chọn một
file trong lượt nhiều file. Cả lượt vẫn dùng cùng tác vụ CPU/Colab, bao gồm các
file chưa hoàn tất khác. Local từ Qt hoặc MCP lưu snapshot trước khi chạy;
khôi phục tạo job MCP mới và dùng lại checkpoint EPUB hợp lệ. Lượt đã hủy/đã xong
không được tự tiếp tục; lịch sử cũ thiếu dữ liệu xác minh chỉ xem lại thiết lập.
URL có thông tin truy cập được che trong `settings_snapshot` trả về; trường
`redacted_fields` cho biết các giá trị đã che. Server dùng bản gốc cục bộ khi khôi phục.
Xem [hướng dẫn chạy tiếp](file-queue-resume.md).

Từ **0.6.8**, `cpu_job_configure(job_id, worker_profile_ids, include_local,
max_workers, expected_revision)` cho phép đổi máy của lượt Nhóm CPU mà không
gửi lại `start_file_generation`. Chỉ CPU máy này dùng `worker_profile_ids=[]`,
`include_local=true`, `max_workers=1`. Profile ID lấy từ `cpu_worker_status`;
chỉ chọn máy cùng broker của lượt cũ. Đọc `get_job.cpu_execution.revision` làm
`expected_revision`, rồi theo dõi `applied_revision`/`pending` để biết bộ điều
phối đã nạp lựa chọn. Máy bị bỏ hoàn tất đoạn đã nhận; không sửa giọng/nhạc,
không xóa cache hoặc đổi job ID. Lượt đang waiting/paused vẫn cần resume riêng.

Để chia một job qua nhiều máy, gửi `generation.remote_compute={"kind":"cpu_pool","backend":"cpu"}` với `generation.runtime_target="remote"`. Tab **Máy CPU** lưu các máy tham gia và giới hạn đồng thời. `cpu_worker_status` trả `pool_enabled` cho mỗi máy và `cpu_pool_limit` cho nhóm. `cpu_worker_control` dùng `include_pool` hoặc `exclude_pool` để thay đổi danh sách tham gia.

Luồng khuyến nghị:

1. Gọi `list_models`.
2. Gọi `get_generation_contract` và `list_voices` cho model đã chọn.
3. Gọi một tool `start_*`, lưu `job_id`.
4. Poll `get_job` đến `succeeded`, `failed` hoặc `cancelled`.

## Ví dụ request text

Với sách, dùng `inspect_epub` trước rồi `start_file_generation` với
`generation.epub`. Chọn nhạc qua `list_chapter_music`; thêm file mới bằng
`import_chapter_music` thay vì chỉ chép MP3 vào thư mục thư viện. Xem
[hướng dẫn EPUB, nhạc và SRT](epub-audiobooks.md) để có ví dụ request đầy đủ.
Xem [tập chọn, preset, catalog và lựa chọn theo nội dung](music-library.md)
cho `selection_mode`, `theme_ids`, `track_ids`, `excluded_track_ids`, `preset_id`,
`random_seed`, `track_overrides` và `music_plan_path`.

Từ 0.6.5, `generation.epub.content` quản lý lọc nguồn, URL, ghi chú và chữ Hán.
Gọi `preview_epub_reading` trước khi sinh giọng; tool trả bản gốc/bản đọc của
`chapter_index`, các thay đổi và `han_issues` theo vị trí. `inspect_epub` nhận
`epub` đầy đủ; `chapter_start/chapter_end` gửi riêng sẽ ghi đè khoảng chương
trong `epub`. Chỉ số chương giữ vị trí trong sách gốc sau khi loại một số phần.

`export_epub_reading(source_file, output_directory, epub)` xuất tài liệu trước
khi tạo audio. `output_directory` phải tuyệt đối và không phải root ổ đĩa.
Job EPUB tự xuất cùng tài liệu, trả `reading_text_path`, `reading_report_path`,
`references_path`. Xem [schema, mặc định và ví dụ](epub-content-filter.md).

`save_chapter_music_preset` nhận tên và toàn bộ tập chọn; khi cập nhật phải gửi
`preset_id` cùng các danh sách muốn lưu. Danh sách bỏ qua được coi là rỗng,
không phải cập nhật một phần. Preset chỉ quản lý nguồn bài: thời lượng, fade,
âm lượng và các vị trí phát vẫn thuộc request tạo sách. Kế hoạch đang chạy
giữ các ID nhạc đã chọn kể cả khi preset được sửa/xóa.

```json
{
  "request": {
    "text": "Xin chào, đây là Colin TTS Studio.",
    "model_id": "omnivoice_vietnamese",
    "voice": {
      "mode": "fixed",
      "voice_id": null
    },
    "output": {
      "directory": "C:\\TTS Output",
      "stem": "demo-mcp",
      "mode": "merged",
      "audio_format": "wav",
      "create_srt": true,
      "srt_granularity": "segment"
    },
    "generation": {
      "language": "vi",
      "runtime_target": "auto",
      "speed": 1.0,
      "provider_options": {},
      "advanced": {
        "sentence_pause_ms": 320
      }
    }
  }
}
```

Ba kiểu voice:

- `fixed`: `voice_id` là preset/speaker ID; có thể null nếu model không bắt buộc.
- `profile`: `voice_id` là profile ID đã lưu; bắt buộc.
- `design`: `voice_id` là designed voice ID đã lưu; bắt buộc.

Để lấy mốc diễn hoạt, đặt `output.create_srt=true` và
`output.srt_granularity="syllable"` trong cả `start_text_generation` lẫn
`start_file_generation`. Mặc định `segment` giữ SRT đoạn; `syllable` xuất thêm
`.syllables.srt` và `.timing.json`, không thay SRT đoạn. Khi `create_srt=false`,
lựa chọn chi tiết được giữ nhưng không chạy căn chỉnh. Tiếng Việt theo tiếng,
tiếng Anh theo từ, bám lời thực sự đọc và audio cuối cùng. Số tiếng Việt được
chuyển sang chữ; với tiếng Anh cần tự viết số bằng chữ nếu model không hỗ trợ
chữ số, nếu không core báo lỗi có hướng xử lý.

`get_generation_contract(model_id)` trả `output_options_schema`, `output_defaults`
và `subtitle_note` để agent khám phá tùy chọn. Gửi `srt_granularity` trong
`output`, không đưa vào `generation.advanced`. Kết quả job trả
`syllable_srt_path`, `timing_json_path`, `item_syllable_srt_paths` và
`item_timing_json_paths`; các trường rỗng khi không có đầu ra tương ứng.

Khi chỉ một số tiếng chưa đủ tin cậy, job vẫn hoàn tất và trả
`subtitle_alignment_status="partial"`, `subtitle_unaligned_token_count` và
`subtitle_alignment_warnings`. Timing JSON v2 giữ tiếng chưa căn được với
`status="unaligned"` và thời gian `null`; SRT chi tiết bỏ qua tiếng đó, còn SRT
đoạn giữ đủ văn bản. Tiến độ căn từng đoạn được cache để chạy tiếp sau lỗi kỹ
thuật, không nội suy hoặc nhận dạng lại toàn bộ chỉ vì một tiếng có điểm thấp.

Căn chỉnh chỉ hỗ trợ VI/EN và chạy CPU, cần extra `alignment`. Model được tải
vào cache cục bộ lần đầu; audio không được upload. Độ phân giải phụ thuộc model,
không cam kết chính xác 1 ms. Xem [hướng dẫn và ví dụ MCP](syllable-subtitles.md).

Tham số nâng cao phụ thuộc vào model. Ví dụ với
`zerotts_202m_gguf_q8_0`, hãy đọc `provider_settings` từ
`get_generation_contract`, rồi gửi các giá trị cần đổi trong
`generation.provider_options`:

```json
{
  "request": {
    "text": "Ngày 13/09/2026, ZeroTTS được gọi qua MCP.",
    "model_id": "zerotts_202m_gguf_q8_0",
    "voice": {"mode": "fixed", "voice_id": "maichi"},
    "generation": {
      "language": "vi",
      "runtime_target": "cpu",
      "provider_options": {
        "normalize_vi_text": true,
        "audio_temperature": 0.8,
        "audio_topk": 25,
        "audio_topp": 0.95,
        "streaming_decoder": true,
        "intra_op_num_threads": 4
      }
    }
  }
}
```

<a id="chon-giong-070"></a>

## Chọn phiên bản giọng qua MCP 0.7.0

Gọi `health()` trên kết nối đang dùng. Với bản 0.7.0, cả `version` của
tiến trình và `installed_distribution_version` của gói đã cài đều là
`0.7.0`. Nếu phiên bản khác nhau, chờ tác vụ kết thúc rồi kết nối lại MCP.

| Mô hình | `model_id` | Cách chọn giọng cố định |
|---|---|---|
| ZeroTTS ONNX FP32 | `zerotts_202m_official` | Tám giọng gốc, mặc định `maichi` |
| ZeroTTS GGUF | `zerotts_202m_gguf_f32`, `zerotts_202m_gguf_q8_0`, `zerotts_202m_gguf_q4_0` | Tám giọng gốc, mặc định `maichi` |
| ZeroTTS ONNX INT8 thử nghiệm | `zerotts_202m_onnx_int8` | Giữ `maichi` cho bản gốc. Chọn `maichi_20260915` cho bản mới |
| VieNeu v3 Turbo 3.6.4 | `vieneu_v3_turbo` | 23 giọng, mặc định `Minh Quân` |
| VieNeu v3 Turbo 3.8.7 | `vieneu_v3_turbo_387` | 25 giọng, mặc định `Hải Đăng`. Có thêm `Thiền Tâm Đức` và `Adam bựa` |
| VieNeu v3 Turbo Rust Q8 thử nghiệm | `vieneu_v3_turbo_rust_q8` | 25 giọng cố định, mặc định `Hải Đăng`. Windows x64, CPU cục bộ |

**Với truyện đang làm**, giữ đúng cặp `model_id` và `voice.voice_id` cùng
thiết lập của lượt trước. Cùng tên giọng ở hai phiên bản VieNeu có thể cho
chất giọng khác nhau. Chỉ bản 3.8.7 nhận các tên cũ Minh Quân, Mạnh Dũng và
Anh Khôi làm bí danh cho Hải Đăng, Quốc Tuấn và Thiện Minh. Các mã mô hình cho Colab và nhóm CPU giữ nguyên.

<a id="rust-q8-mcp"></a>

### Dùng thử VieNeu Rust Q8

Chỉ chọn `vieneu_v3_turbo_rust_q8` cho lượt mới khi người dùng muốn thử Q8.
Model này chạy tiếng Việt trên CPU cục bộ Windows x64. Ngọc Huyền của Rust
dùng dữ liệu khác 3.8.7. Không tự thay model của lượt cũ dù tên giọng trùng nhau.

1. Gọi `health()` và kiểm tra `project_root`. Bản tích hợp vẫn mang số 0.7.0.
   Gọi `list_models(query="Rust Q8", provider_id="vieneu")` để xác nhận danh mục.
   Nếu không có kết quả, chờ các job đang chạy kết thúc, kiểm tra lại thư mục dự án
   và khởi động lại kết nối MCP. Nếu có model nhưng `installed=false`, dùng
   [Quản lý model → Tải model](../README.md#vieneu-rust-q8) trong Studio.
2. Gọi `get_generation_contract(model_id="vieneu_v3_turbo_rust_q8")`.
   Kiểm tra `form.voice_modes` chỉ gồm `fixed`, `fixed_voices` có 25 giọng,
   `runtime_targets` gồm `auto` và `cpu`. Đọc `sampling_limits` để lấy
   `min`, `max` và `default` cho từng tham số.
3. Dùng `list_voices(model_id="vieneu_v3_turbo_rust_q8", query="Hải Đăng")`.
   Gửi đúng `voice_id` trả về, kể cả dấu tiếng Việt. Không gửi nhãn mô tả, bí danh
   của 3.8.7, đường dẫn mẫu, profile, cảm xúc, thiết bị CUDA hay máy từ xa.

#### Đọc một đoạn bằng `start_text_generation`

Đây là đối số đầy đủ của công cụ. Có thể bỏ `generation.advanced` để dùng
nhiệt độ 0,8 và Top-K 25. Khoảng hợp lệ lần lượt là 0,1–1,5 và 1–100.

```json
{
  "request": {
    "text": "Hóa ra, hộp bánh mà An vừa tìm được vốn thuộc về Huy. Cả nhóm cùng im lặng.",
    "model_id": "vieneu_v3_turbo_rust_q8",
    "voice": {"mode": "fixed", "voice_id": "Hải Đăng"},
    "generation": {
      "language": "vi",
      "runtime_target": "cpu",
      "advanced": {"temperature": 0.8, "top_k": 25}
    },
    "output": {"mode": "merged", "audio_format": "wav", "create_srt": true, "srt_granularity": "segment"}
  }
}
```

Lưu `job_id` rồi gọi `get_job(job_id=...)` đến trạng thái cuối. Khi `succeeded`,
mở `result.audio_path` và `result.srt_path`. Để dựng video, đổi
`output.srt_granularity` thành `syllable` nếu máy đã [cài căn mốc](syllable-subtitles.md).
Khi `result.subtitle_alignment_status="partial"`, dùng `result.subtitle_alignment_warnings`
để xác định đoạn cần nghe lại. JSON giữ các tiếng chưa có mốc chắc chắn.

#### Thử một chương bằng `start_file_generation`

Thay đường dẫn mẫu bằng đường dẫn tuyệt đối tới EPUB có trên máy chạy MCP.
Gọi `inspect_epub` và `preview_epub_reading` trước để chọn đúng số chương.

```json
{
  "request": {
    "source_files": ["D:/Sach/Truyen-thu.epub"],
    "model_id": "vieneu_v3_turbo_rust_q8",
    "voice": {"mode": "fixed", "voice_id": "Quỳnh Anh"},
    "generation": {
      "language": "vi",
      "runtime_target": "auto",
      "epub": {"chapter_start": 1, "chapter_end": 1, "output_mode": "merged"}
    },
    "output": {"mode": "merged", "audio_format": "wav", "create_srt": true}
  }
}
```

Theo dõi bằng `get_job`, kiểm tra `result.files[i].status`, `error` và
`result.files[i].result` của từng tệp. Với EPUB, `generation.epub.output_mode`
chọn `chapters` hoặc `merged`. Colin tự chia lô và ghép lại các đoạn dài.
Giới hạn 60 phần mỗi lô và 600 ký tự mỗi phần thuộc giao thức nội bộ.

Nếu một lượt tệp bị lỗi hoặc gián đoạn, gọi `list_file_runs(source_file=...)`
rồi `get_file_run(run_id=...)`. Chỉ gọi `resume_file_run(run_id=...)` khi
`can_resume=true`. Theo dõi `job_id` khôi phục mới. Nếu dữ liệu giọng sai,
khôi phục [đúng gói Q8](vieneu-engine.md#vieneu-v3-turbo-rust-q8) trước.
Khi Windows thiếu bộ nhớ, chờ tác vụ nặng khác hoàn tất. Với lượt đã hủy
hoặc khi muốn đổi model, tạo lượt mới.

### Tra mẫu ZeroTTS trước khi tạo giọng

Gọi `list_models(provider_id="zerotts", installed_only=true)`, sau đó
`get_generation_contract` với `model_id` đã chọn. ZeroTTS có năm mô hình.
Mỗi bản ONNX có 22 tham số. Mỗi bản GGUF có 20 tham số và không nhận
`cfg_scale` hoặc `warmup`.

Gửi các đối số sau cho `list_voices` để tìm giọng nữ kể chuyện.

```json
{
  "model_id": "zerotts_202m_onnx_int8",
  "query": "nu ke chuyen"
}
```

Với gói đầy đủ, kết quả gồm `maichi`, `kimoanh` và `maichi_20260915`.
Các trường `gender`, `tags`, `preview_available` và `preview_path` là tùy chọn
trong `list_voices.voices` và `get_generation_contract.fixed_voices`.
`preview_path` trỏ tới WAV có sẵn trên máy chạy MCP. Chỉ mở khi
`preview_available` là `true`. Mục `__unconditioned__` có thể đổi giọng giữa
các lượt và không có mẫu cố định.

### Đọc thử bằng ZeroTTS INT8 và VieNeu 3.8.7

Gửi yêu cầu sau cho `start_text_generation`. Có thể bỏ `output.directory`
để dùng thư mục đầu ra mặc định của ứng dụng.

```json
{
  "request": {
    "text": "Sáng nay trời đã tạnh mưa. Hai anh em cùng đi qua cầu.",
    "model_id": "zerotts_202m_onnx_int8",
    "voice": {"mode": "fixed", "voice_id": "maichi_20260915"},
    "generation": {"language": "vi", "runtime_target": "cpu"},
    "output": {
      "mode": "merged",
      "audio_format": "wav",
      "create_srt": true,
      "srt_granularity": "syllable"
    }
  }
}
```

Để thử VieNeu 3.8.7, đổi `model_id` thành `vieneu_v3_turbo_387` và
`voice.voice_id` thành `Thiền Tâm Đức`. Lưu `job_id` và gọi `get_job` đến
khi kết thúc. Khi `status` là `succeeded`, đọc `result.audio_path`,
`result.srt_path`, `result.syllable_srt_path` và `result.timing_json_path`.
Kiểm tra `result.subtitle_alignment_status` và nghe lại câu thử trước khi
dùng cho cả bộ truyện.

## Chính sách an toàn và dữ liệu

- File nguồn phải là đường dẫn tuyệt đối, tồn tại, có đuôi TXT/MD/SRT/EPUB, tối đa
  20 MB/file và 100 file/job.
- Output directory phải tuyệt đối và không được là root của ổ đĩa.
- MCP luôn đặt `overwrite=false`; Core tự chọn tên trống nếu file đã tồn tại.
- MCP không nhận đường dẫn audio clone tùy ý. Agent phải dùng profile ID đã được
  ứng dụng quản lý.
- API key từ xa không đi trong request MCP; Core chỉ đọc biến môi trường đã cấu hình.
- SQLite `config/mcp_jobs.sqlite3` lưu payload để retry. Kết quả public chỉ trả
  preview text ngắn, nhưng DB là dữ liệu cục bộ và vẫn có thể chứa toàn văn.
- Job queued/running còn dở khi server khởi động lại được đánh dấu
  `interrupted`, sau đó có thể dùng `retry_job`.

## Kiểm tra

```powershell
uv run --no-sync python -m unittest tests.test_colin_studio_tts_mcp -v
uv run --no-sync python -m unittest discover -s tests -q
```
