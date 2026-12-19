# Portable Distribution Notes

Cập nhật ngày 19/12/2026

Tên bản phát hành cho khách: `colinttslocal`.

## Mục tiêu

Bản portable cho Windows cần đáp ứng:

- người dùng không cần cài Python;
- người dùng chỉ bấm `colinttslocal.bat`;
- source Python gốc không được gửi khách;
- code trong `app/src` và worker đã được PyArmor obfuscate;
- license vẫn dùng local signed license;
- riêng bản owner/internal có thể build với `-OwnerBuild` để không yêu cầu nhập license;
- model và engine nặng có thể copy riêng khi cần.

## Lệnh build

Build skeleton để test app, license, UI:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_portable.ps1
```

Build bản đầy đủ hơn để gửi khách, nếu ổ đĩa còn đủ dung lượng:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_portable.ps1 -IncludeModels -IncludeVoices -IncludeEngineEnvs
```

Build bản owner/internal để dùng trên máy thuê, không yêu cầu nhập license:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_portable.ps1 -OutputRoot "D:\_coder" -IncludeEngineEnvs -IncludeWorkerCaches -IncludeUserState -OwnerBuild
```

Với [VieNeu Rust Q8](vieneu-engine.md#vieneu-v3-turbo-rust-q8) trên Windows x64,
`-IncludeEngineEnvs` chép bộ chạy 0.2.0 đã cài cùng giấy phép, danh mục giọng và
từ điển. Để dùng ngoại tuyến, thêm `-IncludeWorkerCaches` và kiểm tra trước rằng
GGUF đã có trong kho mặc định `.hf_cache/hub`. Tùy chọn này cũng chép kho của các
worker khác. Nếu thiếu Q8, có thể dùng **Quản lý model → Tải model** trên máy đích
khi có mạng. Cần rà điều kiện phân phối lại trước khi gửi kèm bộ chạy và dữ liệu.

Nếu runtime Python của `uv` bị khóa quyền trên máy build, có thể truyền thêm `-RuntimeSource "C:\path\to\python"` để dùng một thư mục Python 3.12 khác làm nguồn runtime portable.

Vị trí output mặc định:

```text
dist_portable/colinttslocal/
```

File khách bấm chạy:

```text
dist_portable/colinttslocal/colinttslocal.bat
```

## Layout portable

```text
colinttslocal/
  colinttslocal.bat
  Create-DesktopShortcut.ps1
  Fix-RTX50-CUDA.bat
  README_FIRST.txt
  app/
    src/                         # source đã obfuscate
    pyarmor_runtime_000000/
  config/
    app.yaml
    models.yaml
    license_public_key.pem
  runtime/
    python/                      # Python runtime + site-packages
  engines/
    vieneu_worker/
      synthesize.py              # obfuscated
      pyarmor_runtime_000000/
      site-packages/             # chỉ có khi build -IncludeEngineEnvs
    qwen_worker/
      synthesize.py              # obfuscated
      pyarmor_runtime_000000/
      site-packages/             # chỉ có khi build -IncludeEngineEnvs
  models/                        # chỉ đầy đủ khi build -IncludeModels
  voices/                        # chỉ đầy đủ khi build -IncludeVoices
  outputs/
  .hf_cache/
```

## Không gửi khách

Không đưa các thư mục/file này vào bản gửi khách:

```text
src/
tools/license_admin/
secrets/
.venv/
build/
config/license_private_key.pem
```

## Lưu ý dung lượng

Bản skeleton hiện đã khoảng 5 GB vì chứa Python runtime và thư viện chính. Bản đầy đủ có thể rất lớn vì:

- `models/` khoảng 13 GB;
- worker env trong `engines/` khoảng 5-6 GB;
- runtime chính khoảng 5 GB.

Nếu ổ C không đủ, build ra ổ khác:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_portable.ps1 -OutputRoot "D:\portable-build" -IncludeModels -IncludeVoices -IncludeEngineEnvs
```

## License

Portable chỉ có public key:

```text
config/license_public_key.pem
```

Private key vẫn nằm ngoài bản gửi khách:

```text
secrets/license_private_key.pem
```

Khách mở tab `Bản quyền`, sao chép mã máy, gửi lại cho chủ phần mềm. Chủ phần mềm tạo `license.json` bằng tool nội bộ rồi gửi khách nhập trong app.

Bản owner/internal dùng `COLIN_TTS_LICENSE_MODE=disabled` trong `colinttslocal.bat`, chỉ để chủ phần mềm dùng riêng. Không gửi bản này cho khách.

## RTX 50xx / Blackwell

Nếu máy thuê dùng RTX 5090/50xx và báo `CUDA capability sm_120` hoặc `no kernel image is available`, chạy một lần trong thư mục portable:

```bat
Fix-RTX50-CUDA.bat
```

Script này nâng PyTorch của runtime portable và Qwen worker lên CUDA 12.8 để có kernel `sm_120`. Sau khi chạy xong, đóng app và mở lại `colinttslocal.bat`.
