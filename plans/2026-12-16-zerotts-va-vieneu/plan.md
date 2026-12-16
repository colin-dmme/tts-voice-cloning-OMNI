# Cập nhật giọng tiếng Việt cho Colin TTS Studio

**Đã triển khai cục bộ trong Colin 0.7.0.** Xem [kết quả thử và hướng dẫn giữ giọng cũ](ket-qua.md). Phần dưới đây ghi nhận hiện trạng lúc lập kế hoạch.

**Đề xuất ngày 16/12/2026** · Colin 0.6.9 · Nhánh `main` · Mốc mã nguồn `b693db2`

**Nên làm trước** là bật nghe thử tám giọng đã có, giữ nguyên giọng của dự án cũ và thử thêm ZeroTTS ONNX INT8 cho máy dùng CPU. Nếu cần đọc nhanh ngay, có thể chọn **ZeroTTS GGUF Q8_0** đã cài rồi nghe thử một đoạn trước khi chạy cả chương. Nâng VieNeu nên có đợt kiểm thử riêng vì dữ liệu một số giọng đã thay đổi.

## 1. Kiểm chứng bài đăng

| Nội dung | Kết quả |
|---|---|
| Phiên bản và nền tảng | [CIT Voice Studio 1.1.0](https://github.com/Cuongyd196/cit-voice-studio/releases/tag/1.1.0) phát hành ngày 16/12/2026. Có bản Windows x64, Linux x64 dạng DEB và macOS cho Apple Silicon và Intel. Trên Windows, từ 1.0.7 có thể cập nhật trong ứng dụng. |
| Tám giọng, 48 kHz, CPU | Đúng. [Danh mục CIT 1.1.0](https://github.com/Cuongyd196/cit-voice-studio/blob/1.1.0/apps/model_catalog.py#L49-L65) trỏ đến [bản ONNX INT8 do tác giả CIT đóng gói](https://huggingface.co/cuongyd196/ZeroTTS-int8/tree/6859efd3f14ad759bb1048b9fb5f9c4fea70b113). Tải thêm khoảng 300 MB do đã có bộ giải mã MOSS dùng chung. ZeroTTS trong CIT chưa hỗ trợ nhân bản giọng hoặc thẻ cảm xúc. |
| RAM giảm từ 2,3 GB xuống 0,9 GB | [CIT công bố](https://github.com/Cuongyd196/cit-voice-studio/releases/tag/1.1.0) mức đỉnh của phần xử lý **VieNeu v3 Turbo INT8** trên Windows, loại trừ cửa sổ giao diện. Bài đăng đặt con số này cạnh ZeroTTS nên dễ hiểu nhầm. Chưa chạy CIT để tái lập số đo. |
| Ngoại tuyến và quyền riêng tư | Theo [chính sách của CIT](https://github.com/Cuongyd196/cit-voice-studio/blob/1.1.0/PRIVACY.md), sau khi tải đủ tệp có thể tạo giọng tại máy, không cần tài khoản. Tải mô hình, kiểm tra phiên bản và cập nhật có dùng mạng. Chưa kiểm toán lưu lượng của bộ cài. Colin có lựa chọn gửi việc sang máy khác, nên chỉ ghi “ngoại tuyến” cho đường chạy cục bộ đã kiểm tra. |
| Miễn phí, mã nguồn mở | [Mã ứng dụng CIT](https://github.com/Cuongyd196/cit-voice-studio/blob/1.1.0/LICENSE) dùng Apache-2.0. [ZeroTTS](https://huggingface.co/zeroweight-ai/ZeroTTS#intended-use-and-limitations) ghi MIT cho mã và trọng số, mô tả các giọng kèm theo dành cho đánh giá và trình diễn. Cần làm rõ quyền dùng giọng trước khi phát hành nội dung thương mại. |

## 2. So với Colin đang cài

Đã kiểm tra trực tiếp bằng MCP và tệp cục bộ. Cả bốn bản ZeroTTS gồm ONNX FP32, GGUF F32, Q8_0 và Q4_0 đều đã cài mô hình và worker. Mỗi bản có đủ [tám giọng của ZeroWeight AI](https://github.com/zeroweight-ai/ZeroTTS/blob/main/docs/VOICES.md#built-in-voices). Mục thứ chín `__unconditioned__` cho giọng có thể thay đổi giữa các lần sinh.

| Mục đích gợi ý | Giọng và mã hiện dùng |
|---|---|
| Tin tức | Quang Minh `quangminh`, Bảo Trang `baotrang` |
| Kể chuyện | Mai Chi `maichi`, Kim Oanh `kimoanh`, Gia Huy `giahuy`, Hữu Đức `huuduc` |
| Bình luận | Tiến Đạt `tiendat` |
| Hoạt hình | Hà My `hamy` |

**Riêng Mai Chi có thay đổi.** Bảy tệp `voice.npz` trùng SHA-256 với gói CIT. Mai Chi có cùng mã nhưng mảng `voice_emb` khác giữa [bản Colin đang dùng](https://huggingface.co/zeroweight-ai/ZeroTTS/tree/8a0c3c29f6f047011f5cae02d0b14475a690be86/voices/maichi) và [bản mới dùng trong CIT](https://huggingface.co/zeroweight-ai/ZeroTTS/tree/18d6681518a4becaed3c125ceb3c7db59905fe86/voices/maichi). Đã so cả dữ liệu giọng dạng `voice.bin` của ba bản GGUF. Cả tám đều khớp với bản ONNX FP32 đang cài.

**Có thể nghe thử ngay từ tệp có sẵn.** Bốn thư mục hiện có cùng tám tệp `preview.wav` 48 kHz. [Thanh chọn giọng Qt](../../src/omni_tts_ui_qt/pages/studio_page.py#L251) đã có ô tìm kiếm, nhưng [nút nghe mẫu](../../src/omni_tts_ui_qt/pages/studio_page.py#L330) chỉ bật cho Profile. Mẫu đi kèm minh họa chất giọng. Muốn so giữa các bản nén cần sinh cùng câu, như phép thử dưới đây.

## 3. Đo trên máy đang dùng

**GGUF Q8_0 nhanh nhất trên ba câu thử.** ONNX INT8 giảm khoảng 40–41% RAM đỉnh so với ONNX FP32. Đây là số đo của worker Colin trên Intel Core i9-10900, RAM 64 GiB.

| ZeroTTS, 4 luồng | Giây xử lý / giây âm thanh | Xử lý 6 lượt | Âm thanh sinh ra | RAM đỉnh lượt 1 / 2 |
|---|---:|---:|---:|---:|
| ONNX FP32 hiện tại | 2,26 | 37,61 giây | 16,64 giây | 1.308 / 1.308 MiB |
| ONNX INT8 thử nghiệm | 0,85 | 14,72 giây | 17,28 giây | 767 / 785 MiB |
| GGUF Q8_0 hiện tại | **0,54** | **9,08 giây** | 16,80 giây | **686 / 670 MiB** |

Hệ số thời gian thực (RTF) bằng tổng thời gian xử lý chia cho tổng thời lượng âm thanh, càng nhỏ càng nhanh. Dùng số liệu thời gian của lượt hai. Mỗi bản đọc ba câu hai lần sau khi nạp, loại câu khởi động. Các lượt chạy nối tiếp trên máy đang sử dụng, tải nền có thể thay đổi. Chưa đo truyện dài, phụ đề, giao diện hoặc truyền qua mạng.

Đo tổng bộ nhớ đang dùng (RSS) của tiến trình Python và tiến trình con mỗi khoảng 50 ms từ lúc khởi động đến khi kết thúc, gồm cả lúc nạp. Loại trừ công đoạn nén mô hình. Lượt hai có thêm một mẫu Mai Chi mới trên INT8 sau phần đo thời gian. Phương pháp này độc lập với cách CIT đo VieNeu.

### Cách tái lập

- Windows, Python 3.12.10, `zerotts==0.1.2`, ONNX Runtime 1.30.0 cho bản ONNX. Dùng [worker ONNX](../../engines/zerotts_worker/synthesize.py) và [worker GGUF](../../engines/zerotts_gguf_worker/synthesize.py) của dự án trong các tiến trình riêng.
- Gọi `_synthesize` với 4 luồng mô hình, 4 luồng codec, seed `20261216`, giải mã theo luồng, WAV mono 48 kHz PCM 16 bit. Dùng cùng bộ giọng cũ trong bảng. Cùng seed giữa hai bộ máy không bảo đảm cùng cách lấy mẫu.
- Dùng [quy trình nén của ZeroWeight AI](https://github.com/zeroweight-ai/ZeroTTS/blob/main/tools/quantize_onnx_int8.py) với ONNX 1.21.0, tối ưu cơ bản rồi nén động các phép MatMul sang QInt8 trên bản sao tạm. Cả ba tệp đầu ra trùng SHA-256 với [bộ ba tệp CIT sử dụng](https://huggingface.co/cuongyd196/ZeroTTS-int8/tree/6859efd3f14ad759bb1048b9fb5f9c4fea70b113/onnx). Chuẩn hóa câu, lấy mẫu và giải mã vẫn theo Colin, nên âm thanh có thể khác ứng dụng CIT.

| Tệp | SHA-256 |
|---|---|
| `text_encoder.onnx` | `6bb80d08a436f451f57d3500e0586ba4fd2d2651097dcde5e59ca900272ccf1f` |
| `prefix_step.onnx` | `b15b9abccf6226eef5b41d6effee2e4ca36155d63b883a149021da1bd6c8e48f` |
| `local_frame_decode.onnx` | `0348d1b75d9e3383b27af5b4e9772dedc03a60bcc3f029c8df88505352710340` |

### Câu thử và nhận xét khi nghe

- Mai Chi đọc “Chiều xuống, những chiếc thuyền nhỏ trở về bên bờ sông.”
- Quang Minh đọc “Bản tin hôm nay được phát lúc 8 giờ 30 phút.”
- Gia Huy đọc “Ông khép cuốn sách lại, rồi im lặng nhìn ra cửa sổ.”

Đã nghe chín mẫu trên và một mẫu dùng Mai Chi mới trên cùng ONNX INT8. Trong câu thử, Mai Chi mới nghe cao và sáng hơn. Chuyển sang Q8_0 cũng làm đổi sắc giọng Mai Chi. Mẫu Quang Minh Q8_0 có bốn giá trị PCM chạm biên. Cần kiểm tra thêm để kết luận có méo nghe thấy được hay không.

## 4. Thứ tự triển khai đề xuất

Mỗi đợt có thể phát hành hoặc hoàn tác độc lập. Ước lượng dành cho một người phát triển trên Windows, đã có môi trường hiện tại. Thời gian nghe duyệt nội dung dài và thử thêm máy khác tính riêng.

| Ưu tiên | Phần việc | Công ước tính | Điều kiện hoàn thành |
|---|---|---:|---|
| 1 | Nghe mẫu và lọc giọng ngay trong Studio | 0,5–1 ngày | Nghe được 8/8 mẫu trên cả 4 bản. Không nạp model, không tạo job, không đổi giọng đang dùng. |
| 2 | Đưa ZeroTTS ONNX INT8 vào thử nghiệm cục bộ | 1–2 ngày | Cài độc lập, chạy ngoại tuyến, không ghi đè FP32 hoặc GGUF. Có lựa chọn nghe Mai Chi cũ và mới. |
| 3 | Kiểm tra truyện dài và tài nguyên | 1–2 ngày | Có báo cáo tốc độ, RAM, lỗi đọc, nối đoạn, SRT và tiếp tục sau khi dừng. Quyết định có giới thiệu INT8 rộng rãi hay giữ ở mức thử nghiệm. |
| Riêng | Nâng VieNeu v3 Turbo và bảo toàn dự án cũ | 1–2 ngày | Có ánh xạ 23 giọng cũ, kiểm tra 25 giọng mới, đọc lại được dự án đã lưu, có cách quay về bản cũ. |

### Đợt 1 · Dùng ngay tài nguyên có sẵn

1. Trong [AppController](../../src/omni_tts_core/app_controller.py) và [trình phát](../../src/omni_tts_core/media_player.py), tra cứu mẫu theo cặp `model_id` và `voice_id` đã có trong danh mục. Đọc `voices/<id>/preview.wav` bên trong thư mục mô hình. Chỉ cho nghe khi tệp hợp lệ, ẩn thao tác nếu thiếu mẫu hoặc là giọng không điều kiện.
2. Mở rộng nút nghe, nhấp đúp và trình đơn của [Studio Qt](../../src/omni_tts_ui_qt/pages/studio_page.py). Dùng lại ô tìm kiếm, thêm lọc giới tính và mục đích đọc từ `voices/index.json`. Tách chọn để nghe khỏi áp giọng vào công việc. Giữ thao tác Profile hiện có.
3. Đưa thông tin mẫu và nhãn lọc vào [MCP](../../src/colin_studio_tts_mcp/server.py) dưới dạng trường tùy chọn, giữ nguyên các mã cũ. Dùng cùng dữ liệu cho Qt và Tkinter. Kiểm thử tìm “nữ kể chuyện”, thiếu tệp, đổi mô hình và mở lại lịch sử.

### Đợt 2 · Thêm một lựa chọn chạy CPU

```text
Qt / Tkinter / MCP
  → AppController và TtsService
  → danh mục ZeroTTS và cấu hình cố định cho cả lượt đọc
  → worker ONNX hiện có, dùng thư mục FP32 hoặc INT8 riêng
  → WAV 48 kHz, phụ đề, lịch sử và tiếp tục công việc
```

- Đề xuất mã `zerotts_202m_onnx_int8` trong [models.yaml](../../config/models.yaml#L1695). Tái sử dụng 22 tùy chọn ONNX, giữ giọng mặc định `maichi` cũ. Chỉ bật CPU tại máy trong đợt thử, giữ nguyên cách chọn Colab và nhóm CPU của bản chính thức.
- Dùng [ModelStorage](../../src/omni_tts_core/model_storage.py) để lắp gói riêng trong thư mục tạm. Ưu tiên tạo ba tệp nén từ bản FP32 đã xác minh bằng công cụ tách khỏi worker. Với máy chưa cài FP32, có thể lấy ba tệp đã ghim phiên bản và mã băm ở mục 3, rồi bổ sung phần còn thiếu từ nguồn ZeroWeight đã ghim. Kiểm đủ tệp, mã băm và một lần đọc thành công trước khi kích hoạt. Không sao chép cả bộ nhớ đệm.
- Không chỉ đổi địa chỉ tải sang gói CIT. [Worker Colin](../../engines/zerotts_worker/synthesize.py) cần `null_voice_emb.npy`, các tệp giải mã MOSS, tokenizer, cấu hình và dữ liệu giọng. Danh mục còn yêu cầu `silence_frame.npy`. Giữ cả bộ giải mã theo luồng và toàn câu, tệp nghe mẫu và thông tin giấy phép. Không phụ thuộc vào việc VieNeu đã cài hay chưa.
- Giữ Mai Chi hiện tại cho lịch sử. Thêm bản mới dưới mã riêng, ví dụ `maichi_20260915`, kèm đúng mẫu của phiên bản đó. Thử thay giọng và thay kiểu nén độc lập. Không nâng đồng loạt SDK hoặc mở tính năng nhân bản chỉ vì có tệp encoder mới trên kho mô hình. [Tài liệu giọng của SDK](https://github.com/zeroweight-ai/ZeroTTS/blob/main/docs/VOICES.md) và gói CIT chỉ bảo đảm đường sử dụng giọng đã có.

### Đợt 3 · Xác nhận trước khi dùng cho truyện dài

1. Đọc cùng bộ 12 câu trên cả tám giọng, gồm hội thoại, tên Hán Việt, số tiền, ngày, giờ, tiếng Anh xen kẽ, câu ngắn và câu có nhiều dấu ngắt. So FP32, Q8_0 và INT8. Đảo thứ tự chạy, đo ba lượt sau nạp và ghi riêng thời gian nạp, tốc độ, RAM đỉnh, số mẫu chạm biên, lỗi dấu, mất chữ, lặp và đổi giọng.
2. Thử hai chương dài 15–30 phút bằng giọng kể nam và nữ. Kiểm tra nhịp nghỉ, ghép nối, chia tệp, hủy, tiếp tục và đổi giọng trên giao diện khi đang chạy. Đối chiếu SRT, tệp thời gian từng tiếng và thời lượng WAV. Nghe kiểm lỗi đọc riêng vì mốc phụ đề bám kịch bản.
3. Thử khi không có mạng sau khi tải đủ. Khóa mã mô hình, phiên bản giọng và thiết lập tại thời điểm vào hàng đợi trong [file_runs.py](../../src/omni_tts_core/file_runs.py). Nếu thiếu đúng phiên bản khi tiếp tục, báo rõ trước khi thay đổi. Thử hết dung lượng ở thư mục tạm và thư mục đầu ra. Chỉ dọn tệp tạm do lượt thử tạo.
4. Nếu RAM tăng theo độ dài, đo riêng bước ghép. [Worker hiện tại](../../engines/zerotts_worker/synthesize.py#L101) gom nhiều mảng trước khi ghi WAV. Thử ghi tuần tự vào tệp tạm rồi đổi tên khi hoàn tất. Đo lại với cùng văn bản trước khi giữ thay đổi.

**Tiêu chí đề xuất.** Chỉ giới thiệu INT8 là lựa chọn nhanh trên máy thử khi RTF tổng dưới 1, RAM đỉnh giảm ít nhất 25% so với FP32 và không tăng lỗi đọc đáng kể khi nghe đối chiếu. Bất kỳ trường hợp mất câu, đổi giọng giữa chương hoặc hỏng lượt tiếp tục đều chặn phát hành. Nếu INT8 không có lợi rõ về chất giọng hoặc tính năng so với Q8_0, giữ nó ở chế độ thử nghiệm. Giữ nguyên mặc định của dự án cũ.

### Đợt độc lập · VieNeu v3 Turbo

Máy đang dùng [worker 3.6.4](../../engines/vieneu_v3_worker/pyproject.toml) với [CPU ONNX FP32 mặc định](../../config/models.yaml#L138). Worker đã nhận tham số `precision`. Đề xuất thử [SDK 3.8.7](https://pypi.org/project/vieneu/3.8.7/) riêng, ghim môi trường và kiểm tra song song trước khi thay thế.

- **Giữ FP32 trên i9-10900.** Máy không báo hỗ trợ AVX-VNNI hoặc AVX-512 VNNI. [Tài liệu VieNeu](https://github.com/pnnbao97/VieNeu-TTS#readme) cảnh báo Turbo INT8 có thể méo tiếng trên CPU thiếu VNNI. Chỉ mở tùy chọn này trên CPU phù hợp sau khi kiểm tra. Quyết định này áp dụng cho VieNeu. ZeroTTS INT8 đã được thử riêng ở mục 3.
- **Bản vá cho GPU.** Theo [thông báo của VieNeu](https://github.com/pnnbao97/VieNeu-TTS/security/advisories/GHSA-v89x-433c-4w5r), bản vá từ 3.8.6 liên quan đến nạp mô hình tùy chỉnh qua PyTorch. Đường CPU ONNX không bị ảnh hưởng. Ưu tiên đợt này trước khi cho phép dùng các mô hình tùy chỉnh trên GPU.
- **Tương thích giọng.** Đã so dữ liệu `voices_v3_turbo.json` của 3.6.4 và gói 3.8.7 trên PyPI. Từ 23 lên 25 giọng, thêm Thiền Tâm Đức và Adam bựa. Ba tên cũ được giữ dưới dạng bí danh trong [SDK](https://github.com/pnnbao97/VieNeu-TTS/blob/v3.8.7/src/vieneu/v3turbo.py). Ánh xạ Minh Quân → Hải Đăng, Mạnh Dũng → Quốc Tuấn, Anh Khôi → Thiện Minh trước khi kiểm tra dữ liệu đã lưu. Tên mặc định mới là Hải Đăng.
- **Nghe lại các giọng đã thay đổi.** Dữ liệu của ba giọng đổi tên và Trúc Ly, Mai Anh, Xuân Vĩnh, Adam, Ngọc Huyền có thay đổi. Giữ bộ giọng có phiên bản cho dự án đang làm. Đo riêng mức dùng RAM với giọng có sẵn, Profile, xử lý hàng loạt, chạy nền và khi thu nhỏ cửa sổ. Thử nạp bộ khử nhiễu chỉ khi cần, đối chiếu [kiểm thử quản lý tài nguyên của CIT](https://github.com/Cuongyd196/cit-voice-studio/blob/1.1.0/tests/test_resource_usage.py).

## 5. Kiểm thử và hoàn tác

Đã chạy **23 kiểm thử hiện trạng**, tất cả đều đạt. Đây là kết quả trước khi triển khai kế hoạch. Các thay đổi sau này cần bổ sung kiểm thử giao diện, MCP, bộ tải INT8, bí danh giọng, hàng đợi, SRT, Colab và nhóm CPU. Với đợt VieNeu, kiểm tra thêm bộ cài Windows, tệp khóa phiên bản và worker từ xa trước khi cho dùng lẫn các máy.

```powershell
& .\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/test_zerotts_integration.py tests/test_zerotts_gguf_integration.py tests/test_zerotts_routing_engine.py tests/test_vieneu_v3_integration.py tests/test_vieneu_v3_worker_cache.py
```

**Hoàn tác** bằng cách ẩn lựa chọn INT8 mới và giữ nguyên thư mục của bốn bản đang có. Nếu VieNeu gặp lỗi tương thích, chuyển về môi trường cùng bộ giọng đã lưu của phiên bản cũ cho các lượt cục bộ liên quan. Không tự thay giọng, xóa lịch sử, ghi đè tệp đã xuất hoặc hạ phiên bản trên đường GPU bị ảnh hưởng.
