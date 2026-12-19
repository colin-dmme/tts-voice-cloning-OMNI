# Tài liệu dự án — Colin TTS Local

## Index

| File | Nội dung | Cập nhật |
|---|---|---|
| [epub-content-filter.md](epub-content-filter.md) | Lọc nguồn/URL, giữ ghi chú, duyệt chữ Hán, bản xem trước và xuất tài liệu riêng | 2026-11-04 |
| [music-library.md](music-library.md) | Tab Nhạc, tích nhiều nhóm/bài, preset, random, metadata và kế hoạch nhạc qua MCP | 2026-10-26 |
| [engine-architecture.md](engine-architecture.md) | Sơ đồ kiến trúc toàn bộ engine system, provider mapping, YAML model registry, capabilities system | 2026-05-15 |
| [Dùng VieNeu Rust Q8 trong Studio](../README.md#vieneu-rust-q8) | Cài trên Windows x64, chọn giọng, đọc thử và xuất phụ đề | 2026-12-19 |
| [Các phiên bản VieNeu v3](fixed-voice-packages.md#vieneu-v3-turbo) | Đối chiếu 3.6.4, 3.8.7 và Rust Q8 khi mở truyện cũ | 2026-12-19 |
| [vieneu-engine.md](vieneu-engine.md) | Tệp của Rust Q8, kiểm tra phiên bản, chia lô và kiến trúc worker Python | 2026-12-19 |
| [mcp-server.md](mcp-server.md#chon-giong-070) | MCP 0.7.0, chọn giọng, [ví dụ Rust Q8](mcp-server.md#rust-q8-mcp) và xuất phụ đề | 2026-12-19 |
| [Tiếp tục lượt đã lưu](file-queue-resume.md) | Khôi phục lượt trên Qt và MCP, giữ đúng model và dữ liệu giọng | 2026-12-19 |
| [zerotts-engine.md](zerotts-engine.md) | ZeroTTS 0.1.2, ONNX FP32/INT8, GGUF F32/Q8_0/Q4_0, giới hạn và kết quả đo | 2026-12-16 |
| [voice-profile-optimization.md](voice-profile-optimization.md) | Hiện trạng và kế hoạch dài hạn tối ưu Profile giọng cho app đa engine | 2026-05-15 |
| [runtime-device-policy.md](runtime-device-policy.md) | Quy ước Auto/CPU/GPU CUDA và các model chỉ chạy CPU | 2026-12-19 |
| [rented-machine-workflow.md](rented-machine-workflow.md) | Cách dùng GitHub làm state source cho máy thuê mới hoàn toàn | 2026-05-17 |
| [engineering-decisions.md](engineering-decisions.md) | Source of truth cho các quyết định kỹ thuật cần giữ nhất quán khi dùng Codex/Cursor/Claude/tự code | 2026-05-15 |
| [license_obfuscation_release_notes.md](license_obfuscation_release_notes.md) | License & obfuscation release notes | — |
| [portable_distribution_notes.md](portable_distribution_notes.md) | Portable distribution notes | — |

## Quick reference

**Thêm model VieNeu mới** → khai báo trong `config/models.yaml`. Nếu dùng bộ chạy mới, kiểm tra định tuyến, cài đặt, thiết bị và khôi phục lượt.
**Thêm model OmniVoice fine-tune/test** → thêm row `provider: omnivoice`, điền `catalog_info.origin/base_model/risk`, giữ `required: false` nếu chưa production
**Tối ưu Profile giọng / clone voice** → xem `voice-profile-optimization.md` trước khi sửa schema, UI hoặc engine cache
**Thêm mode worker mới** → tạo `engines/vieneu_worker/modes/newmode.py` + 1 dòng dispatcher
**Bật GPU** → trong Quản lý model chọn model rồi bấm `Cài tăng tốc GPU cho model đang chọn`, sau đó chọn `Thiết bị xử lý = GPU CUDA`
**Hiểu data flow** → xem `engine-architecture.md` section 4
**Xem danh mục VieNeu hiện tại** → mở **Quản lý model** và lọc nhà cung cấp **VieNeu**.
**Xem quyết định cần giữ nhất quán** → đọc `engineering-decisions.md` trước khi sửa model/runtime
