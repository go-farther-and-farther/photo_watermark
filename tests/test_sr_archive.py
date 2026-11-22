# -*- coding: utf-8 -*-
"""归档预算使用合成尺寸和字节数，不读取真实照片。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))


def test_size_reference_does_not_reduce_requested_master():
    """50% 只作参考，不能自动降低用户选择的母版像素数。"""
    from sr_archive import plan_master
    plan = plan_master(12044, 7988, 2, 1.5, source_bytes=481878147,
                       best_raw_bytes=30131509, jpg_bytes=10870364, ratio=0.5)
    assert plan['scale'] == pytest.approx(1.5)
    assert (plan['width'], plan['height']) == (9033, 5991)


def test_reference_overrun_is_a_hint_not_an_error():
    """少量连拍也应输出母版，体积参考不能拦住处理。"""
    from sr_archive import plan_master
    plan = plan_master(12044, 7988, 2, 1.5, source_bytes=120000000,
                       best_raw_bytes=30000000, jpg_bytes=10000000, ratio=0.5)
    assert plan['scale'] == 1.5


@pytest.mark.parametrize('ratio', [0, -0.1, 1.1, float('nan')])
def test_invalid_budget_ratio_is_rejected(ratio):
    from sr_archive import plan_master
    with pytest.raises(ValueError):
        plan_master(128, 96, 2, 1, source_bytes=10000000,
                    best_raw_bytes=1000, jpg_bytes=1000, ratio=ratio)


def _make_group(tmp_path):
    """合成一组：4 张源片 + 成品 + 预览，返回 (目录, sources, master, jpg)。"""
    sources = []
    for i in range(4):
        p = tmp_path / f'frame{i}.nef'
        p.write_bytes(bytes([i]) * 1000)
        sources.append(p)
    master = tmp_path / 'master.dng'
    jpg = tmp_path / 'preview.jpg'
    master.write_bytes(b'd' * 500)
    jpg.write_bytes(b'j' * 100)
    return sources, master, jpg


def test_report_stores_relative_paths(tmp_path):
    """清单要同时写 base_dir 和 rel，改名后仍能按清单找回文件。"""
    from sr_archive import archive_report
    sources, master, jpg = _make_group(tmp_path)
    rep = archive_report(sources, sources[2], master, jpg, ratio=0.5,
                         verify=lambda p: (True, {}))
    assert rep['base_dir'] == str(tmp_path.resolve())
    assert rep['master_rel'] == 'master.dng'
    assert rep['jpg_rel'] == 'preview.jpg'
    assert [s['rel'] for s in rep['sources']] == [f'frame{i}.nef' for i in range(4)]
    assert rep['retained_raws_rel'] == ['frame2.nef']


def test_relative_paths_survive_folder_rename(tmp_path):
    """文件夹改名后，绝对路径失效，但 rel + 新目录仍能解析到文件。"""
    from sr_archive import archive_report, resolve_manifest_path, resolve_manifest_sources
    src_dir = tmp_path / 'old_name'
    src_dir.mkdir()
    sources, master, jpg = _make_group(src_dir)
    rep = archive_report(sources, sources[2], master, jpg, ratio=0.5,
                         verify=lambda p: (True, {}))

    new_dir = tmp_path / 'new_name'
    src_dir.rename(new_dir)

    # 绝对路径已经失效
    assert not Path(rep['master']).exists()
    resolved = resolve_manifest_path(rep, rep['master'], new_dir)
    assert resolved.exists() and resolved.name == 'master.dng'
    got = resolve_manifest_sources(rep, new_dir)
    assert all(p.exists() for p in got) and len(got) == 4
    assert {p.name for p in got} == {f'frame{i}.nef' for i in range(4)}


def test_final_report_never_authorizes_deletion(tmp_path):
    """合成成功和体积达标均不能冒充人工画质/Lightroom 验收。"""
    from sr_archive import archive_report
    sources = []
    for i in range(4):
        p = tmp_path / f'frame{i}.nef'
        p.write_bytes(bytes([i]) * 1000)
        sources.append(p)
    master = tmp_path / 'master.dng'
    jpg = tmp_path / 'preview.jpg'
    master.write_bytes(b'd' * 500)
    jpg.write_bytes(b'j' * 100)
    report = archive_report(sources, sources[2], master, jpg, ratio=0.5,
                            verify=lambda p: (True, {'bytes': p.stat().st_size}))
    assert report['budget_ok']
    assert report['total_bytes'] == 1600
    assert report['best_raw'] == str(sources[2].resolve())
    assert report['status'] == 'pending_review'
    assert not report['cleanup_allowed']
    assert report['review_candidates'] == [str(p.resolve()) for p in sources if p != sources[2]]


def test_bad_output_or_budget_overrun_blocks_archive(tmp_path):
    from sr_archive import archive_report
    src = tmp_path / 'a.nef'
    master = tmp_path / 'm.dng'
    jpg = tmp_path / 'p.jpg'
    src.write_bytes(b'a' * 1000)
    master.write_bytes(b'd' * 800)
    jpg.write_bytes(b'j' * 200)
    for valid in [True, False]:
        rep = archive_report([src], src, master, jpg, ratio=0.5,
                             verify=lambda p: (valid, {} if valid else '损坏'))
        assert rep['status'] == ('pending_review' if valid else 'blocked')
        assert not rep['cleanup_allowed']
        assert not rep['budget_ok']


def test_two_retained_raws_are_counted_and_excluded_from_cleanup(tmp_path):
    from sr_archive import archive_report
    frames = [tmp_path / f'{i}.nef' for i in range(4)]
    for p in frames:
        p.write_bytes(b'x' * 1000)
    dng, jpg = tmp_path / 'm.dng', tmp_path / 'p.jpg'
    dng.write_bytes(b'x' * 200); jpg.write_bytes(b'x' * 100)
    rep = archive_report(frames, frames[0], dng, jpg, retained_raws=frames[:2],
                         verify=lambda p: (True, {}))
    assert rep['total_bytes'] == 2300
    assert rep['retained_raws'] == [str(p.resolve()) for p in frames[:2]]
    assert rep['review_candidates'] == [str(p.resolve()) for p in frames[2:]]
    assert rep['status'] == 'pending_review'


@pytest.fixture
def synthetic_raw_pipeline(tmp_path, monkeypatch):
    """替换 RAW 解码与外部写入，保留真实预算、文件统计和归档登记路径。"""
    import numpy as np
    import sr_process as sp
    files = []
    for i in range(4):
        p = tmp_path / f'frame{i}.nef'
        p.write_bytes(bytes([i]) * 2000000)
        files.append(p)
    monkeypatch.setattr(sp, 'find_best_ref_frame', lambda *a, **kw: 0)
    monkeypatch.setattr(sp, 'align_all_frames', lambda *a, **kw: ([(0, 0)] * 4, [0.4, 0.9, 0.6, 0.5]))
    monkeypatch.setattr('exif_reader.find_exiftool', lambda: 'synthetic')
    monkeypatch.setattr(sp, 'extract_dng_metadata', lambda p: {'matrix': np.eye(3).tolist(), 'model': '合成相机'})
    monkeypatch.setattr(sp, 'measure_as_shot_neutral', lambda p: [1, 1, 1])
    monkeypatch.setattr(sp, 'derive_camera_to_srgb', lambda p: (np.eye(3), np.zeros(3)))
    monkeypatch.setattr(sp, 'copy_exif_from_frame', lambda *a, **kw: True)
    monkeypatch.setattr(sp, 'verify_sr_output', lambda p: (True, {
        'bytes': Path(p).stat().st_size, 'width': 128, 'height': 96, 'bits': 16}))
    def reconstruct(*args, metadata=None, **kwargs):
        if metadata is not None:
            metadata.update(crop_xywh=[1, 2, 128, 96], used_frames=[str(p) for p in files])
        return np.full((192, 256, 3), 0.2, np.float32), (128, 96)
    monkeypatch.setattr(sp, 'reconstruct', reconstruct)
    def write(path, *a, **kw):
        Path(path).write_bytes(b'd' * 1000)
        return True
    monkeypatch.setattr(sp, 'write_linear_dng', write)
    return sp, files


def test_process_reports_best_raw_independently_of_reference(synthetic_raw_pipeline, tmp_path):
    import json
    sp, files = synthetic_raw_pipeline
    result = sp.process(files=files, output_path=str(tmp_path / 'result.tif'),
                        max_shift=10, use_subject_roi=False, rl_sharpen=False,
                        master_scale=1.5, archive_ratio=0.5)
    report = json.loads(Path(result['archive']).read_text(encoding='utf-8'))
    assert report['best_raw'] == str(files[1].resolve())
    assert report['reference_frame'] == str(files[0].resolve())
    assert report['geometry']['crop_xywh'] == [1, 2, 128, 96]
    assert report['budget_ok'] and not report['cleanup_allowed']
    ranking = Path(result['ranking']).read_text(encoding='utf-8-sig')
    assert all(p.name in ranking for p in files)
    assert ranking.index(files[1].name) < ranking.index(files[0].name)


def test_unspecified_output_is_next_to_source_with_range_name(synthetic_raw_pipeline, tmp_path):
    sp, files = synthetic_raw_pipeline
    result = sp.process(files=files, max_shift=10, use_subject_roi=False, rl_sharpen=False)
    assert Path(result['master']).parent == tmp_path
    assert Path(result['master']).name.startswith('frame0-frame3_')


def test_process_retains_two_candidates_without_forcing_a_smaller_master(synthetic_raw_pipeline, tmp_path):
    import json
    sp, files = synthetic_raw_pipeline
    result = sp.process(files=files, output_path=str(tmp_path / 'two.tif'), max_shift=10,
                        use_subject_roi=False, rl_sharpen=False, master_scale=2,
                        archive_ratio=0.05, keep_raw_count=2)
    report = json.loads(Path(result['archive']).read_text(encoding='utf-8'))
    assert report['retained_raws'] == [str(files[1].resolve()), str(files[2].resolve())]
    assert not report['budget_ok'] and report['status'] == 'pending_review'
    assert result['master'].endswith('_2x.dng')
    assert str(files[2].resolve()) not in report['review_candidates']


def test_archive_does_not_silently_fall_back_from_raw_to_tiff(synthetic_raw_pipeline, tmp_path, monkeypatch):
    sp, files = synthetic_raw_pipeline
    monkeypatch.setattr('exif_reader.find_exiftool', lambda: None)
    with pytest.raises(ValueError, match='DNG'):
        sp.process(files=files, output_path=str(tmp_path / 'result.tif'),
                   max_shift=10, use_subject_roi=False, archive_ratio=0.5)


def test_shift_filter_also_applies_below_frame_limit():
    import sr_process as sp
    files = [Path(f'f{i}.nef') for i in range(5)]
    _, selected, _, _ = sp.select_best_frames(
        files, [(0, 0), (0.2, 0.3), (0.5, 0.6), (0.8, 0.9), (500, 500)],
        0, max_frames=16, max_shift=50)
    assert selected == files[:4]


def test_diverse_phase_selection_ignores_integer_translation():
    import sr_process as sp
    files = [Path(f'f{i}.nef') for i in range(4)]
    _, selected, _, _ = sp.select_best_frames(
        files, [(0, 0), (100, 0), (2.45, 0.45), (2.1, 0.1)],
        0, max_frames=2, max_shift=500)
    assert selected == [files[0], files[2]]


def test_sample_size_is_not_the_suggested_burst_size(monkeypatch):
    import numpy as np
    import sr_suggest as suggest
    from test_sr import _base_image
    gray = _base_image().mean(axis=2).astype(np.float32)
    files = [Path(f'f{i:02}.nef') for i in range(16)]
    monkeypatch.setattr(suggest, 'read_raw_as_gray', lambda *a, **kw: gray)
    monkeypatch.setattr(suggest, 'estimate_shift', lambda *a, **kw: (0.25, 0.2, 1.0))
    verdict = suggest.judge_group(files, sample_frames=8)
    assert verdict.status == 'ok'
    assert verdict.suggested_frames == 16
    assert verdict.metrics['sampled_frames'] == 8
    assert verdict.metrics['suggested_is_estimate']


def test_missing_ranking_text_is_restored_from_registry(tmp_path):
    """TXT 被删后按登记表排名补写，且不覆盖已有文件。"""
    from sr_archive import quality_ranking, restore_ranking
    files = [tmp_path / f'DSC_{i:04}.NEF' for i in range(95, 99)]
    for p in files:
        p.write_bytes(b'raw')
    rows = quality_ranking(files, [0.4, 1.0, 0.999, 0.5])
    entry = {'status': 'ok', 'label': 'DSC_0095-DSC_0098',
             'jpg': str(tmp_path / 'DSC_0095-DSC_0098_2x.jpg'),
             'ranking': str(tmp_path / 'DSC_0095-DSC_0098_质量排序.txt'),
             'quality_ranking': rows}
    path = restore_ranking(entry)
    assert Path(path) == Path(entry['ranking'])
    assert Path(path).read_bytes().startswith(b'\xef\xbb\xbf'), '记事本可直接读'
    text = Path(path).read_text(encoding='utf-8-sig')
    assert all(p.name in text for p in files)
    assert text.index(files[1].name) < text.index(files[0].name)
    assert '登记表' in text and '未重新合成' in text
    Path(path).write_text('手工内容', encoding='utf-8')
    assert restore_ranking(entry) is None
    assert Path(path).read_text(encoding='utf-8') == '手工内容'


def test_restore_ranking_needs_saved_scores(tmp_path):
    """旧登记没有排名数据时不写空文件，也不报错。"""
    from sr_archive import restore_ranking
    entry = {'status': 'ok', 'jpg': str(tmp_path / 'a_2x.jpg'), 'label': 'a'}
    assert restore_ranking(entry) is None
    assert not list(tmp_path.glob('*质量排序*'))


def test_restore_ranking_derives_path_from_label(tmp_path):
    """老条目没登记 TXT 路径时，按组标签还原到成品同目录。"""
    from sr_archive import restore_ranking
    rows = [{'name': 'DSC_0001.NEF', 'score': 1.0, 'rank': 1,
             'relative_percent': 100.0}]
    entry = {'status': 'ok', 'jpg': str(tmp_path / 'x_2x.jpg'),
             'label': 'DSC_0001-DSC_0002', 'quality_ranking': rows}
    path = restore_ranking(entry)
    assert Path(path) == tmp_path / 'DSC_0001-DSC_0002_质量排序.txt'
    assert 'DSC_0001.NEF' in Path(path).read_text(encoding='utf-8-sig')


def test_resume_restores_deleted_ranking_without_reprocessing(
        synthetic_raw_pipeline, tmp_path, monkeypatch):
    """断点恢复跳过时补回 TXT，不能为了补 TXT 重跑整批 RAW。"""
    from sr_suggest import load_done_registry
    sp, files = synthetic_raw_pipeline
    output = tmp_path / '输出'
    groups = [('组01', files)]
    kwargs = dict(max_shift=10, use_subject_roi=False, rl_sharpen=False,
                  master_scale=1.5, archive_ratio=0.5)
    assert sp.run_batch(groups, output, kwargs)['ok'] == 1
    entry, = load_done_registry(output).values()
    ranking = Path(entry['ranking'])
    assert all(p.name in ranking.read_text(encoding='utf-8-sig') for p in files)
    ranking.unlink()
    calls = []
    real = sp.reconstruct
    monkeypatch.setattr(sp, 'reconstruct', lambda *a, **kw: calls.append(1) or real(*a, **kw))
    msgs = []
    resumed = sp.run_batch(groups, output, kwargs, log=msgs.append)
    assert resumed['skipped'] == 1 and resumed['ok'] == 0
    assert calls == [], '补写 TXT 不能重新解码 RAW'
    restored = ranking.read_text(encoding='utf-8-sig')
    assert all(p.name in restored for p in files)
    assert '登记表' in restored
    assert any('质量排序' in m for m in msgs)


@pytest.mark.parametrize('legacy', [False, True])
def test_renamed_folder_resumes_and_restores_ranking_without_decoding(
        synthetic_raw_pipeline, tmp_path, monkeypatch, legacy):
    """新旧登记表均兼容目录改名，缺 TXT 时只补文本，不重跑也不重建旧目录。"""
    import json
    from sr_suggest import load_done_registry

    sp, files = synthetic_raw_pipeline
    old = tmp_path / '旧照片目录'
    old.mkdir()
    files[:] = [p.rename(old / p.name) for p in files]
    kwargs = dict(max_shift=10, use_subject_roi=False, rl_sharpen=False,
                  archive_ratio=0.5, write_jpg=False)
    assert sp.run_batch([('组01', files)], old, kwargs)['ok'] == 1
    reg_path = old / '.sr_done.json'
    if legacy:
        reg = json.loads(reg_path.read_text(encoding='utf-8'))
        for entry in reg.values():
            for key in list(entry):
                if key == 'base_dir' or key.endswith('_rel'):
                    del entry[key]
            for row in entry.get('quality_ranking') or []:
                row.pop('rel', None)
        reg_path.write_text(json.dumps(reg, ensure_ascii=False), encoding='utf-8')
    (old / '组01_质量排序.txt').unlink()
    new = old.rename(tmp_path / '新照片目录')
    files[:] = [new / p.name for p in files]
    before = (new / '.sr_done.json').read_bytes()
    calls = []
    monkeypatch.setattr(sp, 'reconstruct', lambda *a, **k: calls.append(1))
    verify = sp.verify_sr_output
    monkeypatch.setattr(sp, 'verify_sr_output',
                        lambda p: verify(p) if Path(p).is_file() else (False, '成品缺失'))

    result = sp.run_batch([('组01', files)], new, kwargs)

    assert result['skipped'] == 1 and result['ok'] == 0
    assert calls == []
    assert (new / '组01_质量排序.txt').is_file()
    assert not old.exists(), '恢复 TXT 不能重建改名前的照片目录'
    assert (new / '.sr_done.json').read_bytes() == before, '读表兼容不主动改写历史登记'
    entry, = load_done_registry(new).values()
    assert Path(entry['tif']).parent == new
    assert Path(entry['archive']).parent == new
    assert Path(entry['ranking']).parent == new
    assert all(Path(p).parent == new for p in entry['retained_raws'])
    assert all(Path(r['path']).parent == new for r in entry['quality_ranking'])


def test_archive_resume_requires_saved_manifest(synthetic_raw_pipeline, tmp_path):
    from sr_suggest import load_done_registry
    sp, files = synthetic_raw_pipeline
    output = tmp_path / '输出'
    groups = [('组01', files)]
    kwargs = dict(max_shift=10, use_subject_roi=False, rl_sharpen=False,
                  master_scale=1.5, archive_ratio=0.5)
    result = sp.run_batch(groups, output, kwargs, compare_out=False)
    assert result['ok'] == 1
    entry, = load_done_registry(output).values()
    assert entry.get('archive'), '归档清单必须登记，恢复时不能只看 DNG 和 JPG'
    Path(entry['archive']).unlink()
    resumed = sp.run_batch(groups, output, kwargs, compare_out=False)
    assert resumed['ok'] == 1 and resumed['skipped'] == 0
