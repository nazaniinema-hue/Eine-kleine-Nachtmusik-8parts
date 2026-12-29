# Eine kleine Nachtmusik KV. 525 - I. Allegro (8-part score)

Rebuild of the Bronsheim wind-ensemble score with only the upper eight
staves kept: flutes 1-2, oboes 1-2, bassoons 1-2, clarinets 1-2.
Bass horns, horns and string bass are removed, the transcription credit
carries the new name, and the publisher line and the
"MOZART FOR WIND ENSEMBLE" subtitle are gone.

The engraving itself is untouched: `tools/rebuild_score.py` only covers
the lower staves with white, trims the barlines and edits the credit
text, so the music stays vector and at its original size.

The build runs in GitHub Actions (`.github/workflows/build-score.yml`);
the finished PDF and a build report are published on the `score-pdf`
branch:

    out/Eine_kleine_Nachtmusik_8-part.pdf
    out/report.txt

To build it elsewhere:

    pip install pymupdf
    python tools/rebuild_score.py source/mini_Eine_kleine_Nachtmusik_Ens.pdf out/Eine_kleine_Nachtmusik_8-part.pdf

`source/` is fetched by the workflow, so it is not stored in the repository.
