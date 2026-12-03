# Independent review: syllable subtitle timing

Review date: 2026-11-14. Branch: `codex/syllable-subtitle-timing`.

Scope: the approved design, uncommitted subtitle implementation, CTC algorithm,
merged/split/EPUB timeline integration, UI/MCP/result manifests and remote output
proofs. No production code was edited by this reviewer. The user's existing
`broker/client.py` and `broker/local_broker.py` changes were excluded. No browser,
computer use, subagents or full-suite/model validation were run by this reviewer.

## Re-review status

The transcript findings below are resolved in the current source. No outstanding
concrete correctness finding remains from this review. This is a source/probe
review, not a claim that every provider's synthesized speech has been listened to.

- `spoken_projection.py` reuses the selected ZeroTTS worker's official normalizer
  and its relative abbreviation data, respects `normalize_vi_text=False`, and
  selects ONNX/GGUF via `worker_for_spec`.
- Package selection now follows synthesis: an existing worker venv takes priority;
  portable `site-packages` is used only without a worker venv interpreter. The
  projection does not silently load an inactive environment's normalizer.
- Projection runs independently for each engine request before concatenating
  their transcripts. An independent split-pipeline probe with a 60-character core
  limit produced requests ending in `ngày` and beginning with `3/4`. The resulting
  transcript correctly contained `ngày ba trên bốn`, matching separate worker
  normalization; JSON `spoken_text` exactly matched the aligner input.
- Independent direct probes confirmed fraction/decimal/24 outputs match the
  official ZeroTTS normalizer. Tag cleanup is stable when applied twice, strips
  `<en>` and known controls, preserves mathematical comparisons, and performs no
  second lexical normalization.

## Initial transcript findings, resolved in re-review

The evidence in this section records the pre-fix implementation. Locations refer
to the initial review snapshot; the resolution summary above describes the final
source.

### Resolved P1: native ZeroTTS text used a different normalizer

Locations: `src/omni_tts_core/subtitles/ctc_alignment.py:42-44`,
`src/omni_tts_core/subtitles/syllable_export.py:83-89`,
`src/omni_tts_core/service.py:1514-1518` (also the merged spoken-text collection).

ZeroTTS intentionally receives unnormalized text because its registry descriptor
sets `native_text_preprocessing=True`. Its worker performs official ZeroTTS
normalization, while the new alignment pass unconditionally applies the Studio
normalizer. These produce different spoken words for ordinary inputs. Loading the
installed pure-stdlib worker normalizer directly, without model inference, gave:

| Input | ZeroTTS worker transcript | Current alignment transcript |
| --- | --- | --- |
| `Tỉ lệ 3/4 đã được xác nhận.` | `Tỉ lệ ba trên bốn đã được xác nhận.` | `Tỉ lệ ngày ba tháng bốn đã được xác nhận.` |
| `Giá trị 3.14.` | `Giá trị ba chấm một bốn.` | `Giá trị ba chấm mười bốn.` |
| `Số 24.` | `Số hai mươi tư.` | `Số hai mươi bốn.` |
| `Khoảng cách 12 km.` | `Khoảng cách mười hai km.` | `Khoảng cách mười hai ki lô mét.` |

This can reject good synthesized audio or force words that were never spoken.
The JSON `spoken_text` also makes the wrong claim. The transcript must be projected
using the same provider normalization and options used for synthesis, then passed
to alignment without a second lexical rewrite.

Owning normalization routes:

- ONNX ZeroTTS: `engines/zerotts_worker/synthesize.py:46-65`, especially the
  `normalize_vi_text` option at lines 55-56; punctuation cleanup and internal
  segmentation follow in the same helper.
- GGUF ZeroTTS: `engines/zerotts_gguf_worker/synthesize.py:156-174`, with the same
  normalization/cleanup options.
- Installed official pure-stdlib implementation:
  `engines/zerotts_worker/.venv/Lib/site-packages/zerotts/text_norm/vi_normalizer.py`.
  It intentionally differs from Studio's cleaner; fractions, decimals, number
  sandhi, acronyms, URLs and units are not interchangeable.
- `provider_registry.py` contains exactly one `native_text_preprocessing=True`,
  for `zerotts` (descriptor begins at line 158, flag at line 380). Native chunk
  joining is also used by `vieneu`; that is a separate capability.
- VieNeu Standard has another internal lexical normalization step at
  `engines/vieneu_worker/modes/standard.py:84`:
  `tts.normalizer.normalize(payload["text"])`, followed by phonemization with
  `skip_normalize=True`. This should be considered when deriving its exact
  transcript. The registry has no other native lexical-preprocessing flag.
- Higgs uses `normalize_higgs_text` / `compile_higgs_chunks` in
  `src/omni_tts_core/higgs/script.py`, preserving control tokens while normalizing
  spoken fragments. Higgs options can inject extra delivery controls.

### Resolved P1: repeated text preparation turned English spans into spoken markup

Locations: `src/omni_tts_core/subtitles/ctc_alignment.py:35-45` and
`src/omni_tts_core/subtitles/syllable_export.py:83-84`; `CtcAligner.align` invokes
`prepare_alignment_text` again.

The current narrowed tag whitelist omits `<en>` while Studio's Vietnamese
normalizer can introduce `<en>...</en>` for acronyms. Pre-fix direct probes:

```text
prepare_alignment_text('<en>a i</en>', 'vi')
=> 'nhỏ hơn en lớn hơn a i nhỏ hơn en lớn hơn'

prepare_alignment_text('Tôi dùng AI để làm việc.', 'vi')
=> 'Tôi dùng <en>a i</en> để làm việc.'

prepare_alignment_text(the_previous_result, 'vi')
=> 'Tôi dùng nhỏ hơn en lớn hơn a i nhỏ hơn en lớn hơn để làm việc.'
```

This affects ordinary acronyms and can include words for angle brackets/control
names in the forced transcript. Strip supported nonspoken markup after the
provider transcript is derived, and use a single stable projection shared by the
JSON and actual target generation. Add a regression starting with raw `AI` and
one starting with an already-normalized `<en>` span.

## Findings fixed during this review

1. **P1: split audio rebuilt with newly sampled random chunk pauses.** The original
   controlled probe saved a 3.2-second WAV but passed 5.0 seconds to the aligner and
   wrote 5.0 seconds to the timing JSON. The current `_build_split_job_audio` freezes
   `job['chunk_pauses_ms']`; re-running the same probe independently produced saved,
   aligned and JSON durations of 3.2 seconds with only `[100, 100]` sampled.
2. **P2: merged JSON lost the original numbered source.** Originally both text
   fields for `Tôi có 12 con cá.` contained the expanded number. The current service
   preserves original unit text and `source_unit_index`. An independent re-probe
   confirmed original `source_text`, expanded `spoken_text` and unit index 1.
3. **P2: successful audio replacement retained stale fine sidecars on alignment
   failure.** Originally replacing `Xin chào.` with a different text left the old
   `.syllables.srt` and `.timing.json` beside the replacement audio. The current
   invalidation helper is called after audio replacement. An independent re-probe
   confirmed new audio/coarse SRT remain and both old fine sidecars are absent.
4. **P2: Vietnamese normalization ran before stripping speaker/emotion controls.**
   `[S1]` became spoken `ét một` before removal. Preparation now strips these
   controls first. The unrelated broad-angle-tag deletion of mathematical
   comparisons was also narrowed during review. The subsequent `<en>` regression
   is resolved by the stable, nonlexical tag cleanup described above.

## Other inspected areas and validation gaps

- No additional concrete defect found in CTC repeated-symbol transitions,
  backtrace boundaries, blank handling, the 20-second inference-grid stitching,
  or memory-cell checks by source inspection.
- Fine result fields flow through shared manifests, preferences/history, Gradio
  ZIP, Qt/Tkinter result summaries, MCP discovery/schema and supervisor file hashes.
  No concrete sidecar-loss defect was found in these routes.
- EPUB chapter publication, cache-existence checks and merged offsets now carry
  fine sidecars. `source_unit_index` remains local to a part; the generated
  `part_index` disambiguates it when documents are combined.
- The parent reports successful real-model validation of a 27.865-second,
  105-token native-sized speech window across the 20-second boundary; 13 English
  words synthesized by Kokoro and aligned by Wav2Vec2; and a Piper run through the
  MCP contract that expanded `12` to `mười hai` while preserving original source.
  This reviewer did not duplicate those real-model runs.
- The parent also reports green EPUB resume regressions after deleting published
  and cached fine sidecars, and 40 passing dedicated subtitle tests after the
  per-request normalization and active-installation selection fixes. The complete
  suite is being rerun by the parent.
- Meaningful cases not independently exercised here: cancellation during first
  download/active CPU inference; actual music-overlay boundaries containing
  asymmetric leading/trailing engine silence.

The parent owns full-suite and real-model validation. This reviewer used focused
temporary audio/text probes and source inspection to avoid duplicating that work.
All concrete findings raised here have been addressed; final completion still
depends on the parent's current regression/full-suite result.
