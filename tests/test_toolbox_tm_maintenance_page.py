from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from language_tools.corpus_readers import tmx_reader
from language_tools.model import TranslationUnit
from language_tools.writers import tmx_writer
from toolbox.tools.tm_maintenance import page as tm_page
from toolbox.tools.tm_maintenance.page import TmMaintenancePage


def _u(src, tgt, **kw):
    return TranslationUnit(src_lang='en-US', tgt_lang='zh-CN', src_text=src, tgt_text=tgt, **kw)


def _write_tmx(path, units):
    tmx_writer.write(str(path), units, 'en-US', 'zh-CN')


# ------------------------------------------------------------------ clean

def test_clean_empty_input_shows_validation_error(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.clean_btn.click()
    assert '请先选择要清理的文件' in page.log.toPlainText()


def test_clean_no_options_checked_shows_validation_error(qtbot, tmp_path):
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好')])
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.clean_input_edit.setText(str(src))
    for cb in (page.clean_chk_normalize, page.clean_chk_dedupe,
               page.clean_chk_remove_empty, page.clean_chk_remove_identical):
        cb.setChecked(False)
    page.clean_btn.click()
    assert '至少勾选一项清理选项' in page.log.toPlainText()


def test_clean_end_to_end_overwrites_input_by_default(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.Yes)

    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好'), _u('Hello', '你好'), _u('Bye', '再见')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.clean_input_edit.setText(str(src))
    page.clean_btn.click()
    qtbot.waitUntil(lambda: page.clean_btn.isEnabled(), timeout=30000)

    log_text = page.log.toPlainText()
    assert '清理完成' in log_text
    assert '出错了' not in log_text
    units = tmx_reader.read(str(src))
    assert len(units) == 2


def test_clean_end_to_end_saves_to_output_path_when_given(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.Yes)

    src = tmp_path / 'in.tmx'
    out = tmp_path / 'out.tmx'
    _write_tmx(src, [_u('Hello', '你好'), _u('Hello', '你好')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.clean_input_edit.setText(str(src))
    page.clean_output_edit.setText(str(out))
    page.clean_btn.click()
    qtbot.waitUntil(lambda: page.clean_btn.isEnabled(), timeout=30000)

    assert out.exists()
    assert len(tmx_reader.read(str(src))) == 2  # input untouched
    assert len(tmx_reader.read(str(out))) == 1  # deduped output


# ---------------------------------------- clean: P0 预览/确认/取消

def test_clean_preview_job_never_writes(qtbot, tmp_path):
    """只算不写的预览路径（P0）：直接调模块级函数，断言输入文件字节
    完全不变（预览根本不调 write_corpus）。"""
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好'), _u('Hello', '你好'), _u('Bye', '再见')])
    before = src.read_bytes()

    report = tm_page._clean_preview_job(
        str(src), normalize=True, dedupe=True,
        remove_empty=True, remove_identical=False)

    assert report['removed_duplicate'] == 1
    assert src.read_bytes() == before  # 预览不写文件


def test_clean_confirm_writes_after_preview(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.Yes)
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好'), _u('Hello', '你好'), _u('Bye', '再见')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.clean_input_edit.setText(str(src))
    page.clean_btn.click()
    # 预览与写盘是两次独立 worker；按钮只在最终恢复，isEnabled 是汇合点。
    qtbot.waitUntil(lambda: page.clean_btn.isEnabled(), timeout=30000)

    assert '清理完成' in page.log.toPlainText()
    assert len(tmx_reader.read(str(src))) == 2


def test_clean_cancel_leaves_file_byte_identical(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.No)
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好'), _u('Hello', '你好'), _u('Bye', '再见')])
    before = src.read_bytes()

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.clean_input_edit.setText(str(src))
    page.clean_btn.click()
    qtbot.waitUntil(lambda: page.clean_btn.isEnabled(), timeout=30000)

    assert '已取消' in page.log.toPlainText()
    assert '清理完成' not in page.log.toPlainText()
    assert src.read_bytes() == before  # 取消后一个字节都没变


def test_clean_button_shows_running_text_then_restores(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.Yes)
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好'), _u('Hello', '你好')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.clean_input_edit.setText(str(src))
    page.clean_btn.click()
    # click() 只起了预览 worker（异步），此时按钮应显示"运行中"态。
    assert not page.clean_btn.isEnabled()
    assert page.clean_btn.text() == '清理中…'
    qtbot.waitUntil(lambda: page.clean_btn.isEnabled(), timeout=30000)
    assert page.clean_btn.text() == '开始清理'  # 完成/确认后恢复原文字


# ------------------------------------------------------------------ merge

def test_merge_no_files_shows_validation_error(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.merge_btn.click()
    assert '请先添加要合并的文件' in page.log.toPlainText()


def test_merge_no_output_shows_validation_error(qtbot, tmp_path):
    src = tmp_path / 'a.tmx'
    _write_tmx(src, [_u('Hello', '你好')])
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.merge_list.addItem(str(src))
    page.merge_btn.click()
    assert '请指定合并结果的保存位置' in page.log.toPlainText()


def test_merge_remove_selected_removes_only_selected_items(qtbot, tmp_path):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.merge_list.addItem('a.tmx')
    page.merge_list.addItem('b.tmx')
    page.merge_list.item(0).setSelected(True)
    page.merge_remove_btn.click()
    assert page.merge_list.count() == 1
    assert page.merge_list.item(0).text() == 'b.tmx'


def test_merge_clear_empties_the_list(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.merge_list.addItem('a.tmx')
    page.merge_list.addItem('b.tmx')
    page.merge_clear_btn.click()
    assert page.merge_list.count() == 0


def test_merge_strategy_combo_shows_short_labels_but_passes_technical_value(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    assert page.merge_strategy_combo.itemText(2) == '保留后出现的'
    page.merge_strategy_combo.setCurrentIndex(2)
    assert page.merge_strategy_combo.currentData() == 'prefer-last'


def test_merge_strategy_combo_items_have_detail_tooltips(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    for i in range(page.merge_strategy_combo.count()):
        tip = page.merge_strategy_combo.itemData(i, Qt.ToolTipRole)
        assert tip, 'strategy option %d has no tooltip' % i


def test_merge_end_to_end_keep_all(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.Yes)

    a = tmp_path / 'a.tmx'
    b = tmp_path / 'b.tmx'
    out = tmp_path / 'merged.tmx'
    _write_tmx(a, [_u('Hello', '你好')])
    _write_tmx(b, [_u('Bye', '再见')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(1)  # 结果栏按页分存：像真实用户一样先切到该页
    page.merge_list.addItem(str(a))
    page.merge_list.addItem(str(b))
    page.merge_output_edit.setText(str(out))
    page.merge_btn.click()
    qtbot.waitUntil(lambda: page.merge_btn.isEnabled(), timeout=30000)

    log_text = page.log.toPlainText()
    assert '合并完成' in log_text
    assert '出错了' not in log_text
    assert len(tmx_reader.read(str(out))) == 2


def test_merge_end_to_end_prefer_last_resolves_conflict(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.Yes)

    a = tmp_path / 'a.tmx'
    b = tmp_path / 'b.tmx'
    out = tmp_path / 'merged.tmx'
    _write_tmx(a, [_u('Ready', '已就绪')])
    _write_tmx(b, [_u('Ready', '准备好了')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.merge_list.addItem(str(a))
    page.merge_list.addItem(str(b))
    page.merge_output_edit.setText(str(out))
    page.merge_strategy_combo.setCurrentIndex(2)  # prefer-last
    page.merge_btn.click()
    qtbot.waitUntil(lambda: page.merge_btn.isEnabled(), timeout=30000)

    units = tmx_reader.read(str(out))
    assert len(units) == 1
    assert units[0].tgt_text == '准备好了'


# ------------------------------------------- merge: P0 预览/确认/取消

def test_merge_preview_job_never_writes(qtbot, tmp_path):
    a = tmp_path / 'a.tmx'
    b = tmp_path / 'b.tmx'
    _write_tmx(a, [_u('Ready', '已就绪')])
    _write_tmx(b, [_u('Ready', '准备好了')])
    out = tmp_path / 'merged.tmx'

    report = tm_page._merge_preview_job([str(a), str(b)], 'prefer-last')

    assert report['input'] == 2
    assert report['output'] == 1
    assert not out.exists()  # 预览不写盘


def test_merge_cancel_leaves_output_absent(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.No)
    a = tmp_path / 'a.tmx'
    b = tmp_path / 'b.tmx'
    out = tmp_path / 'merged.tmx'
    _write_tmx(a, [_u('Hello', '你好')])
    _write_tmx(b, [_u('Bye', '再见')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(1)  # 结果栏按页分存：像真实用户一样先切到该页
    page.merge_list.addItem(str(a))
    page.merge_list.addItem(str(b))
    page.merge_output_edit.setText(str(out))
    page.merge_btn.click()
    qtbot.waitUntil(lambda: page.merge_btn.isEnabled(), timeout=30000)

    assert '已取消' in page.log.toPlainText()
    assert '合并完成' not in page.log.toPlainText()
    assert not out.exists()  # 取消后目标文件不应被生成


# --------------------------------------------------------------- leverage

def test_leverage_no_candidate_shows_validation_error(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.leverage_btn.click()
    assert '请先选择要分析的文件' in page.log.toPlainText()


def test_leverage_no_tm_shows_validation_error(qtbot, tmp_path):
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好')])
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.leverage_input_edit.setText(str(src))
    page.leverage_btn.click()
    assert '请选择参考 TM' in page.log.toPlainText()


def test_result_log_is_scoped_per_tab(qtbot, tmp_path):
    """回归：共享结果栏的内容按标签页分存——杠杆分析缺参考 TM 的提示
    切到清理标签后不应残留，切回杠杆标签又应重新看到它。"""
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好')])
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(2)  # 杠杆分析
    page.leverage_input_edit.setText(str(src))
    page.leverage_btn.click()
    assert '请选择参考 TM' in page.log.toPlainText()

    page.tabs.setCurrentIndex(0)  # 清理
    assert '请选择参考 TM' not in page.log.toPlainText()

    page.tabs.setCurrentIndex(2)  # 切回杠杆，内容按页保留
    assert '请选择参考 TM' in page.log.toPlainText()


def test_tab_constants_match_tab_order(qtbot):
    """_TAB_* 常量必须与 addTab 的顺序一致——异步回调靠它们把消息记到所属页。"""
    from toolbox.tools.tm_maintenance import page as page_module
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    assert page.tabs.tabText(page_module._TAB_CLEAN) == '清理'
    assert page.tabs.tabText(page_module._TAB_MERGE) == '合并'
    assert page.tabs.tabText(page_module._TAB_LEVERAGE) == '杠杆分析'
    assert page.tabs.tabText(page_module._TAB_COMPARE) == '对比'
    assert page.tabs.tabText(page_module._TAB_STATS) == '统计'


def test_async_result_lands_on_originating_tab_after_switch(qtbot):
    """回归：清理在跑的时候用户切去杠杆标签，worker 回来的结果属于清理页——
    不能出现在杠杆页的结果栏里，切回清理页时必须看得到。"""
    from toolbox.tools.tm_maintenance import page as page_module
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(page_module._TAB_LEVERAGE)  # 用户已切走

    page._on_clean_err('boom')  # 清理 worker 此刻才出错返回

    assert '出错了：boom' not in page.log.toPlainText()  # 没串到当前页
    page.tabs.setCurrentIndex(page_module._TAB_CLEAN)
    assert '出错了：boom' in page.log.toPlainText()


def test_async_result_on_visible_tab_still_shows_immediately(qtbot):
    """不切标签时行为不变：所属页就是当前页，消息立刻出现在 console。"""
    from toolbox.tools.tm_maintenance import page as page_module
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(page_module._TAB_STATS)

    page._on_stats_err('kaboom')

    assert '出错了：kaboom' in page.log.toPlainText()


def test_leverage_end_to_end_fills_bands_table_and_enables_export(qtbot, tmp_path):
    tm = tmp_path / 'tm.tmx'
    candidate = tmp_path / 'in.tmx'
    _write_tmx(tm, [_u('Click OK to continue.', '点击确定继续。')])
    _write_tmx(candidate, [_u('Click OK to continue.', '点击确定继续。'),
                            _u('Totally unrelated text.', '完全无关的文本。')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(2)  # 结果栏按页分存：像真实用户一样先切到该页
    page.leverage_input_edit.setText(str(candidate))
    page.leverage_tm_edit.setText(str(tm))
    page.leverage_btn.click()
    qtbot.waitUntil(lambda: page.leverage_btn.isEnabled(), timeout=30000)

    assert '分析完成' in page.log.toPlainText()
    rows = {page.leverage_table.item(r, 0).text():
            (page.leverage_table.item(r, 1).text(), page.leverage_table.item(r, 2).text())
            for r in range(page.leverage_table.rowCount())}
    assert rows['exact'] == ('1', '4')
    assert rows['no_match'][0] == '1'
    assert page.leverage_export_csv_btn.isEnabled()
    assert page.leverage_export_report_btn.isEnabled()


def test_leverage_export_csv_writes_leverage_columns(qtbot, tmp_path, monkeypatch):
    tm = tmp_path / 'tm.tmx'
    candidate = tmp_path / 'in.tmx'
    _write_tmx(tm, [_u('Click OK to continue.', '点击确定继续。')])
    _write_tmx(candidate, [_u('Click OK to continue.', '点击确定继续。')])
    out = tmp_path / 'report.csv'

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.leverage_input_edit.setText(str(candidate))
    page.leverage_tm_edit.setText(str(tm))
    page.leverage_btn.click()
    qtbot.waitUntil(lambda: page.leverage_btn.isEnabled(), timeout=30000)

    monkeypatch.setattr(
        'toolbox.tools.tm_maintenance.page.QFileDialog.getSaveFileName',
        lambda *a, **kw: (str(out), ''))
    page.leverage_export_csv_btn.click()
    content = out.read_text(encoding='utf-8-sig')
    assert 'leverage_band' in content
    assert 'exact' in content


def _mono_docx(tmp_path, *paragraphs, name='new.docx'):
    from tests import docx_builder as d
    return d.write(tmp_path / name, ''.join(d.para(p) for p in paragraphs))


def _run_leverage(qtbot, page, candidate, tm):
    page.leverage_input_edit.setText(str(candidate))
    page.leverage_tm_edit.setText(str(tm))
    page.leverage_btn.click()
    qtbot.waitUntil(lambda: page.leverage_btn.isEnabled(), timeout=30000)


def _band_rows(page):
    return {page.leverage_table.item(r, 0).text():
            (page.leverage_table.item(r, 1).text(), page.leverage_table.item(r, 2).text())
            for r in range(page.leverage_table.rowCount())}


def test_leverage_language_row_shows_only_for_a_monolingual_document(qtbot, tmp_path):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.show()
    page.tabs.setCurrentIndex(2)  # isVisible() is False for anything on a background tab
    assert not page.leverage_lang_section.isVisible()
    page.leverage_input_edit.setText(str(tmp_path / 'new.docx'))
    assert page.leverage_lang_section.isVisible()
    page.leverage_input_edit.setText(str(tmp_path / 'corpus.tmx'))
    assert not page.leverage_lang_section.isVisible()
    page.leverage_input_edit.setText('')
    assert not page.leverage_lang_section.isVisible()


def test_leverage_monolingual_docx_end_to_end(qtbot, tmp_path):
    tm = tmp_path / 'tm.tmx'
    _write_tmx(tm, [_u('Click OK to continue.', '点击确定继续。')])
    doc = _mono_docx(tmp_path, 'Click OK to continue. Totally unrelated text.')

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(2)
    _run_leverage(qtbot, page, doc, tm)  # default language combos are en-US -> zh-CN

    assert '分析完成：共 2 句' in page.log.toPlainText()
    rows = _band_rows(page)
    assert rows['exact'] == ('1', '4')
    assert rows['no_match'][0] == '1'
    assert page.leverage_export_csv_btn.isEnabled()


def test_leverage_monolingual_language_mismatch_is_reported_not_all_no_match(qtbot, tmp_path):
    tm = tmp_path / 'tm.tmx'
    _write_tmx(tm, [_u('Click OK to continue.', '点击确定继续。')])
    doc = _mono_docx(tmp_path, 'Click OK to continue.')

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(2)
    page.leverage_src_combo.setCurrentText('en')
    page.leverage_tgt_combo.setCurrentText('zh')
    _run_leverage(qtbot, page, doc, tm)

    log_text = page.log.toPlainText()
    assert '出错了' in log_text and 'en-US->zh-CN' in log_text
    assert '分析完成' not in log_text
    assert not page.leverage_export_csv_btn.isEnabled()


def test_leverage_monolingual_missing_source_language_is_a_validation_error(qtbot, tmp_path):
    tm = tmp_path / 'tm.tmx'
    _write_tmx(tm, [_u('Hi', '你好')])
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.leverage_src_combo.setCurrentText('')
    page.leverage_input_edit.setText(_mono_docx(tmp_path, 'Hi.'))
    page.leverage_tm_edit.setText(str(tm))
    page.leverage_btn.click()
    assert '请选择原文语言' in page.log.toPlainText()


def test_leverage_monolingual_csv_export_includes_the_matched_tm_entry(qtbot, tmp_path, monkeypatch):
    tm = tmp_path / 'tm.tmx'
    _write_tmx(tm, [_u('Click OK to continue.', '点击确定继续。')])
    doc = _mono_docx(tmp_path, 'Click OK to continue.', 'Totally unrelated text.')
    out = tmp_path / 'report.csv'

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    _run_leverage(qtbot, page, doc, tm)
    monkeypatch.setattr('toolbox.tools.tm_maintenance.page.QFileDialog.getSaveFileName',
                        lambda *a, **kw: (str(out), ''))
    page.leverage_export_csv_btn.click()
    lines = out.read_text(encoding='utf-8-sig').splitlines()
    assert lines[0].endswith('leverage_band,match_pct,tm_source,tm_target')
    assert '点击确定继续。' in lines[1] and 'exact' in lines[1]
    assert lines[2].endswith(',no_match,0.0,,')


def test_leverage_corpus_csv_export_keeps_its_original_columns(qtbot, tmp_path, monkeypatch):
    tm = tmp_path / 'tm.tmx'
    candidate = tmp_path / 'in.tmx'
    _write_tmx(tm, [_u('Click OK to continue.', '点击确定继续。')])
    _write_tmx(candidate, [_u('Click OK to continue.', '点击确定继续。')])
    out = tmp_path / 'report.csv'

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    _run_leverage(qtbot, page, candidate, tm)
    monkeypatch.setattr('toolbox.tools.tm_maintenance.page.QFileDialog.getSaveFileName',
                        lambda *a, **kw: (str(out), ''))
    page.leverage_export_csv_btn.click()
    header = out.read_text(encoding='utf-8-sig').splitlines()[0]
    assert header.endswith('leverage_band,match_pct') and 'tm_source' not in header


def test_leverage_csv_export_follows_the_analysis_not_the_current_input_box(qtbot, tmp_path, monkeypatch):
    # Analyze a docx, then retarget the input box at a corpus before exporting:
    # the export must still describe the analysis that produced the units.
    tm = tmp_path / 'tm.tmx'
    _write_tmx(tm, [_u('Click OK to continue.', '点击确定继续。')])
    doc = _mono_docx(tmp_path, 'Click OK to continue.')
    out = tmp_path / 'report.csv'

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    _run_leverage(qtbot, page, doc, tm)
    page.leverage_input_edit.setText(str(tmp_path / 'other.tmx'))
    monkeypatch.setattr('toolbox.tools.tm_maintenance.page.QFileDialog.getSaveFileName',
                        lambda *a, **kw: (str(out), ''))
    page.leverage_export_csv_btn.click()
    assert 'tm_source' in out.read_text(encoding='utf-8-sig').splitlines()[0]


def test_leverage_export_report_writes_html(qtbot, tmp_path, monkeypatch):
    tm = tmp_path / 'tm.tmx'
    candidate = tmp_path / 'in.tmx'
    _write_tmx(tm, [_u('Click OK to continue.', '点击确定继续。')])
    _write_tmx(candidate, [_u('Click OK to continue.', '点击确定继续。')])
    out = tmp_path / 'report.html'

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.leverage_input_edit.setText(str(candidate))
    page.leverage_tm_edit.setText(str(tm))
    page.leverage_btn.click()
    qtbot.waitUntil(lambda: page.leverage_btn.isEnabled(), timeout=30000)

    monkeypatch.setattr(
        'toolbox.tools.tm_maintenance.page.QFileDialog.getSaveFileName',
        lambda *a, **kw: (str(out), 'HTML (*.html)'))
    page.leverage_export_report_btn.click()
    assert '<title>Leverage Analysis</title>' in out.read_text(encoding='utf-8')
    assert '已导出报告' in page.log.toPlainText()


# ---------------------------------------------------------------- compare

def test_compare_fewer_than_two_files_shows_validation_error(qtbot, tmp_path):
    a = tmp_path / 'a.tmx'
    _write_tmx(a, [_u('Hello', '你好')])
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.compare_list.addItem(str(a))
    page.compare_btn.click()
    assert '请至少添加 2 个文件' in page.log.toPlainText()


def test_compare_remove_selected_removes_only_selected_items(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.compare_list.addItem('a.tmx')
    page.compare_list.addItem('b.tmx')
    page.compare_list.item(0).setSelected(True)
    page.compare_remove_btn.click()
    assert [page.compare_list.item(i).text() for i in range(page.compare_list.count())] == ['b.tmx']


def test_compare_end_to_end_fills_summary_and_conflict_table(qtbot, tmp_path):
    a = tmp_path / 'a.tmx'
    b = tmp_path / 'b.tmx'
    _write_tmx(a, [_u('Hello', '你好')])
    _write_tmx(b, [_u('Hello', '您好')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(3)  # 结果栏按页分存：像真实用户一样先切到该页
    page.compare_list.addItem(str(a))
    page.compare_list.addItem(str(b))
    page.compare_btn.click()
    qtbot.waitUntil(lambda: page.compare_btn.isEnabled(), timeout=30000)

    assert '对比完成' in page.log.toPlainText()
    assert '1 处冲突' in page.compare_summary_label.text()
    assert page.compare_table.columnCount() == 3  # 原文 + a.tmx + b.tmx
    assert page.compare_table.item(0, 0).text() == 'Hello'
    assert page.compare_export_csv_btn.isEnabled()
    assert page.compare_export_report_btn.isEnabled()


def test_compare_no_conflicts_disables_csv_export_but_not_report(qtbot, tmp_path):
    a = tmp_path / 'a.tmx'
    b = tmp_path / 'b.tmx'
    _write_tmx(a, [_u('Hello', '你好')])
    _write_tmx(b, [_u('Hello', '你好')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.compare_list.addItem(str(a))
    page.compare_list.addItem(str(b))
    page.compare_btn.click()
    qtbot.waitUntil(lambda: page.compare_btn.isEnabled(), timeout=30000)

    assert not page.compare_export_csv_btn.isEnabled()
    assert page.compare_export_report_btn.isEnabled()


def test_compare_export_csv_writes_one_column_per_input(qtbot, tmp_path, monkeypatch):
    a = tmp_path / 'a.tmx'
    b = tmp_path / 'b.tmx'
    _write_tmx(a, [_u('Hello', '你好')])
    _write_tmx(b, [_u('Hello', '您好')])
    out = tmp_path / 'conflicts.csv'

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.compare_list.addItem(str(a))
    page.compare_list.addItem(str(b))
    page.compare_btn.click()
    qtbot.waitUntil(lambda: page.compare_btn.isEnabled(), timeout=30000)

    monkeypatch.setattr(
        'toolbox.tools.tm_maintenance.page.QFileDialog.getSaveFileName',
        lambda *a, **kw: (str(out), ''))
    page.compare_export_csv_btn.click()
    lines = out.read_text(encoding='utf-8-sig').strip().splitlines()
    assert lines[0] == 'source,a.tmx,b.tmx'


def test_compare_export_report_writes_html(qtbot, tmp_path, monkeypatch):
    a = tmp_path / 'a.tmx'
    b = tmp_path / 'b.tmx'
    _write_tmx(a, [_u('Hello', '你好')])
    _write_tmx(b, [_u('Hello', '您好')])
    out = tmp_path / 'report.html'

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.compare_list.addItem(str(a))
    page.compare_list.addItem(str(b))
    page.compare_btn.click()
    qtbot.waitUntil(lambda: page.compare_btn.isEnabled(), timeout=30000)

    monkeypatch.setattr(
        'toolbox.tools.tm_maintenance.page.QFileDialog.getSaveFileName',
        lambda *a, **kw: (str(out), 'HTML (*.html)'))
    page.compare_export_report_btn.click()
    assert '<title>TM Comparison</title>' in out.read_text(encoding='utf-8')


# ------------------------------------------------------------------ stats

def test_stats_empty_input_shows_validation_error(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.stats_btn.click()
    assert '请先选择要查看统计的文件' in page.log.toPlainText()


def test_stats_end_to_end(qtbot, tmp_path):
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好'), _u('Hello', '你好'), _u('Bye', '再见')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(4)  # 结果栏按页分存：像真实用户一样先切到该页
    page.stats_input_edit.setText(str(src))
    page.stats_btn.click()
    qtbot.waitUntil(lambda: page.stats_btn.isEnabled(), timeout=30000)

    assert '统计完成' in page.log.toPlainText()

    def _table_rows():
        return {page.stats_table.item(r, 0).text(): page.stats_table.item(r, 1).text()
                for r in range(page.stats_table.rowCount())}

    rows = _table_rows()
    assert rows['总条数'] == '3'
    assert rows['去重后条数'] == '2'
    assert '语言对 en-US-zh-CN' in rows
    assert rows['语言对 en-US-zh-CN'] == '3 条'
    assert rows['更新年份 未知'] == '3 条'  # tmx_reader doesn't populate modified_at


def test_stats_export_report_disabled_until_a_run_succeeds(qtbot, tmp_path):
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    assert not page.stats_export_report_btn.isEnabled()
    page.stats_input_edit.setText(str(src))
    page.stats_btn.click()
    qtbot.waitUntil(lambda: page.stats_btn.isEnabled(), timeout=30000)
    assert page.stats_export_report_btn.isEnabled()


def test_stats_export_report_disabled_again_after_a_failed_rerun(qtbot, tmp_path):
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.stats_input_edit.setText(str(src))
    page.stats_btn.click()
    qtbot.waitUntil(lambda: page.stats_btn.isEnabled(), timeout=30000)
    assert page.stats_export_report_btn.isEnabled()

    src.unlink()
    page.stats_btn.click()
    qtbot.waitUntil(lambda: page.stats_btn.isEnabled(), timeout=30000)
    assert not page.stats_export_report_btn.isEnabled()


def test_stats_export_report_writes_html(qtbot, tmp_path, monkeypatch):
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好'), _u('Bye', '再见')])
    out = tmp_path / 'report.html'

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.stats_input_edit.setText(str(src))
    page.stats_btn.click()
    qtbot.waitUntil(lambda: page.stats_btn.isEnabled(), timeout=30000)

    monkeypatch.setattr(
        'toolbox.tools.tm_maintenance.page.QFileDialog.getSaveFileName',
        lambda *a, **kw: (str(out), 'HTML (*.html)'))
    page.stats_export_report_btn.click()
    assert '<title>Corpus Inventory</title>' in out.read_text(encoding='utf-8')
    assert '已导出报告' in page.log.toPlainText()


def test_stats_table_is_cleared_before_a_new_run(qtbot, tmp_path):
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.stats_input_edit.setText(str(src))
    page.stats_btn.click()
    qtbot.waitUntil(lambda: page.stats_btn.isEnabled(), timeout=30000)
    assert page.stats_table.rowCount() > 0

    # Clicking again with no valid input (file removed) shouldn't leave
    # stale results from the previous successful run sitting in the table.
    src.unlink()
    page.stats_btn.click()
    qtbot.waitUntil(lambda: page.stats_btn.isEnabled(), timeout=30000)
    assert page.stats_table.rowCount() == 0


def test_stats_table_header_left_aligned_to_match_item_content(qtbot):
    # Header text used to default to centered while item text defaults to
    # left -- with the value column stretched wide, that mismatch looked
    # inconsistent. Both should now agree.
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    alignment = page.stats_table.horizontalHeader().defaultAlignment()
    assert alignment & Qt.AlignLeft


def test_tab_content_has_padding_so_it_does_not_touch_pane_border(qtbot):
    # Each tab's own layout used to have 0 left/right/bottom margin, so
    # section hairline dividers and the browse/save buttons sat flush
    # against the QTabWidget::pane border -- every divider then visually
    # crossed the border, and rounded button corners nearly touched a
    # straight border line right next to them. Every side needs some
    # breathing room now.
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    for i in range(page.tabs.count()):
        left, top, right, bottom = page.tabs.widget(i).layout().getContentsMargins()
        assert left > 0 and right > 0 and bottom > 0, page.tabs.tabText(i)


# ------------------------------------------------------------------ shared

def test_clean_option_checkboxes_have_tooltips(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    assert page.clean_chk_normalize.toolTip()
    assert page.clean_chk_dedupe.toolTip()
    assert page.clean_chk_remove_empty.toolTip()
    assert page.clean_chk_remove_identical.toolTip()


def test_tabs_present_for_all_five_actions(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    titles = [page.tabs.tabText(i) for i in range(page.tabs.count())]
    assert titles == ['清理', '合并', '杠杆分析', '对比', '统计']


# ------------------------------------------------------------- settings

def test_restore_settings_defaults_when_nothing_saved_yet(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.restore_settings()
    assert page.clean_chk_normalize.isChecked() is True
    assert page.clean_chk_dedupe.isChecked() is True
    assert page.clean_chk_remove_empty.isChecked() is True
    assert page.clean_chk_remove_identical.isChecked() is False
    assert page.merge_strategy_combo.currentData() == 'keep-all'
    assert page._last_dir == ''


def test_save_then_restore_settings_round_trips(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.clean_chk_normalize.setChecked(False)
    page.clean_chk_remove_identical.setChecked(True)
    idx = page.merge_strategy_combo.findData('prefer-last')
    page.merge_strategy_combo.setCurrentIndex(idx)
    page._last_dir = '/some/folder'
    page.save_settings()

    fresh = TmMaintenancePage()
    qtbot.addWidget(fresh)
    fresh.restore_settings()
    assert fresh.clean_chk_normalize.isChecked() is False
    assert fresh.clean_chk_dedupe.isChecked() is True
    assert fresh.clean_chk_remove_identical.isChecked() is True
    assert fresh.merge_strategy_combo.currentData() == 'prefer-last'
    assert fresh._last_dir == '/some/folder'


def test_leverage_language_choice_survives_a_settings_round_trip(qtbot):
    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.leverage_src_combo.setCurrentText('zh-CN')
    page.leverage_tgt_combo.setCurrentText('en-US')
    page.save_settings()

    fresh = TmMaintenancePage()
    qtbot.addWidget(fresh)
    fresh.restore_settings()
    from toolbox.widgets import lang_combo_code
    assert lang_combo_code(fresh.leverage_src_combo) == 'zh-CN'
    assert lang_combo_code(fresh.leverage_tgt_combo) == 'en-US'


def test_cleanup_waits_for_running_stats_instead_of_crashing(qtbot, tmp_path):
    """Regression test: closing the window while any of this page's five
    worker actions is still running used to destroy a live QThread (see
    ``TmMaintenancePage.cleanup()``). Calling ``cleanup()`` right after
    ``stats_btn.click()``, with no wait in between, reproduces that race
    deliberately instead of relying on timing luck -- stats stands in for
    all five here since ``cleanup()`` waits on the same worker slots the
    same way regardless of which tab started one.
    """
    src = tmp_path / 'in.tmx'
    _write_tmx(src, [_u('Hello', '你好'), _u('Bye', '再见')])

    page = TmMaintenancePage()
    qtbot.addWidget(page)
    page.tabs.setCurrentIndex(4)  # 结果栏按页分存：像真实用户一样先切到该页
    page.stats_input_edit.setText(str(src))
    page.stats_btn.click()
    page.cleanup()  # simulates closeEvent() landing mid-run
    qtbot.wait(50)  # cleanup() only waits for the thread; let its queued
                     # finished_ok signal actually reach its slot too

    assert page._stats_worker.isFinished()
    assert '统计完成' in page.log.toPlainText()
