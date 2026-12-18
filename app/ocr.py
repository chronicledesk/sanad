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

# One PDF kept in memory per worker at a time. A scanned book is twenty odd
# megabytes in Postgres, and pulling it once per unread page is the most
# expensive thing this app can do to the bandwidth allowance. Keyed by hash, and
# only one book at a time so the free instance's memory stays small.
_pdf_cache = {"sha": None, "bytes": None}


def _pdf(sha):
    if _pdf_cache["sha"] == sha:
        return _pdf_cache["bytes"]
    doc = db.q("SELECT pdf FROM books WHERE sha=%s", (sha,), one=True)
    raw = bytes(doc["pdf"]) if doc and doc["pdf"] else None
    _pdf_cache["sha"], _pdf_cache["bytes"] = (sha, raw) if raw else (None, None)
    return raw


def has_image(sha, page):
    raw = _pdf(sha)
    if not raw:
        return False
    pdf = fitz.open(stream=raw, filetype="pdf")
    try:
        if page < 1 or page > pdf.page_count:
            return False
        return bool(pdf[page - 1].get_images(full=True))
    finally:
        pdf.close()


def render(sha, page, dpi=120):
    raw = _pdf(sha)
    if not raw:
        return None
    pdf = fitz.open(stream=raw, filetype="pdf")
    try:
        if page < 1 or page > pdf.page_count:
            return None
        # JPEG, not PNG: a photographed page as PNG is two to three megabytes,
        # and every one of those leaves Render as billed outbound traffic. At 120
        # dpi JPEG quality 70 the same page is around a quarter of a megabyte and
        # transcribes just as well.
        return pdf[page - 1].get_pixmap(dpi=dpi).tobytes("jpeg", jpg_quality=70)
    finally:
        pdf.close()


def looks_blank(jpeg):
    """True when the page image is one flat colour, so no model call can help.

    A white scan of nothing is not a page the model should be asked to read: it
    would either say NONE after a slow call or, worse, start describing what such
    a page usually contains. Measured on a subsample so it costs nothing.
    """
    pix = fitz.Pixmap(jpeg)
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
    jpeg = render(sha, page)
    if not jpeg:
        return ""
    if looks_blank(jpeg):
        return ""
    text = model.transcribe_page_image(jpeg)
    if len(text.strip()) < MIN_TEXT:
        return ""
    db.x("UPDATE pages SET text=%s WHERE sha=%s AND page=%s", (text, sha, page))
    # Once the last unread page has text, the blob has no further use and every
    # read of it was billed traffic.
    still = db.q("SELECT 1 FROM pages WHERE sha=%s AND length(btrim(text)) < 40 LIMIT 1",
                 (sha,), one=True)
    if not still:
        db.x("UPDATE books SET pdf=NULL WHERE sha=%s", (sha,))
        _pdf_cache["sha"], _pdf_cache["bytes"] = None, None
    return text


def image_to_jpeg(raw, max_side=1600):
    """Turn an uploaded photo or scan into the JPEG the transcriber reads.

    A photo arrives as JPEG, PNG, BMP, TIFF or WebP depending on the phone and the browser.
    MuPDF opens all of those except WebP, so WebP goes through Pillow first. The long side is
    capped at 1600 px: a twelve megapixel photo transcribes no better than a two megapixel one
    and costs several times the upload, and every byte leaves Render as billed traffic.
    """
    blob = raw
    doc = None
    try:
        doc = fitz.open(stream=blob)
    except Exception:
        doc = None
    if doc is None:
        import io as _io

        from PIL import Image
        img = Image.open(_io.BytesIO(raw))
        buf = _io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=90)
        blob = buf.getvalue()
        doc = fitz.open(stream=blob)
    try:
        page = doc[0]
        long_side = max(page.rect.width, page.rect.height)
        scale = min(1.0, float(max_side) / long_side) if long_side else 1.0
        return page.get_pixmap(matrix=fitz.Matrix(scale, scale)).tobytes("jpeg", jpg_quality=75)
    finally:
        doc.close()
