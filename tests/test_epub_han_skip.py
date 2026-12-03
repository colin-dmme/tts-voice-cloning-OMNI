import asyncio
import json
import os
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from omni_tts_core.epub_generation import chapter_units
from omni_tts_core.text.epub_content import HAN, prepare_epub, reading_summary
from omni_tts_core.text.epub_reader import BookBlock, BookChapter, EpubBook
from omni_tts_shared.epub import EpubOptions
from omni_tts_shared.schemas import GenerateSpeechRequest
from tests.test_epub import fake_service
from tests.test_epub_content import content_epub
from tests.test_syllable_pipeline import AudioProbeAligner


def test_skip_han_preserves_vietnamese_glosses_and_explicit_readings():
    chapter = BookChapter(
        1,
        "第一章 Chương một",
        "chapter.xhtml",
        [
            BookBlock("Tác giả: 年轻宦官"),
            BookBlock("医保 (bảo hiểm y tế), 万 và Trước中文sau."),
        ],
        volume="第一卷 Quyển một",
    )
    book = EpubBook("Sách", "年轻宦官", "vi", [chapter])
    plan = prepare_epub(
        book,
        EpubOptions(
            content={
                "han_mode": "skip",
                "han_readings": {"万": "vạn"},
            }
        ),
    )

    assert plan.chapters[0].title == "Chương một"
    assert plan.chapters[0].volume == "Quyển một"
    assert plan.chapters[0].blocks[0].text == "Tác giả:"
    assert "bảo hiểm y tế, vạn và Trước sau." in plan.text()
    assert not HAN.search(plan.text())
    assert plan.summary["glosses_used"] == 1
    assert plan.summary["custom_han_readings_used"] == 1
    assert plan.summary["han_characters_skipped"] == 12
    assert plan.summary["han_characters"] == 0
    assert not plan.warnings
    assert "Bỏ 12 chữ Hán" in reading_summary(plan.summary)
    assert any(
        c["reason"] == "han_skip" and c["before"] == "Tác giả: 年轻宦官"
        for c in plan.report(full=True)["changes"]
    )
    assert chapter.title == "第一章 Chương một"
    assert chapter.blocks[0].text == "Tác giả: 年轻宦官"


@pytest.mark.parametrize(
    "text",
    [
        "年轻宦官",
        "（年轻宦官）",
        "[年轻宦官]",
        "\U00020000",
        "年轻宦官。",
        "《年轻宦官》",
    ],
)
def test_skip_han_omits_empty_paragraphs_and_titles(text):
    book = EpubBook(
        "Sách",
        "",
        "vi",
        [
            BookChapter(
                1,
                text,
                "chapter.xhtml",
                [BookBlock(text), BookBlock("Nội dung.")],
            )
        ],
    )
    options = EpubOptions(content={"han_mode": "skip"})
    plan = prepare_epub(book, options)
    assert [b.text for b in plan.chapters[0].blocks] == ["Nội dung."]
    units = chapter_units(plan.chapters[0], options, read_volume=True, has_next=False)
    assert [u.text for u in units] == ["Nội dung."]


@pytest.mark.parametrize("output_mode", ["chapters", "merged"])
def test_skip_han_reaches_audio_and_both_subtitle_exports(tmp_path, output_mode):
    source = content_epub(
        tmp_path / "book.epub",
        [
            "<h1>Giới thiệu</h1><p>Tác giả: 年轻宦官</p><p>Nội dung chính.</p>",
            "<h1>第二章</h1><p>Tiếp tục.</p>",
        ],
    )
    original = source.read_bytes()
    service, engine = fake_service(tmp_path, "piper")
    request = GenerateSpeechRequest(
        text="book",
        model_id="fake",
        language="vi",
        output_dir=tmp_path / "out",
        output_srt=True,
        srt_granularity="syllable",
        epub_options={"output_mode": output_mode, "content": {"han_mode": "skip"}},
    )

    class HanRejectingAligner(AudioProbeAligner):
        def align(self, audio, sample_rate, text, cancel_event=None):
            assert text.strip() and not HAN.search(text)
            return super().align(audio, sample_rate, text, cancel_event)

    with (
        patch(
            "omni_tts_core.subtitles.syllable_export.CtcAligner", HanRejectingAligner
        ),
        patch.object(service, "_ensure_request_can_generate"),
        patch.object(service, "_cached_prompt_path_for", return_value=None),
    ):
        result = service.generate_from_source_file(source, request)

    assert engine.calls
    assert all(not HAN.search(text) for batch in engine.calls for text in batch)
    assert source.read_bytes() == original
    assert result.audio_path.is_file()
    for path in (result.srt_path, result.syllable_srt_path, result.reading_text_path):
        assert path.is_file() and not HAN.search(path.read_text(encoding="utf-8"))
    detail = json.loads(result.timing_json_path.read_text(encoding="utf-8"))
    assert detail["tokens"]
    report = json.loads(result.reading_report_path.read_text(encoding="utf-8"))
    assert report["summary"]["han_characters"] == 0
    assert report["summary"]["han_characters_skipped"] == 7
    assert any(c["before"] == "Tác giả: 年轻宦官" for c in report["changes"])


def test_qt_han_skip_selection_roundtrips():
    from PySide6.QtWidgets import QApplication

    from omni_tts_ui_qt.widgets.epub_content import EpubContentWidget

    app = QApplication.instance() or QApplication([])
    assert app is not None
    widget = EpubContentWidget()
    try:
        index = widget.han_mode.findData("skip")
        assert index >= 0
        widget.han_mode.setCurrentIndex(index)
        saved = widget.options()
        widget.set_options(saved)
        assert widget.options()["han_mode"] == "skip"
    finally:
        widget.close()


def test_mcp_preview_accepts_skip_and_keeps_original_text(tmp_path):
    from mcp import Client

    from colin_studio_tts_mcp.server import mcp

    source = content_epub(
        tmp_path / "book.epub",
        [
            "<h1>Giới thiệu</h1><p>Tác giả: 年轻宦官</p><p>Nội dung.</p>",
        ],
    )

    async def preview():
        async with Client(mcp) as client:
            result = await client.call_tool(
                "preview_epub_reading",
                {
                    "source_file": str(source),
                    "epub": {"content": {"han_mode": "skip"}},
                },
            )
            return result.structured_content

    data = asyncio.run(preview())
    assert data["summary"]["han_characters_skipped"] == 4
    assert data["summary"]["han_characters"] == 0
    assert "年轻宦官" in data["chapter"]["original_text"]
    assert "年轻宦官" not in data["chapter"]["reading_text"]
