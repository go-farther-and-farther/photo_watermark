# -*- coding: utf-8 -*-
"""只处理用户选择的照片，不枚举所在目录，也不依赖真实 RAW。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))


def test_selected_files_never_scan_the_parent_directory(tmp_path, monkeypatch):
    import sr_suggest as suggest
    chosen = [tmp_path / f'frame{i}.nef' for i in range(4)]
    for p in chosen + [tmp_path / 'unselected.nef']:
        p.write_bytes(b'synthetic')
    received = []
    def judge(files, **kwargs):
        received.extend(files)
        return suggest.Verdict(files, 0, 'ok', '合成数据')
    monkeypatch.setattr(suggest, 'judge_group', judge)
    monkeypatch.setattr(suggest, 'scan_photos', lambda *a, **k: pytest.fail('选文件时不能扫描目录'))
    monkeypatch.setattr(suggest, '_read_timestamp', lambda p: None)
    verdicts, singles = suggest.scan_and_judge(files=chosen[::-1] + [chosen[0]])
    assert received == chosen
    assert len(verdicts) == 1 and singles == 0
    assert tmp_path / 'unselected.nef' not in received


def test_invalid_selection_is_not_silently_replaced_by_folder_scan(tmp_path):
    import sr_suggest as suggest
    with pytest.raises(ValueError, match='不存在'):
        suggest.scan_and_judge(files=[tmp_path / 'missing.nef'])
    with pytest.raises(ValueError, match='选择'):
        suggest.scan_and_judge(files=[])


def test_external_engine_is_removed_from_public_api():
    import inspect
    import sr_process
    assert 'k14_backend' not in inspect.signature(sr_process.process).parameters
    assert not hasattr(sr_process, 'run_k14_engine')
