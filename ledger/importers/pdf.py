"""Extract positioned words from PDF statements."""

from pathlib import Path

import pdfplumber

from .base import Line, Page, Word

# Words whose top edges differ by at most this many points belong to the same line
LINE_TOLERANCE = 3.0


def read_pdf(path: Path) -> list[Page]:
    with pdfplumber.open(path) as pdf:
        return [group_lines(page.extract_words()) for page in pdf.pages]


def group_lines(words: list[dict]) -> Page:
    lines: list[Line] = []
    for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and word["top"] - lines[-1].top <= LINE_TOLERANCE:
            lines[-1].words.append(Word(word["x0"], word["text"]))
        else:
            lines.append(Line(word["top"], [Word(word["x0"], word["text"])]))
    for line in lines:
        line.words.sort(key=lambda w: w.x0)
    return lines
