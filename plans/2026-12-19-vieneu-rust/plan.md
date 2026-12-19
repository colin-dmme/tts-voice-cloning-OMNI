# Có nên thêm VieNeu-TTS-Rust vào Colin TTS Studio?

**Đề xuất ngày 19/12/2026 · Colin 0.7.0 · Windows x64**

> Đây là đánh giá trước khi tích hợp. Xem [kết quả triển khai và kiểm thử](ket-qua.md)
> và [hướng dẫn dùng Q8 trong Studio](../../README.md#vieneu-rust-q8) cho bản hiện tại.

**Nên thử riêng Rust Candle Q8 cho máy ít RAM và công việc thường xuyên đổi model. Tiếp tục dùng VieNeu 3.8.7 cho sản xuất hiện tại và giữ nguyên 3.6.4 cho lượt cũ.** Nếu mục tiêu duy nhất là rút thời gian xuất truyện trên máy này, chưa có lý do đủ mạnh để thêm một bộ chạy mới. Nếu mục tiêu là nghe sớm đoạn văn vừa nhập, thử luồng âm thanh có sẵn của SDK 3.8.7 trước.

| Nhu cầu | Lựa chọn đề xuất | Lý do |
|---|---|---|
| Tiếp tục truyện đang đọc | Đúng mã model, giọng và cấu hình đã lưu | Cùng tên giọng vẫn có thể khác dữ liệu hoặc cách đọc. |
| Làm truyện mới trên máy hiện tại | Giữ 3.8.7 | Tốc độ đọc sau khi đã nạp model cạnh tranh tốt. Đường xuất, phụ đề và khôi phục đã có. |
| Laptop ít RAM, bản cài nhỏ, đổi model liên tục | Thử Q8 ở chế độ cục bộ, chọn thủ công | Tiết kiệm khoảng 877 MiB RAM đỉnh của worker và hơn 2 giây cho lần đọc đầu. |
| Nghe thử nội dung đang gõ | Thử `infer_stream` của SDK qua giao thức riêng cho nghe thử | SDK đã trả âm thanh từng phần. Colin hiện chờ WAV hoàn chỉnh. |
| Thêm giọng, clone, GPU, Colab hoặc máy CPU từ xa | Tách thành quyết định sau | Turbo Rust trùng 25 tên giọng. Các đường còn lại cần dữ liệu, đóng gói và kiểm tra riêng. |

## 1. Kết quả đo trên máy này

Mã Colin trên `main` tại `db5f56eaff46f2f0bfead8094dd249230f25b31e`. Đã kiểm tra MCP `list_models` và `get_generation_contract`, cả 3.6.4 và 3.8.7 đều đã cài. Dùng bản [Windows x64 v0.2.0](https://github.com/vuisme/VieNeu-TTS-Rust/releases/tag/v0.2.0) tại `f5d90519475c7811ea833cd8f1b5a1de3c1d5233`. So sánh với `main` lúc kiểm tra (`31c2a23`) chỉ thấy thay đổi tài liệu và ví dụ. Đã đối chiếu SHA-256 tệp ZIP với GitHub và Q8 với metadata Hugging Face.

**Phép đo ngắn.** Windows, Core i9-10900, chỉ CPU. Mỗi cấu hình tạo ba tiến trình mới lần lượt, có đổi thứ tự. Mỗi lượt đọc một câu khởi động bằng Hải Đăng rồi hai lô, mỗi lô ba đoạn, lần lượt Hải Đăng và Quỳnh Anh. Tổng cộng 72 đoạn sau khởi động. Mỗi WAV đã được kiểm tra mono 48 kHz, độ dài, giá trị hữu hạn và mức tín hiệu. Xem [dữ liệu đo và bộ câu](benchmark.json).

| Bộ chạy | Từ mở tiến trình đến xong WAV đầu | 6 đoạn đã nạp | RTF gộp | RAM đỉnh khi tạo WAV | Âm đầu khi đã nạp |
|---|---:|---:|---:|---:|---:|
| Colin 3.8.7 · ONNX CPU | 3,60 s | 10,53 s | **0,561** | 1.401 MiB | Chưa có ở giao thức Colin |
| **Rust Candle Q8** | **1,53 s** | 11,32 s | 0,584 | **524 MiB** | 437 ms |
| Rust ONNX CPU | 4,58 s | 11,69 s | 0,622 | 1.269 MiB | 312 ms |
| Rust Candle Base FP32 | 2,79 s | 21,06 s | 1,072 | 1.225 MiB | 462 ms |

Các cột thời gian và bộ nhớ là trung vị ba lượt. RTF bằng tổng giây xử lý chia tổng giây WAV của hai lô sau khởi động, càng thấp càng tốt. Q8 dùng ít hơn 62,6% RAM đỉnh và giảm 57,4% thời gian đến WAV đầu. RTF Q8 cao hơn khoảng 4% trong mẫu ngắn. Các lượt có dao động, nên chưa thể kết luận hai bộ chạy luôn chênh nhau mức đó.

- Đo từ tiến trình cha đến phản hồi hoàn thành của worker, gồm cả ghi WAV. Mốc đầu dùng tiến trình mới, không xóa bộ nhớ đệm của Windows. Chỉ tính bộ nhớ tiến trình tạo giọng và tiến trình con qua Windows peak working set đến hết đoạn thứ sáu. RAM của Qt, lõi Colin, căn phụ đề và ứng dụng khác nằm ngoài phép đo.
- Dùng worker thật của Colin `--serve` với dữ liệu do `_base_payload` dựng và Rust `worker` với `stream=false`. Truyền cùng văn bản thô cho hai bên. Cấu hình nhiệt độ 0,8, top-k 25, cửa sổ lặp 64. ONNX đặt 8 luồng. Candle nhận `RAYON_NUM_THREADS=8`, chưa xác minh số luồng thực dùng. Rust nhận seed 41–43, Colin giữ cách ngẫu nhiên hiện có. Không yêu cầu đầu ra trùng mẫu sóng.
- Rust ONNX dùng cùng thư mục `onnx_update` và codec với Colin. Bảy tệp ONNX ở hai snapshot `61b85e3` và `8b7e9cf` trên máy trùng SHA-256. Rust Base dùng `update/model.safetensors` cùng kho và MOSS cục bộ. Q8 dùng [GGUF riêng](https://huggingface.co/pnnbao-ump/VieNeu-TTS-v3-Turbo/tree/b5daee790bf7f94da74232259b4d8388dd2b80a7/gguf). Khác biệt gồm định dạng trọng số, triển khai, phiên bản ONNX Runtime và cách lấy mẫu. Không thể gán toàn bộ kết quả cho ngôn ngữ Rust.
- Đo riêng SDK 3.8.7 trong môi trường Colin, `infer_stream` cho mẩu đầu sau 231–286 ms, trung vị **256 ms** trên cùng câu khi model đã nạp. Đây là phép đo trực tiếp trong Python. Số của Rust đo đến sự kiện `audio` qua ống liên tiến trình. Cả hai chưa tính bộ đệm phát hoặc loa. Chưa có phép đo ngang hàng từ lúc bấm nút trong Qt.
- Sau lệnh `unload`, Q8 còn khoảng 36 MiB theo trung vị. Thử riêng tự nhả model sau 2 giây cho thấy RAM đang dùng giảm từ 411 xuống 28 MiB. Lần nạp lại với cùng câu, giọng và seed trả WAV trùng SHA-256. Thời gian tự nhả mặc định của Rust là 20 giây.

### Thử 61 đoạn liên tiếp

Bài tự soạn có 580 từ tách theo khoảng trắng, một giọng Hải Đăng, một lần đo sau khởi động. Q8 nhận 60 đoạn rồi 1 đoạn trên cùng tiến trình, mỗi lô có thư mục riêng. Colin nhận 61 đoạn trong một lần gọi `infer_batch`.

| Bộ chạy | WAV hợp lệ | Tổng thời lượng | Xử lý | RTF | RAM đỉnh worker |
|---|---:|---:|---:|---:|---:|
| Colin 3.8.7 | 61/61 | 130,48 s | 69,18 s | 0,530 | 1.423 MiB |
| Rust Q8 | 61/61 | 131,20 s | 71,66 s | 0,546 | 524 MiB |

Q8 mất thêm 2,49 giây khi đã nạp model. Đã nghe các đoạn 1, 60 và 61 của cả hai, thứ tự và nội dung ở điểm chuyển lô đúng. Đây là phép thử ranh giới giao thức với khoảng hai phút tiếng đọc. Chưa chạy EPUB, một chương hàng chục phút hay chuỗi xuất kèm SRT, nhạc và chỉnh nhịp. Đủ 61 WAV không chứng minh mọi chữ đều được đọc đúng.

## 2. Kiểm tra các điểm trong ba ảnh

| Nội dung được giới thiệu | Điều kiểm tra được | Ý nghĩa với Colin |
|---|---|---|
| Âm đầu 154 ms, nhanh 3,9 lần, nạp 2,43 giây | [Bảng đo gốc](https://github.com/vuisme/VieNeu-TTS-Rust/blob/31c2a230acae2bbe41e72c6dad4ab622978b497e/README.md#L23-L48) so Rust ONNX CUDA với Python 3.8.3 trên RTX 3060. Chính bảng đó ghi tổng hợp GPU không phát dần mất 0,53 s với PyTorch BF16 và 1,40 s với Rust ONNX. | Máy này có GTX 1080 Ti và Colin 3.8.7 chạy CPU trong bài thử. Không dùng 3,9 lần để dự báo thời gian xuất sách. |
| Một tệp 11 MB, chạy nền 12 MB | Ảnh là 0.1.0. ZIP Windows 0.2.0 đã kiểm tra có EXE 14,75 MiB. EXE, Q8, từ điển và danh mục giọng cộng lại khoảng 254 MiB. Giữ cả gói giải nén cùng thư viện ORT và các tệp trên là 270,6 MiB. | Dữ liệu khi đã nhả model khác lúc đang đọc. Python của Studio và công cụ căn phụ đề vẫn cần thiết. Thiết lập Q8 riêng cũng chiếm thêm ổ đĩa nếu giữ các bản cũ. |
| 25 giọng ba miền | Đã so [danh mục trong release](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/assets/voices_v3_turbo.json) với hai worker. JSON của Rust có 15 Bắc, 2 Trung, 8 Nam. Cả 25 tên trùng 3.8.7, 24 mục trùng toàn bộ nội dung. | Ảnh ghi 14/2/9. Dùng dữ liệu phiên bản khi lập danh mục. Không cộng thêm 25 giọng vào thống kê giọng duy nhất. |
| Clone 3,5–5 giây, bỏ nhạc nền | [Mã chuẩn bị mẫu](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/crates/vieneu-tts/src/engine.rs#L4287-L4339) dùng bộ mã hóa người nói và có thể khử nhiễu. AudioSet, HTDemucs cần tệp riêng, chỉ tách khi phát hiện nhạc và tách thành công. Không có hai model này trong ZIP đã kiểm. [Chọn lại mẫu](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/crates/vieneu-tts/src/engine.rs#L4561-L4600) có thể tạo thêm ba lần. | Clone là bài đo riêng. Không suy tốc độ hoặc độ giống từ giọng có sẵn. |
| Hỗ trợ Windows, Linux, macOS, GPU | Có năm gói theo hệ điều hành và kiến trúc. [Workflow phát hành](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/.github/workflows/release.yml#L27-L119) của Windows kèm ORT CPU, không bật tính năng Candle CUDA. | Giai đoạn đầu chỉ Windows x64, CPU. Không hiện nút cài CUDA cho bản Q8 này. |
| API OpenAI và xử lý song song | Có [đường HTTP](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/crates/vieneu-cli/src/server.rs#L1073-L1156) và phát PCM. Mốc 166 ms qua HTTP do tác giả công bố, chưa đo lại. Trường `model` không chuyển model mỗi lần gọi. [Một luồng xử lý](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/crates/vieneu-cli/src/server.rs#L233-L258) nhận lệnh từ hàng đợi 32 mục. | Nhiều kết nối không bảo đảm nhiều lượt suy luận đồng thời. Colin đã có hàng đợi, MCP và tiến trình con. Không cần mở cổng HTTP. |

### Trường hợp Ngọc Huyền

Trong 25 mục, riêng Ngọc Huyền có `speaker_emb` khác 3.8.7 ở 192/192 phần tử, còn `codes` trùng. Vector trong gói Rust khớp vector của 3.6.4. Dùng Q8, seed 42 và cùng văn bản, hai tệp giọng cho WAV dài 4,48 và 4,16 giây. Chênh lệch này không chấm điểm giọng nào hay hơn. Nó cho thấy tệp giọng phải được khóa theo lượt. Đây là preset Turbo, tách biệt với [model Ngọc Huyền chuyên biệt](../../docs/engineering-decisions.md).

Nghe đối chiếu sáu đoạn lượt đầu của Q8 và Colin cùng hai bản Ngọc Huyền không thấy bỏ trọn câu. Có khác biệt về khoảng nghỉ và cách kết câu. Bộ mẫu nhỏ, chưa kiểm tra mù và chưa đánh giá toàn bộ 25 giọng.

## 3. Những thay đổi cần làm trong Colin

### Kiến trúc đề xuất

Giữ `provider: vieneu` để dùng lại lựa chọn giọng và thông số lấy mẫu. Cấp mã riêng **`vieneu_v3_turbo_rust_q8`** và nhãn **VieNeu v3 Turbo Q8 · CPU nhẹ · Thử nghiệm**. Đề xuất bổ sung `runtime.worker_kind: vieneu_rust`, `worker_name: vieneu_rust_worker`, `cpu_only: true` và `cpu_backend_label: Candle Q8`. Các trường mới là thiết kế dự kiến. Không đổi nghĩa hai mã đã phát hành.

```text
Qt / MCP
  → TtsService · từ điển phát âm, văn bản hiển thị, nhịp đọc
  → provider_registry._vieneu(spec)
      ├─ vieneu_v3_turbo       → VieneuRoutingEngine → 3.6.4 cục bộ / từ xa
      ├─ vieneu_v3_turbo_387   → VieneuSubprocessEngine → 3.8.7
      └─ worker_kind mới       → VieneuRustEngine → vieneu.exe worker (CPU)
  ← danh sách TtsEngineResult theo đúng thứ tự gốc
  → ghép / tách tệp, SRT, mốc từng tiếng, nhạc, lịch sử của Colin
```

**Mấu chốt là giao thức.** [Worker Python hiện tại](../../engines/vieneu_v3_worker/synthesize.py#L58) giữ model trong RAM, gọi `infer_batch` và ghi WAV. [Lớp gọi](../../src/omni_tts_core/engines/vieneu_engine.py#L200) chỉ đọc một dòng phản hồi có `ok`. [Rust worker](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/crates/vieneu-tts/src/engine.rs#L5224-L5511) phát nhiều sự kiện và tạo từng WAV theo thứ tự. Nếu chỉ đổi lệnh chạy, Colin sẽ coi sự kiện `loading` là lỗi. Gọi `speak` lại theo câu cũng làm mất lợi ích giữ model trong RAM.

| Vị trí | Thay đổi cụ thể |
|---|---|
| [Danh mục](../../config/models.yaml#L138), [factory](../../src/omni_tts_core/provider_registry.py#L57), [giao diện engine](../../src/omni_tts_core/engines/base.py) | Thêm một nhánh theo `worker_kind`. Đầu tiên chỉ nhận tiếng Việt, giọng cố định theo danh sách đã kiểm tra, xuất mono 48 kHz. Từ chối profile, tốc độ, cao độ, cảm xúc và thiết bị không hỗ trợ ngay từ đầu. |
| [Cài worker](../../src/omni_tts_core/worker_installation.py#L92), [kho model](../../src/omni_tts_core/model_storage.py#L99), [thiết lập](../../src/omni_tts_core/setup_tasks.py#L121) | Tách kiểm tra EXE gốc khỏi `.venv`, `site-packages` và `uv sync`. Dùng kho HF hiện hữu với revision cố định và chỉ lấy `gguf/vieneu-v3-turbo-q8_0.gguf`. Kiểm tra EXE, danh mục, từ điển và model trước khi báo sẵn sàng. Gỡ Q8 phải bảo toàn cache chung và hai bản Python. |
| [Trạng thái](../../src/omni_tts_core/runtime_status.py#L94), [giao diện](../../src/omni_tts_core/ui_presenters/control_policy.py#L182), [thiết bị](../../src/omni_tts_core/runtime_devices.py#L32) | Sửa riêng nhãn trạng thái CPU đang ghi cố định ONNX. Nhận Auto và CPU cục bộ, xác nhận `loaded.backend` là Candle Q8 và `sampleRate=48000`. Giữ nguyên danh sách máy CPU từ xa và Colab. |
| [Chuẩn bị văn bản](../../src/omni_tts_core/service.py#L1717), [cách nối](../../src/omni_tts_core/chunk_join.py), [nhịp đọc](../../src/omni_tts_core/rhythm/capabilities.py#L160) | Giữ quan hệ giữa chữ hiển thị và chữ để đọc. Tách tiếp sau chuẩn hóa nếu vượt giới hạn. Kiểm thử nghỉ kép khi thư viện tự ghép và Colin áp dụng nhịp. Đừng mặc định mọi dấu chấm đều có 500 ms im lặng. |
| [Lượt lưu](../../src/omni_tts_core/file_runs.py#L46), [dịch vụ](../../src/omni_tts_core/service.py#L1960) | Nhánh cũ tìm JSON trong môi trường Python nên có thể bỏ qua dấu kiểm tra với Rust. Lưu mã model, mã giọng chuẩn, SHA-256 EXE, GGUF, từ điển, JSON giọng, phiên bản cách chia lô và cấu hình lấy mẫu. Chặn khôi phục sai dữ liệu. Giữ phép so sánh lượt cũ. Mở rộng kiểm tra dung lượng tạm cho Q8. |
| [MCP](../../src/colin_studio_tts_mcp/server.py#L103), [mẫu giọng](../../src/omni_tts_core/fixed_voices.py#L56), [đóng gói](../../packaging/build_portable.ps1#L172) | Dùng công cụ MCP hiện có. Kiểm tra danh sách và form thực tế, không công bố khả năng clone. Mẫu WAV tĩnh hiện dành cho ZeroTTS, cần mở rộng riêng nếu muốn thêm nút nghe giọng. Đóng gói native theo phiên bản, không đi qua quy trình sao chép môi trường Python. |

### Hợp đồng với worker

1. Chạy tiến trình ẩn, đường dẫn tuyệt đối, với `worker --home <thư_mục_riêng> --backend candle --model <đường_dẫn_Q8.gguf> --cpu --idle-timeout 20`. Chỉ định tệp giọng, từ điển đã xác minh, giới hạn biến môi trường và không tự tải model trong lúc đọc. Một yêu cầu tại một thời điểm. Đọc liên tục cả stdout và stderr. Khi đổi model, `close()` phải tuân theo [vòng đời của Colin](../../src/omni_tts_core/service.py#L1057).
2. Gửi một dòng JSON UTF-8 cho mỗi lô, `stream=false`. Ví dụ đã rút gọn, thay thư mục bằng thư mục tạm của lô.

```json
{"id":"job01-b01","directory":"C:/scratch/job01/b01","voice":"Hải Đăng","stream":false,"options":{"threads":8,"temperature":0.8,"topK":25,"topP":0.95,"repetitionPenalty":1.2,"repetitionWindow":64,"maxChars":180,"seed":42},"scenes":[{"narration":"Tôi nghe tiếng mưa rơi bên hiên nhà."}]}
```

3. Kiểm tra trước cả lô. Tối đa 60 `scenes`, mỗi `narration` từ 1 đến 600 ký tự sau xử lý. Dòng tối đa 256.000 byte, gồm ký tự xuống dòng. `outputOffset + số đoạn ≤ 60`, nên dùng thư mục mới và chỉ số 0 ở mỗi lô. `options.maxChars` chỉ điều khiển cách tách **bên trong**, nhận 80–400. [Giới hạn lấy mẫu của Rust](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/crates/vieneu-tts/src/engine.rs#L5120-L5208) hẹp hơn [Colin](../../src/omni_tts_shared/schemas.py#L286). Dùng phần giao, báo lỗi rõ nếu vượt, không âm thầm thay thông số.
4. Tái hiện được `Auto` trả 870 ký tự cho một đoạn dù đặt 220. Chuỗi liền 640 ký tự vẫn vượt cả khi dùng bộ tách theo từ. Chia tại câu, rồi dấu nhẹ, rồi từ. Nếu vẫn còn một từ quá dài, báo chính xác vị trí để sửa. Giữ bảng ánh xạ từ từng phần về đoạn gốc, ghép lại đúng một kết quả mỗi đầu vào. Phân lô theo giọng và cấu hình. Rust khởi tạo bộ số ngẫu nhiên mỗi yêu cầu, nên lưu seed theo lô và ranh giới lô để thử lại nhất quán.
5. Xử lý `loading → loaded → timing/scene → complete` theo `id`, chấp nhận bỏ qua `loading` khi đã nạp. Dùng `scene` để báo tiến độ. Chỉ nhận kết quả khi đủ chỉ số và `complete`, kiểm tra `scene-N.wav`, số kênh, tần số, dữ liệu hữu hạn, không im lặng và thứ tự. Trong thử nghiệm, lô có đoạn thứ hai dài 601 ký tự đã ghi được WAV đầu **rồi trả lỗi**. [Đường tách tệp của Colin](../../src/omni_tts_core/service.py#L1410) đã phân biệt thông báo tiến độ với kết quả cuối, cần giữ nguyên.
6. Khi hủy hoặc quá hạn giữa câu, dừng cây tiến trình, chờ đóng tệp rồi dọn thư mục tạm. `action=unload` phục vụ lúc rảnh, không ngắt suy luận đang chạy. Không chuyển sang Python giữa truyện. Nếu muốn đổi engine, tạo lượt mới.

## 4. Kế hoạch triển khai và quyết định phát hành

**Ưu tiên theo lợi ích.** Nếu giữ nguyên máy và chủ yếu đọc truyện dài, dừng ở kết quả nghiên cứu này. Nếu cần bản CPU gọn, làm ba bước dưới đây. Ước tính sơ bộ cho một người đã quen mã nguồn là 4–7 ngày công, chưa gồm thời gian người dùng nghe duyệt và mở rộng sang nền tảng khác.

| Bước | Phạm vi | Khi nào chuyển bước |
|---|---|---|
| 1 · 1–2 ngày | Viết `VieneuRustEngine` và thử ngoài danh mục công khai. Chỉ Q8, Windows, giọng cố định. Kiểm thử giao thức giả lập và chạy thật. | Các ca 1/60/61/121 đoạn, 599/600/601 ký tự, đường dẫn có dấu, thiếu WAV, sai ID, hủy, mất tiến trình và hết hạn đều được xử lý. Không xuất tệp thiếu. |
| 2 · 1–2 ngày | Thêm trình cài theo phiên bản, trạng thái, mã mới, cấu hình Qt/MCP, khóa dữ liệu khôi phục và đường gỡ. | Máy chưa có Python worker VieNeu vẫn chạy được Q8 với Colin. Tắt mạng sau cài vẫn đọc được. Dùng sai tệp phải báo lỗi. Gỡ Q8 vẫn đọc và tiếp tục được 3.6.4, 3.8.7. |
| 3 · 2–3 ngày | Chạy 25 giọng, nghe mù ít nhất Hải Đăng, Quỳnh Anh, Ngọc Huyền và một giọng miền Trung. Thử hai chương 20–30 phút, có hội thoại, số, ngày tháng, tên riêng, tiếng Anh. Chạy gộp, tách tệp và EPUB qua Qt/MCP. | Kiểm đủ đoạn, nghe lại chỗ nghi ngờ bằng tai và đối chiếu nhận dạng độc lập. Kiểm mốc SRT, `.syllables.srt`, `.timing.json`, nhạc, nghỉ, hủy và tiếp tục. Đánh giá cả bộ nhớ toàn ứng dụng. |

**Ngưỡng đề xuất cho nhãn thử nghiệm.** Ở cùng máy và bộ câu, cần giảm ít nhất 40% RAM đỉnh worker, giảm ít nhất 30% thời gian có WAV đầu, RTF chương dài không tăng quá 10% so với 3.8.7. Không chấp nhận bỏ, lặp, đảo câu hoặc đổi giọng đã xác nhận. Việc căn mốc theo văn bản có thể vẫn khớp dù TTS đọc sai. Xem [bài học từ ZeroTTS](../2026-12-16-zerotts-va-vieneu/ket-qua.md). Các ngưỡng này là đề xuất, chưa qua thử nghiệm chương dài. Chỉ cân nhắc đổi mặc định cho truyện mới nếu có lợi ích tốc độ rõ rệt trên nhiều máy và chất lượng được nghe duyệt.

**Khôi phục.** Khi có lỗi, ngừng cung cấp Q8 cho lượt mới, giữ đúng phiên bản đã dùng cho các lượt đã lưu hoặc yêu cầu khôi phục gói đó. Không tự chuyển giọng, ghi lại ID hay xóa cache chung. Không cập nhật tệp cũ tại chỗ.

**Quản lý phiên bản.** Dùng bản phát hành cố định để thử nội bộ. Lưu SHA-256 trong manifest do Colin quản lý cho từng kiến trúc, gồm ZIP, EXE, GGUF, [từ điển 0.11.0](https://github.com/pnnbao97/sea-g2p/releases/tag/v0.11.0) và đúng JSON giọng. Tải vào thư mục tạm, kiểm đường dẫn, dung lượng, hash và WAV thử trước khi kích hoạt. [Trình tải của Rust](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/crates/vieneu-tts/src/engine.rs#L6565-L6604) lấy Q8 theo `main` nên không dùng để tự cập nhật trong nền. Chọn bộ giọng phát hành Rust riêng khi thử, ghi rõ nguồn của Ngọc Huyền. Không ghi đè tài sản 3.8.7. Khi phân phối cần rà [giấy phép mã](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/LICENSE), [model Turbo](https://huggingface.co/pnnbao-ump/VieNeu-TTS-v3-Turbo), [MOSS](https://huggingface.co/OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano), [điều kiện Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0#redistribution), thư viện, từ điển và quyền sử dụng giọng. Kiểm hash tệp tải xuống không chứng minh EXE được xây dựng từ đúng mã đã đọc.

### Việc tách riêng

- **Nghe thử.** Nếu cần nghe khi đang sinh, so sánh `infer_stream` của 3.8.7 và `stream=true` của Rust trên cùng đường phát Qt. Đo đến âm thực sự phát, gồm cả lượng đệm và độ trễ khi hủy. PCM xem trước đi riêng. Tệp xuất chờ kết quả cuối như hiện tại. [SDK gốc](https://github.com/pnnbao97/VieNeu-TTS) đã cung cấp đường phát từng phần trong phiên bản cài trên máy.
- **Cảm xúc.** Thử thực tế với `language=vi`, bộ làm sạch hiện tại biến `[cười]` và `[thở dài]` thành chữ thường. [Rust nhận ba ký hiệu](https://github.com/vuisme/VieNeu-TTS-Rust/blob/v0.2.0/crates/vieneu-tts/src/engine.rs#L1029-L1045) nhưng từ chối chuỗi điều khiển thô. Ban đầu cảnh báo khi phát hiện chỉ dẫn. Về sau chỉ giữ các ký hiệu cho phép khi chuẩn hóa, loại chúng khỏi chữ căn phụ đề, thử với dấu ngoặc dùng trong truyện. Không tắt chuẩn hóa toàn cục.
- **Clone và thiết bị khác.** Đánh giá `referenceAudio` với mẫu có quyền sử dụng, thứ tự lọc, chi phí chọn lại và cách tách cache theo giọng. Để GPU, Linux/macOS, máy khác và Colab ngoài đợt đầu. [Nano](https://huggingface.co/pnnbao-ump/VieNeu-TTS-v3-Nano) là một lựa chọn 24 kHz khác, cần kiểm riêng nếu mục tiêu là tốc độ trên CPU yếu. Enhanced yêu cầu quyền truy cập riêng.

**Phạm vi đã xác minh.** 86 kiểm thử hiện có về VieNeu, định tuyến, cache, phiên bản giọng, lượt lưu, nhịp nghỉ, thiết lập, provider và MCP đều đạt trên mã gốc. Thử nghiệm trên là gọi worker độc lập. Chưa có mã tích hợp Rust trong Colin, chưa kiểm bản portable, cài mới trên máy sạch, GPU, clone hoặc phát trực tiếp qua Qt. Không đổi mã ứng dụng hay dữ liệu dự án người dùng.
