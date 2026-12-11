"""Reading a page that has no text layer.

Most of what a student owns is a phone photo or a flatbed scan of a printed
book. PyMuPDF returns an empty string for those pages, and an explainer handed
an empty page invents a topic, which is worse than saying nothing. So a page
with no text is transcribed once from its own image, stored in pages.text, and
from then on it is an ordinary page: same explanation, same cache, same
questions, and no second transcription for the next student on the book.
"""
import fitz

import db
import model

# Below this many characters a page is treated as unread, not as a very short page.
MIN_TEXT = 40


def has_image(sha, page):
    doc = db.q("SELECT pdf FROM books WHERE sha=%s", (sha,), one=True)
    if not doc or not doc["pdf"]:
        return False
    pdf = fitz.open(stream=bytes(doc["pdf"]), filetype="pdf")
    try:
        if page < 1 or page > pdf.page_count:
            return False
        return bool(pdf[page - 1].get_images(full=True))
    finally:
        pdf.close()


def render(sha, page, dpi=150):
    doc = db.q("SELECT pdf FROM books WHERE sha=%s", (sha,), one=True)
    if not doc or not doc["pdf"]:
        return None
    pdf = fitz.open(stream=bytes(doc["pdf"]), filetype="pdf")
    try:
        if page < 1 or page > pdf.page_count:
            return None
        return pdf[page - 1].get_pixmap(dpi=dpi).tobytes("png")
    finally:
        pdf.close()


def looks_blank(png):
    """True when the page image is one flat colour, so no model call can help.

    A white scan of nothing is not a page the model should be asked to read: it
    would either say NONE after a slow call or, worse, start describing what such
    a page usually contains. Measured on a subsample so it costs nothing.
    """
    pix = fitz.Pixmap(png)
    data = pix.samples
    if not data:
        return True
    step = max(1, len(data) // 4000)
    sample = data[::step]
    return (max(sample) - min(sample)) < 12


def ensure(sha, page, current):
    """Return readable text for a page, transcribing its image if it has none.

    Returns "" when the page has neither a text layer nor a readable image. The
    caller must not explain a page in that state: an explanation of nothing is
    an invention.
    """
    text = (current or "").strip()
    if len(text) >= MIN_TEXT:
        return text
    png = render(sha, page)
    if not png:
        return ""
    if looks_blank(png):
        return ""
    text = model.transcribe_page_image(png)
    if len(text.strip()) < MIN_TEXT:
        return ""
    db.x("UPDATE pages SET text=%s WHERE sha=%s AND page=%s", (text, sha, page))
    return text
