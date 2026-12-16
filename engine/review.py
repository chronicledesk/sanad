"""Render a deck and review it page by page against Kareem's standard.

    python review.py /path/to/deck.pptx [outdir]

Produces, in outdir (default ./review):
  page-01.png ...        one image per slide, for looking at each page
  contact-sheet.png      every page in one image, for the shape of the deck at a glance
  qa.txt                 the mechanical checklist from qa_check.py

It refuses to pretend: if the PDF cannot be produced (no LibreOffice) it says so and still runs
the mechanical checks on the pptx itself.
"""
import glob
import os
import subprocess
import sys


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def main(argv):
    if len(argv) < 2:
        print("usage: python review.py deck.pptx [outdir]")
        return 2
    deck = argv[1]
    out = argv[2] if len(argv) > 2 else "review"
    os.makedirs(out, exist_ok=True)
    for old in glob.glob(os.path.join(out, "page-*.png")) + glob.glob(os.path.join(out, "contact-sheet.png")):
        os.remove(old)

    pdf = None
    conv = _run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", out, deck])
    candidate = os.path.join(out, os.path.splitext(os.path.basename(deck))[0] + ".pdf")
    if os.path.exists(candidate):
        pdf = candidate
        r = _run(["pdftoppm", "-r", "110", "-png", pdf, os.path.join(out, "page")])
        if r.returncode != 0:
            print("pdftoppm failed: %s" % r.stderr.strip()[:200])
    else:
        print("no PDF produced (LibreOffice missing or the file did not convert); "
              "mechanical checks only")

    pages = sorted(glob.glob(os.path.join(out, "page-*.png")))
    if pages:
        try:
            from PIL import Image
            ims = [Image.open(p) for p in pages]
            w, h = ims[0].size
            cols = 4
            rows = (len(ims) + cols - 1) // cols
            sc = 0.42
            tw, th = int(w * sc), int(h * sc)
            sheet = Image.new("RGB", (cols * tw, rows * th), "white")
            for i, im in enumerate(ims):
                sheet.paste(im.resize((tw, th)), ((i % cols) * tw, (i // cols) * th))
            sheet.save(os.path.join(out, "contact-sheet.png"))
        except Exception as exc:
            print("contact sheet failed: %s" % exc)

    qa_path = os.path.join(out, "qa.txt")
    with open(qa_path, "w", encoding="utf-8") as fh:
        import qa_check
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            try:
                qa_check.check(deck)
            except SystemExit:
                pass
        fh.write(buf.getvalue())
    print(buf.getvalue().rstrip())
    print("\npages: %d  sheet: %s  qa: %s"
          % (len(pages), os.path.join(out, "contact-sheet.png"), qa_path))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
