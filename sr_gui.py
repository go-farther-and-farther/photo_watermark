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
from sr_profiles import PROFILE_NAMES, PROFILE_HINTS, profile_kwargs

# 判定 -> (表格显示, 着色 tag)
STATUS_DISPLAY = {
    'ok': ('✅ 可超分', 'ok'),
    'denoise_only': ('🧊 仅降噪', 'denoise'),
    'no': ('❌ 不可超分', 'no'),
    'done': ('✔️ 已完成', 'done'),
}

USAGE_GUIDE = (
    ('第一次使用：选照片 → 看判定 → 勾组合成',
     '优先点“选择照片…”，选同一场景连续拍摄的至少4张，建议先试8–16张。选好后会自动分析，'
     '只看你选的照片；检查表格里的判定，勾选要处理的组，再点“② 合成选中组”。'
     '“选择文件夹…”用于按拍摄时间批量分组，会分析该文件夹内的照片。'),
    ('档位怎么选',
     '第一次用“均衡”。想先快点看效果，或电脑还要做其他事，选“性能”。'
     '“质量”会花更多时间处理静态细节，但普通画面可能没有区别，局部效果也可能变差。'
     '不要把档位高低当作清晰度保证。'),
    ('母版倍率：决定最终照片有多大',
     '1倍保留原像素数量；2倍是宽和高各放大2倍，像素数量变为4倍，文件会大不少。'
     '日常保存可先试Z7的1–1.25倍、Z6的1–1.5倍；需要大幅输出或裁切再试更大倍率。'
     '换档位不会改这个倍率，画面放大也不代表多出同样多的真实细节。'),
    ('DNG、JPG 和保存位置',
     'DNG是供Lightroom继续调色的母版；JPG方便直接看图或分享。只用Lightroom时，'
     '可展开“高级调整”，取消“出 JPG 预览”，更省处理时间，月亮照片也适用。'
     '母版优先选“无损压缩”，打不开再试“无压缩”。成品默认放原图旁边，按起止文件名命名，'
     '不会改写原片；需要其他位置可手动选择输出文件夹。'),
    ('哪些照片适合一起处理',
     '同一场景的风景、建筑、静物更适合；人物、动物、飞机等位置变化明显时，'
     '可能出现重影或被跳过，单张更合适。默认会尝试跳过人像组，自动识别也可能误判或漏判。'
     '三脚架拍摄、画面几乎不动时，主要收益可能是减少噪点。'),
    ('合成之后，先这样看结果',
     '在Lightroom里先复位旧的曝光、阴影等调整，再用相同设置对比原图。放大看细小纹理、'
     '高光和有移动物体的位置，不只看缩略图。JPG或缩略图的颜色与Lightroom显示可能不同，'
     '先检查调色设置，不要只凭预览判断母版好坏。'),
    ('想暂停、续跑，或比较两种设置',
     '“本组完成后停止”会先完成当前组再停。下次用同一批照片和设置运行，已完成且成品完好的组会跳过；'
     '排序TXT不见了会从记录补回，照片目录改名后也支持恢复。改变档位或倍率会重新处理，'
     '同组同名成品可能被替换；要并排比较两版，请选不同的输出文件夹。'),
    ('排名与原片保留',
     '“优先标记RAW”只是保留建议，每组的“质量排序.txt”仍列出全部照片。分数接近时，'
     '也要自己看主体是否清楚。程序不会自动删除原片；满意后再自行决定是否清理这组多余照片，'
     '未成组的独立照片另行保留。'),
    ('电脑忙或提示内存不足',
     '大照片可能要等几分钟，进度和当前步骤会写在运行日志里。电脑还要做其他事时，'
     '可选性能档，或在高级调整里把“并行数”填4；内存不足时减少每组使用张数。'
     '线程多、照片多，都不代表一定更快或更好。'),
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
        root.title('手持多帧超分辨率合成（连拍分组版）')
        apply_theme(root)
        self.q = queue.Queue()
        self.selected_files = []    # 明确多选时不扫描父目录
        self.verdicts = []          # sr_suggest.Verdict 列表（与表格行号一一对应）
        self.checked = set()        # 勾选的组号（1 起）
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
        self._dst_auto = True       # 输出目录是自动填的才跟随源文件夹变化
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
        tk.Label(head, text='🔬 超分合成', font=('Microsoft YaHei UI', 15, 'bold'),
                 bg='#1e3a5f', fg='#ffffff').pack(side='left', padx=14, pady=10)
        tk.Label(head, text='选择本次连拍 → 看判定 → 合成（原片保留，成品可继续调色）',
                 font=('Microsoft YaHei UI', 9), bg='#1e3a5f', fg='#9db4d0').pack(side='left')
        pad = dict(padx=8, pady=4)
        f1 = ttk.Frame(self.root); f1.pack(fill='x', **pad)
        ttk.Label(f1, text='输入照片:').pack(side='left')
        self.var_src = tk.StringVar(value='请先选择本次要处理的照片')
        ttk.Entry(f1, textvariable=self.var_src, state='readonly').pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(f1, text='选择照片…', command=self._pick_files, style='PW.Primary.TButton').pack(side='left', padx=4)
        ttk.Button(f1, text='选择文件夹…', command=self._pick_src).pack(side='left')

        f2 = ttk.Frame(self.root); f2.pack(fill='x', **pad)
        ttk.Label(f2, text='输出文件夹:').pack(side='left')
        self.var_dst = tk.StringVar(value='')
        ttk.Entry(f2, textvariable=self.var_dst).pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(f2, text='浏览…', command=self._pick_dst).pack(side='left')
        ttk.Label(self.root, text='默认保存到原图所在文件夹，按起止文件名命名；也可浏览选择其他位置。',
                  foreground='#555').pack(anchor='w', padx=12)

        plan = ttk.LabelFrame(self.root, text=' 成品与原片 ', padding=(10, 6))
        plan.pack(fill='x', **pad)
        profile_row = ttk.Frame(plan)
        profile_row.grid(row=0, column=0, columnspan=6, sticky='ew', pady=(0, 6))
        ttk.Label(profile_row, text='处理档位').pack(side='left', padx=4)
        saved_profile = _cfg.get('run', 'quality_profile', fallback='均衡')
        self.var_profile = tk.StringVar(value=saved_profile if saved_profile in PROFILE_NAMES else '均衡')
        selector = ttk.Combobox(profile_row, textvariable=self.var_profile, values=PROFILE_NAMES,
                                state='readonly', width=6)
        selector.pack(side='left', padx=(0, 12))
        selector.bind('<<ComboboxSelected>>', self._apply_profile)
        self.var_profile_hint = tk.StringVar()
        ttk.Label(profile_row, textvariable=self.var_profile_hint, foreground='#555',
                  wraplength=680).pack(side='left', fill='x', expand=True)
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

        row, self.keep_raw_hint = option_cell('优先标记RAW', '只作保留建议；全部照片排名看TXT')
        self.keep_raw_picker = ttk.Combobox(row, textvariable=self.var_keep_raw, values=(1, 2),
                                            state='readonly', width=3)
        self.keep_raw_picker.pack(side='left')

        row, self.dng_hint = option_cell('DNG母版', '优先无损压缩；打不开再试无压缩')
        ttk.Combobox(row, textvariable=self.var_compression, values=('无损压缩', '无压缩'),
                     state='readonly', width=9).pack(side='left')

        row, self.master_hint = option_cell('母版倍率', 'Z7可从1–1.25倍试；Z6可试1–1.5倍')
        ttk.Spinbox(row, from_=1.0, to=2.0, increment=0.1, width=4,
                    textvariable=self.var_master).pack(side='left')

        self.var_archive = tk.BooleanVar(value=_archive_cfg)
        ttk.Checkbutton(plan, text='生成归档复核清单（原片不自动删除）',
                         variable=self.var_archive).grid(row=2, column=0, columnspan=6, sticky='w', pady=(8, 0))
        ttk.Label(plan, text='1倍=原像素；1.5倍=2.25倍像素；2倍=4倍像素。50%仅为体积参考，不强制缩图。',
                  foreground='#555', wraplength=900).grid(row=3, column=0, columnspan=6, sticky='w', pady=(4, 0))
        self.var_advanced = tk.BooleanVar(value=False)
        ttk.Checkbutton(self.root, text='高级调整（连拍分组、锐化、并行等）',
                         variable=self.var_advanced, command=self._toggle_advanced).pack(anchor='w', padx=12, pady=4)
        self.advanced_frame = ttk.Frame(self.root)
        f3 = ttk.LabelFrame(self.advanced_frame, text=' 高级合成参数 ', padding=(10, 6))
        f3.pack(fill='x', **pad)
        for column in range(3):
            f3.columnconfigure(column, weight=1, uniform='parameters')
        self.var_gap = tk.DoubleVar(value=2.0)
        self.var_min = tk.IntVar(value=4)
        self.var_topk = tk.IntVar(value=12)
        self.var_scale = tk.IntVar(value=2)
        self.var_sharpen = tk.DoubleVar(value=0.3)
        self.var_deghost = tk.BooleanVar(value=True)
        self.var_threads = tk.StringVar(value=str(_threads_cfg) if _threads_cfg > 0 else '自动')
        for index, (lab, var, w, tip) in enumerate([
            ('组内最大间隔(秒)', self.var_gap, 6, '连拍组内相邻两帧的最大时间间隔；大于此间隔算新的一组'),
            ('每组最少帧数', self.var_min, 5, '少于此帧数的组不进表格（计入散照）'),
            ('每组最多用帧', self.var_topk, 5, '先剔除明显糊片，再按位移和亚像素分布挑选；最佳保留原片单独标记'),
            ('放大倍率', self.var_scale, 5, '输出 = 输入分辨率 × 倍率'),
            ('锐化强度', self.var_sharpen, 5, '0-1，0 为不锐化'),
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
            else:
                e = ttk.Entry(row, textvariable=var, width=w + 2, justify='center')
            e.pack(side='right', padx=(8, 0))
            ToolTip(e, tip)
            advice = {'组内最大间隔(秒)': '仅文件夹分组使用，通常2秒；手选一批不拆组。',
                      '每组最少帧数': '至少4张；建议一次连拍8–24张。',
                      '每组最多用帧': '随档位设置，可手动覆盖；更多不一定更好。',
                      '放大倍率': '内部融合网格建议2倍，最终尺寸由母版倍率决定。',
                      '锐化强度': '用于普通图片流程；RAW母版始终不烙锐化。',
                      '并行数': '自动优先速度；同时做其他事可手填4。'}[lab]
            ttk.Label(cell, text=advice, foreground='#666', wraplength=280).pack(anchor='w', pady=(2, 0))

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
        ttk.Button(f4, text='① 分析当前输入', command=self._detect,
                   style='PW.Primary.TButton').pack(side='left', padx=4)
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
        self.var_status = tk.StringVar(value='就绪')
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

        self.var_summary = tk.StringVar(value='选择本次连拍照片即可分析；需要批量处理时再选择文件夹')
        ttk.Label(self.root, textvariable=self.var_summary,
                  foreground='#555').pack(anchor='w', padx=10)

        # 判定结果表（点击行切换勾选）
        cols = ('check', 'gi', 'time', 'frames', 'status', 'reason')
        table = ttk.Frame(self.root)
        table.pack(fill='both', expand=True, padx=12, pady=(4, 6))
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=cols, show='headings', height=8,
                                 selectmode='browse', style='PW.Treeview')
        for cid, text, w, anchor in [
            ('check', '勾', 36, 'center'), ('gi', '组', 44, 'center'),
            ('time', '拍摄时间', 80, 'center'), ('frames', '帧数', 50, 'center'),
            ('status', '判定', 100, 'center'), ('reason', '说明', 520, 'w'),
        ]:
            self.tree.heading(cid, text=text)
            self.tree.column(cid, width=w, anchor=anchor, stretch=(cid == 'reason'))
        self.tree.tag_configure('ok', foreground='#0a7')
        self.tree.tag_configure('denoise', foreground='#369')
        self.tree.tag_configure('no', foreground='#c33')
        self.tree.tag_configure('done', foreground='#888')
        self.tree.grid(row=0, column=0, sticky='nsew')
        yscroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        yscroll.grid(row=0, column=1, sticky='ns')
        xscroll = ttk.Scrollbar(table, orient='horizontal', command=self.tree.xview)
        xscroll.grid(row=1, column=0, sticky='ew')
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.tree.bind('<ButtonRelease-1>', self._on_tree_click)
        self.tree.bind('<space>', self._on_tree_click)

        log_frame = ttk.LabelFrame(self.root, text=' 运行日志 ', padding=4)
        log_frame.pack(fill='x', padx=12, pady=(0, 10), before=table)
        self.txt = tk.Text(log_frame, height=5, wrap='word', relief='flat',
                           background='#f5f7fa', foreground='#33465e', padx=8, pady=6)
        self.txt.pack(side='left', fill='both', expand=True)
        log_scroll = ttk.Scrollbar(log_frame, orient='vertical', command=self.txt.yview)
        log_scroll.pack(side='right', fill='y')
        self.txt.configure(yscrollcommand=log_scroll.set)
        self._apply_profile()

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

    def _apply_profile(self, event=None):
        """切换计算档位，保留用户选择的母版尺寸、格式和并行数。"""
        profile = profile_kwargs(self.var_profile.get())
        self.var_topk.set(profile['max_frames'])
        self.var_rl.set(profile['rl_sharpen'])
        self.var_deghost.set(True)
        self.var_enhance.set(True)
        self.var_profile_hint.set(PROFILE_HINTS[self.var_profile.get()])

    def _toggle_advanced(self):
        """常用输出设置常驻，技术参数按需展开。"""
        if self.var_advanced.get():
            self.advanced_frame.pack(fill='x', padx=8, pady=4, before=self.action_frame)
        else:
            self.advanced_frame.pack_forget()

    def _clear_analysis(self):
        """换输入后使旧分析失效，不能合成上一次选中的组。"""
        self.tree.delete(*self.tree.get_children())
        self.verdicts, self.checked = [], set()
        self.var_summary.set('输入已更新，等待分析当前输入')
        self.txt.delete('1.0', 'end')
        self.var_status.set('输入已更新，等待分析')
        self._sync_actions()

    def _pick_files(self):
        paths = filedialog.askopenfilenames(
            title='选择本次连拍照片（只处理选中的文件）', parent=self.root,
            filetypes=[('照片', '*.nef *.nrw *.arw *.cr2 *.cr3 *.dng *.rw2 *.orf *.raf *.jpg *.jpeg *.png *.tif *.tiff'),
                       ('所有文件', '*.*')])
        if not paths:
            return
        try:
            selected = sr_suggest.selected_input_files(paths)
        except ValueError as exc:
            messagebox.showerror('照片选择错误', str(exc), parent=self.root)
            return
        self.selected_files = selected
        self.var_archive.set(all(p.suffix.lower() in sr_suggest.RAW_EXTS for p in selected))
        self.var_src.set(f'已选择 {len(selected)} 张照片：{selected[0].name} 等（不扫描所在文件夹）')
        self._clear_analysis()
        if self._dst_auto or not self.var_dst.get():
            parent = selected[0].parent
            self.var_dst.set(str(parent))
            self._dst_auto = True
        self._detect()

    def _pick_src(self):
        p = filedialog.askdirectory(title='选择照片文件夹（RAW/JPG 连拍混放即可）', parent=self.root)
        if p:
            self.selected_files = []
            self.var_src.set(p)
            self._clear_analysis()
            # 默认与原片同目录，成品范围名称用于名称排序。
            if self._dst_auto or not self.var_dst.get():
                self.var_dst.set(str(Path(p)))
                self._dst_auto = True

    def _pick_dst(self):
        p = filedialog.askdirectory(title='选择输出文件夹', parent=self.root)
        if p:
            self.var_dst.set(p)
            self._dst_auto = False    # 手选后不再跟随源文件夹重填

    def log(self, s):
        self.txt.insert('end', s + '\n')
        self.txt.see('end')
        self.root.update_idletasks()

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if msg == '__DONE__':
                    self.var_status.set('完成')
                    self._scanning = False
                    self._composing = False
                    self.pbar.config(value=0)
                    self._set_buttons(True)
                elif isinstance(msg, tuple) and msg[0] == '__VERDICTS__':
                    self._populate(msg[1], msg[2], msg[3])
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
            self.checked.add(gi)
            values[0] = '☑'
        self.tree.item(iid, values=values)
        self._sync_actions()
        return 'break'

    def _populate(self, verdicts, singles, cancelled):
        self.verdicts = verdicts
        self.checked = set()
        self.tree.delete(*self.tree.get_children())
        counts = {'ok': 0, 'denoise_only': 0, 'no': 0, 'done': 0}
        for gi, v in enumerate(verdicts, 1):
            label, tag = STATUS_DISPLAY[v.status]
            if v.status == 'ok':
                self.checked.add(gi)
            tstr = datetime.datetime.fromtimestamp(v.start_time).strftime('%H:%M:%S') \
                if v.start_time else '--:--:--'
            self.tree.insert('', 'end', iid=str(gi),
                             values=('☑' if gi in self.checked else '☐', gi, tstr,
                                     len(v.files), label, v.reason),
                             tags=(tag,))
            counts[v.status] += 1
        tail = '（已取消，仅显示已判定的组）' if cancelled else ''
        self.var_summary.set(
            f"可超分 {counts['ok']} 组 · 仅降噪 {counts['denoise_only']} · "
            f"不可 {counts['no']} · 已完成 {counts['done']}；另有 {singles} 张散照/小组 {tail}")
        self._sync_actions()

    def _detect(self):
        src = self.var_src.get().strip()
        selected = tuple(self.selected_files)
        if not selected and not Path(src).is_dir():
            messagebox.showerror('错误', '请先选择照片，或选择一个存在的照片文件夹', parent=self.root)
            return
        # Tkinter 变量只能在主线程访问：参数先取好再交给工作线程
        dst = self.var_dst.get().strip()
        try:
            gap, min_frames = self.var_gap.get(), self.var_min.get()
        except tk.TclError:
            messagebox.showerror('参数错误', '组内最大间隔 / 每组最少帧数必须是数字', parent=self.root)
            return
        if gap <= 0:
            messagebox.showerror('参数错误', '组内最大间隔必须大于 0 秒', parent=self.root)
            return
        self.txt.delete('1.0', 'end')
        self.tree.delete(*self.tree.get_children())
        self.verdicts, self.checked = [], set()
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
                self.q.put('__DONE__')
            except Exception:
                self.q.put('扫描失败:\n' + traceback.format_exc())
                self.q.put('__DONE__')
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
            scale = self.var_scale.get()
            topk = self.var_topk.get()
            sharpen = self.var_sharpen.get()
            threads = self._read_threads()
            keep_raw_count = self.var_keep_raw.get()
        except (tk.TclError, ValueError):
            messagebox.showerror('参数错误', '倍率 / 帧数上限 / 锐化必须是数字；并行数请填自动或非负整数', parent=self.root)
            return
        if scale < 1:
            messagebox.showerror('参数错误', '放大倍率至少为 1（1 = 不放大只降噪）', parent=self.root)
            return
        use_dng = self.var_dng.get()
        try:
            master_v = float(self.var_master.get())
        except (ValueError, tk.TclError):
            messagebox.showerror('参数错误', '母版倍率必须是 1.0 ~ 2.0 之间的数字', parent=self.root)
            return
        if not 1.0 <= master_v <= 2.0:
            messagebox.showerror('参数错误', '母版倍率请在 1.0 ~ 2.0 之间（2.0 = 不缩的全尺寸母版）', parent=self.root)
            return
        # 2.0 == 输出倍率：process 视为不缩母版；命名标签与 process 的
        # f'{ms:g}x' 口径一致（1.5→'1.5x'、1.2→'1.2x'、2.0 走全尺寸分支）
        master = None if master_v >= scale else master_v
        deghost = self.var_deghost.get()
        rl = self.var_rl.get()
        write_jpg = self.var_jpg.get()
        skip_portrait = self.var_portrait.get()
        enhance = self.var_enhance.get()
        profile = profile_kwargs(self.var_profile.get())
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
                          'quality_profile': self.var_profile.get(),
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
                # 标签跨次运行必须稳定（组号+开始时间）：断点恢复靠标签和
                # 登记表对号。不再用 _unique_base 追 _2/_3——同名=同一组，
                # 重跑本就该覆盖旧成品（成品验收通过才会被跳过）。
                groups = []
                for gi in sel:
                    v = self.verdicts[gi - 1]
                    groups.append((burst_name(v.files), [Path(p) for p in v.files]))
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

                # 恢复判定/登记/输出验收/失败汇总都在 run_batch（可测的主线逻辑）；
                # redirect 只为把 process 的过程日志接进界面
                with contextlib.redirect_stdout(_LiveLog(self.q)):
                    result = run_batch(
                        groups, dst, kw, log=self.q.put, progress=_pb, compare_out=compare_out,
                        stop_requested=self._stop_after_group.is_set,
                        portrait_gate=skip_portrait,
                        group_started=lambda i, n, label: self.q.put(('group_started', i, n, label)))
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
                    or '并行:' in text or text.startswith('读入帧缓存')):
                self._q.put(('status', text))
        return len(s)


def open_sr_window(parent):
    """作为水印工具（photo_watermark）的子窗口打开；独立运行走 main()"""
    win = tk.Toplevel(parent)
    win.transient(parent)
    win.withdraw()
    App(win)
    win.deiconify()
    return win


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
