"""Monolingual DITA text feed reader: a ``dita-text`` JSONL file -> text blocks.

``dita-text`` (github.com/aREversez/dita-tools, ``packages/dita-text``) is the
one place that reads DITA -- maps, conrefs, keys, DITAVAL -- and prints the text
of a project as JSON Lines, one block of text per line. This module is the
Python side of that contract: it reads the feed and nothing else, so no DITA
parsing lives in this repository.

One line is one block::

    {"file":"topics/intro.dita","line":7,"element":"p","id":"warn","lang":"en-US","text":"Do not remove the mesh."}

``file``, ``line``, ``element`` and ``text`` are required; ``lang`` (a string or
``null``), ``id`` and ``keys`` are optional. Any other field is ignored, so a
later ``dita-text`` can add one without breaking this reader. A malformed line is
an error naming the line, never a skipped one: a feed that is silently missing
blocks would make every report built on it look cleaner than the document is.

A feed may carry a meta record, ``{"format":"dita-text","version":1}``, ``dita-text``
prints it first. It is not a block: the reader checks it and skips it wherever it
stands (concatenated feeds hold several). A ``version`` newer than ``SUPPORTED_VERSION``
is an error naming both numbers, since a breaking change to a frozen field is what bumps
it. A feed without one is still accepted: feeds written before the meta record exist.

Languages: one feed may hold several (a map that publishes a Chinese and an
English topic). ``for_language`` picks the blocks of one language and raises when
there are none, listing the languages the feed does hold, rather than returning
an empty list that reads as "nothing to report".
"""
import json
from dataclasses import dataclass

FORMAT = 'dita-text'
SUPPORTED_VERSION = 1


@dataclass(frozen=True)
class Block:
    """One record of the feed. ``file`` is relative to the DITA root, written with ``/``."""

    file: str
    line: int
    element: str
    text: str
    lang: str | None = None
    id: str | None = None
    keys: tuple[str, ...] = ()

    @property
    def meta(self):
        """What a ``TranslationUnit.meta['dita']`` carries: the parts of the record that
        are not already ``source_file``/``source_key`` (``id`` and ``keys`` only when set)."""
        out = {'element': self.element}
        if self.id is not None:
            out['id'] = self.id
        if self.keys:
            out['keys'] = list(self.keys)
        return out


def read(path):
    """Reads a feed file into its non-empty blocks, in file order.

    Raises ``ValueError`` (message starts ``path:line:``) for a line that is not a
    JSON object or lacks a required field, and for a file that holds no record at
    all -- an empty feed means ``dita-text`` read nothing, which is worth stopping
    for rather than reporting as a clean run (a meta record alone is no record).
    Blank lines are allowed.
    """
    blocks = []
    saw_record = False
    # utf-8-sig: PowerShell's ``>`` redirection writes a BOM, and the first line
    # would otherwise fail to parse with a baffling "Expecting value".
    with open(path, encoding='utf-8-sig', newline='') as f:
        for number, raw in enumerate(f, 1):
            if not raw.strip():
                continue
            block = _parse_line(raw, '%s:%d' % (path, number))
            if block is None:  # a meta record: checked, not a block
                continue
            saw_record = True
            if block.text.strip():
                blocks.append(block)
    if not saw_record:
        raise ValueError('%s: the feed holds no records (is it the output of dita-text?)' % path)
    return blocks


def for_language(blocks, lang):
    """The blocks written in ``lang``, plus the ones whose language the feed does not
    know (``lang`` is ``null``: no ``xml:lang`` anywhere and no ``--lang`` for the run,
    so the caller's choice is all there is to go by).

    A tag matches when it is the same ignoring case, or when one of the two has no
    region (``en`` asks for ``en-US`` and ``en-GB`` blocks; ``en-US`` does not match
    ``en-GB``). Raises ``ValueError`` listing the languages present when nothing matches.
    """
    wanted = _tag(lang)
    chosen = [b for b in blocks if b.lang is None or _matches(wanted, _tag(b.lang))]
    if not any(b.lang is not None for b in chosen) and any(b.lang is not None for b in blocks):
        found = sorted({b.lang for b in blocks if b.lang is not None})
        raise ValueError('the feed has no text in language %r; it contains: %s' % (lang, ', '.join(found)))
    return chosen


def _tag(lang):
    return tuple(str(lang).lower().replace('_', '-').split('-', 1))


def _matches(wanted, other):
    if wanted[0] != other[0]:
        return False
    return len(wanted) == 1 or len(other) == 1 or wanted[1] == other[1]


def _check_meta(record, where):
    if record['format'] == 'dita-pairs':
        raise ValueError('%s: this is a dita-pairs feed (the pairs of two languages), not a dita-text feed (the text '
                         'of one); a monolingual input is the output of dita-text, and a pairs feed goes to '
                         'biconvert' % where)
    if record['format'] != FORMAT:
        raise ValueError('%s: unknown feed format %r; this reader reads %r' % (where, record['format'], FORMAT))
    version = record.get('version')
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError('%s: "version" must be a whole number from 1' % where)
    if version > SUPPORTED_VERSION:
        raise ValueError('%s: the feed is dita-text version %d, this reader supports up to version %d; '
                         'update laelaps' % (where, version, SUPPORTED_VERSION))


def _parse_line(raw, where):
    try:
        record = json.loads(raw)
    except ValueError as e:
        raise ValueError('%s: not valid JSON (%s); a dita-text feed is one JSON object per line' % (where, e)) from None
    if not isinstance(record, dict):
        raise ValueError('%s: expected a JSON object, got %s' % (where, type(record).__name__))
    if 'format' in record and 'file' not in record:
        _check_meta(record, where)
        return None
    missing = [k for k in ('file', 'line', 'element', 'text') if k not in record]
    if missing:
        raise ValueError('%s: not a dita-text record, missing %s' % (where, ', '.join(missing)))
    for key in ('file', 'element', 'text'):
        if not isinstance(record[key], str):
            raise ValueError('%s: %r must be a string' % (where, key))
    line = record['line']
    if isinstance(line, bool) or not isinstance(line, int) or line < 1:
        raise ValueError('%s: "line" must be a whole number from 1' % where)
    lang = record.get('lang')
    if lang is not None and not isinstance(lang, str):
        raise ValueError('%s: "lang" must be a string or null' % where)
    ident = record.get('id')
    if ident is not None and not isinstance(ident, str):
        raise ValueError('%s: "id" must be a string' % where)
    keys = record.get('keys', [])
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        raise ValueError('%s: "keys" must be a list of strings' % where)
    return Block(file=record['file'], line=line, element=record['element'], text=record['text'],
                 lang=lang or None, id=ident, keys=tuple(keys))
