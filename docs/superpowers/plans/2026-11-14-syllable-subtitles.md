# Syllable Subtitle Timing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Export aligned Vietnamese syllable / English word SRT and reusable timing JSON, with clear UI controls and matching MCP support.

**Architecture:** An optional CPU CTC aligner processes completed speech windows and exports fine artifacts beside the existing SRT. Core owns time offsets; frontends and MCP only transport settings and expose artifacts.

**Tech Stack:** Python, numpy, lazy torch/transformers/scipy, existing Qt/Tkinter/Gradio and Pydantic MCP.

**Spec:** `docs/superpowers/specs/2026-11-14-syllable-subtitles-design.md`

## Global Constraints

- Preserve existing segment SRT and synthesis behavior by default.
- `srt_granularity` values are `segment` and `syllable`; aligned mode requires `output_srt`.
- Core result fields: `syllable_srt_path`, `timing_json_path`, `item_syllable_srt_paths`, `item_timing_json_paths`.
- CPU alignment, Vietnamese and English, local model cache; no invented timestamps.
- Preserve pre-existing broker/client.py and broker/local_broker.py edits. No computer use, commits or publishing required.

## Review Focus

- Numerals and pronunciation replacements must align against the actual spoken transcript.
- Long/native paragraphs must not exhaust memory; inference windows and alignment allocations are bounded.
- Split offsets, pacing, music and chapter offsets must use the final audio clock.
- Missing models/dependencies and cancellation must preserve saved audio and explain failure.
- Sidecars must survive result serialization, EPUB cache, queues and remote downloads.

### Task 1: Aligner and core export

**Files:** New `src/omni_tts_core/subtitles/{ctc_alignment,syllable_export}.py`, tests; modify schemas, service, EPUB, remote daemon/artifact consumers and pyproject.

**Interfaces:** `export_syllable_subtitles(audio, sample_rate, windows, language, srt_path, cancel_event=None) -> tuple[Path, Path]`; windows carry start/end, display and spoken text. Result fields follow Global Constraints.

- [ ] Write and run failing behavioral tests for CTC word boundaries, repeats and rejection of impossible alignments.
- [ ] Implement lazy CPU inference, text token mapping, bounded alignment and cancel checks.
- [ ] Test and integrate merged/split final clocks and EPUB publication/cache.
- [ ] Verify remote artifact enumeration and normalization preserve sidecars without changing unrelated broker work.
- [ ] Run focused core tests and a real Vietnamese audio alignment.

### Task 2: Frontends and MCP

**Files:** UI settings/preferences/state and output collection in Qt/Tkinter/Gradio; core presenters/tooltips/file_queue; MCP contracts/server; docs/README and tests.

**Interfaces:** Consume `srt_granularity` and the four result fields in Global Constraints. MCP exposes `output.srt_granularity` and maps it to shared GenerationSettings.

- [ ] Test settings/MCP mapping and artifact manifests, observe failures.
- [ ] Add a Vietnamese selector beside SRT, remember it, and explain units, files, CPU/download, VI/EN and spoken normalization in tooltip.
- [ ] Include sidecars in results, queue/history manifests and Gradio ZIP.
- [ ] Update MCP discovery/documentation and usage examples.
- [ ] Run relevant frontend and MCP tests offscreen without computer use.

### Task 3: Integration and review

- [ ] Run the complete test suite and compilation checks; report any unrelated failures.
- [ ] Inspect the diff for silent fallback, timestamp drift and missing artifact transfer; obtain independent review.
- [ ] Record real model validation evidence, dependency/cache requirements and any runtime restart needed.

## Execution ledger

Ruling: Continue in the shared working directory with existing model/venv caches; preserve unrelated dirty files. The user authorized implementation of the preceding proposal. No additional design approval is needed for routine implementation choices.

Completed 2026-11-14: Tasks 1–3 implemented and verified. Final complete suite:
868 passed + 338 subtests passed. Real Piper/MCP-contract and English Kokoro
generation, >20s inference stitching, split clocks and EPUB resume verified.
Independent review findings resolved. The idle legacy supervisor was verified
as project-owned and reloaded; new heartbeat advertises subtitle protocol 1.
UI/MCP reload remains a client restart instruction. No commits or pushes.
See `docs/SYLLABLE-TIMING-VALIDATION-2026-11-14.md` for exact evidence and limits.
