"""PDF pages and source-grounding helpers for research evidence extraction."""

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path

from storage import EvidenceError


def normalize_text(text):
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    text = text.replace("−", "-").replace("–", "-").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    return " ".join(text.split())


def read_pdf(path, source_id, sha256, max_pages=100, max_chars=180000):
    try:
        import pdfplumber
    except ImportError:
        raise EvidenceError("Install requirements-papers.txt to read research PDFs.") from None
    pages = []
    with pdfplumber.open(path) as pdf:
        if len(pdf.pages) > max_pages:
            raise EvidenceError("The PDF exceeds the configured page limit; select an explicit larger limit.")
        for index, page in enumerate(pdf.pages, 1):
            text = page.extract_text() or ""
            layout = page.extract_text(layout=True) or ""
            pages.append({"page": index, "text": text, "layout_text": layout,
                          "width": float(page.width), "height": float(page.height)})
    if sum(len(p["text"]) for p in pages) > max_chars:
        raise EvidenceError("The paper exceeds the configured text limit; no text is silently truncated.")
    if not pages or sum(len(p["text"].strip()) for p in pages) < 100:
        raise EvidenceError("The PDF lacks usable native text; OCR is not implemented in this first pass.")
    return {"schema_version": 1, "source_id": source_id, "source_sha256": sha256, "page_count": len(pages), "pages": pages}


def check_citation(citation, packet):
    page = citation["page"]
    quote = normalize_text(citation["quote"])
    if type(page) is not int or not 1 <= page <= len(packet["pages"]) or len(quote) < 8:
        raise EvidenceError("A paper citation has an invalid page or an insufficient source quotation.")
    item = packet["pages"][page - 1]
    if not any(quote in normalize_text(item[key]) for key in ("text", "layout_text")):
        raise EvidenceError("A paper citation is not present on the cited PDF page (page {}).".format(page))
    return {"page": page, "quote": citation["quote"], "source_verified": True}


def number_tokens(text):
    tokens = re.findall(r"(?<![\w.])[-+]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:[Ee][-+]?\d+)?", normalize_text(text))
    values = set()
    for token in tokens:
        try:
            values.add(Decimal(token.replace(",", "")))
        except InvalidOperation:
            pass
    units = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), range(20)))
    tens = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
    pattern = r"\b(?:" + "|".join(tens) + r")(?:[- ](?:" + "|".join(list(units)[1:10]) + r"))?\b|\b(?:" + "|".join(units) + r")\b"
    for token in re.findall(pattern, normalize_text(text).casefold()):
        parts = token.replace("-", " ").split()
        values.add(Decimal(sum(tens.get(part, units.get(part, 0)) for part in parts)))
    return values


def check_number(value, citations, packet):
    for citation in citations:
        check_citation(citation, packet)
    if Decimal(str(value)) not in set().union(*(number_tokens(c["quote"]) for c in citations)):
        raise EvidenceError("A reported numerical value is absent from its supporting quotations.")


def render_pages(path, page_numbers, destination):
    import pdfplumber
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    outputs = []
    with pdfplumber.open(path) as pdf:
        for page in sorted(set(page_numbers)):
            target = destination / ("page-{}.png".format(page))
            pdf.pages[page - 1].to_image(resolution=110).save(target)
            outputs.append(str(target))
    return outputs
