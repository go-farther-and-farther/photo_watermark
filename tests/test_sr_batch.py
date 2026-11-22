# -*- coding: utf-8 -*-
"""断点恢复批量合成（sr_process.run_batch）的回归。

覆盖用户定的恢复规则：输入+参数一致且输出验收通过才跳过；参数变化、
成品缺失/损坏必须重处理并明确提示；单组失败不中断整批并准确汇总；
成品原子落盘，半成品不会被登记成成功。逻辑用例用假件 process（秒级），
另有一个真 process 的端到端恢复用例。"""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'modules'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
pytest.importorskip('cv2')
pytest.importorskip('tifffile')
import sr_process
from sr_suggest import (group_fingerprint, load_done_registry,
                        params_fingerprint, record_done)


def _groups(tmp_path, count=2):
    """count 组假输入：内容无所谓（process 会被替换），大小随组不同保证指纹不同"""
    groups = []
    for g in range(count):
        files = []
        for i in range(4):
            p = tmp_path / f'g{g}_frame_{i}.raw'
            p.write_bytes(b'x' * (100 + g))
            files.append(p)
        groups.append((f'组{g + 1:02d}_12000{g}', files))
    return groups


@pytest.fixture()
def fake_process(monkeypatch):
    """可安装的 process 替身：写出能通过验收的小成品，按标签记录调用，
    可指定某些标签抛 RuntimeError（故障）或 ValueError（不适用）。"""
    import cv2
    import tifffile
    calls = []

    def install(fail=frozenset(), unsuitable=frozenset()):
        def fake(files=None, output_path=None, compare_out=False, **kw):
            label = Path(output_path).stem          # "<标签>.tif" → 标签
            calls.append(label)
            if label in fail:
                raise RuntimeError(f'模拟故障: {label}')
            if label in unsuitable:
                raise ValueError('画面内容大幅移动（模拟）')
            op = str(output_path)
            base = Path(op[:-4] if op.endswith('.tif') else op)
            arr = np.random.default_rng(1).integers(0, 255, (16, 16, 3), dtype=np.uint8)
            ok, buf = cv2.imencode('.jpg', cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
            assert ok
            jpg = base.parent / f'{base.name}_2x.jpg'
            jpg.write_bytes(buf.tobytes())
            # 用真实的 16 位 TIFF 作为假件，不能把裸 TIFF 改后缀冒充有效 DNG。
            master = base.parent / f'{base.name}_1.5x.tif'
            tifffile.imwrite(str(master), arr.astype(np.uint16))
            return {'jpg': str(jpg), 'master': str(master)}
        monkeypatch.setattr(sr_process, 'process', fake)
        return calls

    return install


@pytest.mark.parametrize('failed', [False, True])
def test_stop_after_current_group_records_then_resumes(tmp_path, fake_process, failed):
    """停止请求不打断当前组登记；下次开始只补未完成组。"""
    groups = _groups(tmp_path, count=3)
    calls = fake_process(fail={groups[0][0]} if failed else frozenset())
    starts = []
    out = tmp_path / '输出'
    result = sr_process.run_batch(
        groups, out, log=lambda _: None, stop_requested=lambda: bool(calls),
        group_started=lambda index, total, label: starts.append((index, total, label)))
    assert calls == [groups[0][0]]
    assert result['stopped'] and result['remaining'] == 2
    assert result['failed' if failed else 'ok'] == 1
    assert len(load_done_registry(out)) == 1
    assert starts == [(1, 3, groups[0][0])]
    calls = fake_process()
    resumed = sr_process.run_batch(groups, out, log=lambda _: None)
    assert resumed['ok'] == (3 if failed else 2)
    assert resumed['skipped'] == (0 if failed else 1)
    assert not resumed['stopped'] and resumed['remaining'] == 0


def test_stop_before_first_group_does_not_process(tmp_path, fake_process):
    """启动前已请求停止，不写虚假的失败登记。"""
    calls = fake_process()
    result = sr_process.run_batch(_groups(tmp_path), tmp_path / '输出',
                                  log=lambda _: None, stop_requested=lambda: True)
    assert calls == []
    assert result['stopped'] and result['remaining'] == 2


def test_first_run_records_and_verifies(tmp_path, fake_process):
    """首轮全处理：登记表带状态/参数指纹/验收信息；目录无 .part 残留"""
    calls = fake_process()
    out = tmp_path / 'SR输出'
    groups = _groups(tmp_path)
    s = sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    assert s['ok'] == 2 and s['failed'] == 0 and s['skipped'] == 0
    assert len(calls) == 2
    reg = load_done_registry(out)
    assert len(reg) == 2
    for e in reg.values():
        assert e['status'] == 'ok'
        assert e['params_fp'] == params_fingerprint({'scale': 2})
        assert e['seconds'] >= 0 and 'verify' in e and e['label']
        assert len(e['sources']) == 4 and e['sources'][0].startswith('g')
    assert not list(out.glob('*.part'))
    assert s['seconds'] >= 0 and s['failures'] == []


def test_second_run_skips_verified_groups(tmp_path, fake_process):
    """重跑：输入+参数一致且验收通过 → 全部跳过，一个组都不重跑"""
    calls = fake_process()
    out = tmp_path / 'SR输出'
    groups = _groups(tmp_path)
    sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    n_after_first = len(calls)
    msgs = []
    s = sr_process.run_batch(groups, out, {'scale': 2}, log=msgs.append)
    assert s['skipped'] == 2 and s['ok'] == 0
    assert len(calls) == n_after_first
    assert any('跳过' in m for m in msgs)


def test_corrupt_output_triggers_reprocess(tmp_path, fake_process):
    """成品损坏（JPG 被写坏）：只有坏的那组重跑，提示验收未通过"""
    calls = fake_process()
    out = tmp_path / 'SR输出'
    groups = _groups(tmp_path)
    sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    reg = load_done_registry(out)
    fp1 = next(fp for fp, e in reg.items() if e['label'] == groups[0][0])
    Path(reg[fp1]['jpg']).write_bytes(b'not a jpg')
    msgs = []
    s = sr_process.run_batch(groups, out, {'scale': 2}, log=msgs.append)
    assert s['ok'] == 1 and s['skipped'] == 1
    assert calls.count(groups[0][0]) == 2
    assert calls.count(groups[1][0]) == 1
    assert any('输出验收未通过' in m for m in msgs)


def test_missing_output_triggers_reprocess(tmp_path, fake_process):
    """成品被删：重处理而不是拿着登记表硬跳过"""
    calls = fake_process()
    out = tmp_path / 'SR输出'
    groups = _groups(tmp_path)
    sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    reg = load_done_registry(out)
    fp2 = next(fp for fp, e in reg.items() if e['label'] == groups[1][0])
    Path(reg[fp2]['jpg']).unlink()
    s = sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    assert s['ok'] == 1 and s['skipped'] == 1
    assert calls.count(groups[1][0]) == 2


@pytest.mark.parametrize('damage', ['missing', 'corrupt'])
@pytest.mark.parametrize('legacy', [False, True])
def test_copied_folder_does_not_use_original_product_to_hide_damage(
        tmp_path, fake_process, damage, legacy):
    """旧目录还在时，当前副本缺失或损坏的母版也必须重处理。"""
    import json
    import shutil

    groups = _groups(tmp_path, count=1)
    calls = fake_process()
    old = tmp_path / '旧输出'
    assert sr_process.run_batch(groups, old, {'scale': 2})['ok'] == 1
    new = tmp_path / '新输出'
    shutil.copytree(old, new)
    if legacy:
        reg_path = new / '.sr_done.json'
        reg = json.loads(reg_path.read_text(encoding='utf-8'))
        for entry in reg.values():
            for key in list(entry):
                if key == 'base_dir' or key.endswith('_rel'):
                    del entry[key]
        reg_path.write_text(json.dumps(reg, ensure_ascii=False), encoding='utf-8')
    product = next(new.glob('*.tif'))
    if damage == 'missing':
        product.unlink()
    else:
        product.write_bytes(b'broken')

    result = sr_process.run_batch(groups, new, {'scale': 2})

    assert result['ok'] == 1 and result['skipped'] == 0
    assert len(calls) == 2


def test_param_change_triggers_reprocess_and_threads_do_not(tmp_path, fake_process):
    """参数变化必须重跑；threads 不影响输出，不参与指纹，改动仍跳过"""
    calls = fake_process()
    out = tmp_path / 'SR输出'
    groups = _groups(tmp_path)
    sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    msgs = []
    s = sr_process.run_batch(groups, out, {'scale': 3}, log=msgs.append)
    assert s['ok'] == 2 and s['skipped'] == 0
    assert any('参数与上次不同' in m for m in msgs)
    msgs = []
    s = sr_process.run_batch(groups, out, {'scale': 3, 'threads': 4}, log=msgs.append)
    assert s['skipped'] == 2


def test_single_failure_continues_batch_and_summarizes(tmp_path, fake_process):
    """单组故障不中断整批：汇总含失败清单；重跑时失败的组重试、完成的组跳过"""
    groups = _groups(tmp_path)
    calls = fake_process(fail={groups[0][0]})
    out = tmp_path / 'SR输出'
    s = sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    assert s['failed'] == 1 and s['ok'] == 1
    assert s['failures'][0][0] == groups[0][0]
    assert '模拟故障' in s['failures'][0][1]
    reg = load_done_registry(out)
    bad = next(e for e in reg.values() if e['label'] == groups[0][0])
    assert bad['status'] == 'failed' and '模拟故障' in bad['error']
    # 重跑：故障组仍失败（替身钉死它的行为），完成的组跳过
    s = sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    assert s['ok'] == 0 and s['failed'] == 1 and s['skipped'] == 1


def test_unsuitable_valueerror_recorded_as_skipped(tmp_path, fake_process):
    """不适用（ValueError，如内容在动）单独计数登记，不与故障混为一谈"""
    groups = _groups(tmp_path)
    fake_process(unsuitable={groups[0][0]})
    out = tmp_path / 'SR输出'
    s = sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    assert s['unsuitable'] == 1 and s['ok'] == 1 and s['failed'] == 0
    reg = load_done_registry(out)
    entry = next(e for e in reg.values() if e['label'] == groups[0][0])
    assert entry['status'] == 'skipped' and '内容大幅移动' in entry['error']


def test_legacy_registry_entry_is_not_skipped(tmp_path, fake_process):
    """旧格式登记（无参数指纹）：无法证明参数一致，重处理而不是盲跳"""
    groups = _groups(tmp_path, count=1)
    out = tmp_path / 'SR输出'
    out.mkdir(parents=True)
    record_done(out, group_fingerprint(groups[0][1]), str(out / '旧.jpg'))
    calls = fake_process()
    s = sr_process.run_batch(groups, out, {'scale': 2}, log=lambda _: None)
    assert s['ok'] == 1 and s['skipped'] == 0
    assert calls == [groups[0][0]]


def test_atomic_write_rolls_back_on_failure(tmp_path):
    """原子写：writer 抛错时目标不出现、无 .part 残留；成功才替换"""
    target = tmp_path / 'a.jpg'

    def boom(_tmp):
        raise RuntimeError('boom')

    with pytest.raises(RuntimeError):
        sr_process._atomic_write(target, boom)
    assert not target.exists()
    assert not list(tmp_path.glob('*.part'))
    sr_process._atomic_write(target, lambda t: Path(t).write_bytes(b'ok'))
    assert target.read_bytes() == b'ok'
    assert not list(tmp_path.glob('*.part'))


def test_verify_sr_output(tmp_path):
    """验收器：JPG 可解码/损坏、TIF 位深尺寸、DNG 必须 16bit、缺失/空文件"""
    import cv2
    import tifffile
    ok, buf = cv2.imencode('.jpg', np.zeros((8, 8, 3), np.uint8))
    assert ok
    p = tmp_path / 'good.jpg'
    p.write_bytes(buf.tobytes())
    okv, info = sr_process.verify_sr_output(p)
    assert okv and info['width'] == 8 and info['bits'] == 8

    bad = tmp_path / 'bad.jpg'
    bad.write_bytes(b'\xff\xffgarbage')
    okv, why = sr_process.verify_sr_output(bad)
    assert not okv and '损坏' in why

    t = tmp_path / 'master.tif'
    tifffile.imwrite(str(t), np.zeros((6, 10, 3), np.uint16))
    okv, info = sr_process.verify_sr_output(t)
    assert okv and info['width'] == 10 and info['height'] == 6 and info['bits'] == 16

    d = tmp_path / 'fake.dng'
    tifffile.imwrite(str(d), np.zeros((4, 4, 3), np.uint8))
    okv, why = sr_process.verify_sr_output(d)
    assert not okv and '16bit' in why

    okv, _ = sr_process.verify_sr_output(tmp_path / '不存在.tif')
    assert not okv
    e = tmp_path / 'empty.tif'
    e.write_bytes(b'')
    okv, why = sr_process.verify_sr_output(e)
    assert not okv


def test_verify_catches_truncated_tif(tmp_path):
    """截断 TIF 必须拒收（回归：只读头时，删掉尾部的文件头元数据完好、照样过验收，
    断点恢复就会跳过损坏成品）"""
    import tifffile
    p = tmp_path / 'master.tif'
    tifffile.imwrite(str(p), np.zeros((64, 64, 3), np.uint16))
    okv, _ = sr_process.verify_sr_output(p)
    assert okv                                   # 完整文件本身通过
    p.write_bytes(p.read_bytes()[:-8192])        # 模拟写入中断/传输不完整
    okv, why = sr_process.verify_sr_output(p)
    assert not okv and '截断' in why


def test_record_group_clears_stale_master(tmp_path):
    """新结果没有母版必须清掉登记表旧路径（回归：tif=None 曾保留旧值，
    恢复时拿着失效路径误判）；不传 tif 字段才保留旧值——区分"明确清空"与"不更新" """
    from sr_suggest import record_group
    record_done(tmp_path, 'fp', 'a.jpg', tif='旧.dng')
    record_group(tmp_path, 'fp', status='ok', jpg='a2.jpg')      # 不传 tif：保留
    assert Path(load_done_registry(tmp_path)['fp']['tif']).name == '旧.dng'
    record_group(tmp_path, 'fp', status='ok', jpg='a3.jpg', tif=None)   # None：清空
    entry = load_done_registry(tmp_path)['fp']
    assert entry['tif'] is None and Path(entry['jpg']).name == 'a3.jpg'


def test_real_burst_resume_skips_second_run(tmp_path, monkeypatch):
    """真 process 端到端：首轮处理并登记，重跑零调用全跳过（JPG 输入走 TIF 分支）"""
    from test_sr_reconstruct_branches import _make_burst
    files, _ = _make_burst(tmp_path)
    out = tmp_path / 'SR输出'
    groups = [('组01_090000', files)]
    real = sr_process.process
    calls = []

    def counting(*a, **kw):
        calls.append(kw.get('output_path'))
        return real(*a, **kw)

    monkeypatch.setattr(sr_process, 'process', counting)
    kw = {'scale': 2, 'max_frames': 4, 'max_shift': 50.0, 'sharpen': 0.0}
    s = sr_process.run_batch(groups, out, kw, log=lambda _: None)
    assert s['ok'] == 1 and len(calls) == 1
    assert not (tmp_path / 'SR对比图').exists(), '批量合成默认只输出母版和JPG，不生成对比目录'
    reg = load_done_registry(out)
    (entry,) = reg.values()
    assert entry['status'] == 'ok'
    assert Path(entry['tif']).suffix == '.tif'      # JPG 组母版=全尺寸 TIF
    s = sr_process.run_batch(groups, out, kw, compare_out=False, log=lambda _: None)
    assert s['skipped'] == 1 and len(calls) == 1
