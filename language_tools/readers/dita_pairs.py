"""Bilingual DITA pairs feed: a ``dita-corpus`` JSONL file -> ``ParagraphPair`` list.

``dita-corpus`` (github.com/aREversez/dita-tools, ``packages/dita-corpus``) reads the
two language versions of a DITA project with ``dita-text`` and pairs their blocks of
text: files by path, blocks by ``@id`` where both sides have the same one, by position
where both have the same elements in the same order between two ids, and nothing else.
This module is the Python side of that contract: it reads the pairs and nothing else, so
no DITA parsing and no pairing logic live in this repository. Each pair is one block of
text on each side; the sentence alignment inside it is ``align_paragraph_pairs``'s job,
and it never crosses a pair, exactly as it never crosses a paragraph of a .docx.

The first line is a format record that names the two languages::

    {"format":"dita-pairs","version":1,"src":"en-US","tgt":"zh-CN"}

Every line after it is one pair::

    {"src":{"file":"topics/a.dita","line":7,"element":"p","id":"before","text":"Close it."},
     "tgt":{"file":"topics/a.dita","line":7,"element":"p","id":"before","text":"关闭它。"},
     "by":"id","flags":[]}

``file``, ``line``, ``element`` and ``text`` of each side and ``by`` (``"id"`` or
``"position"``) are required; ``id``, ``keys`` and ``flags`` are optional. Any other field
is ignored, so a later ``dita-corpus`` can add one without breaking this reader. A
malformed line is an error naming the line, never a skipped one: a feed that is silently
missing pairs would make a corpus look more complete than it is.

The format record is required, and it must come first. It is the only place the languages
are written, so a feed without one cannot be told from its swapped twin: that is refused,
not guessed. A ``version`` newer than ``SUPPORTED_VERSION`` is an error naming both
numbers. The languages the caller names (``--src`` / ``--tgt``) are checked against the
record, region aside, and sides the wrong way round are named as that.

A pair carries where it came from: ``source_file`` is the topic, ``key`` the line of the
source block, and ``meta['dita']`` the source block's ``element`` (and ``id`` / ``keys``
when it has them), how the pair was made (``by``), its ``flags`` when there are any, and
the target block's own place (``tgt``: ``file``, ``line``, ``element``, and ``id`` /
``keys`` when it has them). ``by == 'position'`` is the less certain of the two.
"""
import json

from language_tools.model import ParagraphPair

FORMAT = 'dita-pairs'
SUPPORTED_VERSION = 1
_TEXT_FORMAT = 'dita-text'


def read(path, src_lang=None, tgt_lang=None):
    """Reads a pairs feed into ``ParagraphPair`` objects, in file order.

    ``src_lang`` / ``tgt_lang``, when given, are checked against the feed's own
    (``ValueError`` when they differ); they never change what is read.

    Raises ``ValueError`` (message starts ``path:line:``) for a first record that is not
    a format record, a line that is not a JSON object or lacks a required field, a second
    format record for other languages, and a feed with no pair at all: an empty feed means
    nothing could be paired, which is worth stopping for rather than writing an empty
    corpus. Blank lines and a byte order mark are allowed.
    """
    pairs = []
    feed_src = feed_tgt = None
    with open(path, encoding='utf-8-sig', newline='') as f:
        for number, raw in enumerate(f, 1):
            if not raw.strip():
                continue
            where = '%s:%d' % (path, number)
            record = _load(raw, where)
            if 'format' in record and 'by' not in record:
                langs = _check_meta(record, where)
                if feed_src is None:
                    feed_src, feed_tgt = langs
                elif langs != (feed_src, feed_tgt):
                    raise ValueError('%s: this format record is for other languages (%s to %s) than the first one '
                                     '(%s to %s); feeds of different language pairs cannot be joined into one file'
                                     % (where, langs[0], langs[1], feed_src, feed_tgt))
                continue
            if feed_src is None:
                raise ValueError('%s: the first record must be the format record '
                                 '{"format":"dita-pairs",...} that names the two languages; this is not the output '
                                 'of dita-corpus, or it is from a version that did not write one' % where)
            pairs.append(_pair(record, where))
    if feed_src is None or not pairs:
        raise ValueError('%s: the feed holds no pairs (nothing could be paired: see the report of dita-corpus)' % path
                         if feed_src is not None else
                         '%s: the feed is empty (is it the output of dita-corpus?)' % path)
    _check_requested(path, feed_src, feed_tgt, src_lang, tgt_lang)
    return pairs


def languages(path):
    """The ``(src, tgt)`` the feed's format record names. Reads only up to that record."""
    with open(path, encoding='utf-8-sig', newline='') as f:
        for number, raw in enumerate(f, 1):
            if not raw.strip():
                continue
            where = '%s:%d' % (path, number)
            record = _load(raw, where)
            if 'format' in record and 'by' not in record:
                return _check_meta(record, where)
            raise ValueError('%s: the first record must be the format record '
                             '{"format":"dita-pairs",...} that names the two languages; this is not the output '
                             'of dita-corpus, or it is from a version that did not write one' % where)
    raise ValueError('%s: the feed is empty (is it the output of dita-corpus?)' % path)


def _primary(tag):
    return str(tag).lower().replace('_', '-').split('-', 1)[0]


def _check_requested(path, feed_src, feed_tgt, src_lang, tgt_lang):
    if src_lang and tgt_lang and _primary(src_lang) == _primary(feed_tgt) and _primary(tgt_lang) == _primary(feed_src):
        raise ValueError('%s: the sides look swapped: --src %s and --tgt %s, but the feed says the source is %s '
                         'and the target %s' % (path, src_lang, tgt_lang, feed_src, feed_tgt))
    for flag, given, own, name in (('--src', src_lang, feed_src, 'source'), ('--tgt', tgt_lang, feed_tgt, 'target')):
        if given and _primary(given) != _primary(own):
            raise ValueError("%s: %s %s, but the feed's %s language is %s" % (path, flag, given, name, own))


def _load(raw, where):
    try:
        record = json.loads(raw)
    except ValueError as e:
        raise ValueError('%s: not valid JSON (%s); a dita-pairs feed is one JSON object per line' % (where, e)) from None
    if not isinstance(record, dict):
        raise ValueError('%s: expected a JSON object, got %s' % (where, type(record).__name__))
    return record


def _check_meta(record, where):
    if record['format'] == _TEXT_FORMAT:
        raise ValueError('%s: this is a dita-text feed (the text of one language); biconvert needs the output of '
                         'dita-corpus, which pairs the text of two' % where)
    if record['format'] != FORMAT:
        raise ValueError('%s: unknown feed format %r; this reader reads %r' % (where, record['format'], FORMAT))
    version = record.get('version')
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError('%s: "version" must be a whole number from 1' % where)
    if version > SUPPORTED_VERSION:
        raise ValueError('%s: the feed is dita-pairs version %d, this reader supports up to version %d; '
                         'update laelaps' % (where, version, SUPPORTED_VERSION))
    for key in ('src', 'tgt'):
        value = record.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError('%s: "%s" must be a language code, such as en-US' % (where, key))
    src, tgt = record['src'].strip(), record['tgt'].strip()
    if _primary(src) == _primary(tgt):
        raise ValueError('%s: both sides are in %s (%s and %s); a pair of the same language is no translation'
                         % (where, _primary(src), src, tgt))
    return src, tgt


def _side(record, name, where):
    side = record[name]
    if not isinstance(side, dict):
        raise ValueError('%s: %r must be an object' % (where, name))
    missing = [k for k in ('file', 'line', 'element', 'text') if k not in side]
    if missing:
        raise ValueError('%s: %s: missing %s' % (where, name, ', '.join(repr(k) for k in missing)))
    for key in ('file', 'element', 'text'):
        if not isinstance(side[key], str):
            raise ValueError('%s: %s: %r must be a string' % (where, name, key))
    line = side['line']
    if isinstance(line, bool) or not isinstance(line, int) or line < 1:
        raise ValueError('%s: %s: "line" must be a whole number from 1' % (where, name))
    ident = side.get('id')
    if ident is not None and not isinstance(ident, str):
        raise ValueError('%s: %s: "id" must be a string' % (where, name))
    keys = side.get('keys', [])
    if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
        raise ValueError('%s: %s: "keys" must be a list of strings' % (where, name))
    return side


def _origin(side):
    """The parts of a side that ``source_file`` / ``key`` do not already say."""
    out = {'element': side['element']}
    if side.get('id') is not None:
        out['id'] = side['id']
    if side.get('keys'):
        out['keys'] = list(side['keys'])
    return out


def _pair(record, where):
    missing = [k for k in ('src', 'tgt', 'by') if k not in record]
    if missing:
        raise ValueError('%s: not a dita-pairs record, missing %s' % (where, ', '.join(repr(k) for k in missing)))
    src = _side(record, 'src', where)
    tgt = _side(record, 'tgt', where)
    if record['by'] not in ('id', 'position'):
        raise ValueError('%s: "by" must be "id" or "position", got %r' % (where, record['by']))
    flags = record.get('flags', [])
    if not isinstance(flags, list) or not all(isinstance(f, str) for f in flags):
        raise ValueError('%s: "flags" must be a list of strings' % where)

    dita = _origin(src)
    dita['by'] = record['by']
    if flags:
        dita['flags'] = list(flags)
    dita['tgt'] = dict(_origin(tgt), file=tgt['file'], line=tgt['line'])
    return ParagraphPair(key=str(src['line']), src_text=src['text'], tgt_text=tgt['text'],
                         source_file=src['file'], meta={'dita': dita})
