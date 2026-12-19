"""Gale-Church-style sentence aligner.

Architectural invariant (see DESIGN.md section 2): the DP alignment MUST
NOT cross ``ParagraphPair`` boundaries. Each pair's source/target sentence
lists are aligned independently; ``_align_sentences`` never sees sentences
from more than one pair in a single call. The one thing shared across pairs
is the global length ratio ``R`` used to normalize the cost function -- that
is a single scalar computed once, not shared DP state, and does not let the
DP path jump between pairs. ``tests/test_align_boundary.py`` asserts this
directly by constructing a case where crossing the boundary would produce a
cheaper (but wrong) alignment, and confirming the aligner doesn't take it.
"""
import copy
import math

from language_tools.align.repair import NULL_REPAIRER
from language_tools.align.splitters import nolen, pick_splitter
from language_tools.model import ParagraphPair, TranslationUnit

MATCHES = [(1, 1), (2, 1), (1, 2), (2, 2), (3, 2), (2, 3), (1, 3), (3, 1), (3, 3), (1, 0), (0, 1)]
INF = float('inf')

# Human-readable (Chinese) label per align_move value (see
# align_paragraph_pairs() below, which sets meta['align_move'] to one of
# these codes) -- colocated with MATCHES rather than in align_report.py
# or csv_writer.py so there's exactly one place that needs updating if a
# new move shape is ever added, and so csv_writer.py (which needs this
# for exporting alignment diagnostics) doesn't have to import
# align_report.py, which would create a cycle (align_report.py imports
# api.py, which imports csv_writer.py). Kept exhaustive against MATCHES,
# not a best-effort guess -- see test_align_report.py's
# test_move_labels_cover_every_move_aligner_can_actually_produce for the
# guard that keeps it that way.
MOVE_LABELS = {
    '1:1': '一一对应',
    '2:1': '合并（2→1）',
    '1:2': '拆分（1→2）',
    '2:2': '合并+拆分（2→2）',
    '3:2': '合并+拆分（3→2）',
    '2:3': '合并+拆分（2→3）',
    '1:3': '拆分（1→3）',
    '3:1': '合并（3→1）',
    '3:3': '合并+拆分（3→3）',
    '1:0': '跳过（原文无对应）',
    '0:1': '跳过（译文无对应）',
}


def move_label(move_code):
    return MOVE_LABELS.get(move_code, move_code)

# GAP is deliberately large relative to typical MP-scale costs (~2-6), so
# in practice (1,0)/(0,1) only fire when NO other move can possibly connect
# the DP endpoints -- i.e. when one side of the pair has zero sentences
# after splitting. It will not realistically get chosen over a bad-but-
# possible merge for a single untranslated sentence buried among several
# translated ones (confirmed: merging costs ~5, a lone gap costs 60). That
# would need GAP recalibrated against real cost distributions, which is a
# separate, more invasive tuning decision -- not bundled into this fix.
#
# What this fix DOES address, confirmed by reverting and reproducing:
# before adding (1,0)/(0,1), a ParagraphPair where one side splits to zero
# sentences (e.g. an empty string) had no reachable DP path to (n, m) at
# all, and _align_sentences silently returned [] -- the whole pair's
# content vanished with no warning. The current shipped readers all filter
# one-sided-empty rows before calling the aligner (see e.g. _rowreader.py's
# "missing" warning), so this isn't known to be reachable through the
# normal pipeline today -- this is a defense-in-depth fix to the aligner's
# own API contract, not a fix for an actively manifesting pipeline bug.


def _align_sentences(e, z, join_src, join_tgt, R, S2, MP, MP0, GAP):
    """DP-align one pair's sentence lists. Never called across pair boundaries."""
    n, m = len(e), len(z)

    def cost(en_g, zh_g):
        if not en_g or not zh_g:
            return GAP
        le = sum(nolen(s) for s in en_g)
        lc = sum(nolen(s) for s in zh_g)
        if le == 0 or lc == 0:
            return GAP
        exp = le / R
        zscore = (lc - exp) / math.sqrt(max(exp * S2, 1.0))
        pen = 0.5 * zscore * zscore
        pen += MP * ((len(en_g) - 1) + (len(zh_g) - 1))
        if (len(en_g), len(zh_g)) != (1, 1):
            pen += MP0
        return pen

    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    bt = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for i in range(n + 1):
        for j in range(m + 1):
            if dp[i][j] == INF:
                continue
            for di, dj in MATCHES:
                ni, nj = i + di, j + dj
                if ni > n or nj > m:
                    continue
                c = cost(e[i:ni], z[j:nj])
                if c != INF and dp[i][j] + c < dp[ni][nj]:
                    dp[ni][nj] = dp[i][j] + c
                    bt[ni][nj] = (i, j)
    if dp[n][m] == INF:
        return []
    res, i, j = [], n, m
    while (i, j) != (0, 0):
        pi, pj = bt[i][j]
        move = (i - pi, j - pj)
        res.append((join_src.join(e[pi:i]), join_tgt.join(z[pj:j]), cost(e[pi:i], z[pj:j]), move))
        i, j = pi, pj
    res.reverse()
    return res


def align_paragraph_pairs(pairs, src_lang, tgt_lang, repairer=NULL_REPAIRER,
                           S2=0.8, MP=2.5, MP0=2.0, GAP=60.0, source_file=None):
    """list[ParagraphPair] -> (list[TranslationUnit], length_ratio).

    ``repairer`` is a ``align.repair.Repairer`` (defaults to a no-op one).

    ``ParagraphPair.key`` is diagnostic metadata only (surfaced on the
    resulting TranslationUnit.source_key for warnings/QA), not required to
    be unique -- split results are kept positionally paired with their
    source ``ParagraphPair``, not looked up by key. An earlier version
    used ``{p.key: ...}`` as an intermediate dict, which would silently
    drop/corrupt content for any two pairs sharing a key (each shipped
    reader happens to always produce unique keys today, so this wasn't
    reachable through the normal pipeline, but it's a real trap for
    anyone constructing ParagraphPair lists directly against this API).
    """
    sample_src = next((p.src_text for p in pairs if p.src_text), '')
    sample_tgt = next((p.tgt_text for p in pairs if p.tgt_text), '')
    split_src, join_src, lang_tag_src = pick_splitter(src_lang, sample_src, 'src')
    split_tgt, join_tgt, lang_tag_tgt = pick_splitter(tgt_lang, sample_tgt, 'tgt')
    repair_src = repairer.for_lang(lang_tag_src)
    repair_tgt = repairer.for_lang(lang_tag_tgt)

    split_pairs = [(p, split_src(p.src_text, repair_src), split_tgt(p.tgt_text, repair_tgt))
                   for p in pairs]
    src_len = sum(nolen(s) for _, e, _ in split_pairs for s in e)
    tgt_len = sum(nolen(s) for _, _, z in split_pairs for s in z)
    R = src_len / max(tgt_len, 1)

    units = []
    for pair, e, z in split_pairs:
        for src_text, tgt_text, align_cost, move in _align_sentences(e, z, join_src, join_tgt, R, S2, MP, MP0, GAP):
            move_src, move_tgt = move
            units.append(TranslationUnit(
                src_lang=src_lang, tgt_lang=tgt_lang,
                src_text=src_text, tgt_text=tgt_text,
                source_file=pair.source_file or source_file, source_key=pair.key,
                meta={
                    **copy.deepcopy(pair.meta),
                    'alignment_cost': round(align_cost, 4),
                    # e.g. '2:1' (two src sentences merged into one tgt
                    # sentence), '1:1' (the common case), '1:0'/'0:1' (a
                    # GAP move -- one side had no corresponding sentence
                    # at all, not just a short/empty one). Kept as a
                    # display-ready string here rather than the raw
                    # (int, int) tuple since every consumer so far
                    # (align_report's summary, the alignment_check GUI
                    # table) wants it as text, not as numbers to compute
                    # on further.
                    'align_move': '%d:%d' % move,
                    'align_gap': move_src == 0 or move_tgt == 0,
                },
            ))
    return units, R
