"""The other reader for Word, PowerPoint and old Word, in the place of the present one. PDF and Excel stay.

run.py puts this among the programs of read.py and adds two lines to a copy of read.py, which call take(READ).
Every option that can leave out, shorten, merge or reorder text is written down here with its value; so is every
number of threads, so that nothing depends on the machine.
"""
import asyncio
import json
import os
import re

THREADS = 2
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
SLIDES = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
OLD = "application/msword"
FILTER = {
    "include_headers": True,
    "include_footers": True,
    "include_footnotes": True,
    "include_watermarks": True,
    "include_hidden_text": True,
    "include_comments": True,
    "strip_repeating_text": False,
}
# The unit's own limits decide what is too large; these must not cut anything before them.
LIMITS = {
    "max_archive_size": 1 << 30,
    "max_compression_ratio": 1_000_000,
    "max_files_in_archive": 10_000,
    "max_nesting_depth": 1024,
    "max_entity_length": 1 << 30,
    "max_content_size": 1 << 30,
    "max_iterations": 1 << 40,
    "max_xml_depth": 1024,
    "max_table_cells": 1 << 30,
    "max_pages": None,
}
OPTIONS = {
    "use_cache": False,
    "disable_ocr": True,
    "force_ocr": False,
    "enable_quality_processing": False,
    "output_format": "markdown",
    "result_format": "unified",
    "escape_markdown": False,
    "table_anchors": False,
    "include_document_structure": False,
    "strict_parse": True,
    "extraction_timeout_secs": 3600,
    "max_concurrent_extractions": 1,
    "max_archive_depth": 0,
    "mime_detection_policy": "prefer_content",
    **dict.fromkeys(
        ("chunking", "images", "token_reduction", "language_detection", "keywords", "layout", "redaction", "summarization")
    ),
}


def settings(xberg, pages):
    options = dict(OPTIONS)
    options["mime_detection_policy"] = xberg.MimeDetectionPolicy(options["mime_detection_policy"])
    options["result_format"] = xberg.ResultFormat(options["result_format"])
    return xberg.ExtractionConfig(
        **options,
        content_filter=xberg.ContentFilterConfig(**FILTER),
        security_limits=xberg.SecurityLimits(**LIMITS),
        pages=xberg.PageConfig(extract_pages=pages, insert_page_markers=False, keep_native_content=False),
        postprocessor=xberg.PostProcessorConfig(enabled=False),
        concurrency=xberg.ConcurrencyConfig(max_threads=THREADS, max_concurrent_ocr=1),
    )


def package():
    for name in ("TOKIO_WORKER_THREADS", "RAYON_NUM_THREADS", "OMP_NUM_THREADS"):
        os.environ[name] = str(THREADS)
    import xberg

    return xberg


def text(content):
    # The present reader says the same of a picture.
    return re.sub(r"\\?!\[[^\]\n]*\]\([^)\n]*\)", "[picture]", content)


def extract(file, kind):
    """The document as the reader understands it. A warning of any sort is an end without a text.

    What it would have been is kept beside the reason, for the trial only.
    """
    xberg = package()
    os.lseek(file, 0, os.SEEK_SET)
    with os.fdopen(os.dup(file), "rb") as document:
        source = xberg.ExtractInput(kind=xberg.ExtractInputKind("bytes"), bytes=document.read(), mime_type=kind)
    result = asyncio.run(xberg.extract(source, settings(xberg, kind == SLIDES)))
    if result.errors or len(result.results) != 1:
        raise ValueError(f"errors: {[str(error) for error in result.errors or []]}")
    [found] = result.results
    if found.processing_warnings:
        raise ValueError(f"warnings: {[(one.source, one.message) for one in found.processing_warnings]}", found.content[:20000])
    if found.mime_type != kind:
        raise ValueError(f"another type: {found.mime_type}")
    return found


def word(file):
    return [({}, text(extract(file, WORD).content))]


def slides(file):
    parts = []
    for page in extract(file, SLIDES).pages or []:
        notes = page.speaker_notes or ""
        parts.append(({"slide": page.page_number}, text(page.content) + (f"\n\nNotes: {notes}" if notes else "")))
    return parts


def old_word(file):
    start = os.pread(file, 8, 0)
    if start.startswith(b"PK"):
        return word(file)
    if start != bytes.fromhex("d0cf11e0a1b11ae1"):
        raise ValueError("not a Word file")
    return [({}, text(extract(file, OLD).content))]


def alone(_):
    """Nothing but the start: what the package costs before it reads anything."""
    package()
    return [({}, "started")]


class Why(dict):
    """In the place of the list of parts: no list, so the document is not readable, and the trial sees the reason."""

    def __or__(self, _):
        return dict(self)


def told(read):
    def work(file):
        try:
            return read(file)
        except Exception as error:
            why, *text = error.args or ("",)
            return [(Why(why=f"{type(error).__name__}: {why}"[:500], text=str(text[0]) if text else ""), "")]

    return work


def take(table):
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "xberg")
    table |= {"docx": (told(word), here), "pptx": (told(slides), here), "doc": (told(old_word), here), "alone": (told(alone), here)}


if __name__ == "__main__":  # a look at one file outside the unit: other.py <folder of the package> <file>
    import sys

    sys.path.insert(0, sys.argv[1])
    read = {"pptx": slides, "pptm": slides, "doc": old_word}.get(sys.argv[2].rpartition(".")[2], word)
    print(json.dumps(told(read)(os.open(sys.argv[2], os.O_RDONLY)), ensure_ascii=False, default=str))
