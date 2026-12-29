#!/usr/bin/env python3
"""Rebuild the wind-ensemble mini score as an 8-part version.

The engraving of the original score (Bronsheim, transcription Yves
Bouillot) is kept vector for vector.  The script only

  * covers the staves of the removed parts (bass horns, horns, string
    bass) with white, reading each staff's instrument label to know what
    to keep,
  * trims the barlines at the last kept staff of every system,
  * removes the slurs, beams and ledger lines of the removed staves that
    stick out above the cut,
  * replaces the transcription credit with the new name,
  * drops the "MOZART FOR WIND ENSEMBLE" subtitle and the publisher line,
  * rewrites the document metadata.

Usage: rebuild_score.py <source.pdf> <output.pdf> [tag]
"""

import os
import re
import sys

import fitz

NEW_NAME = "Nazanin Nemati"
CREDIT_WORD = "transcription"

KEEP_PART = re.compile(r"^(fl|flute|ob|oboe|bsn|bassoon|cl|clarinet)", re.I)


# ---------------------------------------------------------------- geometry

def drawing_boxes(drawing):
    """Yield one bounding box per stroke of a drawing."""
    for it in drawing.get("items", []):
        kind = it[0]
        if kind == "l":
            a, b = it[1], it[2]
            yield fitz.Rect(min(a.x, b.x), min(a.y, b.y),
                            max(a.x, b.x), max(a.y, b.y))
        elif kind == "re":
            yield fitz.Rect(it[1])
        elif kind == "qu":
            yield fitz.Rect(it[1].rect)
        elif kind == "c":
            pts = it[1:5]
            xs = [p.x for p in pts]
            ys = [p.y for p in pts]
            yield fitz.Rect(min(xs), min(ys), max(xs), max(ys))


def staff_groups(page):
    """Return [(y_top, y_bottom)] for every five-line staff on the page."""
    w = page.rect.width
    ys = []
    for d in page.get_drawings():
        for it in d.get("items", []):
            if it[0] == "l":
                a, b = it[1], it[2]
                if abs(a.y - b.y) < 0.7 and abs(b.x - a.x) >= 0.35 * w:
                    ys.append((a.y + b.y) / 2.0)
            elif it[0] == "re":
                r = it[1]
                if r.height < 1.6 and r.width >= 0.35 * w:
                    ys.append((r.y0 + r.y1) / 2.0)
    ys.sort()

    lines = []
    for y in ys:
        if not lines or y - lines[-1] > 1.2:
            lines.append(y)

    groups = []
    for y in lines:
        if groups and y - groups[-1][-1] < 7.0:
            groups[-1].append(y)
        else:
            groups.append([y])
    return [(g[0], g[-1]) for g in groups if len(g) >= 4]


def text_spans(page):
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                txt = span["text"].strip()
                if txt:
                    out.append({
                        "rect": fitz.Rect(span["bbox"]),
                        "text": txt,
                        "size": span["size"],
                        "font": span.get("font", ""),
                        "origin": span["origin"],
                    })
    return out


def staff_label(spans, top, bottom, margin=95.0):
    """The instrument name printed to the left of a staff."""
    parts = []
    for s in spans:
        r = s["rect"]
        if r.x1 > margin:
            continue
        if r.y0 < top - 14 or r.y1 > bottom + 14:
            continue
        if not any(ch.isalpha() for ch in s["text"]):
            continue            # clef and key signature glyphs
        parts.append((r.y0, r.x0, s["text"]))
    parts.sort()
    return " ".join(p[2] for p in parts).strip()


def keep_part(label):
    t = (label or "").strip().lower()
    if not t:
        return True
    if "hrn" in t or "horn" in t:
        return False
    if "st. bass" in t or "string bass" in t:
        return False
    if KEEP_PART.match(t):
        return True
    return True


def choose_cut(spans, y_above, y_below):
    """Where the gap between two staves has to be cut.

    As low as the next staff allows, so that the dynamics and low stems
    of the kept staff stay whole, stepping up just far enough not to
    slice through a piece of text.
    """
    top = y_below - 2.0
    bottom = y_above + 4.0
    y = top
    while y >= bottom:
        if not any(s["rect"].y0 - 0.8 < y < s["rect"].y1 + 0.8 for s in spans):
            return y
        y -= 0.5
    return top


def erase_block(page, spans, y_t, y_b, y_above):
    """White out one block of removed staves.

    y_above is the bottom line of the last kept staff above the block
    (None when the block starts the page).
    """
    trimmed = fragments = 0

    def white(x0, y0, x1, y1):
        page.draw_rect(fitz.Rect(x0, y0, x1, y1), color=None, fill=(1, 1, 1))

    for d in page.get_drawings():
        for box in drawing_boxes(d):
            if box.y1 <= y_t + 0.5:
                # wholly above the block: a leftover of a removed staff if
                # it sits close to the block; the markings of the kept
                # staff above stay within about 20pt of it
                if y_above is not None and box.y0 >= y_above + 20.0:
                    white(box.x0 - 1.2, box.y0 - 1.2, box.x1 + 1.2, box.y1 + 1.2)
                    fragments += 1
                continue
            if box.y0 >= y_b - 0.5:
                continue                        # below the block
            if box.y0 >= y_t - 0.5:
                continue                        # inside, covered by the block
            if box.width <= 3.0 and box.height >= 50.0:
                # a barline or bracket: let it end just below the last
                # kept staff of its system
                if y_above is not None:
                    white(box.x0 - 1.5, y_above + 7.0, box.x1 + 1.5,
                          min(box.y1, y_b))
                    trimmed += 1
                continue
            # sticks out above the block: the removed staff's own slur,
            # beam or stem
            white(box.x0 - 1.2, box.y0 - 1.2, box.x1 + 1.2, y_t + 0.5)
            fragments += 1

    for s in spans:
        r = s["rect"]
        if r.y0 - 1.0 < y_t < r.y1 + 1.0 and r.y1 <= y_b + 0.5:
            white(r.x0 - 1.0, r.y0 - 1.0, r.x1 + 1.0, y_t + 0.5)
            fragments += 1

    white(0, y_t, page.rect.width, y_b)
    return trimmed, fragments


# ------------------------------------------------------------------- text

def match_font(name):
    n = (name or "").lower()
    if "italic" in n or "oblique" in n:
        return "tiit"
    if "bold" in n:
        return "tibo"
    return "tiro"


def front_matter(page, log):
    """Edit the title page: drop the old credits, insert the new name."""
    spans = text_spans(page)
    groups = staff_groups(page)
    top_limit = groups[0][0] if groups else page.rect.height

    def blank(pred, label):
        hit = [s for s in spans if pred(s["text"].lower())]
        if not hit:
            log.append("   %s: nothing to remove" % label)
            return
        for s in hit:
            r = s["rect"]
            page.draw_rect(fitz.Rect(r.x0 - 2, r.y0 - 2, r.x1 + 2, r.y1 + 2),
                           color=None, fill=(1, 1, 1))
        log.append("   %s: removed %s" % (label, [s["text"] for s in hit]))

    blank(lambda t: ("wind" in t or "ensemble" in t)
          and "transcription" not in t, "subtitle")
    blank(lambda t: any(k in t for k in ("worldcopyright", "bronsheim",
                                         "muziekuitgeverij", "postbus",
                                         "netherlands")), "publisher line")

    hit = [s for s in spans
           if CREDIT_WORD in s["text"].lower() or "bouillot" in s["text"].lower()]
    if not hit:
        log.append("   credit: transcription line not found")
        return

    left = min(s["rect"].x0 for s in hit)
    right = max(s["rect"].x1 for s in hit)
    top = min(s["rect"].y0 for s in hit)
    bottom = max(s["rect"].y1 for s in hit)
    base = max(s["origin"][1] for s in hit)
    size = max(s["size"] for s in hit)
    font = match_font(hit[0]["font"])

    page.draw_rect(fitz.Rect(left - 2, top - 2, right + 2, bottom + 2),
                   color=None, fill=(1, 1, 1))

    text = "%s: %s" % (CREDIT_WORD, NEW_NAME)
    width = fitz.get_text_length(text, fontname=font, fontsize=size)
    x = right - width
    page.insert_text((x, base), text, fontname=font, fontsize=size,
                     color=(0, 0, 0))
    log.append("   credit: %r -> %r (%s size %.1f, right edge %.1f)"
               % (hit[0]["text"], text, font, size, right))


# ------------------------------------------------------------------- main

def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "source/mini_Eine_kleine_Nachtmusik_Ens.pdf"
    out = sys.argv[2] if len(sys.argv) > 2 else "out/Eine_kleine_Nachtmusik_8-part.pdf"
    tag = sys.argv[3] if len(sys.argv) > 3 else ""
    debug = bool(os.environ.get("SCORE_DEBUG"))
    outdir = os.path.dirname(out) or "."
    os.makedirs(outdir, exist_ok=True)

    doc = fitz.open(src)
    log = ["source: %s (%d pages, %.1f x %.1f pt)"
           % (src, doc.page_count, doc[0].rect.width, doc[0].rect.height)]
    crops = {}

    for pno in range(doc.page_count):
        page = doc[pno]
        groups = staff_groups(page)
        spans = text_spans(page)
        labels = [staff_label(spans, t, b) for (t, b) in groups]
        kept = [keep_part(l) for l in labels]
        log.append("-- page %d: %d staves" % (pno + 1, len(groups)))
        log.append("   parts: " + " | ".join(
            "%s%s" % (l or "?", "" if k else " (out)")
            for l, k in zip(labels, kept)))

        blocks = []
        i = 0
        while i < len(groups):
            if kept[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(groups) and not kept[j + 1]:
                j += 1
            blocks.append((i, j))
            i = j + 1

        for (a, b) in blocks:
            y_above = groups[a - 1][1] if a > 0 else None
            y_t = (choose_cut(spans, y_above, groups[a][0])
                   if y_above is not None else max(0.0, groups[a][0] - 18.0))
            if b + 1 < len(groups):
                gap = groups[b + 1][0] - groups[b][1]
                y_b = groups[b][1] + 0.72 * max(gap, 10.0)
            else:
                y_b = page.rect.height

            if debug:
                for d in page.get_drawings():
                    for box in drawing_boxes(d):
                        if box.y0 > y_t - 25 and box.y1 < y_b + 5:
                            log.append("     %s x %.1f-%.1f y %.1f-%.1f"
                                       % (d.get("type"), box.x0, box.x1,
                                          box.y0, box.y1))

            # crop of the cut, taken from the untouched page
            if pno in (0, 1, 4, 5, 6, 8):
                clip = fitz.Rect(0, max(0.0, (y_above or y_t) - 8),
                                 page.rect.width, max(y_b, y_t) + 8)
                crops[(pno, a)] = clip
                pix = page.get_pixmap(dpi=240, clip=clip)
                pix.save(os.path.join(outdir, "gap_src_page%d_%d%s.png"
                                      % (pno + 1, a + 1, tag)))

            trimmed, fragments = erase_block(page, spans, y_t, y_b, y_above)
            log.append("   block %d-%d (%s): y %.1f-%.1f, %d barlines trimmed, "
                       "%d fragments removed"
                       % (a + 1, b + 1, ", ".join(labels[a:b + 1]), y_t, y_b,
                          trimmed, fragments))

        if pno == 0:
            front_matter(page, log)

    doc.set_metadata({
        "title": "Eine kleine Nachtmusik KV. 525 - I. Allegro",
        "author": NEW_NAME,
        "subject": "Score (flutes, oboes, bassoons, clarinets)",
        "keywords": "",
        "creator": NEW_NAME,
        "producer": NEW_NAME,
    })

    doc.save(out, garbage=4, deflate=True)
    log.append("written: %s (%d bytes)" % (out, os.path.getsize(out)))
    doc.close()

    preview = fitz.open(out)
    for pno in (0, 1, 4, 5, 6, 8):
        if pno < preview.page_count:
            pix = preview[pno].get_pixmap(dpi=110)
            pix.save(os.path.join(outdir, "preview_page%d%s.png" % (pno + 1, tag)))
    for (pno, _a), clip in sorted(crops.items()):
        pix = preview[pno].get_pixmap(dpi=240, clip=clip)
        pix.save(os.path.join(outdir, "gap_out_page%d_%d%s.png"
                              % (pno + 1, _a + 1, tag)))
    preview.close()

    report = "\n".join(log)
    print(report)
    with open(os.path.join(outdir, "report.txt"), "w") as fh:
        fh.write(report + "\n")


if __name__ == "__main__":
    main()
