import json
import os

import pytest

from language_tools import mono
from language_tools.readers_mono import dita_text

FEED = os.path.join(os.path.dirname(__file__), 'fixtures', 'dita_text', 'feed.jsonl')
FEED_META = os.path.join(os.path.dirname(__file__), 'fixtures', 'dita_text', 'feed_with_meta.jsonl')
META = {'format': 'dita-text', 'version': 1}
# FEED is the real output of `dita-text --map guide.ditamap` on a two-topic project (an English
# topic with a key, a conref-free list and a codeblock, and a Chinese task), not a hand-written
# imitation of it: the reader is only worth anything if it reads what the tool really prints.


def _feed(tmp_path, *lines, name='feed.jsonl'):
    path = tmp_path / name
    path.write_text('\n'.join(l if isinstance(l, str) else json.dumps(l) for l in lines) + '\n', encoding='utf-8')
    return str(path)


def _rec(**fields):
    rec = {'file': 'topics/a.dita', 'line': 1, 'element': 'p', 'lang': 'en-US', 'text': 'Text.'}
    rec.update(fields)
    return {k: v for k, v in rec.items() if v is not ...}


# ---- reading ----------------------------------------------------------------

def test_reads_the_real_feed_in_file_order_with_every_field():
    blocks = dita_text.read(FEED)
    assert [(b.file, b.line, b.element, b.lang) for b in blocks] == [
        ('topics/intro.dita', 4, 'title', 'en-US'),
        ('topics/intro.dita', 5, 'shortdesc', 'en-US'),
        ('topics/intro.dita', 7, 'p', 'en-US'),
        ('topics/intro.dita', 8, 'li', 'en-US'),
        ('topics/intro.dita', 8, 'li', 'en-US'),
        ('topics/mesh.dita', 4, 'title', 'zh-CN'),
        ('topics/mesh.dita', 5, 'cmd', 'zh-CN'),
    ]
    title, _, warn = blocks[0], blocks[1], blocks[2]
    assert title.text == 'About Acme Solver' and title.keys == ('product',) and title.id is None
    assert warn.id == 'warn' and warn.keys == ()
    assert blocks[6].text == '单击网格。'


def test_block_meta_carries_element_and_only_the_optional_fields_that_are_set():
    title, _, warn = dita_text.read(FEED)[:3]
    assert title.meta == {'element': 'title', 'keys': ['product']}
    assert warn.meta == {'element': 'p', 'id': 'warn'}


def test_blank_lines_a_bom_and_unknown_fields_are_accepted(tmp_path):
    path = tmp_path / 'feed.jsonl'
    path.write_bytes(b'\xef\xbb\xbf' + json.dumps(_rec(future='x')).encode() + b'\n\n   \n'
                     + json.dumps(_rec(line=2)).encode() + b'\r\n')
    assert [b.line for b in dita_text.read(str(path))] == [1, 2]


def test_null_language_is_kept_as_unknown_and_empty_lang_too(tmp_path):
    blocks = dita_text.read(_feed(tmp_path, _rec(lang=None), _rec(lang='')))
    assert [b.lang for b in blocks] == [None, None]


def test_blocks_without_text_are_dropped_but_do_not_make_the_feed_empty(tmp_path):
    assert dita_text.read(_feed(tmp_path, _rec(text='   '), _rec(text='Kept.', line=2))) == [
        dita_text.Block('topics/a.dita', 2, 'p', 'Kept.', 'en-US')]
    assert dita_text.read(_feed(tmp_path, _rec(text='  '))) == []


@pytest.mark.parametrize('content', ['', '\n\n   \n'])
def test_a_feed_with_no_records_is_an_error_not_a_clean_run(tmp_path, content):
    path = tmp_path / 'feed.jsonl'
    path.write_text(content, encoding='utf-8')
    with pytest.raises(ValueError, match='no records'):
        dita_text.read(str(path))


@pytest.mark.parametrize('bad, message', [
    ('{not json', 'not valid JSON'),
    ('[1, 2]', 'expected a JSON object'),
    (json.dumps({'src': 'Hello', 'tgt': '你好'}), 'missing file, line, element, text'),
    (json.dumps(_rec(line=0)), '"line"'),
    (json.dumps(_rec(line='3')), '"line"'),
    (json.dumps(_rec(line=True)), '"line"'),
    (json.dumps(_rec(text=5)), "'text' must be a string"),
    (json.dumps(_rec(lang=5)), '"lang"'),
    (json.dumps(_rec(id=5)), '"id"'),
    (json.dumps(_rec(keys='product')), '"keys"'),
    (json.dumps(_rec(keys=[1])), '"keys"'),
])
def test_a_bad_line_is_an_error_naming_its_file_and_line_number(tmp_path, bad, message):
    path = _feed(tmp_path, _rec(), bad)
    with pytest.raises(ValueError) as e:
        dita_text.read(path)
    assert '%s:2:' % path in str(e.value) and message in str(e.value)


def test_a_training_data_jsonl_is_recognised_as_not_a_feed(tmp_path):
    # the jsonl that `biconvert --to jsonl` writes shares the extension
    path = _feed(tmp_path, {'src_lang': 'en-US', 'tgt_lang': 'zh-CN', 'src': 'Hello', 'tgt': '你好'})
    with pytest.raises(ValueError, match='not a dita-text record'):
        dita_text.read(path)


# ---- meta record ------------------------------------------------------------

def test_a_meta_record_is_skipped_and_the_blocks_are_the_same_as_without_it():
    assert dita_text.read(FEED_META) == dita_text.read(FEED)


def test_a_meta_record_in_the_middle_is_skipped_too(tmp_path):
    # concatenated feeds (`cat a.jsonl b.jsonl`) carry one meta record per part
    blocks = dita_text.read(_feed(tmp_path, META, _rec(), META, _rec(line=2)))
    assert [b.line for b in blocks] == [1, 2]


def test_a_feed_without_a_meta_record_is_still_accepted(tmp_path):
    assert len(dita_text.read(_feed(tmp_path, _rec()))) == 1


def test_a_meta_record_alone_is_still_an_empty_feed(tmp_path):
    with pytest.raises(ValueError, match='no records'):
        dita_text.read(_feed(tmp_path, META))


def test_a_newer_version_is_an_error_naming_both_versions(tmp_path):
    path = _feed(tmp_path, {'format': 'dita-text', 'version': 2}, _rec())
    with pytest.raises(ValueError) as e:
        dita_text.read(path)
    assert '%s:1:' % path in str(e.value) and 'version 2' in str(e.value) and 'version 1' in str(e.value)


def test_a_meta_record_with_another_format_is_an_error_not_skipped(tmp_path):
    path = _feed(tmp_path, _rec(), {'format': 'something-else', 'version': 1})
    with pytest.raises(ValueError) as e:
        dita_text.read(path)
    assert '%s:2:' % path in str(e.value) and 'something-else' in str(e.value)


@pytest.mark.parametrize('version', [None, 0, -1, '1', 1.5, True])
def test_a_meta_record_needs_a_whole_number_version(tmp_path, version):
    meta = {'format': 'dita-text'} if version is None else {'format': 'dita-text', 'version': version}
    with pytest.raises(ValueError, match='"version"'):
        dita_text.read(_feed(tmp_path, meta, _rec()))


def test_a_block_that_happens_to_carry_a_format_field_is_still_a_block(tmp_path):
    assert len(dita_text.read(_feed(tmp_path, _rec(format='future')))) == 1


# ---- language selection -----------------------------------------------------

def test_for_language_picks_one_language_of_a_mixed_feed():
    blocks = dita_text.read(FEED)
    assert [b.line for b in dita_text.for_language(blocks, 'en-US')] == [4, 5, 7, 8, 8]
    assert [b.text for b in dita_text.for_language(blocks, 'zh-CN')] == ['划分网格', '单击网格。']


@pytest.mark.parametrize('wanted', ['en', 'EN', 'en_US', 'en-us'])
def test_a_bare_or_differently_cased_code_matches_its_regional_blocks(wanted):
    assert len(dita_text.for_language(dita_text.read(FEED), wanted)) == 5


def test_a_different_region_does_not_match():
    with pytest.raises(ValueError) as e:
        dita_text.for_language(dita_text.read(FEED), 'en-GB')
    assert 'en-GB' in str(e.value) and 'en-US' in str(e.value) and 'zh-CN' in str(e.value)


def test_a_bare_code_in_the_feed_matches_a_regional_request(tmp_path):
    blocks = dita_text.read(_feed(tmp_path, _rec(lang='en')))
    assert len(dita_text.for_language(blocks, 'en-US')) == 1


def test_blocks_of_unknown_language_follow_the_requested_one(tmp_path):
    blocks = dita_text.read(_feed(tmp_path, _rec(lang=None), _rec(lang='zh-CN', line=2), _rec(lang='en-US', line=3)))
    assert [b.line for b in dita_text.for_language(blocks, 'en-US')] == [1, 3]


def test_a_feed_that_never_names_a_language_is_taken_whole(tmp_path):
    blocks = dita_text.read(_feed(tmp_path, _rec(lang=None), _rec(lang=None, line=2)))
    assert len(dita_text.for_language(blocks, 'fr-FR')) == 2


def test_unknown_language_blocks_alone_do_not_hide_a_language_mismatch(tmp_path):
    blocks = dita_text.read(_feed(tmp_path, _rec(lang=None), _rec(lang='zh-CN', line=2)))
    with pytest.raises(ValueError, match='zh-CN'):
        dita_text.for_language(blocks, 'en-US')


# ---- through mono.read_source / read_candidates -----------------------------

def test_read_source_gives_one_unit_per_sentence_located_at_the_topic_and_line():
    units = mono.read_source(FEED, 'en-US', 'zh-CN')
    assert [(u.source_file, u.source_key, u.src_text) for u in units] == [
        ('topics/intro.dita', '4', 'About Acme Solver'),
        ('topics/intro.dita', '5', 'Use the Solver to run an FEA study.'),
        ('topics/intro.dita', '5', 'Check the mesh first.'),
        ('topics/intro.dita', '7', 'Do not remove the mesh.'),
        ('topics/intro.dita', '8', 'Open the model.'),
        ('topics/intro.dita', '8', 'Click Run.'),
    ]
    assert all(u.tgt_text == '' and u.src_lang == 'en-US' and u.tgt_lang == 'zh-CN' for u in units)
    assert units[0].meta == {'dita': {'element': 'title', 'keys': ['product']}}
    assert units[3].meta == {'dita': {'element': 'p', 'id': 'warn'}}


def test_unit_meta_is_not_shared_between_sentences_of_one_block():
    first, second = mono.read_source(FEED, 'en-US', 'zh-CN')[1:3]
    first.meta['dita']['x'] = 1
    first.meta['other'] = 1
    assert 'other' not in second.meta


def test_paragraph_granularity_keeps_each_block_whole():
    units = mono.read_source(FEED, 'en-US', 'zh-CN', granularity='paragraph')
    assert [u.src_text for u in units][1] == 'Use the Solver to run an FEA study. Check the mesh first.'
    assert len(units) == 5


def test_chinese_blocks_are_split_with_the_chinese_splitter(tmp_path):
    path = _feed(tmp_path, _rec(lang='zh-CN', text='点击确定。然后保存文件！'))
    assert [u.src_text for u in mono.read_source(path, 'zh-CN', 'en-US')] == ['点击确定。', '然后保存文件！']


def test_other_language_blocks_are_left_out_of_the_units():
    assert [u.src_text for u in mono.read_source(FEED, 'zh-CN', 'en-US')] == ['划分网格', '单击网格。']


def test_wrong_language_is_an_error_not_an_empty_result():
    with pytest.raises(ValueError, match='contains: en-US, zh-CN'):
        mono.read_source(FEED, 'ja-JP', 'en-US')


def test_a_feed_still_needs_both_language_codes():
    with pytest.raises(ValueError, match='src_lang and tgt_lang'):
        mono.read_source(FEED, 'en-US', None)


def test_jsonl_is_a_monolingual_input_and_named_in_the_unsupported_message(tmp_path):
    assert mono.is_monolingual(FEED) and '.jsonl' in mono.SUPPORTED_EXTS and '.docx' in mono.SUPPORTED_EXTS
    with pytest.raises(ValueError, match=r'\.tmx.*\.docx.*\.jsonl'):
        mono.read_candidates(str(tmp_path / 'a.pdf'), 'en-US', 'zh-CN')


def test_read_candidates_checks_the_language_pair_against_the_tm():
    from language_tools.model import TranslationUnit as U
    tm = [U('en-US', 'zh-CN', 'Open the model.', '打开模型。')]
    units = mono.read_candidates(FEED, 'en-US', None, tm_units=tm)
    assert {u.tgt_lang for u in units} == {'zh-CN'}
    with pytest.raises(ValueError, match='no entries for language pair en->zh-CN'):
        mono.read_candidates(FEED, 'en', 'zh-CN', tm_units=tm)
