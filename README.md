# Colin TTS Local v0.7.0

App TTS local ưu tiên tiếng Việt, có lõi tách khỏi giao diện để sau này đổi Gradio sang CustomTkinter, PyQt6 hoặc giao diện khác mà không phải viết lại logic model.

**VieNeu Rust Q8 đã có trên nhánh `main` để thử nghiệm trên Windows x64.**
Chọn thủ công khi muốn đọc tiếng Việt bằng CPU với 25 giọng cố định.
Xem [cách cài và đọc thử](#vieneu-rust-q8), [ví dụ MCP](docs/mcp-server.md#rust-q8-mcp)
và [kết quả thử hai chương dài](plans/2026-12-19-vieneu-rust/ket-qua.md).

Phiên bản **0.7.0** thêm nghe mẫu, lọc giọng ZeroTTS và hai lựa chọn chạy cục bộ.
Với truyện đang làm, mở lại **Lượt đã lưu** và giữ nguyên mô hình, giọng cùng
thiết lập của lượt trước. Bốn bản ZeroTTS cũ và VieNeu v3 Turbo 3.6.4 vẫn có sẵn.
Trong Studio, chọn một giọng ZeroTTS để nghe bằng nút **Nghe giọng mẫu** hoặc
nhấp đúp. Chỉ bấm **Dùng giọng này** khi muốn đổi lựa chọn của lượt tiếp theo.
Xem [kết quả thử và cách chọn phiên bản](plans/2026-12-16-zerotts-va-vieneu/ket-qua.md).

**Dùng qua MCP** · Gọi `health()` để kiểm tra phiên bản. Với truyện đang làm,
giữ nguyên `model_id` và `voice.voice_id` của lượt trước. Xem
[bảng mã giọng và ví dụ MCP 0.7.0](docs/mcp-server.md#chon-giong-070).

Phiên bản **0.6.9** sửa giao diện Qt bị **Not Responding** khi đọc sách có lịch sử
trên Google Drive/ổ mạng: tra cứu lượt cũ chạy nền, chỉ lọc lịch sử đúng file và
gộp các lần cập nhật tiến độ. Thanh tiêu đề và góc trên hiển thị phiên bản đã nạp.
Mở lại ứng dụng sau khi cập nhật.

Phiên bản **0.6.8** thêm **Đổi máy CPU…** ngay cạnh Tiếp tục trong Hàng đợi file.
Cho phép thêm/bớt máy, chỉnh số máy đồng thời hoặc chọn **Chỉ CPU máy này** cho
riêng lượt đó, giữ nguyên giọng, nhạc và các đoạn đã xác minh. Máy bị bỏ hoàn tất
đoạn đã nhận rồi ngừng nhận đoạn mới; CPU mới cần cùng phiên bản model/tần số.
MCP có `cpu_job_configure`, trạng thái lựa chọn và xác nhận áp dụng trong `get_job`.
Xem [cấu hình có thể đổi khi tiếp tục](docs/file-queue-resume.md#đổi-cpu-khi-tiếp-tục-từ-068).

Phiên bản **0.6.7** thêm **Tiếp tục** ngay trong **Hàng đợi file**: chọn file,
chọn **Lượt đã lưu**, rồi bấm **Tiếp tục**. Bảng bên phải hiện thiết lập của
đúng lượt đó, kể cả giọng, nhịp nghỉ, nhạc, phụ đề và nhóm CPU đã dùng. Lượt CPU/Colab
giữ nguyên mã tác vụ; lượt local bị gián đoạn dùng lại chương EPUB đã hoàn tất
theo checkpoint hợp lệ. Xem lại lượt cũ không ghi đè mặc định cho lượt mới.
MCP có cùng luồng qua `list_file_runs`, `get_file_run`, `resume_file_run`.
Xem [hướng dẫn chạy tiếp sau gián đoạn](docs/file-queue-resume.md).

Phiên bản **0.6.6** mặc định **Bỏ qua chữ Hán còn lại** khi đọc EPUB: dùng
nghĩa Việt hoặc cách đọc đã có, rồi bỏ chữ Hán chưa xử lý trước khi tạo audio
và SRT. Không còn lỗi căn mốc từng tiếng vì tên tác giả như `年轻宦官`.
EPUB gốc giữ nguyên; báo cáo lưu phần đã bỏ. Qt, Tkinter, Web và MCP dùng
chung mặc định; thiết lập cảnh báo cũ được chuyển một lần khi mở lại ứng dụng.
Lựa chọn bạn đổi sau đó vẫn được ghi nhớ. Xem [changelog](CHANGELOG.md).

**Mốc phụ đề từng tiếng/từ để diễn hoạt:** bật **Xuất kèm SRT**, rồi chọn
**Theo đoạn + từng tiếng/từ** ngay bên cạnh để xuất cả hai bản. App vẫn giữ SRT đoạn, đồng thời thêm
`.syllables.srt` và `.timing.json` theo audio đã tạo. Tiếng Việt căn từng tiếng,
tiếng Anh căn từng từ; mốc theo lời thực sự phát ra, số tiếng Việt được viết
bằng chữ. Với tiếng Anh, tự viết số bằng chữ nếu model không hỗ trợ chữ số. Căn chỉnh chạy
trên CPU, tải model vào cache cục bộ lần đầu và không upload audio. Cần cài
extra `alignment`; xem [hướng dẫn phụ đề từng tiếng/từ](docs/syllable-subtitles.md)
để biết đầu ra, giới hạn và cách gọi MCP.

Phiên bản 0.6.5 thêm **lọc nội dung EPUB trước khi tạo giọng**: bỏ
nguồn tham khảo và URL/DOI, giữ ghi chú giải thích, dùng nghĩa Việt đã có cạnh
chữ Hán và cung cấp chế độ cảnh báo. Có bản gốc/bản đọc/phần đã bỏ để so sánh,
cách đọc chữ Hán riêng, TXT bản đọc, báo cáo JSON và nguồn MD cạnh audio.
Qt, Tkinter, Web và MCP dùng chung `generation.epub.content`; SRT và cache
theo đúng bản đọc sau lọc. Xem [lọc nội dung EPUB](docs/epub-content-filter.md).

Phiên bản 0.6.4 thêm tab **Nhạc** trên thanh điều hướng Qt: tích nhiều nhóm chủ
đề, thêm/bỏ từng bản, tìm kiếm, nghe thử, sửa mô tả/tag và lưu preset phối nhạc.
Studio có thể random trong tập đang tích hoặc theo preset đã lưu. Bài thuộc
nhiều nhóm chỉ tính một lần; bài đã bỏ tích không tham gia random. Tkinter,
Web và MCP dùng chung quy tắc chọn nhạc và preset cục bộ.

Phiên bản 0.6.3 gom tùy chọn thành **từng vị trí nghỉ EPUB**: không nghỉ,
khoảng lặng hoặc nhạc; nhạc phát trọn hoặc theo số giây cố định, có fade-in/out
riêng. Ô số giây bị khóa khi phát trọn; fade chỉ bật khi chọn nhạc; tắt đọc
tiêu đề/quyển sẽ khóa nhịp tương ứng. Nhạc cố định/random và MCP dùng chung
quy tắc `generation.epub.breaks`, tương thích thiết lập cũ.

Phiên bản 0.6.2 thêm **random nhạc trong nhóm chủ đề** (ví dụ `tam-quoc`),
trộn hết nhóm trước khi lặp, có lượt trộn để tiếp tục checkpoint ổn định. Thư viện
có mô tả/tag/chủ đề trong `library.json` và `MUSIC_CATALOG.md`; GUI hiển thị mô tả,
MCP lọc nhóm, cập nhật metadata, xem trước kế hoạch và cho agent chỉ định nhạc
từng nhịp bằng `track_overrides`. Xem [thư viện nhạc và random](docs/music-library.md).

Mục **Độ dài nhạc** cho chọn **Số giây cố định** hoặc **Phát trọn bản nhạc**.
Khi phát trọn, mỗi nhịp có nhạc dùng độ dài thực của bài đã
chọn và SRT tự dịch theo cùng PCM; dùng được với cả bản cố định và random.

Phiên bản 0.6.1 thêm **nhạc đệm trong nhịp nghỉ EPUB**: thư viện riêng có nghe
thử/nhập nhạc, chọn âm lượng và vị trí giữa chương hoặc sau tên chương. Nhạc tự
cắt/fade vừa nhịp đã đặt, không làm đổi thời lượng hoặc lệch SRT. Qt, Tkinter,
Web và MCP dùng chung bộ ghép; không gọi API nhạc khi đọc sách. Audio thư viện
nằm trong `music_library/` cục bộ, không đóng gói vào mã nguồn phân phối.

Phiên bản 0.6.0 thêm nhập EPUB, xem trước/chọn khoảng chương, nghỉ riêng sau tên
chương, giữa chương, chuyển cảnh và đầu quyển. Dùng cùng core/model/voice hiện có;
WAV/MP3 và SRT được xuất theo chương hoặc ghép sách trên cùng timeline. Qt có nút
**Nhập EPUB…** và mục **Đọc sách EPUB**; Tkinter có nút **Nhập EPUB / chỉnh nhịp…**
ở tab Xử lý file; Web có phần **Đọc sách EPUB**. Xem [hướng dẫn EPUB](docs/epub-audiobooks.md).

Phiên bản `0.5.1` nâng VieNeu v3 Turbo lên SDK 3.6.4 và tiếp tục cung cấp MCP
server cục bộ để agent điều khiển cùng TTS core mà desktop app đang dùng. Bản
này cũng kế thừa package Piper local có kiểm chứng,
bộ tinh chỉnh Piper ONNX dùng thống nhất cho toàn provider và các rào chắn chi tiết
của AI Performance Director:
người dùng có thể bật/tắt từng nhóm điều khiển, cấm riêng từng cảm xúc,
phong cách, prosody hoặc SFX. Prompt và bộ lọc core cùng cưỡng chế phạm vi đó.
Ứng dụng cũng nhận diện kết quả đã áp dụng để tự dùng lại văn bản gốc và đúng
lịch sử thay vì phân tích chồng lên Higgs tags. Gemini/API key vẫn được quản
trị riêng trong trang **AI / API**, không trộn với provider TTS.

Tkinter và PySide6 phân biệt rõ **Giọng cố định** và **Clone từ Profile** theo
contract của từng model. Catalog hiện có 46 model Piper tiếng Việt; 13 mục
`— Vbee Export` dùng luồng nhập package local riêng, các mục online vẫn tải/gỡ
như cũ. VIVOS x-low còn cho chọn đủ 65 speaker. VieNeu v3 Turbo cung cấp preset
3.6.4 có đủ 23 giọng 48 kHz và clone Profile trong hai chế độ tách biệt. Xem
[quản lý giọng cố định](docs/fixed-voice-packages.md).

**Nhịp kể chuyện & nhạc chuyển** (TXT/SRT ghép một file): thay khoảng nghỉ
đều nhau bằng các tầng nghỉ (nối ý, đoạn thường, sau câu hỏi, chuyển ý), kéo
dài riêng nghỉ cuối câu và chèn nhạc chuyển fade chồng lên giọng ở các phần lớn.
Hook đầu để trơn; theme series vào ở câu giới thiệu. Qt có mục **Nhịp kể
chuyện & nhạc chuyển**; MCP dùng `generation.pacing`, `plan_narrative_pacing`
và `pace_existing_audio` (áp cho file đã tạo). Xem [nhịp kể chuyện](docs/narrative-pacing.md).

## Mục tiêu thiết kế

- Model nằm trong thư mục dự án tại `models/`.
- Quản lý môi trường bằng `uv`.
- UI không gọi trực tiếp OmniVoice.
- Core xử lý model, chia câu, chuẩn hóa text, sinh audio và tạo SRT.
- Mỗi file source nên nhỏ, giới hạn kiểm tra là 700 dòng.

## Đọc EPUB, nhịp nghỉ và nhạc chuyển chương

1. **Nhập EPUB**: Qt dùng **Nhập EPUB…**; Tkinter vào **Xử lý file → Nhập EPUB /
   chỉnh nhịp…**; Web tải sách vào **File nguồn** rồi mở phần **Đọc sách EPUB**.
2. Xem trước nội dung, chọn khoảng chương (vị trí bắt đầu từ 1; kết thúc 0 là
   hết sách), chọn giọng/model thường dùng và bật **Xuất kèm SRT** nếu cần phụ đề.
   Trong **Nội dung đưa vào giọng đọc**, kiểm tra nguồn, URL, ghi chú và chữ Hán;
   xem các tab **Văn bản sẽ đọc / Bản gốc / Đã bỏ / đã đổi / Chữ Hán còn lại**.
   **Chữ Hán** mặc định là **Bỏ qua chữ Hán còn lại**, không cần chọn lại cho
   mỗi lần chạy. Có thể đổi sang giữ/cảnh báo hoặc khai báo cách đọc riêng.
3. Chọn **Loại nghỉ** ở từng vị trí sau tên chương/giữa hai chương: không nghỉ,
   khoảng lặng hoặc nhạc. Nhạc có số giây cố định/phát trọn và fade riêng; các
   ô không áp dụng tự khóa. Chuyển cảnh và tên quyển có thiết lập riêng.
4. Muốn phối nhiều nhóm, vào tab **Nhạc** sau tab **Giọng**, tích các chủ đề và
   thêm/bỏ từng bài. Đặt tên, **Lưu preset**, rồi **Dùng preset đã lưu trong
   Studio**. Có thể **Dùng tập đang tích trong Studio** mà không lưu preset.
5. Ở **Nguồn nhạc cho các nhịp nghỉ**, chọn preset hoặc tập đã tích, lượt trộn
   và âm lượng. Đặt **Loại nghỉ → Nhạc** tại vị trí muốn phát; **Nghe thử nhịp
   này** dùng đúng độ dài/fade của vị trí đó. Preset chỉ quản lý tập bài.
6. Tự thêm MP3/WAV/FLAC/OGG/M4A bằng **Thêm nhạc…**. Chỉ chép file vào
   `music_library/` **chưa làm ứng dụng tự nhận**: nút này đăng ký vào catalog,
   giữ file gốc, lấy tối đa 30 giây, trim im lặng và cân mức âm.

EPUB xuất từng chương hoặc một bản ghép WAV/MP3; SRT cùng timeline với audio,
kể cả các khoảng nghỉ có nhạc. Nên thử 1–2 chương trước khi chạy cả sách.
Khi mở lại cùng nguồn và thiết lập, chương đã hoàn tất được dùng lại từ cache.

`music_library/` là thư viện riêng trên từng máy, gồm audio, `library.json`,
`MUSIC_CATALOG.md` và các preset trong `presets.json`.
Giữ/copy cả thư mục này khi chuyển máy; các bản nhạc riêng và API key không được
đưa lên Git. Máy mới clone repo cần nhập nhạc của mình hoặc chuyển thư viện riêng
sang. Mở lại Colin và kết nối MCP sau khi cập nhật để nhận tính năng mới.

Xem [hướng dẫn EPUB và nhạc](docs/epub-audiobooks.md) cùng
[hợp đồng MCP](docs/mcp-server.md) để chọn chương, xuất SRT và điều khiển từ agent.

<a id="vieneu-rust-q8"></a>

## Dùng VieNeu Rust Q8 trong Colin TTS Studio

**Truyện đang làm** cần giữ đúng phiên bản và giọng đã chọn. Vào **Hàng đợi file → Lượt đã lưu**
để [tiếp tục lượt cũ](docs/file-queue-resume.md). Giọng Ngọc Huyền của Q8 có dữ liệu
khác bản 3.8.7. Chỉ đổi model khi tạo lượt mới.

| Model VieNeu v3 Turbo | Mã dùng trong MCP | Giọng cố định | Mặc định |
|---|---|---:|---|
| 3.6.4 | `vieneu_v3_turbo` | 23 | Minh Quân |
| 3.8.7 | `vieneu_v3_turbo_387` | 25 | Hải Đăng |
| Rust Q8 thử nghiệm | `vieneu_v3_turbo_rust_q8` | 25 | Hải Đăng |

### Cài và đọc thử

1. Trên Windows x64, đợi các lượt đang chạy hoàn tất rồi mở lại Studio bằng `run_qt.bat`.
2. Vào **Quản lý model**, tìm `Rust Q8`, chọn **VieNeu v3 Turbo Rust Q8 · CPU nhẹ · Thử nghiệm**
   và bấm **Tải model** nếu chưa cài. Lần đầu cần Internet. Colin kiểm tra tệp và đọc thử
   trước khi báo sẵn sàng. Bộ chạy cùng dữ liệu chiếm khoảng 254 MiB. Nút **Cài worker**
   chỉ cài bộ chạy. Không cần cài thêm Python cho VieNeu hay CUDA.
3. Trong **Studio**, chọn **Nhà cung cấp → VieNeu**, chọn đúng **Model TTS** vừa cài,
   **Tiếng Việt**, **Tự động** hoặc **CPU Candle Q8**. Chọn một giọng cố định, ví dụ
   **Hải Đăng** hoặc **Quỳnh Anh**.
4. Dán một đoạn có tên riêng, số và hội thoại. Bỏ chọn **Tách mỗi đoạn/dòng SRT thành file riêng**
   nếu muốn một tệp liền. Bật **Xuất kèm SRT** khi cần phụ đề. Bấm **Tạo giọng đọc** rồi
   nghe lại trước khi đưa cả chương vào hàng đợi.

Q8 tạo giọng mono 48 kHz. Mặc định nhiệt độ 0,8 và Top-K 25. Bản này chỉ dùng CPU
cục bộ và giọng có sẵn. Các tính năng clone, cảm xúc, chỉnh tốc độ, cao độ, GPU, Colab
và nhóm CPU chưa được hỗ trợ. Bỏ các chỉ dẫn như `[cười]` trước khi đọc.

### Khi đọc truyện dài

- Với EPUB, thử trước một chương, kiểm tra tên nhân vật, nhịp chuyển cảnh và nhạc.
  Khi bị gián đoạn, giữ tệp nguồn và thư mục kết quả để Colin dùng lại chương đã hoàn tất.
- **Chỉ theo đoạn** phù hợp nếu chỉ cần SRT thường. **Theo đoạn + từng tiếng/từ**
  cần [bộ căn mốc riêng](docs/syllable-subtitles.md), dùng thêm RAM và có thể tải model lần đầu.
  Khi có cảnh báo, nghe lại đoạn được nêu. Trong bài thử Quỳnh Anh, thêm dấu phẩy
  trong “Hóa ra, hộp bánh…” giúp đọc rõ tiếng “hộp”.
- Nếu Windows báo thiếu bộ nhớ, đợi tác vụ nặng khác kết thúc rồi thử lại.
  Nếu báo sai phiên bản tệp, [kiểm tra bộ chạy Q8](docs/vieneu-engine.md#vieneu-v3-turbo-rust-q8)
  trước khi tiếp tục. Không chép đè tệp giọng từ bản khác.

## MCP server

MCP chạy tại máy qua stdio, dùng chung thư viện giọng, mô hình, kiểm tra GPU
và bộ xuất phụ đề với ứng dụng. Trên Windows đã cài MCP, cấu hình trình khách
chạy `.venv\Scripts\colin-studio-tts-mcp.exe` trong thư mục dự án.
Có thể khởi động từ thư mục gốc bằng lệnh sau.

```powershell
uv run --no-sync colin-studio-tts-mcp
```

1. Gọi `health()` và kiểm tra cả `version` lẫn `installed_distribution_version`.
   Nếu phiên cũ còn chạy, đợi tác vụ hiện tại xong rồi kết nối lại phiên đó.
2. Gọi `list_models(installed_only=true)` hoặc [tìm riêng Rust Q8](docs/mcp-server.md#rust-q8-mcp). Lấy
   `get_generation_contract` cho đúng mã mô hình trước khi tạo giọng.
3. Tìm giọng bằng `list_voices(model_id="zerotts_202m_onnx_int8", query="nữ kể chuyện")`.
   Khi `preview_available` là `true`, có thể phát tệp `preview_path` tại máy.
   Tra cứu mẫu không tạo tác vụ đọc.
4. Gọi `start_text_generation` hoặc `start_file_generation` và theo dõi
   `job_id` qua `get_job`. Để tiếp tục tệp cũ, tra `list_file_runs`, xem
   `get_file_run` rồi gọi `resume_file_run` cho lượt đủ điều kiện.

Server dùng stdio nên không được ghi log thường ra stdout. Xem hợp đồng tool,
cấu hình Desktop Coworker, job nền, hủy/thử lại và chính sách đường dẫn tại
[docs/mcp-server.md](docs/mcp-server.md).

## Chạy app

Chạy 1-click cho máy làm việc hoặc máy thuê:

```bat
Start-ColinTTS.bat
```

Đây là file chính cần bấm sau khi clone repo sang máy khác. File này tự chuẩn bị môi trường `uv`, pull source mới nhất nếu có Git, restore `user_state/` vào profile/setting runtime rồi mở giao diện Tkinter.
Sau lần chạy đầu, script cũng tạo shortcut `Colin TTS Local` ngoài Desktop để mở lại nhanh.

Nếu máy thuê chưa có source, chạy bootstrap từ GitHub bằng PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/colin-dmme/tts-voice-cloning-OMNI/main/scripts/install_from_github.ps1 | iex"
```

Nếu máy thuê là Docker GPU Linux, mở container template `pytorch`, expose port `7860`, rồi chạy:

```bash
git clone https://github.com/colin-dmme/tts-voice-cloning-OMNI.git
cd tts-voice-cloning-OMNI
bash Start-ColinTTS-Docker-GPU.sh
```

Sau đó mở URL port `7860` do nhà cung cấp cloud hiển thị. Xem thêm `docs/docker_gpu_webui.md`.

Chạy giao diện web Gradio bằng cùng launcher chính:

```bat
Start-ColinTTS.bat -Web
```

Các file `run_app.bat` và `run_tkinter.bat` chỉ giữ lại cho dev/debug. Khi dùng hằng ngày hoặc sang máy mới, ưu tiên `Start-ColinTTS.bat`.

Chạy giao diện Tkinter thủ công trong lúc debug:

```bat
run_tkinter.bat
```

Nếu muốn dừng app đang chạy nền:

```bat
stop_app.bat
```

Hoặc chạy thủ công:

```bat
uv sync
uv run omni-tts-gradio
```

`run_app.bat` dùng `uv sync --inexact` để không gỡ các thư viện TTS optional đã cài trước đó.

## Cài thêm engine TTS

Bản UI và quản lý model chạy với nhóm thư viện nhẹ. Khi muốn dùng model nào, mở tab `Quản lý model`, chọn model đó rồi dùng các nút:

- `Tải model`: tải payload/cache cần cho model.
- `Cài worker/môi trường`: cài worker riêng hoặc thư viện TTS chính.
- `Cài GPU/CUDA`: cài bộ tăng tốc CUDA phù hợp với provider/model.

Ứng dụng gọi các tệp `install_*.bat` khi cần trên Windows. Các bộ máy TTS
chạy trong môi trường riêng dưới `engines/`. VieNeu có ba môi trường Python độc lập
gồm `vieneu_v3_387_worker` cho 3.8.7, `vieneu_v3_worker` cho 3.6.4 và
`vieneu_worker` cho VieNeu v2/GGUF cũ. [Rust Q8](#vieneu-rust-q8) dùng
`vieneu_rust_worker` riêng và được cài trực tiếp từ **Tải model**.

Ba provider ONNX độc lập được ghi rõ xuất xứ trong tên catalog:

- `Kokoro 82M v1.0 Timestamped · ONNX Community · 54 giọng`: bản chuyển đổi
  của `onnx-community`, hỗ trợ 8 ngôn ngữ nhưng **không có tiếng Việt**.
- `Supertonic 3 · ONNX Official · 31 ngôn ngữ`: model chính thức của Supertone,
  có tiếng Việt, 10 voice style `F1–F5/M1–M5`, chạy CPU 44,1 kHz.
- ZeroTTS 202M có năm lựa chọn trên CPU gồm ONNX FP32, ONNX INT8 thử nghiệm,
  GGUF F32, GGUF Q8_0 và GGUF Q4_0. Cả năm dùng tám giọng gốc và bộ giải mã
  48 kHz. Riêng INT8 có thêm **Mai Chi (09/2026)** với mã riêng. Mặc định
  vẫn là Mai Chi gốc. Mẫu đi kèm minh họa giọng, hãy thử đọc đoạn truyện
  ngắn bằng đúng mô hình trước khi chọn cho cả bộ.

Thông số riêng của ba provider được khai báo trong Core và giao diện tự dựng:
Kokoro có cắt im lặng/ngữ điệu liên tục; Supertonic có mức chất lượng 5–12.
ZeroTTS ONNX công bố 22 điều khiển cho chuẩn hóa, chia đoạn, sampling, seed,
streaming, số frame, số luồng và warmup. Ba bản GGUF công bố 20 điều khiển vì
runtime ggml upstream chưa hỗ trợ CFG và không cần warmup ONNX model.
Tốc độ, chia chunk, nghỉ dấu câu, nghỉ đoạn gốc, đầu ra WAV/MP3, hàng đợi và SRT
vẫn dùng cùng hành vi chung của ứng dụng.

Bản mã nguồn mở ZeroTTS 0.1.2 không phát hành voice encoder, nên provider này
không hiển thị Clone từ Profile. Xem kiến trúc, bằng chứng source, benchmark và
kết quả MCP thật tại [docs/zerotts-engine.md](docs/zerotts-engine.md).

VieNeu v3.6.4 mặc định chạy **CPU ONNX FP32** bằng
`install_vieneu_v3_worker.bat`, không cài PyTorch. Chỉ dùng
`install_vieneu_v3_worker_cuda.bat` khi cần **GPU PyTorch** cho văn bản dài hoặc
batch lớn. Màn hình sẽ ghi rõ `VieNeu v3`/`VieNeu v2` và backend thực tế để tránh
chọn nhầm runtime.

VieNeu v3 Turbo **3.8.7** có bộ cài riêng `install_vieneu_v3_387_worker.bat`
và 25 giọng. Mặc định dùng Hải Đăng trên CPU ONNX FP32. Một số giọng cùng tên
có dữ liệu mới, nên giữ bản 3.6.4 cho dự án đã chọn bản đó. Khi chọn 3.8.7,
các tên Minh Quân, Mạnh Dũng và Anh Khôi lần lượt trỏ tới Hải Đăng, Quốc Tuấn
và Thiện Minh. Bản 3.8.7 chỉ chạy ở máy này.

### Higgs TTS 3 trên GPU từ xa

Trong giao diện Qt, chọn nhà cung cấp `Higgs Remote GPU` và model
`Higgs TTS 3 · Remote GPU`. Model này không tải payload/worker vào máy hiện tại:

1. Dán URL gốc hoặc URL đầy đủ `/v1/audio/speech` vào `URL endpoint`.
2. Bấm `Kiểm tra kết nối` để kiểm tra `/health` và đọc ID thực từ `/v1/models`.
3. Có thể để `Model API` trống để dùng model server đang serve, hoặc điền đúng ID
   vừa kiểm tra. `voice=default` là lựa chọn thông thường.
4. Chọn `Clone từ Profile` để app gửi audio tham chiếu dưới dạng Data URI kèm
   transcript. Bật streaming PCM để nhận dữ liệu sớm qua proxy.

URL TryCloudflare Quick Tunnel có thể đổi khi tunnel khởi động lại; URL được lưu
trong preferences, không hardcode trong source. Phiên bản hiện tại không gửi
Authorization. Lớp endpoint đã hỗ trợ cấu hình Bearer token qua biến môi trường
để có thể đặt gateway bảo vệ phía trước khi chuyển sang GPU thuê ngoài.

## Giao diện mới Colin TTS Studio (PySide6)

Giao diện studio mới nằm song song trong `src/omni_tts_ui_qt/`, **không dùng chung
code với Tkinter** nên có thể xóa `src/omni_tts_ui_tkinter/` sau này mà không ảnh
hưởng. Chạy bằng file 1-click ở gốc repo:

```bat
run_qt.bat
```

File này tự `uv sync --inexact --extra qt` (cài PySide6) rồi mở `omni-tts-qt`.

Điểm khác so với Tkinter:

- Một cửa sổ studio: rail trái chuyển trang **Studio / Model / Cách đọc / Giọng /
  Bản quyền / Liên hệ**; giữa là danh sách giọng + bảng hàng đợi + tab văn bản; phải là panel
  thiết lập gập/mở theo từng model (dựa trên `generation_form_descriptor` và
  `provider_registry`, không hardcode logic vào GUI).
- **Chọn model theo nhà cung cấp**: catalog có hơn 40 model nên cả hai giao diện
  (Qt và Tkinter) đều có combobox `Nhà cung cấp` kèm số lượng
  theo từng nhóm đứng trước combobox `Model TTS`; chọn nhà cung
  cấp trước rồi mới chọn model. Danh sách mở sẵn ở nhà cung cấp của model đang lưu.
  Tab **Quản lý model** dùng đúng cơ chế đó: có bộ lọc `Nhà cung cấp` + ô tìm kiếm,
  bảng luôn **nhóm theo nhà cung cấp** (thứ tự khai báo trong provider registry) rồi
  xếp theo tên, cột Provider hiện nhãn thân thiện (`Piper ONNX` thay cho `piper`).
  Logic nhóm nằm ở `omni_tts_core/ui_presenters/model_groups.py` để hai giao diện
  dùng chung.
- **Tìm kiếm không dấu**: mọi ô tìm kiếm (model, hàng đợi file, danh sách giọng) đi
  qua `omni_tts_core/ui_presenters/search.py`, nên gõ `ngoc` vẫn ra `Piper Ngọc
  Huyền` và `dat` vẫn ra `Đạt Phi`.
- **Cách đọc / Từ điển phát âm theo preset**: trang quản lý tập trung cho phép lưu,
  tìm kiếm, nhân bản, nhập/xuất JSON và gắn tag/dự án cho nhiều bộ quy tắc. Ví dụ
  `IIKO → Y Cô` chỉ thay văn bản gửi tới engine; ô Văn bản, nội dung lịch sử và SRT
  vẫn giữ `IIKO`. Tab Văn bản tô màu từng chỗ đang khớp và hiện số từ/số lần/xung
  đột. Hàng đợi có thể theo preset Studio, tắt riêng, hoặc ghim một preset cho từng
  nhóm file; đổi binding sẽ đánh dấu kết quả cũ là cần chạy lại. Mỗi job lưu snapshot
  bất biến cùng `pronunciation_report.json`, nên sửa preset giữa lúc chạy không làm
  các file sau đổi cách đọc. Matching, ưu tiên, thống kê và persistence đều nằm trong
  `omni_tts_core/pronunciation/`; Qt chỉ hiển thị và chuyển thao tác vào Core.
- **Chọn nhiều model + nút tự khoá đúng ngữ cảnh**: bảng model cho chọn nhiều dòng
  (Ctrl/Shift click) ở cả hai giao diện. `omni_tts_core/ui_presenters/model_actions.py`
  quyết định nút nào bật/tắt và **chạy trên đúng những model nào**:
  - `Cài GPU/CUDA` tắt với Piper/Valtec vì không có script CUDA (trước đây bấm vào
    là lỗi `ConfigError`).
  - `Gỡ model` bỏ qua model bắt buộc và model chưa tải.
  - `Tải model` chỉ chạy cho các model còn thiếu trong nhóm đang chọn.
  - Tác vụ cấp provider (`Cài worker`, `Cài GPU/CUDA`) chỉ chạy **một lần cho mỗi
    nhà cung cấp** — chọn 46 giọng Piper vẫn chỉ cài worker Piper một lần.
  - `Mở nơi lưu` chỉ bật khi chọn đúng một model.
  Nút bị tắt luôn kèm tooltip nói rõ lý do.
- Thanh phần cứng trên cùng (GPU/VRAM/CPU/RAM) + biểu đồ nhiệt độ có đường cảnh báo
  đứt nét, học theo cách hiển thị của S3Voice, và **theo dõi toàn cục** chứ không gắn
  vào một model.
- **Thông số bám theo model, không có nút "ảo"**: mỗi model khai báo khả năng trong
  `capabilities` của `config/models.yaml`, còn runtime cho biết CUDA có thật hay
  không. `omni_tts_core/ui_presenters/control_policy.py` gộp hai nguồn đó thành một
  policy dùng chung cho cả hai giao diện:
  - Ngôn ngữ chỉ liệt kê thứ model hỗ trợ (Piper chỉ `vi`, Chatterbox chỉ `en`).
  - Thiết bị chỉ hiện những gì chạy được — model không có CUDA thì mất luôn mục
    `GPU CUDA` (trước đây chọn vào sẽ lỗi `ConfigError` lúc chạy).
  - `Tốc độ đọc` / `Pitch shift` bị ẩn hoặc khoá kèm lý do khi model không hỗ trợ,
    và request luôn gửi giá trị trung tính (1.00 / 0.0) thay vì giá trị rác.
  - Thông số riêng của provider gom vào **một** section động
    `Tinh chỉnh riêng · <Provider>`, chỉ hiện đúng những dòng model hỗ trợ (ví dụ
    VieNeu v3 Turbo có temperature/top-k nhưng không có codec và cảm xúc). Tắt
    `ACTIVE` ở section này sẽ gửi mặc định của model thay vì giá trị đang nhập.
    Provider không có thông số riêng (OmniVoice, Qwen, Valtec) thì section
    biến mất và app nói rõ lý do thay vì để trống.
  - Giá trị đang tinh chỉnh **chỉ bị nạp lại mặc định khi đổi model**; đổi
    `Giọng cố định ↔ Clone từ Profile` không còn xóa seed/temperature đang nhập,
    và các giá trị này được nhớ lại cho lần mở app sau.
  - `Ký tự tối đa mỗi đoạn nhỏ` là **chia ở tầng app, không phải model tự cắt**:
    ưu tiên cắt hết câu → dấu phẩy → theo từ, không bao giờ cắt giữa từ (xem
    `omni_tts_core/text/splitter.py`). Tooltip giải thích ngay trên cả hai giao diện.
- **Bảo vệ GPU toàn cục**: mọi model chạy CUDA đều được chặn/chờ trước khi chạy khi
  GPU nóng hoặc thiếu VRAM (không chỉ Chatterbox). Chatterbox vẫn tự bảo vệ trong
  worker như cũ nên được bỏ qua ở lớp gate ngoài để tránh chờ đôi. Vì ngưỡng dùng
  chung nên **cả hai giao diện đặt phần này thành mục riêng** (Tkinter: tab
  `Bảo vệ GPU`; Qt: section `Bảo vệ GPU (toàn cục)`), không còn nằm trong nhóm
  Chatterbox, và chỉ khoá lại khi model đang chạy CPU. Mỗi model hiển thị một dòng
  cho biết ai đang thực thi bảo vệ.

Toàn bộ logic dùng chung nằm trong core (`omni_tts_core.app_controller`,
`omni_tts_core.ui_presenters`, `omni_tts_core.hardware_monitor`,
`omni_tts_core.safety_coordinator`); GUI chỉ hiển thị.

Hai thứ dưới đây được rút hẳn vào core để hai giao diện không thể lệch nhau:

- `ui_presenters/field_limits.py`: dải min/max/bước nhảy của mọi ô số **đọc trực
  tiếp từ `GenerateSpeechRequest`**. GUI không tự đặt dải nữa, nên không còn nhập
  được giá trị mà core sẽ từ chối lúc chạy (ví dụ Top-K 5000 hay 100 °C).
- `ui_presenters/tooltips.py`: một bộ tooltip tiếng Việt duy nhất cho mọi thiết
  lập, kể cả nhóm Bảo vệ GPU và nhóm Đầu ra. Thiết lập được hỗ trợ có tooltip
  hướng dẫn; thiết lập bị khoá hiện đúng lý do model không dùng được.

Thiết lập được nhớ trong
`config/ui_qt.json` (Tkinter vẫn dùng `config/ui_tkinter.json` riêng). Cả hai giao
diện dùng chung `config/file_queue.sqlite3`, nên **chỉ mở một giao diện tại một thời
điểm** để tránh ghi đè hàng đợi.

## Quy ước model local

Model được khai báo trong `config/models.yaml` và tải về `models/`:

```text
models/
  omnivoice/
    vietnamese/
    base/
  tokenizer/
  asr/
```

App sẽ ưu tiên load model từ đường dẫn local trong dự án.
Các phiên bản VieNeu dùng worker độc lập và dùng chung kho Hugging Face ở
`.hf_cache/` theo mặc định. Mỗi bản v3 yêu cầu đúng phiên bản tệp của mình.

## Giao diện Tkinter

Source code nằm riêng trong `src/omni_tts_ui_tkinter/` và chỉ gọi core qua controller. Giao diện này hỗ trợ:

- Tiếng Việt trên toàn bộ UI.
- Tạo audio từ văn bản nhập trực tiếp.
- Kéo thả hoặc chọn nhiều file nguồn `.txt`, `.md`, `.srt`.
- Mặc định xuất WAV/SRT cùng thư mục với file nguồn và dùng tên file nguồn.
- Có thể chọn thư mục xuất riêng.
- Có checkbox `Tách dòng SRT/đoạn văn thành file riêng`, mặc định bật và Tkinter sẽ nhớ trạng thái cho lần mở sau.
- Quản lý profile giọng trong tab `Profile giọng`, lưu theo tên, dự án, transcript và ghi chú.
- Quản lý model và tải các model bắt buộc còn thiếu.

Khi bật chế độ tách file, `.srt` sẽ xuất mỗi cue/dòng subtitle thành một cặp file riêng như `tenfile_001.wav` và `tenfile_001.srt`. Nếu nhập văn bản trực tiếp, mỗi đoạn cách nhau bằng một dòng trống sẽ thành một file audio riêng. `Nghỉ giữa câu/chunk` áp dụng bên trong đoạn dài bị chia nhỏ; `Nghỉ giữa đoạn trong file tổng` áp dụng giữa các đoạn gốc khi xuất một file liền mạch, nối thêm file tổng, hoặc tạo SRT timeline.

Profile giọng được lưu trong `voices/profiles/`, còn file audio mẫu được copy vào `voices/samples/`. Các giao diện chỉ chọn `profile_id`; core sẽ tự lấy file giọng mẫu và transcript khi tạo audio.

Cache Hugging Face cũng được trỏ về `.hf_cache/` khi chạy qua các file `.bat`, để dữ liệu không bị rải sang cache hệ thống.

## Bảo vệ GPU

Bảo vệ GPU áp dụng cho **mọi model chạy CUDA**. App kiểm tra `nvidia-smi` trước mỗi lần tạo và trước mỗi file trong hàng đợi, chỉ bắt đầu sau khi GPU an toàn qua nhiều mẫu liên tiếp. Mặc định app sẽ chờ nếu GPU nóng hơn `75°C`, còn dưới `6000 MB` VRAM trống, GPU đang bận trên `20%`, hoặc NVENC đang dùng trên `5%`. Riêng Chatterbox tự bảo vệ ngay trong worker (chờ trước khi chạy và tạm nghỉ giữa chừng) nên được bỏ qua ở lớp gate ngoài để tránh chờ đôi.

Các ngưỡng nằm ở mục riêng của từng giao diện: Tkinter là tab `Bảo vệ GPU`, Qt là section `Bảo vệ GPU (toàn cục)`. Model đang chạy CPU thì phần này bị khóa kèm lý do. Di chuột lên từng tên/ô nhập để xem tooltip về đơn vị, cách dùng và mức khuyến nghị. Giao diện đọc các mốc target/giảm xung/tự tắt từ `nvidia-smi`; với GTX 1080 Ti, mức max NVIDIA công bố là `91°C`. Mốc `82°C` chỉ bắt đầu đếm và mặc định phải nóng liên tục `10 giây` mới chuyển sang cooldown; nếu nhiệt độ hạ dưới ngưỡng thì bộ đếm được xóa. Khi nhiệt độ, VRAM hoặc NVENC vượt ngưỡng runtime, app suspend worker thật sự và kiểm tra lại theo backoff `10s → 20s → 40s → 80s...`. Nếu GPU phục hồi, worker tự resume; mặc định chỉ báo lỗi sau tổng cộng `300 giây`, và thời gian tối đa này chỉnh được từ giao diện. Mốc nguy cấp mặc định `90°C` cũng chỉnh được, nhưng tăng quá vùng giảm xung/tự tắt của card sẽ khiến bảo vệ không kịp can thiệp. Nếu một tiến trình nhẹ luôn giữ VRAM, có thể hạ `VRAM trống trước khi chạy` từ `6000` xuống `5000 MB`; không nên tắt toàn bộ bảo vệ.

Trong lúc sinh giọng, app tiếp tục theo dõi nhiệt độ, NVENC và VRAM. Tác vụ sẽ dừng ở `82°C`, khi một tiến trình encode khác xuất hiện, hoặc khi VRAM trống xuống dưới `700 MB`. Lỗi CUDA toàn cục như `CUFFT_INTERNAL_ERROR`, mất CUDA driver hoặc `torch.cuda` không khả dụng sẽ dừng cả queue; các file chưa chạy vẫn ở trạng thái chờ.

Các chunk Chatterbox hoàn thành được giữ tại `outputs/checkpoints/chatterbox/` và tự động được dùng lại khi chạy đúng nội dung, profile giọng và thiết lập cũ. Chẩn đoán GPU được ghi theo JSON Lines tại `logs/gpu_safety.jsonl`. Thiết lập thủ công được nhớ trong `config/ui_tkinter.json`; giá trị mặc định kỹ thuật nằm ở phần `runtime` của model Chatterbox trong `config/models.yaml`.

## Đồng bộ máy thuê

Máy chính là nguồn chuẩn cho profile giọng và setting dùng chung. Khi muốn đưa state hiện tại lên GitHub:

```bat
Sync-State-To-Git.bat
```

Script này export `voices/profiles`, `voices/samples` và các setting UI portable vào `user_state/`, commit riêng phần state đó rồi push lên branch hiện tại. Trên máy thuê mới, `Start-ColinTTS.bat` sẽ restore `user_state/` trước khi mở app. Model, cache tải model, output và license vẫn không đưa vào Git.

Nếu dùng GTX 1080 Ti, chạy:

```bat
install_tts_deps_cuda126.bat
```

Thông thường bạn có thể bấm `Cài GPU/CUDA` trong tab `Quản lý model`. Lệnh thủ công này chỉ còn dùng khi debug hoặc cần cài trực tiếp ngoài app; nó cài nhóm TTS rồi ép cài lại `torch==2.7.1+cu126` và `torchaudio==2.7.1+cu126`, phù hợp hơn với GTX 1080 Ti.

Nếu dùng RTX 50xx/5090 Blackwell và gặp lỗi `CUDA capability sm_120` hoặc `no kernel image is available`, chạy:

```bat
Fix-RTX50-CUDA.bat
```

Với source checkout có thể cài riêng Qwen worker Blackwell bằng:

```bat
install_qwen_worker_blackwell.bat
```
