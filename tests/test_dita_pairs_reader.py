import csv
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from language_tools import align_report, api, mono
from language_tools.align.aligner import align_paragraph_pairs
from language_tools.model import ParagraphPair, TranslationUnit
from language_tools.readers import dita_pairs
from language_tools.writers import csv_writer, tmx_writer

HERE = os.path.join(os.path.dirname(__file__), 'fixtures')
PAIRS = os.path.join(HERE, 'dita_pairs', 'pairs.jsonl')
TEXT_FEED = os.path.join(HERE, 'dita_text', 'feed_with_meta.jsonl')
META = {'format': 'dita-pairs', 'version': 1, 'src': 'en-US', 'tgt': 'zh-CN'}
# PAIRS is the real output of `dita-corpus` on tests/fixtures/dita_pairs/project (an English install task with a
# keyed title, one paragraph with an id, two steps, and a topic only the English side has), not a hand-written
# imitation of it: the reader is only worth anything if it reads what the tool really prints. To make it again:
#   cd tests/fixtures/dita_pairs/project && dita-corpus --src-map en/guide.ditamap --src-root en --src-lang en-US \
#       --tgt-map zh/guide.ditamap --tgt-root zh --tgt-lang zh-CN --out ../pairs.jsonl --report ../unmatched.csv


def _feed(tmp_path, *lines, name='pairs.jsonl'):
    path = tmp_path / name
    path.write_text('\n'.join(l if isinstance(l, str) else json.dumps(l, ensure_ascii=False) for l in lines) + '\n',
                    encoding='utf-8')
    return str(path)


def _rec(by='position', flags=(), src=None, tgt=None):
    s = {'file': 'topics/a.dita', 'line': 3, 'element': 'p', 'text': 'Hello.'}
    t = {'file': 'topics/a.dita', 'line': 3, 'element': 'p', 'text': '你好。'}
    s.update(src or {})
    t.update(tgt or {})
    for side in (s, t):  # ``...`` removes a field, so that a test can leave one out
        for k in [k for k, v in side.items() if v is ...]:
            del side[k]
    rec = {'src': s, 'tgt': t, 'by': by, 'flags': list(flags)}
    return {k: v for k, v in rec.items() if v is not ...}


# ---- reading ----------------------------------------------------------------

def test_reads_the_real_feed_into_paragraph_pairs_with_where_each_came_from():
    pairs = dita_pairs.read(PAIRS)
    assert [(p.key, p.src_text, p.tgt_text) for p in pairs] == [
        ('4', 'Install Acme Solver', '安装 Acme Solver'),
        ('5', 'Install the program on your computer.', '在计算机上安装该程序。'),
        ('7', 'Close all other programs. Then start the installer.', '关闭所有其他程序。然后启动安装程序。'),
        ('9', 'Run the installer.', '运行安装程序。'),
        ('10', 'Restart the computer.', '重新启动计算机。'),
    ]
    assert {p.source_file for p in pairs} == {'topics/install.dita'}
    title, _, before = pairs[0], pairs[1], pairs[2]
    assert title.meta == {'dita': {'element': 'title', 'keys': ['product'], 'by': 'position',
                                   'tgt': {'file': 'topics/install.dita', 'line': 4, 'element': 'title', 'keys': ['product']}}}
    assert before.meta['dita']['by'] == 'id' and before.meta['dita']['id'] == 'before'
    assert before.meta['dita']['tgt'] == {'file': 'topics/install.dita', 'line': 7, 'element': 'p', 'id': 'before'}


def test_languages_come_from_the_format_record():
    assert dita_pairs.languages(PAIRS) == ('en-US', 'zh-CN')


def test_flags_are_carried_only_when_there_are_some(tmp_path):
    path = _feed(tmp_path, META, _rec(flags=['length-ratio']), _rec(src={'line': 4}))
    first, second = dita_pairs.read(path)
    assert first.meta['dita']['flags'] == ['length-ratio']
    assert 'flags' not in second.meta['dita']


def test_blank_lines_a_bom_crlf_unknown_fields_and_a_repeated_identical_format_record_are_accepted(tmp_path):
    path = tmp_path / 'pairs.jsonl'
    rec = _rec()
    rec['future'] = 'x'
    rec['src']['future'] = 1
    path.write_bytes(b'\xef\xbb\xbf' + json.dumps(META).encode() + b'\r\n\r\n   \r\n' + json.dumps(rec, ensure_ascii=False).encode('utf-8')
                     + b'\r\n' + json.dumps(META).encode() + b'\r\n' + json.dumps(_rec(src={'line': 9})).encode() + b'\r\n')
    assert [p.key for p in dita_pairs.read(str(path))] == ['3', '9']


def test_pairs_are_returned_in_the_order_of_the_file(tmp_path):
    path = _feed(tmp_path, META, _rec(src={'line': 9, 'text': 'B.'}), _rec(src={'line': 2, 'text': 'A.'}))
    assert [p.src_text for p in dita_pairs.read(path)] == ['B.', 'A.']


# ---- what it refuses --------------------------------------------------------

def test_a_dita_text_feed_is_named_as_that_and_the_command_that_makes_pairs_is_named(tmp_path):
    with pytest.raises(ValueError) as e:
        dita_pairs.read(TEXT_FEED)
    msg = str(e.value)
    assert 'dita-text' in msg and 'one language' in msg and 'dita-corpus' in msg and TEXT_FEED in msg


def test_a_feed_without_a_format_record_is_refused_since_the_languages_would_be_a_guess(tmp_path):
    path = _feed(tmp_path, _rec())
    with pytest.raises(ValueError, match=r'pairs\.jsonl:1: .*format record.*dita-corpus'):
        dita_pairs.read(path)


def test_the_format_record_must_come_before_the_first_pair(tmp_path):
    path = _feed(tmp_path, _rec(), META)
    with pytest.raises(ValueError, match=r'pairs\.jsonl:1: .*format record'):
        dita_pairs.read(path)


def test_an_unknown_format_is_refused_by_name(tmp_path):
    with pytest.raises(ValueError, match=r"unknown feed format 'tmx'.*dita-pairs"):
        dita_pairs.read(_feed(tmp_path, {'format': 'tmx', 'version': 1}, _rec()))


@pytest.mark.parametrize('version', [0, -1, True, '1', 1.5, None])
def test_a_version_that_is_not_a_whole_number_from_1_is_refused(tmp_path, version):
    with pytest.raises(ValueError, match='"version" must be a whole number from 1'):
        dita_pairs.read(_feed(tmp_path, dict(META, version=version), _rec()))


def test_a_newer_version_names_both_numbers_and_says_to_update(tmp_path):
    with pytest.raises(ValueError, match=r'version 2.*supports up to version 1.*update laelaps'):
        dita_pairs.read(_feed(tmp_path, dict(META, version=2), _rec()))


@pytest.mark.parametrize('meta, why', [
    (dict(META, src=''), '"src"'),
    (dict(META, tgt=3), '"tgt"'),
    ({'format': 'dita-pairs', 'version': 1, 'src': 'en-US'}, '"tgt"'),
    (dict(META, tgt='en-GB'), 'both sides are in en'),
])
def test_the_two_languages_must_be_there_and_must_differ(tmp_path, meta, why):
    with pytest.raises(ValueError, match=why):
        dita_pairs.read(_feed(tmp_path, meta, _rec()))


def test_a_second_format_record_for_other_languages_is_refused(tmp_path):
    path = _feed(tmp_path, META, _rec(), dict(META, tgt='ja-JP'), _rec())
    with pytest.raises(ValueError, match=r'pairs\.jsonl:3: .*other languages'):
        dita_pairs.read(path)


@pytest.mark.parametrize('line, why', [
    ('{not json', 'not valid JSON'),
    ('[1, 2]', 'expected a JSON object, got list'),
    (json.dumps({'tgt': {}, 'by': 'id'}), "missing 'src'"),
    (json.dumps(_rec(src={'file': ...})), "src: missing 'file'"),
    (json.dumps(_rec(tgt={'text': ...})), "tgt: missing 'text'"),
    (json.dumps(_rec(src={'text': 5})), "src: 'text' must be a string"),
    (json.dumps(_rec(tgt={'line': 0})), 'tgt: "line" must be a whole number from 1'),
    (json.dumps(_rec(tgt={'line': True})), 'tgt: "line" must be a whole number from 1'),
    (json.dumps(_rec(src={'id': 4})), 'src: "id" must be a string'),
    (json.dumps(_rec(src={'keys': 'product'})), 'src: "keys" must be a list of strings'),
    (json.dumps(_rec(by='fuzzy')), '"by" must be "id" or "position"'),
    (json.dumps(_rec(by=...)), "missing 'by'"),
    (json.dumps(_rec(flags=[1])), '"flags" must be a list of strings'),
])
def test_a_malformed_pair_is_an_error_naming_the_line_never_a_skipped_one(tmp_path, line, why):
    path = _feed(tmp_path, META, _rec(), line)
    with pytest.raises(ValueError, match=r'pairs\.jsonl:3: .*' + why):
        dita_pairs.read(path)


def test_a_feed_with_no_pairs_is_an_error_that_points_at_the_report(tmp_path):
    with pytest.raises(ValueError, match=r'holds no pairs.*report'):
        dita_pairs.read(_feed(tmp_path, META))


# ---- the languages the caller names -----------------------------------------

def test_the_callers_languages_may_differ_in_region_from_the_feeds():
    assert len(dita_pairs.read(PAIRS, src_lang='en', tgt_lang='zh')) == 5
    assert len(dita_pairs.read(PAIRS, src_lang='en-GB', tgt_lang='zh_TW')) == 5


def test_sides_given_the_wrong_way_round_are_named_as_that():
    with pytest.raises(ValueError, match=r'swapped.*feed says the source is en-US and the target zh-CN'):
        dita_pairs.read(PAIRS, src_lang='zh-CN', tgt_lang='en-US')


def test_another_language_than_the_feeds_is_named_with_both():
    with pytest.raises(ValueError, match=r"--src fr.*feed's source language is en-US"):
        dita_pairs.read(PAIRS, src_lang='fr', tgt_lang='zh-CN')
    with pytest.raises(ValueError, match=r"--tgt ja.*feed's target language is zh-CN"):
        dita_pairs.read(PAIRS, src_lang='en-US', tgt_lang='ja')


# ---- what the rest of the pipeline does with it -----------------------------

def test_a_paragraph_pair_without_source_file_or_meta_is_what_it_always_was():
    p = ParagraphPair('1', 'a', 'b')
    assert p.source_file is None and p.meta == {}
    assert ParagraphPair('1', 'a', 'b').meta is not p.meta


def test_the_aligner_gives_each_unit_the_origin_of_its_pair_and_its_own_copy_of_the_meta():
    pair = ParagraphPair('7', 'Close it. Then open it.', '关闭它。然后打开它。', source_file='topics/a.dita',
                         meta={'dita': {'element': 'p', 'by': 'id'}})
    units, _ = align_paragraph_pairs([pair], 'en-US', 'zh-CN', source_file='pairs.jsonl')
    assert len(units) == 2
    assert {(u.source_file, u.source_key) for u in units} == {('topics/a.dita', '7')}
    assert all(u.meta['dita'] == {'element': 'p', 'by': 'id'} for u in units)
    units[0].meta['dita']['by'] = 'changed'
    assert units[1].meta['dita']['by'] == 'id' and pair.meta['dita']['by'] == 'id'
    assert 'align_move' in units[0].meta, 'the aligner still writes its own fields'


def test_other_readers_pairs_still_get_the_file_the_caller_names():
    units, _ = align_paragraph_pairs([ParagraphPair('1', 'Hello.', '你好。')], 'en-US', 'zh-CN', source_file='x.docx')
    assert units[0].source_file == 'x.docx' and 'dita' not in units[0].meta


def test_the_languages_of_a_feed_are_not_needed_on_the_command_line_and_each_pair_is_aligned_inside_itself():
    units = align_report.run(PAIRS, None, None)
    sentences = [(u.src_text, u.tgt_text) for u in units]
    assert len(units) == 6, 'five pairs, one of them two sentences long'
    assert ('Close all other programs.', '关闭所有其他程序。') in sentences
    assert ('Then start the installer.', '然后启动安装程序。') in sentences
    before = [u for u in units if u.source_key == '7']
    assert len(before) == 2 and {u.meta['dita']['by'] for u in before} == {'id'}
    assert {u.source_file for u in units} == {'topics/install.dita'}


def test_convert_writes_the_corpus_formats_from_a_feed_with_no_languages_given(tmp_path):
    out = str(tmp_path / 'corpus')
    result = api.convert(PAIRS, out, formats=('tmx', 'csv', 'sdltm'))
    assert result['units'] == 6 and result['written']['tmx'] == 6
    tmx = (tmp_path / 'corpus.tmx').read_text(encoding='utf-8')
    assert 'srclang="en-US"' in tmx and '关闭所有其他程序。' in tmx
    assert (tmp_path / 'corpus.sdltm').exists() and (tmp_path / 'corpus.csv').exists()


def test_convert_refuses_sides_the_wrong_way_round(tmp_path):
    with pytest.raises(ValueError, match='swapped'):
        api.convert(PAIRS, str(tmp_path / 'corpus'), src_lang='zh-CN', tgt_lang='en-US', formats=('tmx',))


def test_convert_never_overwrites_the_file_it_reads(tmp_path):
    feed = str(tmp_path / 'pairs.jsonl')
    shutil.copy(PAIRS, feed)
    before = open(feed, 'rb').read()
    with pytest.raises(ValueError, match='overwrite'):
        api.convert(feed, str(tmp_path / 'pairs'), formats=('jsonl',))
    assert open(feed, 'rb').read() == before


_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _biconvert(*args):
    # encoding pinned: the cli forces UTF-8 on its own streams (see test_cli.py).
    r = subprocess.run([sys.executable, '-m', 'language_tools.cli', *args], capture_output=True, text=True,
                       encoding='utf-8', env=dict(os.environ, PYTHONPATH=_REPO_ROOT))
    return r.returncode, r.stdout, r.stderr


def test_biconvert_takes_a_feed_without_src_and_tgt(tmp_path):
    code, out, err = _biconvert(PAIRS, '-o', str(tmp_path / 'corpus'))
    assert code == 0, err
    assert 'Units=6' in out
    assert sorted(p.name for p in tmp_path.iterdir()) == ['corpus.csv', 'corpus.sdltm', 'corpus.tmx']


def test_biconvert_says_swapped_in_one_line_and_exits_1(tmp_path):
    code, _out, err = _biconvert(PAIRS, '-o', str(tmp_path / 'corpus'), '--src', 'zh-CN', '--tgt', 'en-US')
    assert code == 1
    assert err.startswith('error: ') and 'swapped' in err and 'Traceback' not in err
    assert list(tmp_path.iterdir()) == []


def test_the_monolingual_reader_names_a_pairs_feed_as_that():
    with pytest.raises(ValueError, match=r'dita-pairs.*two languages.*biconvert'):
        mono.read_source(PAIRS, 'en-US', 'zh-CN')


# ---- what a dita pair keeps in the files that are written --------------------

def test_tmx_csv_and_qa_keep_where_each_pair_came_from(tmp_path):
    feed = _feed(tmp_path, META, _rec(flags=['keys-differ', 'numbers-differ'],
                                      src={'file': 'topics/a&b.dita', 'line': 3}, tgt={'line': 9}))
    out = str(tmp_path / 'corpus')
    api.convert(feed, out, formats=('tmx', 'csv'), qa=True)

    tu = ET.parse(out + '.tmx').find('body/tu')
    assert [(p.get('type'), p.text) for p in tu.findall('prop')] == [
        ('x-dita-source', 'topics/a&b.dita:3'), ('x-dita-target', 'topics/a.dita:9'), ('x-dita-by', 'position'),
        ('x-dita-flag', 'keys-differ'), ('x-dita-flag', 'numbers-differ')]
    assert len(tu.findall('tuv')) == 2

    with open(out + '.csv', encoding='utf-8-sig', newline='') as f:
        header, row = list(csv.reader(f))
    got = dict(zip(header, row))
    assert [got[k] for k in ('source_file', 'source_line', 'target_file', 'target_line', 'paired_by', 'dita_flags')] == [
        'topics/a&b.dita', '3', 'topics/a.dita', '9', 'position', 'keys-differ;numbers-differ']
    # keys-differ is the flag QA cannot find for itself; numbers-differ is left to its own number check, which
    # finds nothing wrong in this pair.
    assert got['issues'] == '两侧引用的键不同(KEYS_DIFFER)'


def test_a_source_without_dita_pairs_has_no_dita_columns_or_props(tmp_path):
    units = [TranslationUnit('en-US', 'zh-CN', 'Hello.', '你好。', meta={'dita': {'element': 'p'}})]
    csv_writer.write(str(tmp_path / 'a.csv'), units)
    tmx_writer.write(str(tmp_path / 'a.tmx'), units, 'en-US', 'zh-CN')
    assert (tmp_path / 'a.csv').read_text(encoding='utf-8-sig').splitlines()[0] == 'No,EN,ZH'
    assert '<prop' not in (tmp_path / 'a.tmx').read_text(encoding='utf-8')
