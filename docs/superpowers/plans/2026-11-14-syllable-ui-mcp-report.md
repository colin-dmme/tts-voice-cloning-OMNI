# Task 2: Frontends and MCP implementation report

Completed the UI/MCP transport and artifact work in the shared working tree.
No commits, pushes, browser automation, computer use or further subagents.

## Behavior

- Qt, Tkinter and Gradio show a Vietnamese selector beside SRT: `Theo đoạn`
  (`segment`, default) and `Thêm từng tiếng/từ` (`syllable`). It is disabled
  when SRT is off while retaining the remembered selection. Both desktop EPUB
  import dialogs expose and preserve the same choice.
- Shared GenerationSettings, Tkinter UiSettings, preferences, portable state,
  history snapshots and all three request builders carry `srt_granularity`.
- Tooltip explains VI syllables / EN words, supplementary `.syllables.srt`
  and `.timing.json`, local CPU/model cache/download, no audio upload,
  speech normalization, supported languages and model-estimated precision.
  VI numerals expand; EN users must spell numbers out if its vocabulary lacks digits.
- Result summaries display the fine SRT/JSON paths. Shared output helpers keep
  merged and individual sidecars; Tkinter and Gradio reuse those helpers.
- Queue/history manifests retain JSON in backwards-compatible `extra_paths`.
  Reading artifacts also survive this shared collection. Fine SRT stays in
  `srt_paths`; preferred subtitle selection prioritizes coarse SRT even when
  fine SRT was supplied first. Legacy flat-path inference now materializes
  iterators once, fixing lost subtitles on generator inputs.
- Gradio ZIP contains coarse plus fine SRT and JSON, including both aggregate
  and individual paths. Its existing coarse SRT download remains coarse.
- MCP accepts `output.srt_granularity`, validates the enum, protects it from
  advanced overrides, and maps it through shared settings. Discovery exposes
  `output_options_schema`, `output_defaults` and `subtitle_note`. Existing
  generic job serialization already includes all newly added result fields,
  so job_manager required no mutation.

## Changed ownership paths

- `src/omni_tts_core/ui_presenters/{settings_state,tooltips,results,labels}.py`
- `src/omni_tts_core/{file_queue,user_state}.py`
- `src/omni_tts_ui_qt/pages/{settings_panel,studio_page}.py`
- `src/omni_tts_ui_qt/widgets/epub_options.py`
- `src/omni_tts_ui_tkinter/{app,controller,state,preferences}.py`
- `src/omni_tts_ui_tkinter/panels/{generation_tabs,epub_dialog}.py`
- `src/omni_tts_ui_gradio/{components,handlers}.py`
- `src/colin_studio_tts_mcp/{contracts,server}.py`
- `tests/test_syllable_frontends.py`
- `README.md`, `docs/mcp-server.md`, `docs/syllable-subtitles.md`

Shared schemas, service, aligner/exporter, EPUB core, remote and broker files
were left to the parent owner. Existing unrelated broker edits were preserved.

## Verification

Observed RED before implementing each nontrivial contract: initial nine tests
failed for dropped settings, artifacts and missing discovery; two later cases
failed for missing result paths and EPUB import selection; the final regression
failed because fine SRT replaced coarse as the preferred subtitle.

Focused regression command:

```powershell
.venv\Scripts\python.exe -m pytest tests/test_syllable_frontends.py tests/test_ui_presenters.py tests/test_file_queue.py tests/test_user_state.py tests/test_colin_studio_tts_mcp.py tests/test_qt_rhythm.py tests/test_generation_history.py tests/test_tooltips.py tests/test_history_restore.py tests/test_queue_controller_restore.py tests/test_app_controller.py tests/test_generation_form.py tests/test_qt_generation_feedback.py tests/test_qt_input_behavior.py -q --tb=short
```

Result: **94 passed, 77 subtests passed**. Final dedicated rerun after stronger
real-result/history assertions: **12 passed**. Qt tests use the offscreen
platform, including the EPUB import dialog. No window was operated.

After the final VI/EN numeral wording refinement, reran
`tests/test_syllable_frontends.py tests/test_tooltips.py`: **16 passed,
77 subtests passed**. Final compilation and whitespace checks also passed.

Constructed the real Gradio app and inspected its registered generation
function: all **80 inputs** match the handler signature, and `srt_granularity`
is correctly connected to the Vietnamese selector. This did not launch a
browser or TTS job.

`compileall` passed for all frontend/MCP/presenter modules and the two core
storage modules. `git diff --check` found no whitespace errors; Git emitted
only repository line-ending conversion notices.

## Rulings and remaining integration

Ruling: use generic `extra_paths` for JSON instead of new per-format manifest
fields, preserving old stored manifests and existing positional construction.

Ruling: keep Gradio's positional handler interface compatible by appending
the new optional setting and corresponding input after existing inputs.

The parent changed VI's checkpoint to
`nguyenvulebinh/wav2vec2-base-vietnamese-250h` after real validation; the guide
uses that checkpoint. English remains `facebook/wav2vec2-base-960h`.

Full-suite execution, independent whole-change review and real alignment
quality validation belong to the parent integration step. This report does
not claim those checks. Live Tkinter interaction and listening were not done.
Studio/MCP must restart to load changed controls/schema; install the
`alignment` extra before using fine subtitles. The guide describes the local
model cache, English numeral limitation and bounded-memory long-input limit.
