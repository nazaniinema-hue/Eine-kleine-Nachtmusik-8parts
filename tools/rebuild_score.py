#!/usr/bin/env python3
"""Rebuild the wind-ensemble mini score as an 8-part version.

The original engraving (Bronsheim, transcription Yves Bouillot) is kept
vector for vector.  The script only

  * blanks staves 9-13 (bass horns, horns, string bass) with white,
  * trims the system barlines at the new last staff,
  * removes the stray fragments that cross the cut,
  * replaces the transcription credit with the new name,
  * drops the "MOZART FOR WIND ENSEMBLE" subtitle and the publisher line,
  * rewrites the document metadata.

Usage: rebuild_score.py <source.pdf> <output.pdf>
"""

import os
import sys

import fitz

KEEP_STAVES = 8
NEW_NAME = "Nazanin Nemati"
CREDIT_WORD = "transcription"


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


def choose_cut(spans, y_low, y_high):
    """Pick the height where the page is cut.

    The cut goes as low as the next staff allows, so that the dynamics
    and low stems of the last kept staff stay whole, and it steps up just
    far enough not to slice through a piece of text.
    """
    top = y_high - 2.0
    bottom = y_low + 4.0
    y = top
    while y >= bottom:
        if not any(s["rect"].y0 - 0.8 < y < s["rect"].y1 + 0.8 for s in spans):
            return y
        y -= 0.5
    return top


def clean_cut(page, spans, y_cut, y_low):
    """Trim barlines and drop whatever else crosses the cut."""
    trimmed = fragments = texts = 0

    for d in page.get_drawings():
        for box in drawing_boxes(d):
            if box.y0 >= y_cut - 0.5:
                continue                        # wholly in the removed part
            if box.y1 <= y_cut + 0.5:
                # wholly above the cut: leftover of the removed staves
                # (slurs, beams, ledger lines, trills) if it sits near the
                # next staff; the own markings of the last kept staff stay
                if box.y0 >= y_low + 20.0:
                    page.draw_rect(fitz.Rect(box.x0 - 1.2, box.y0 - 1.2,
                                             box.x1 + 1.2, box.y1 + 1.2),
                                   color=None, fill=(1, 1, 1))
                    fragments += 1
                continue
            if box.width <= 3.0 and box.height >= 50.0:
                # barline or bracket: let it end just below the last staff
                page.draw_rect(fitz.Rect(box.x0 - 1.5, y_low + 7.0,
                                         box.x1 + 1.5, min(box.y1, y_cut) + 1.0),
                               color=None, fill=(1, 1, 1))
                trimmed += 1
            else:
                # a slur, beam or stem of the removed staffs: the part
                # that sticks out above the cut has to go as well
                page.draw_rect(fitz.Rect(box.x0 - 1.2, box.y0 - 1.2,
                                         box.x1 + 1.2, y_cut + 0.5),
                               color=None, fill=(1, 1, 1))
                fragments += 1

    for s in spans:
        r = s["rect"]
        if r.y0 - 1.0 < y_cut < r.y1 + 1.0:
            page.draw_rect(fitz.Rect(r.x0 - 1.0, r.y0 - 1.0,
                                     r.x1 + 1.0, y_cut + 0.5),
                           color=None, fill=(1, 1, 1))
            texts += 1

    return trimmed, fragments, texts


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

    for s in spans:
        if s["rect"].y0 < top_limit:
            log.append("   title span: %r font=%s size=%.1f rect=%s"
                       % (s["text"], s["font"], s["size"],
                          tuple(round(v, 1) for v in s["rect"])))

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

    blank(lambda t: "wind" in t or "ensemble" in t, "subtitle")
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
    outdir = os.path.dirname(out) or "."
    os.makedirs(outdir, exist_ok=True)

    doc = fitz.open(src)
    log = ["source: %s (%d pages, %.1f x %.1f pt)"
           % (src, doc.page_count, doc[0].rect.width, doc[0].rect.height)]
    gap_clips = {}

    for pno in range(doc.page_count):
        page = doc[pno]
        groups = staff_groups(page)
        log.append("-- page %d: %d staves" % (pno + 1, len(groups)))
        if len(groups) <= KEEP_STAVES:
            log.append("   left as it is")
            continue

        y_low = groups[KEEP_STAVES - 1][1]
        y_high = groups[KEEP_STAVES][0]
        spans = text_spans(page)
        y_cut = choose_cut(spans, y_low, y_high)
        log.append("   staff %d ends %.1f, staff %d starts %.1f, cut %.1f"
                   % (KEEP_STAVES, y_low, KEEP_STAVES + 1, y_high, y_cut))

        if pno in (0, 1, 4, 8):
            clip = fitz.Rect(0, y_low - 6, page.rect.width, y_high + 6)
            gap_clips[pno] = clip
            pix = page.get_pixmap(dpi=260, clip=clip)
            pix.save(os.path.join(outdir, "gap_src_page%d.png" % (pno + 1)))

        trimmed, fragments, texts = clean_cut(page, spans, y_cut, y_low)
        log.append("   cut: %d barlines trimmed, %d fragments and %d texts removed"
                   % (trimmed, fragments, texts))

        if pno in (0, 1, 4, 8):
            band = []
            for d in page.get_drawings():
                for box in drawing_boxes(d):
                    if box.y0 >= y_low - 1 and box.y1 <= y_high + 1:
                        band.append("%s x %.1f-%.1f y %.1f-%.1f (%s)"
                                    % (d.get("type"), box.x0, box.x1,
                                       box.y0, box.y1, "crossing" if box.y1 > y_cut else "above"))
            for s in spans:
                r = s["rect"]
                if r.y0 >= y_low - 1 and r.y1 <= y_high + 1:
                    band.append("text %r x %.1f-%.1f y %.1f-%.1f"
                                % (s["text"][:10], r.x0, r.x1, r.y0, r.y1))
            log.append("   band items: %d" % len(band))
            for item in band:
                log.append("     " + item)

        page.draw_rect(fitz.Rect(0, y_cut, page.rect.width, page.rect.height),
                       color=None, fill=(1, 1, 1))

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
    log.append("written: %s (%d bytes)"
               % (out, os.path.getsize(out)))
    doc.close()

    preview = fitz.open(out)
    for pno in (0, 1, 4, 8):
        if pno < preview.page_count:
            pix = preview[pno].get_pixmap(dpi=110)
            name = os.path.join(outdir, "preview_page%d.png" % (pno + 1))
            pix.save(name)
            log.append("preview: %s" % name)
    for pno in (0, 1, 4, 8):
        if pno < preview.page_count and pno in gap_clips:
            page = preview[pno]
            pix = page.get_pixmap(dpi=260, clip=gap_clips[pno])
            name = os.path.join(outdir, "gap_out_page%d.png" % (pno + 1))
            pix.save(name)
            log.append("preview: %s" % name)
    preview.close()

    report = "\n".join(log)
    print(report)
    with open(os.path.join(outdir, "report.txt"), "w") as fh:
        fh.write(report + "\n")


if __name__ == "__main__":
    main()
