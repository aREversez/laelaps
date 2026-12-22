"""Write a TMX 1.4 interchange file."""
import datetime

from language_tools.writers.sdltm_writer import esc, normalize_ts


def _seg_body(unit_text, unit_markup):
    """Build the inside of a <seg>...</seg> element.

    When ``unit_markup`` is None (the common case -- text-only TUs from
    docx/xlsx/csv inputs and from corpus readers whose <seg> had no
    inline tags), this is just the escaped plain text -- unchanged from
    pre-markup behavior. When markup is present (TMX input whose <seg>
    contained <bpt>/<ept>/<ph>/...), each tag fragment is written out
    verbatim and each text node is escaped -- so a TMX round-tripped
    through this writer preserves its inline structure losslessly instead
    of collapsing it back to plain text. The visible-text round-trip
    (escaping only, no markup) is still covered by the existing
    ``test_tmx_reader_round_trips_text_and_lang`` test.
    """
    if not unit_markup:
        return esc(unit_text)
    parts = []
    for node in unit_markup:
        if node.kind == 'text':
            parts.append(esc(node.content))
        else:  # 'tag' -- already an XML fragment from the source TMX, escape
            # nothing: it's already valid XML, just echo it back.
            parts.append(node.content)
    return ''.join(parts)


def _dita_props(unit):
    """The <prop>s that say where a unit of a ``dita-corpus`` feed came from; empty for any other unit."""
    dita = unit.meta.get('dita', {})
    if 'by' not in dita:
        return []
    tgt = dita['tgt']
    return [('x-dita-source', '%s:%s' % (unit.source_file, unit.source_key)),
            ('x-dita-target', '%s:%s' % (tgt['file'], tgt['line'])),
            ('x-dita-by', dita['by'])] + [('x-dita-flag', flag) for flag in dita.get('flags', [])]


def write(path, units, src_lang, tgt_lang):
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    # newline='\n': without it Python translates every '\n' to os.linesep on
    # write, so on Windows a segment containing a literal '\r\n' becomes
    # '\r\r\n' in the file, which ET.parse then normalizes to two newlines --
    # the text mutates on round-trip. LF-only output keeps the file
    # byte-identical across platforms and stops embedded newlines doubling.
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        n = 0
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<tmx version="1.4">\n')
        f.write('  <header creationtool="laelaps" creationtoolversion="1.0" o-tmf="SDLTM" '
                'adminlang="en-US" srclang="%s" datatype="unknown" segtype="sentence" '
                'creationdate="%s" creationid="laelaps"/>\n  <body>\n' % (src_lang, stamp))
        for u in units:
            src_text, tgt_text = u.src_text.strip(), u.tgt_text.strip()
            if not src_text or not tgt_text:
                continue
            created = normalize_ts(getattr(u, 'created_at', None), '%Y%m%dT%H%M%SZ', stamp)
            # changedate is only meaningful when the unit actually carries a
            # modification stamp; omitting it (rather than echoing creation)
            # keeps "no known modified_at" distinguishable downstream, e.g.
            # stats aging routes such TUs to the 'unknown' bucket.
            attrs = 'creationdate="%s"' % created
            if getattr(u, 'modified_at', None):
                attrs += ' changedate="%s"' % normalize_ts(
                    u.modified_at, '%Y%m%dT%H%M%SZ', created)
            f.write('    <tu %s creationid="laelaps">\n' % attrs)
            for kind, value in _dita_props(u):
                f.write('      <prop type="%s">%s</prop>\n' % (kind, esc(value)))
            f.write('      <tuv xml:lang="%s"><seg>%s</seg></tuv>\n'
                    % (src_lang, _seg_body(src_text, getattr(u, 'src_markup', None))))
            f.write('      <tuv xml:lang="%s"><seg>%s</seg></tuv>\n'
                    % (tgt_lang, _seg_body(tgt_text, getattr(u, 'tgt_markup', None))))
            f.write('    </tu>\n')
            n += 1
        f.write('  </body>\n</tmx>\n')
    return n
