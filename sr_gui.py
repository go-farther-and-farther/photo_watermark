#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
手持多帧超分辨率合成 · 连拍分组版（GUI）

选择包含 RAW/JPG 连拍的文件夹 -> 自动按拍摄时间分组 -> 逐组判定能否超分 -> 勾选合成

- 作为水印工具的子窗口打开（open_sr_window），也可独立运行（python sr_gui.py）
- 判定与防重复引擎见 sr_suggest.py（设计：docs/superpowers/specs/2026-10-16-sr-suggest-design.md）
"""
import os
import sys
import configparser

# 导入依赖前读取上次设置；线程数量不代表绑定到特定物理核心。
_cfg = configparser.ConfigParser()
_exe_dir = os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else __file__)
try:
    _cfg.read(os.path.join(_exe_dir, 'sr_gui.ini'), encoding='utf-8')
except Exception:
    pass
_threads_cfg = _cfg.getint('run', 'threads', fallback=0)
_archive_cfg = _cfg.getboolean('run', 'archive', fallback=True)
_keep_raw_cfg = _cfg.getint('run', 'keep_raw', fallback=1)
_compression_cfg = _cfg.get('run', 'dng_compression', fallback='jpeg_lossless')
_write_jpg_cfg = _cfg.getboolean('run', 'write_jpg', fallback=True)
_portrait_cfg = _cfg.getboolean('run', 'skip_portrait', fallback=True)
if _threads_cfg > 0:
    for _v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
        os.environ[_v] = str(_threads_cfg)

import datetime
import io
import queue
import threading
import time
import traceback
from pathlib import Path

# 库模块在 modules/ 下（扁平 import，见 photo_watermark.py 顶部同款引导），
# 必须在首次 import ui_common 之前加进 sys.path
_MODULES_DIR = str(Path(__file__).resolve().parent / 'modules')
if os.path.isdir(_MODULES_DIR) and _MODULES_DIR not in sys.path:
    sys.path.insert(0, _MODULES_DIR)

sys.path.insert(0, str(Path(__file__).parent))
import tkinter as tk
from tkinter import filedialog, ttk, messagebox
from ui_common import apply_theme, place_window

import sr_suggest
from sr_suggest import scan_and_judge
from sr_archive import burst_name
from sr_profiles import (
    MODE_DISPLAY_NAMES, MODE_HINTS, MODE_KEY_TO_DISPLAY,
    PROFILE_HINTS, PROFILE_NAMES, mode_kwargs, normalize_mode, profile_kwargs,
)

# 判定 -> (表格默认显示, 着色 tag)
STATUS_DISPLAY = {
    'ok': ('🔬 推荐 2x 超分', 'ok'),
    'denoise_only': ('✨ 推荐 1x 净彩', 'denoise'),
    'no': ('不建议合成', 'no'),
    'done': ('✔️ 已完成', 'done'),
}


def verdict_badge(v):
    """根据 Verdict 状态与推荐倍率返回 (表格徽章文本, 颜色 tag)。"""
    if v.status == 'done':
        return STATUS_DISPLAY['done']
    if v.status == 'no':
        return STATUS_DISPLAY['no']
    rec = float(getattr(v, 'recommended_scale', 2.0) or 1.0)
    if v.status == 'denoise_only':
        return ('✨ 推荐 1x 净彩', 'denoise')
    if rec >= 1.8:
        return ('🔬 推荐 2x 超分', 'ok')
    if rec >= 1.3:
        return ('📐 推荐 1.5x 超分', 'ok')
    return ('✨ 推荐 1x 净彩', 'ok')


USAGE_GUIDE = (
    ('第一次使用：选照片 → 看推荐 → 点合成',
     '优先点“选择照片…”，选同一场景连续拍摄的至少4张（建议4–16张）。选好后会自动分析，'
     '表格会标出每组适合“1x 净彩”、“1.5x 超分”还是“2x 超分”，直接点“② 合成选中组”即可。'
     '处理多组时，点“选择文件夹…”再点“① 分析当前输入”，按拍摄时间分组。'
     '“只选推荐”会恢复初始勾选，排除已完成和不建议合成的组。'),
    ('合成模式怎么选',
     '日常保持“自动推荐”最省心：程序会根据可用张数和微移分布自动选最合适的倍率。\n'
     '· 1x 原像素净彩：保持原尺寸直接融合，消除细密条纹的红绿伪色并大幅减少暗部噪点（适合4–8张短连拍或三脚架拍摄，体积小、速度最快）；\n'
     '· 1.5x 折中超分：像素量变为约2.25倍，兼顾细节提升和文件体积；\n'
     '· 2x 满血超分：像素量变为4倍（如4575万变约1.83亿），适合10张以上手持静态风景建筑。'),
    ('处理档位：控制用时与张数上限',
     '默认“均衡”即可。电脑同时还要做其他事或想先快速看效果可选“性能”（最多用8张）；'
     '拍精细建筑静物且时间充裕可选“质量”。切换档位只改变计算步骤，不会偷偷缩小你的输出尺寸。'),
    ('DNG、JPG 和保存位置',
     'RAW连拍通过原生拜耳直融生成纯净DNG母版，色温、白平衡和镜头矫正在Lightroom里和原厂RAW一样自由调节，不会烙入锐化白边。'
     '只用Lightroom调色时，可在“高级调整”里取消“出 JPG 预览”进一步节省时间。成品默认保存在原图旁，绝不修改原片。'),
    ('哪些照片会自动跳过（也可手动强制合成）',
     '程序默认不勾选横向接片扫景、中途换构图、人像组以及动物/飞鸟持续活动的连拍（这类照片通常单张更清晰）。'
     '若遇到风吹树叶或角落行人被误拦、确认想强制尝试，可直接点击表格中该行打勾后再点合成（将自动跳过预筛拦截并启用像素级去鬼影）。'
     '部分新型机身的高效率有损压缩RAW（HE/HE*）若暂不支持，也会在表格里明确提示，不会中断其他组。'),
    ('合成之后，先这样看结果',
     '在Lightroom里用相同的曝光和锐化设置对比原图100%放大：1x净彩重点看暗部纯净度与细密织物/百叶窗伪色是否消失；'
     '1.5x/2x超分重点看远景文字、砖墙枝叶纹理是否更扎实。'),
    ('想暂停、续跑，或比较两种设置',
     '“本组完成后停止”会安全写完当前组再停。下次用相同设置重跑会自动跳过已完成且完好的组；'
     '更换合成模式或档位后会重新合成。若想保留两版并排对比，请浏览选择不同的输出文件夹。'),
    ('排名与原片保留',
     '“优先标记RAW”只作保留建议，每组的“质量排序.txt”会列出全部原片清晰度排名。'
     '程序永远不会自动删除任何原片。'),
)


class ToolTip:
    """悬停提示：鼠标停 800ms 弹出说明气泡（术语解释不占界面）"""

    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self._tip = None
        self._after = None
        widget.bind('<Enter>', self._schedule)
        widget.bind('<Leave>', self._hide)
        widget.bind('<ButtonPress>', self._hide)

    def _schedule(self, _e):
        self._hide()
        self._after = self.widget.after(800, self._show)

    def _show(self):
        if self._tip is not None:
            return
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self._tip = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f'+{x}+{y}')
        tk.Label(tw, text=self.text, justify='left', bg='#ffffe0', fg='#333',
                 relief='solid', borderwidth=1, wraplength=460,
                 font=('Microsoft YaHei UI', 9)).pack()

    def _hide(self, _e=None):
        if self._after is not None:
            self.widget.after_cancel(self._after)
            self._after = None
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


class App:
    def __init__(self, root):
        self.root = root
        root.withdraw()
        root.title('超分合成 · 照片水印')
        apply_theme(root)
        self.q = queue.Queue()
        self.selected_files = []    # 明确多选时不扫描父目录
        self.verdicts = []          # sr_suggest.Verdict 列表（与表格行号一一对应）
        self.checked = set()        # 勾选的组号（1 起）
        self.recommended = set()    # 分析时的初始勾选，不受手动操作影响
        self._cancel = False
        self._scanning = False      # 取消按钮只对扫描有意义
        self._composing = False
        self._stop_after_group = threading.Event()
        self._group_info = None
        self._phase = ''
        self._batch_started = 0.0
        self._work = None           # 当前工作线程句柄（关窗确认用）
        self._busy = False
        self._usage_window = None
        self._auto_dst = ''         # 保留用户手填或浏览选择的输出目录
        self._auto_topk_default = 16  # 记录档位/模式自动填入的默认帧数上限，区分用户手动覆盖
        self._build()
        place_window(root, root.master, (1160, 820), (900, 680))
        self.root.protocol('WM_DELETE_WINDOW', self._on_close)
        self.root.after(100, self._poll)

    def _on_close(self):
        """合成/扫描进行中关窗会杀掉 daemon 工作线程，可能留下半成品文件"""
        if self._work is not None and self._work.is_alive():
            if not messagebox.askyesno(
                    '确认关闭', '正在扫描/合成，关闭会中断任务，\n'
                    '可能留下不完整的输出文件。仍要关闭？', parent=self.root):
                return
        self.root.destroy()

    def _build(self):
        # 深蓝标题栏：与主窗口 / 清糊片窗口同一套视觉（三窗一致）
        head = tk.Frame(self.root, bg='#1e3a5f')
        head.pack(fill='x')
        tk.Label(head, text='超分合成', font=('Microsoft YaHei UI', 15, 'bold'),
                 bg='#1e3a5f', fg='#ffffff').pack(side='left', padx=14, pady=10)
        tk.Label(head, text='选同一场景的连拍，建议先试 4–16 张。合成后保留原片。',
                 font=('Microsoft YaHei UI', 9), bg='#1e3a5f', fg='#d2e0f0').pack(side='left')
        pad = dict(padx=8, pady=4)
        f1 = ttk.Frame(self.root); f1.pack(fill='x', **pad)
        ttk.Label(f1, text='输入照片').pack(side='left')
        self.var_src = tk.StringVar()
        ttk.Entry(f1, textvariable=self.var_src, state='readonly').pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(f1, text='选择照片…', command=self._pick_files, style='PW.Primary.TButton').pack(side='left', padx=4)
        ttk.Button(f1, text='选择文件夹…', command=self._pick_src).pack(side='left')

        f2 = ttk.Frame(self.root); f2.pack(fill='x', **pad)
        ttk.Label(f2, text='保存位置').pack(side='left')
        self.var_dst = tk.StringVar(value='')
        ttk.Entry(f2, textvariable=self.var_dst).pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(f2, text='浏览…', command=self._pick_dst).pack(side='left', padx=4)
        self.btn_open = ttk.Button(f2, text='打开文件夹', command=self._open_dst, state='disabled')
        self.btn_open.pack(side='left')
        self.var_dst.trace_add('write', lambda *_: self._sync_destination())

        plan = self.plan = ttk.LabelFrame(self.root, text=' 合成模式与成品 ', padding=(10, 6))
        plan.pack(fill='x', **pad)
        mode_row = ttk.Frame(plan)
        mode_row.grid(row=0, column=0, columnspan=6, sticky='ew', pady=(0, 6))
        ttk.Label(mode_row, text='合成模式').pack(side='left', padx=4)
        saved_mode_raw = _cfg.get('run', 'synth_mode', fallback='auto')
        try:
            saved_mode_disp = MODE_KEY_TO_DISPLAY[normalize_mode(saved_mode_raw)]
        except ValueError:
            saved_mode_disp = '自动推荐'
        self.var_mode = tk.StringVar(value=saved_mode_disp)
        self.mode_picker = ttk.Combobox(
            mode_row, textvariable=self.var_mode, values=MODE_DISPLAY_NAMES,
            state='readonly', width=14,
        )
        self.mode_picker.pack(side='left', padx=(0, 12))
        self.mode_picker.bind('<<ComboboxSelected>>', self._apply_mode)
        self.var_mode_hint = tk.StringVar()
        ttk.Label(mode_row, textvariable=self.var_mode_hint, foreground='#555',
                  wraplength=680).pack(side='left', fill='x', expand=True)

        saved_profile = _cfg.get('run', 'quality_profile', fallback='均衡')
        self.var_profile = tk.StringVar(value=saved_profile if saved_profile in PROFILE_NAMES else '均衡')
        self.var_profile_hint = tk.StringVar()
        self.var_keep_raw = tk.IntVar(value=_keep_raw_cfg if _keep_raw_cfg in (1, 2) else 1)
        self.var_compression = tk.StringVar(value='无压缩' if _compression_cfg == 'none' else '无损压缩')
        self.var_master = tk.StringVar(value='2.0')
        options = ttk.Frame(plan)
        options.grid(row=1, column=0, columnspan=6, sticky='w')

        def option_cell(title, advice, wrap=300):
            """控件与其正下方建议一组；列间留空，三条建议不能连成一句话。"""
            cell = ttk.Frame(options)
            cell.pack(side='left', anchor='n', padx=(0, 36))
            row = ttk.Frame(cell)
            row.pack(fill='x')
            ttk.Label(row, text=title).pack(side='left', padx=(0, 6))
            hint = ttk.Label(cell, text=advice, foreground='#555', wraplength=wrap)
            hint.pack(anchor='w', pady=(3, 0))
            return row, hint

        row, self.keep_raw_hint = option_cell('优先标记 RAW', '仅作保留建议，详细排名见 TXT')
        self.keep_raw_picker = ttk.Combobox(row, textvariable=self.var_keep_raw, values=(1, 2),
                                            state='readonly', width=3)
        self.keep_raw_picker.pack(side='left')

        row, self.dng_hint = option_cell('DNG 母版', '打不开时再试无压缩')
        ttk.Combobox(row, textvariable=self.var_compression, values=('无损压缩', '无压缩'),
                     state='readonly', width=9).pack(side='left')

        row, self.master_hint = option_cell('处理档位', '日常选均衡，想快一点选性能')
        selector = ttk.Combobox(row, textvariable=self.var_profile, values=PROFILE_NAMES,
                                state='readonly', width=6)
        selector.pack(side='left')
        selector.bind('<<ComboboxSelected>>', self._apply_profile)

        self.var_archive = tk.BooleanVar(value=_archive_cfg)
        ttk.Checkbutton(plan, text='生成归档复核清单（原片不自动删除）',
                         variable=self.var_archive).grid(row=2, column=0, columnspan=6, sticky='w', pady=(8, 0))
        self.var_advanced = tk.BooleanVar(value=False)
        self.advanced_toggle = ttk.Checkbutton(self.root, text='高级调整（连拍分组、锐化、并行等）',
                                               variable=self.var_advanced, command=self._toggle_advanced)
        self.advanced_toggle.pack(anchor='w', padx=12, pady=4, before=plan)
        self.advanced_frame = ttk.Frame(self.root)
        f3 = ttk.LabelFrame(self.advanced_frame, text=' 高级合成参数 ', padding=(10, 6))
        f3.pack(fill='x', **pad)
        for column in range(3):
            f3.columnconfigure(column, weight=1, uniform='parameters')
        self.var_gap = tk.StringVar(value='自动')
        self.var_min = tk.IntVar(value=4)
        self.var_topk = tk.IntVar(value=16)
        self.var_sharpen = tk.DoubleVar(value=0.3)
        self.var_deghost = tk.BooleanVar(value=True)
        self.var_threads = tk.StringVar(value=str(_threads_cfg) if _threads_cfg > 0 else '自动')
        for index, (lab, var, w, tip) in enumerate([
            ('组内最大间隔(秒)', self.var_gap, 6, '默认“自动”按快门速度智能分段(≥0.65秒)；也可手填固定秒数'),
            ('每组最少帧数', self.var_min, 5, '少于此帧数的组不进表格（计入散照）'),
            ('每组最多用帧', self.var_topk, 5, '先剔除明显糊片，再按2x2拜耳色彩与亚像素分布挑选'),
            ('母版倍率上限', self.var_master, 5, '1.0~2.0；默认 2.0 不额外缩小合成母版，手填如 1.25 可限制体积'),
            ('锐化强度', self.var_sharpen, 5, '0-1，仅用于普通图片流程；RAW 的 DNG 母版始终纯净不锐化'),
            ('并行数', self.var_threads, 5,
             f'本机 {os.cpu_count() or 4} 个逻辑处理器；自动或 0 按任务数和可用内存分配。\n'
             '可选择或手填；更多线程不一定更快，实际并行数在运行日志显示。'),
        ]):
            cell = ttk.Frame(f3)
            cell.grid(row=index // 3, column=index % 3, sticky='ew', padx=8, pady=4)
            row = ttk.Frame(cell); row.pack(fill='x')
            ttk.Label(row, text=lab).pack(side='left')
            if var is self.var_threads:
                e = self.thread_picker = ttk.Combobox(
                    row, textvariable=var, width=w + 2, justify='center',
                    values=('自动', '4', '8', '12', '16', '24'))
            elif var is self.var_gap:
                e = ttk.Combobox(row, textvariable=var, width=w + 2, justify='center',
                                 values=('自动', '0.5', '0.8', '1.5', '2.0'))
            else:
                e = ttk.Entry(row, textvariable=var, width=w + 2, justify='center')
            e.pack(side='right', padx=(8, 0))
            ToolTip(e, tip)
            advice = {'组内最大间隔(秒)': '仅扫描文件夹时按间隔分组。',
                      '每组最少帧数': '至少 4 张，短连拍可尝试 1x。',
                      '每组最多用帧': '随档位和模式调整，也可手填。',
                      '母版倍率上限': '调低可缩小母版体积。',
                      '锐化强度': '仅用于普通图片，RAW 母版不锐化。',
                      '并行数': '同时做其他事时可以填 4。'}[lab]
            ttk.Label(cell, text=advice, foreground='#555', wraplength=245).pack(anchor='w', pady=(2, 0))

        # 复选框单独一行：单行 pack 不换行，塞进参数行会被窗宽裁掉（实测）
        f3b = ttk.Frame(self.advanced_frame); f3b.pack(fill='x', **pad)
        c = ttk.Checkbutton(f3b, text='去鬼影', variable=self.var_deghost)
        c.pack(side='left', padx=(14, 2))
        ToolTip(c, '多张连拍自动去掉画面里移动/变化的部分（人物走动等），避免重影')
        # DNG 底片：LR 里色温/相机配置/镜头矫正全可用（RAW 组生效，JPG 组自动回退 TIF）
        self.var_dng = tk.BooleanVar(value=True)
        c = ttk.Checkbutton(f3b, text='DNG底片(色温可调)', variable=self.var_dng)
        c.pack(side='left', padx=2)
        ToolTip(c, '输出类似"数码底片"的 DNG：白平衡、色温、镜头矫正全部留到 Lightroom 里随便调。\n'
                   'JPG 素材的组不支持，自动改出 TIF')
        # JPG 锐化：只影响 JPG，DNG 底片永远保持原样
        self.var_rl = tk.BooleanVar(value=True)
        c = ttk.Checkbutton(f3b, text='JPG更锐利', variable=self.var_rl)
        c.pack(side='left', padx=(14, 2))
        ToolTip(c, '输出的 JPG 先做智能锐化，看起来更锐；只影响 JPG，DNG 底片保持原始数据')
        # 只出 DNG：调色全部交给 Lightroom，省掉锐化 + 全尺寸渲染 + JPEG 编码
        self.var_jpg = tk.BooleanVar(value=_write_jpg_cfg)
        c = ttk.Checkbutton(f3b, text='出 JPG 预览', variable=self.var_jpg)
        c.pack(side='left', padx=(14, 2))
        ToolTip(c, '取消勾选 = 只出 DNG 母版（调色自己进 Lightroom 做）。\n'
                   'JPG 方便看图或分享；只出母版可省去 JPG 锐化和编码，更省处理时间。')
        # 仅在用户明确勾选时生成，正常合成不增加对比图或目录。
        self.var_compare = tk.BooleanVar(value=False)
        c = ttk.Checkbutton(f3b, text='生成对比图（可选）', variable=self.var_compare)
        c.pack(side='left', padx=(14, 2))
        ToolTip(c, '仅勾选时额外生成双图对比：归档模式用最佳保留帧，其他模式用中位锐度帧。\n'
                   '同一渲染管线（色调可比），输出到 SR输出 同级的 SR对比图/<批次>/ 目录。')
        # 人像组闸：漫展/合影这类人像连拍合成出来只会糊，默认跳过
        self.var_portrait = tk.BooleanVar(value=_portrait_cfg)
        c = ttk.Checkbutton(f3b, text='跳过人像组', variable=self.var_portrait)
        c.pack(side='left', padx=(14, 2))
        ToolTip(c, '自动识别人像连拍并跳过，减少人物微动叠出的模糊和重影。\n'
                   '自动判断可能误判或漏判；遇到跳过请先看运行日志里的原因。')

        # 高级画质参数，默认折叠
        f3c = ttk.Frame(self.advanced_frame); f3c.pack(fill='x', **pad)
        # 画质增强三项合一：透视精修对齐 + 逐块视差校正 + 清晰帧智能加权，
        # 全部默认最优、各自带自动兜底（不适用时自动退回保守模式），无需分别关
        self.var_enhance = tk.BooleanVar(value=True)
        c = ttk.Checkbutton(f3c, text='画质增强(推荐)', variable=self.var_enhance)
        c.pack(side='left', padx=(14, 2))
        ToolTip(c, '三项自动画质增强：更准的画面对齐（透视+局部）、清晰帧多出力模糊帧少出力。\n'
                   '全部自动兜底，遇到不适用的情况会自己退回保守模式；个别画质异常时才需要关掉。\n'
                   '需要单独控制请用命令行参数 --no-homography / --no-noise-weight / --no-local-align')
        f4 = self.action_frame = ttk.Frame(self.root); f4.pack(fill='x', **pad)
        self.btn_detect = ttk.Button(f4, text='① 分析当前输入', command=self._detect,
                                     style='PW.Secondary.TButton', state='disabled')
        self.btn_detect.pack(side='left', padx=4)
        self.btn_compose = ttk.Button(f4, text='② 合成选中组', command=self._run,
                                      style='PW.Primary.TButton', state='disabled')
        self.btn_compose.pack(side='left', padx=4)
        btn_cancel = ttk.Button(f4, text='取消分析', command=self._cancel_scan,
                                state='disabled', style='PW.Secondary.TButton')
        btn_cancel.pack(side='left', padx=4)
        btn_cancel.skip_set = True  # 扫描中其他按钮禁用时它必须可用
        self.btn_cancel = btn_cancel
        self.btn_stop = ttk.Button(f4, text='本组完成后停止', command=self._request_stop,
                                   state='disabled', style='PW.Secondary.TButton')
        self.btn_stop.pack(side='left', padx=4)
        self.btn_stop.skip_set = True
        self.btn_usage = ttk.Button(f4, text='使用提示', command=self._show_usage_help,
                                     style='PW.Secondary.TButton')
        self.btn_usage.pack(side='right', padx=4)
        self.btn_usage.skip_set = True  # 合成期间也能看说明，不影响当前任务。
        self.var_status = tk.StringVar(value='选择照片后自动分析。处理多组连拍，请选文件夹再点「① 分析当前输入」。')
        status_bar = ttk.Frame(self.root)
        status_bar.pack(fill='x', padx=12, pady=(0, 4))
        self.status_label = ttk.Label(status_bar, textvariable=self.var_status,
                                      foreground='#2b579a', wraplength=650)
        self.status_label.pack(side='left', fill='x', expand=True)
        # 合成进度条：逐组推进（此前合成几分钟内状态栏只有一句"合成中…"）
        self.pbar = ttk.Progressbar(status_bar, length=200, mode='determinate')
        self.pbar.pack(side='right', padx=8)
        status_bar.bind('<Configure>', lambda e: self.status_label.configure(
            wraplength=max(240, e.width - 230)))

        selection = ttk.Frame(self.root)
        selection.pack(fill='x', padx=12)
        self.var_selection = tk.StringVar(value='已选 0 组')
        ttk.Label(selection, textvariable=self.var_selection, foreground='#244d7a').pack(side='left')
        self.btn_clear = ttk.Button(selection, text='清空勾选', command=lambda: self._select_groups(False))
        self.btn_clear.pack(side='right')
        self.btn_recommend = ttk.Button(selection, text='只选推荐', command=lambda: self._select_groups(True))
        self.btn_recommend.pack(side='right', padx=6)
        self.var_summary = tk.StringVar(value='成品默认保存在原图所在文件夹。')
        ttk.Label(selection, textvariable=self.var_summary, foreground='#555').pack(side='left', padx=12)

        # 表格和日志共用空间，小屏也能看到分组，日志仍可随时查看。
        self.results = ttk.Notebook(self.root)
        self.results.pack(fill='both', expand=True, padx=12, pady=(5, 10))
        cols = ('check', 'gi', 'time', 'frames', 'status', 'reason')
        table = ttk.Frame(self.results)
        self.results.add(table, text='  连拍分组  ')
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=cols, show='headings', height=8,
                                 selectmode='browse', style='PW.Treeview')
        for cid, text, w, anchor in [
            ('check', '勾', 36, 'center'), ('gi', '组', 44, 'center'),
            ('time', '拍摄时间', 80, 'center'), ('frames', '帧数', 50, 'center'),
            ('status', '推荐模式', 124, 'center'), ('reason', '说明', 500, 'w'),
        ]:
            self.tree.heading(cid, text=text)
            self.tree.column(cid, width=w, anchor=anchor, stretch=(cid == 'reason'))
        self.tree.tag_configure('ok', foreground='#067253')
        self.tree.tag_configure('denoise', foreground='#369')
        self.tree.tag_configure('no', foreground='#c33')
        self.tree.tag_configure('done', foreground='#666')
        self.tree.grid(row=0, column=0, sticky='nsew')
        yscroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        yscroll.grid(row=0, column=1, sticky='ns')
        xscroll = ttk.Scrollbar(table, orient='horizontal', command=self.tree.xview)
        xscroll.grid(row=1, column=0, sticky='ew')
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.tree.bind('<ButtonRelease-1>', self._on_tree_click)
        self.tree.bind('<space>', self._on_tree_click)

        log_frame = ttk.Frame(self.results, padding=4)
        self.results.add(log_frame, text='  运行日志  ')
        self.txt = tk.Text(log_frame, height=5, wrap='word', relief='flat',
                           background='#f5f7fa', foreground='#33465e', padx=8, pady=6)
        self.txt.pack(side='left', fill='both', expand=True)
        log_scroll = ttk.Scrollbar(log_frame, orient='vertical', command=self.txt.yview)
        log_scroll.pack(side='right', fill='y')
        self.txt.configure(yscrollcommand=log_scroll.set)
        self._apply_profile()
        self._apply_mode()
        self._sync_actions()

    def _show_usage_help(self):
        """打开只读、可滚动的使用说明，重复点击复用窗口，不改变参数或任务状态。"""
        if self._usage_window is not None and self._usage_window.winfo_exists():
            self._usage_window.lift()
            return self._usage_window
        window = self._usage_window = tk.Toplevel(self.root)
        window.withdraw()
        window.title('连拍合成 · 使用提示')
        window.transient(self.root)
        ttk.Label(window, text='先用均衡试一组，看过效果再调整',
                  font=('Microsoft YaHei UI', 12, 'bold')).pack(anchor='w', padx=16, pady=(14, 4))
        ttk.Label(window, text='随时可查；查看说明不会改动照片、参数或正在运行的任务。',
                  foreground='#596b80').pack(anchor='w', padx=16, pady=(0, 10))
        footer = ttk.Frame(window, padding=(12, 8))
        footer.pack(side='bottom', fill='x')
        ttk.Button(footer, text='关闭', command=window.destroy).pack(side='right')
        body = ttk.Frame(window)
        body.pack(fill='both', expand=True, padx=16, pady=(0, 4))
        text = tk.Text(body, wrap='word', relief='flat', padx=10, pady=8,
                       background='#f5f7fa', foreground='#33465e',
                       font=('Microsoft YaHei UI', 10), spacing1=4, spacing3=8)
        scroll = ttk.Scrollbar(body, orient='vertical', command=text.yview)
        scroll.pack(side='right', fill='y')
        text.pack(side='left', fill='both', expand=True)
        text.configure(yscrollcommand=scroll.set)
        text.tag_configure('heading', font=('Microsoft YaHei UI', 10, 'bold'),
                           foreground='#23384e', spacing1=12, spacing3=4)
        for title, content in USAGE_GUIDE:
            text.insert('end', title + '\n', 'heading')
            text.insert('end', content + '\n\n')
        text.configure(state='disabled')
        window.bind('<Escape>', lambda event: window.destroy())
        place_window(window, self.root, (760, 640), (500, 360))
        return window

    def _apply_mode(self, event=None):
        """切换合成模式（自动推荐 / 1x / 1.5x / 2x），同步提示与默认帧数上限。"""
        key = normalize_mode(self.var_mode.get())
        self.var_mode_hint.set(MODE_HINTS[key])
        if key != 'auto':
            mk = mode_kwargs(key)
            if self.var_profile.get() == '均衡':
                self.var_topk.set(mk['max_frames'])
                self._auto_topk_default = mk['max_frames']
        else:
            if self.var_profile.get() == '均衡':
                def_max = profile_kwargs('均衡')['max_frames']
                self.var_topk.set(def_max)
                self._auto_topk_default = def_max

    def _apply_profile(self, event=None):
        """切换计算档位，保留用户选择的合成模式、母版尺寸、格式和并行数。"""
        profile = profile_kwargs(self.var_profile.get())
        key = normalize_mode(self.var_mode.get())
        if self.var_profile.get() == '均衡' and key != 'auto':
            target_max = mode_kwargs(key)['max_frames']
        else:
            target_max = profile['max_frames']
        self.var_topk.set(target_max)
        self._auto_topk_default = target_max
        self.var_rl.set(profile['rl_sharpen'])
        self.var_deghost.set(True)
        self.var_enhance.set(True)
        self.var_profile_hint.set(PROFILE_HINTS[self.var_profile.get()])

    def _toggle_advanced(self):
        """两套参数面板共用位置，给下方的合成按钮和分组表留出空间。"""
        active, hidden = ((self.advanced_frame, self.plan) if self.var_advanced.get()
                          else (self.plan, self.advanced_frame))
        hidden.pack_forget()
        active.pack(fill='x', padx=8, pady=4, before=self.action_frame)

    def _clear_analysis(self):
        """换输入后使旧分析失效，不能合成上一次选中的组。"""
        self.tree.delete(*self.tree.get_children())
        self.verdicts, self.checked = [], set()
        self.recommended.clear()
        self.var_summary.set('将按拍摄时间分组，保留散照。')
        self.txt.delete('1.0', 'end')
        self.results.select(0)
        self.pbar.config(value=0)
        self.var_status.set('请确认保存位置，再点「① 分析当前输入」。')
        self._sync_actions()

    def _pick_files(self):
        paths = filedialog.askopenfilenames(
            title='选择本次连拍照片（只处理选中的文件）', parent=self.root,
            filetypes=[('照片', '*.nef *.nrw *.arw *.cr2 *.cr3 *.dng *.rw2 *.orf *.raf *.jpg *.jpeg *.png *.tif *.tiff'),
                       ('所有文件', '*.*')])
        if paths:
            self.load_files(paths)

    def load_files(self, paths):
        """手选照片和工作台多选走同一条路径，不扩大到所在目录。"""
        if self._busy:
            return
        try:
            selected = sr_suggest.selected_input_files(paths)
            if len(selected) < sr_suggest.MIN_COMPOSE_FRAMES:
                raise ValueError(f'请至少选择 {sr_suggest.MIN_COMPOSE_FRAMES} 张连拍。'
                                 f'同名 RAW 和 JPG 只计一张，当前共 {len(selected)} 张。')
        except ValueError as exc:
            messagebox.showerror('照片选择错误', str(exc), parent=self.root)
            return
        self.selected_files = selected
        self.var_archive.set(all(p.suffix.lower() in sr_suggest.RAW_EXTS for p in selected))
        self.var_src.set(f'已选择 {len(selected)} 张照片：{selected[0].name} 等（不扫描所在文件夹）')
        self._clear_analysis()
        self._default_destination(selected[0].parent)
        self._detect()

    def _pick_src(self):
        p = filedialog.askdirectory(title='选择照片文件夹（RAW/JPG 连拍混放即可）', parent=self.root)
        if p:
            self.selected_files = []
            self.var_src.set(p)
            self._clear_analysis()
            self._default_destination(p)

    def _default_destination(self, folder):
        current = self.var_dst.get().strip()
        if not current or current == self._auto_dst:
            self._auto_dst = str(folder)
            self.var_dst.set(self._auto_dst)

    def _pick_dst(self):
        p = filedialog.askdirectory(title='选择输出文件夹', parent=self.root)
        if p:
            self._auto_dst = ''
            self.var_dst.set(p)

    def _sync_destination(self):
        enabled = self.var_dst.get().strip() and not self._busy
        self.btn_open.state(['!disabled'] if enabled else ['disabled'])

    def _open_dst(self):
        """只打开已有目录，不执行输入框里的文件或命令。"""
        path = self.var_dst.get().strip()
        if not path or not Path(path).is_dir():
            self.var_status.set('保存目录尚不存在，请检查路径或等合成完成后再打开。')
            return
        try:
            os.startfile(str(Path(path).resolve()))
        except OSError as exc:
            messagebox.showerror('无法打开保存目录', str(exc), parent=self.root)

    def log(self, s):
        self.txt.insert('end', s + '\n')
        self.txt.see('end')
        self.root.update_idletasks()

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if isinstance(msg, tuple) and msg[0] in ('__VERDICTS__', 'scan_error'):
                    self._scanning = False
                    try:
                        if msg[0] == '__VERDICTS__':
                            self._populate(msg[1], msg[2], msg[3])
                        else:
                            self.log('分析失败\n' + msg[1])
                            self.results.select(1)
                            self.var_status.set('分析失败，请查看运行日志，检查照片后重新分析。')
                            self.var_summary.set('没有可用的分析结果')
                    finally:
                        self._set_buttons(True)
                elif isinstance(msg, tuple) and msg[0] == 'status':
                    self._phase = msg[1]
                    if not self._composing:
                        self.var_status.set(msg[1])
                elif isinstance(msg, tuple) and msg[0] == 'group_started':
                    self._group_info = (*msg[1:], time.monotonic())
                    self._phase = '准备处理'
                elif isinstance(msg, tuple) and msg[0] == 'batch_done':
                    result = msg[1]
                    self._composing = False
                    self._group_info = None
                    text = (f"已停止，剩余 {result['remaining']} 组，下次开始可继续"
                            if result['stopped'] else
                            f"完成：成功 {result['ok']} / 已完成跳过 {result['skipped']} / "
                            f"失败 {result['failed']} / 不适用 {result['unsuitable']}")
                    self.var_status.set(text)
                    self._set_buttons(True)
                elif isinstance(msg, tuple) and msg[0] == 'batch_error':
                    self._composing = False
                    self._group_info = None
                    self.log('合成失败：\n' + msg[1])
                    self.results.select(1)
                    self.var_status.set('合成失败，详见运行日志；可重新开始')
                    self._set_buttons(True)
                elif isinstance(msg, tuple) and msg[0] == 'pb':
                    self.pbar.config(value=msg[1])   # 合成逐组推进
                else:
                    self.log(msg)
        except queue.Empty:
            pass
        except Exception:                              # noqa: BLE001
            # 处理消息自身出错不能杀死轮询循环——循环一死，消息/按钮/进度
            # 全部停摆（2026-10-26 实锤：state(['normal']) 的 TclError 让
            # 界面卡死，与 blur_gui 修过的同类问题一个模子）
            import traceback as _tb
            try:
                self.log('处理消息出错：\n' + _tb.format_exc(limit=3))
            except Exception:                          # noqa: BLE001
                pass
        if self._composing:
            self._update_run_status()
        self.root.after(150, self._poll)

    def _update_run_status(self):
        """主线程更新组号、阶段和实际已用时间；不虚构剩余时间。"""
        elapsed = int(time.monotonic() - self._batch_started)
        if self._group_info:
            index, total, label, started = self._group_info
            text = (f'[{index}/{total}] {label} · {self._phase} · '
                    f'本组 {int(time.monotonic() - started)}s / 总计 {elapsed}s')
        else:
            text = f'准备合成 · 总计 {elapsed}s'
        if self._stop_after_group.is_set():
            text += ' · 本组完成后停止'
        self.var_status.set(text)

    def _read_threads(self):
        """自动兼容旧配置的 0；手填必须为非负整数。"""
        value = self.var_threads.get().strip()
        threads = 0 if value == '自动' else int(value)
        if threads < 0:
            raise ValueError('并行数不能为负数')
        return threads

    def _request_stop(self):
        """仅请求组间停止，当前组仍完成输出验收与断点登记。"""
        if self._composing:
            self._stop_after_group.set()
            self._sync_actions()
            self._update_run_status()

    def _set_buttons(self, on):
        self._busy = not on
        pending = list(self.root.winfo_children())
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, (ttk.Button, ttk.Entry, ttk.Checkbutton)):
                if not getattr(widget, 'skip_set', False):
                    widget.state(['!disabled'] if on else ['disabled'])
        self._sync_actions()

    def _sync_actions(self):
        """按钮状态反映当前步骤，避免空选、重复提交或无效取消。"""
        self._sync_destination()
        self.var_selection.set(f'已选 {len(self.checked)} 组')
        self.btn_detect.state(['!disabled'] if self.var_src.get() and not self._busy else ['disabled'])
        self.btn_recommend.state(['!disabled'] if self.recommended and not self._busy else ['disabled'])
        self.btn_clear.state(['!disabled'] if self.checked and not self._busy else ['disabled'])
        self.btn_compose.state(['!disabled'] if self.checked and not self._busy else ['disabled'])
        self.btn_cancel.state(['!disabled'] if self._scanning and not self._cancel else ['disabled'])
        self.btn_stop.state(['!disabled'] if self._composing and not self._stop_after_group.is_set()
                            else ['disabled'])

    def _cancel_scan(self):
        if not self._scanning:
            return                   # 合成阶段没有取消钩子，别让状态栏误导
        self._cancel = True
        self._sync_actions()
        self.var_status.set('正在取消…（保留已判定结果）')

    def _select_groups(self, recommended):
        """批量勾选只包含推荐组，强制合成必须逐组确认。"""
        if self._busy:
            return
        chosen = self.recommended.copy() if recommended else set()
        for gi in self.checked ^ chosen:
            self.tree.set(str(gi), 'check', '☑' if gi in chosen else '☐')
        self.checked = chosen
        self.results.select(0)
        self._selection_hint()
        self._sync_actions()

    def _selection_hint(self):
        forced = sum(self.verdicts[gi - 1].status == 'no' for gi in self.checked - self.recommended)
        if forced:
            self.var_status.set(f'已选组中有 {forced} 组不建议合成。继续会强制尝试，可能出现模糊或重影。')
        elif self.checked:
            self.var_status.set('确认保存位置后，点「② 合成选中组」。点击表格行或按空格可调整勾选。')
        elif self.recommended:
            self.var_status.set('请点击表格行勾选要合成的组，或点「只选推荐」恢复初始勾选。')
        else:
            self.var_status.set('没有新的推荐组，请查看表格中的说明，或换一组连拍。')

    def _on_tree_click(self, event):
        if self._busy:
            return
        if getattr(event, 'keysym', '') == 'space':
            iid = self.tree.focus()
        else:
            iid = self.tree.identify_row(event.y)
        if not iid:
            return
        gi = int(iid)
        values = list(self.tree.item(iid, 'values'))
        if gi in self.checked:
            self.checked.discard(gi)
            values[0] = '☐'
        else:
            v = self.verdicts[gi - 1] if 0 < gi <= len(self.verdicts) else None
            if v is not None and v.status == 'no':
                if len(v.files) < 4 or '压缩格式暂不支持' in v.reason:
                    self.var_status.set(f'第 {gi} 组无法强制合成：{v.reason}')
                    return 'break'
            self.checked.add(gi)
            values[0] = '☑'
        self.tree.item(iid, values=values)
        self._selection_hint()
        self._sync_actions()
        return 'break'

    def _populate(self, verdicts, singles, cancelled):
        self.verdicts = verdicts
        self.recommended = {gi for gi, v in enumerate(verdicts, 1) if v.status in ('ok', 'denoise_only')}
        self.checked = self.recommended.copy()
        self.tree.delete(*self.tree.get_children())
        counts = {'ok': 0, 'denoise_only': 0, 'no': 0, 'done': 0}
        tier_counts = {'2x': 0, '1.5x': 0, '1x': 0}
        for gi, v in enumerate(verdicts, 1):
            label, tag = verdict_badge(v)
            if gi in self.checked:
                rec = float(getattr(v, 'recommended_scale', 2.0) or 1.0)
                if v.status == 'denoise_only' or rec < 1.3:
                    tier_counts['1x'] += 1
                elif rec < 1.8:
                    tier_counts['1.5x'] += 1
                else:
                    tier_counts['2x'] += 1
            tstr = datetime.datetime.fromtimestamp(v.start_time).strftime('%H:%M:%S') \
                if v.start_time else '--:--:--'
            self.tree.insert('', 'end', iid=str(gi),
                             values=('☑' if gi in self.checked else '☐', gi, tstr,
                                     len(v.files), label, v.reason),
                             tags=(tag,))
            counts[v.status] = counts.get(v.status, 0) + 1
        self.var_summary.set(
            f"推荐  1x {tier_counts['1x']} · 1.5x {tier_counts['1.5x']} · 2x {tier_counts['2x']}"
            f"   |   不建议 {counts['no']} · 已完成 {counts['done']} · 散照 {singles} 张")
        self.results.select(0)
        if cancelled:
            self.var_status.set('分析已取消，仅保留已分析的组。')
        elif not verdicts:
            self.var_status.set('没有找到连拍组。可点「选择照片…」，直接选择同一场景的至少 4 张连拍。')
        else:
            self._selection_hint()
        self._sync_actions()

    def _read_gap(self):
        """解析组内最大间隔：'自动' 返回 None（启用快门感知自适应切组），手填须为正数。"""
        raw = str(self.var_gap.get()).strip()
        if raw in ('', '自动', 'auto'):
            return None
        val = float(raw)
        if val <= 0:
            raise ValueError('组内最大间隔必须大于 0 秒，或设为“自动”')
        return val

    def _detect(self):
        src = self.var_src.get().strip()
        selected = tuple(self.selected_files)
        if not selected and (not src or not Path(src).is_dir()):
            messagebox.showerror('错误', '请先选择照片，或选择一个存在的照片文件夹', parent=self.root)
            return
        # Tkinter 变量只能在主线程访问：参数先取好再交给工作线程
        dst = self.var_dst.get().strip()
        try:
            gap = self._read_gap()
            min_frames = self.var_min.get()
        except (tk.TclError, ValueError):
            messagebox.showerror('参数错误', '组内最大间隔请选“自动”或填正数；每组最少帧数必须是整数', parent=self.root)
            return
        self._clear_analysis()
        self.var_summary.set('扫描中…')
        self._cancel = False
        self._scanning = True
        self.var_status.set(f'正在分析本批 {len(selected)} 张照片…' if selected else '扫描判定中…')
        self._set_buttons(False)

        def work():
            try:
                self.q.put(f'只分析所选 {len(selected)} 张照片' if selected else f'扫描文件夹 {src} …')
                verdicts, singles = scan_and_judge(
                    None if selected else src, files=(selected if selected else None),
                    output_dir=dst or None,   # 给定输出目录时检测已合成过的组
                    gap=gap,
                    min_frames=min_frames,
                    progress_cb=self.q.put,
                    cancel_cb=lambda: self._cancel)
                self.q.put(('__VERDICTS__', verdicts, singles, self._cancel))
            except Exception:
                self.q.put(('scan_error', traceback.format_exc()))
        self._work = threading.Thread(target=work, daemon=True)
        self._work.start()

    def _run(self):
        if not self.verdicts:
            messagebox.showinfo('提示', '请先选择照片并分析', parent=self.root)
            return
        sel = sorted(self.checked)
        if not sel:
            messagebox.showinfo('提示', '没有勾选任何组（点击表格行切换勾选）', parent=self.root)
            return
        dst = self.var_dst.get().strip()
        if not dst:
            messagebox.showerror('错误', '请设置输出文件夹', parent=self.root)
            return
        # Tkinter 变量只能在主线程访问：参数先取好再交给工作线程
        try:
            mode_key = normalize_mode(self.var_mode.get())
            topk = self.var_topk.get()
            sharpen = self.var_sharpen.get()
            threads = self._read_threads()
            keep_raw_count = self.var_keep_raw.get()
        except (tk.TclError, ValueError):
            messagebox.showerror('参数错误', '合成模式 / 帧数上限 / 锐化必须是有效值；并行数请填自动或非负整数', parent=self.root)
            return
        use_dng = self.var_dng.get()
        try:
            master_v = float(self.var_master.get())
        except (ValueError, tk.TclError):
            messagebox.showerror('参数错误', '母版倍率上限必须是 1.0 ~ 2.0 之间的数字', parent=self.root)
            return
        if not 1.0 <= master_v <= 2.0:
            messagebox.showerror('参数错误', '母版倍率上限请在 1.0 ~ 2.0 之间（2.0 = 不额外缩小的原生母版）', parent=self.root)
            return
        if mode_key == 'auto':
            scale = 2.0
        else:
            scale = mode_kwargs(mode_key)['scale']
        master = None if master_v >= scale else master_v
        deghost = self.var_deghost.get()
        rl = self.var_rl.get()
        write_jpg = self.var_jpg.get()
        skip_portrait = self.var_portrait.get()
        enhance = self.var_enhance.get()
        profile_name = self.var_profile.get()
        profile = profile_kwargs(profile_name)
        compare_out = self.var_compare.get()
        archive = self.var_archive.get()
        dng_compression = 'jpeg_lossless' if self.var_compression.get() == '无损压缩' else None
        if keep_raw_count not in (1, 2):
            messagebox.showerror('参数错误', '保留RAW数量请选择1或2张', parent=self.root)
            return
        # 先建输出目录：非法字符/无权限在此给出明确弹窗，而不是裸抛进控制台
        try:
            Path(dst).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            messagebox.showerror('错误', f'输出文件夹无法创建:\n{e}', parent=self.root)
            return
        try:
            _c2 = configparser.ConfigParser()
            _c2['run'] = {'threads': str(threads),
                          'archive': str(archive), 'keep_raw': str(keep_raw_count),
                          'synth_mode': mode_key,
                          'quality_profile': profile_name,
                          'dng_compression': dng_compression or 'none',
                          'write_jpg': str(write_jpg),
                          'skip_portrait': str(skip_portrait)}
            with open(os.path.join(_exe_dir, 'sr_gui.ini'), 'w', encoding='utf-8') as f:
                _c2.write(f)
        except Exception:
            pass
        self.var_status.set('合成中…')
        self._stop_after_group.clear()
        self._composing = True
        self._group_info = None
        self._batch_started = time.monotonic()
        self._set_buttons(False)
        self.btn_cancel.state(['disabled'])   # 合成没有取消钩子，别留可点的取消
        self.pbar.config(maximum=len(sel), value=0)

        def work():
            try:
                import contextlib
                from sr_process import run_batch
                groups = []
                per_group_kw = {}
                user_overrode_topk = (topk != self._auto_topk_default)
                for gi in sel:
                    v = self.verdicts[gi - 1]
                    lbl = burst_name(v.files)
                    groups.append((lbl, [Path(p) for p in v.files]))
                    g_override = {}
                    forced_group = (getattr(v, 'status', '') == 'no')
                    if forced_group:
                        g_override['strict_gates'] = False
                    if mode_key == 'auto':
                        raw_rec = float(getattr(v, 'recommended_scale', 0.0) or 0.0)
                        rec_sc = 1.0 if (forced_group or raw_rec <= 0.0) else raw_rec
                        g_mk = mode_kwargs('auto', recommended_scale=rec_sc)
                        g_scale = g_mk['scale']
                        g_master = None if master_v >= g_scale else master_v
                        if profile_name == '均衡' and not user_overrode_topk:
                            g_max = min(topk, g_mk['max_frames'])
                        else:
                            g_max = topk
                        if (g_scale, g_master, g_max) != (scale, master, topk):
                            g_override.update({
                                'scale': g_scale,
                                'master_scale': g_master,
                                'max_frames': g_max,
                            })
                    if g_override:
                        per_group_kw[lbl] = g_override
                kw = dict(scale=scale, max_frames=topk, use_deghost=deghost,
                          sharpen=sharpen, threads=threads, master_scale=master,
                          output_dng=use_dng, rl_sharpen=rl,
                          use_homography=enhance and profile['use_homography'],
                          use_noise_weight=enhance and profile['use_noise_weight'],
                          use_local_align=enhance and profile['use_local_align'],
                          archive_ratio=(0.5 if archive else None), keep_raw_count=keep_raw_count,
                          dng_compression=dng_compression, write_jpg=write_jpg)

                def _pb(done):
                    self.q.put(('pb', done))

                run_extra = dict(
                    log=self.q.put, progress=_pb, compare_out=compare_out,
                    stop_requested=self._stop_after_group.is_set,
                    portrait_gate=skip_portrait,
                    group_started=lambda i, n, label: self.q.put(('group_started', i, n, label)),
                )
                if per_group_kw:
                    run_extra['group_kwargs'] = per_group_kw

                with contextlib.redirect_stdout(_LiveLog(self.q)):
                    result = run_batch(groups, dst, kw, **run_extra)
                self.q.put(f'输出在: {dst}（登记表 .sr_done.json，中断后重跑只补没完成的组）')
                self.q.put(('batch_done', result))
            except Exception:
                self.q.put(('batch_error', traceback.format_exc()))
        self._work = threading.Thread(target=work, daemon=True)
        self._work.start()



class _LiveLog(io.StringIO):
    """process() 的 stdout 三写：缓冲（供"耗时"正则）+ GUI 日志 + 控制台。

    - 完成行（不含 \\r）→ 队列 → 日志区实时滚动（此前整段吞进缓冲，
      合成几分钟内界面毫无反馈）；
    - \\r 覆写式进度（"融合: 3/48 块"）→ ('status', ...) → 状态栏单行刷新，
      不进日志区防刷屏；
    - 全部内容同时写 sys.__stdout__：带控制台的启动方式（py 脚本 / 带控制台
      的 exe）黑窗口里也能看到合成过程，而不是只有启动日志。
    print 的一次调用可能拆成多次 write，按片段判断即可：\\r 进度总是
    独立片段开头。"""

    def __init__(self, q):
        super().__init__()
        self._q = q
        self._con = sys.__stdout__

    def write(self, s):
        super().write(s)
        if self._con is not None:
            try:
                self._con.write(s)
                self._con.flush()
            except Exception:                          # noqa: BLE001
                self._con = None                       # 控制台没了就不再试
        if s.startswith('\r'):
            self._q.put(('status', s.strip() or '…'))
        elif s.strip():
            self._q.put(s.rstrip())
            text = s.strip()
            if (text.startswith(('[1/4]', '[2/4]', '[3/4]', '[4/4]'))
                    or '并行:' in text or text.startswith(('读入帧缓存', '读入原生拜耳'))):
                self._q.put(('status', text))
        return len(s)


def open_sr_window(parent, *, files=None):
    """作为水印工具（photo_watermark）的子窗口打开；独立运行走 main()"""
    win = tk.Toplevel(parent)
    win.transient(parent)
    win.withdraw()
    app = App(win)
    win.deiconify()
    if files is not None:
        app.load_files(files)
    return win


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
