# 预览渲染缓存与后台缩放

主窗口预览拖动窗口缩放时不跟手：拖动过程中只有画布框变化，图片停在松手前的像素大小；
松手后等 250ms + 150ms，再把每个样式从原图整张重渲、逐个替换。改为每个样式只渲染一次
屏幕能显示的最大尺寸并缓存，窗口变化时只在后台缩放缓存、主线程贴图（用户选定的方案 A）。

## 依据

- `render_preview` 按原分辨率调色、加水印，最后才缩到 `max_size`，耗时与输出尺寸无关：
  示例照片 1.7MP，`max_size` 800 与 2400 都是约 2.4 秒/六样式。
- 从屏幕适配的 2160px 缓存用 LANCZOS 缩到 6 格大小，每格约 17ms；放在主线程做 6 格约 100ms，
  会拖慢拖动本身，所以缩放必须离开主线程。`ImageTk.PhotoImage` 生成每格 0.5ms。

## 用户可见行为

1. 拖动缩放：画布和图片一起跟随，格子少时更流畅。
2. 松手：贴上最终尺寸的一帧即结束，不再触发任何渲染。目标是松手后 300ms 内完成
   （6 格、屏幕适配缓存的基准约 100ms）。
3. 切视图、切单个视图的样式、勾选新样式：已缓存的样式立即显示，只渲染还缺的样式。
4. 首次出图和换照片后的重渲速度不变（仍受原分辨率渲染限制）。

## 不依赖 tkinter 的部分

`PreviewRenderCache` 记账“哪些样式已有有效渲染”：

- 状态：`images`（样式 → PIL 图）、`failed`（本版渲染失败的样式）、`inflight`（样式 → 正在渲染它的票据）、`version`（失效计数）。
- `invalidate()`：清空三张表，`version` 加一，返回去重后的在途票据供调用方置 `cancel`。
- `missing(styles)`：按顺序去重返回没缓存、也没在渲染的样式。失败的样式算缺失，下次刷新会重试，与现状一致。
- `begin(styles)`：生成票据 `{version, styles, results, cancel, ready}`，把样式登记进 `inflight` 并移出 `failed`。
- `deliver(ticket, style, img)`：票据已取消、`version` 过期或该样式已不属于这张票据时返回 `'stale'`；
  否则摘掉在途登记，`img` 为 `None` 时记入 `failed` 并返回 `'failed'`，否则写入 `images` 并返回 `'cached'`。
- `finish(ticket)`：摘掉仍属于该票据的在途登记。
- `state(style)`：返回 `cached`、`failed`、`pending`、`none` 之一。

`fit_preview_image(pil_img, max_w, max_h)`：输出尺寸与 `Image.thumbnail((max_w, max_h), LANCZOS)`
完全一致，不放大。需要缩小时返回新图，不需要时原样返回 `pil_img`，不拷贝源图。
`pil_img` 为 `None`，或 `max_w`、`max_h` 向下取整后不大于 0 时返回 `None`。

`preview_render_long_side(aspect, screen_w, screen_h)`：照片按 `fit_aspect_box` 放进屏幕后的长边，
上限 3200（限制内存）；`aspect` 为 `None` 时取屏幕长边。2560×1440 屏上 3:2 照片得 2160，
每个样式约 9MB，六样式约 56MB（现状约 8MB）。换照片时旧缓存整体释放。

## 主窗口接入（`select_paths_gui` 内）

- **补渲染**：`refresh_main_preview(invalidate=False)` 先立即用缓存重新贴图并刷新图注，再防抖 150ms
  调 `_ensure_rendered()`。后者按当前视图取需要的样式（全部视图是 `_preview_checked()`，
  单个视图是当前单个样式），只为 `missing` 的样式开后台线程，`max_size` 取
  `preview_render_long_side`。一张票据顺序渲染多个样式，`ready` 在 `finally` 里置位。
- **收结果**：`_poll_render(ticket)` 每 40ms 在主线程收一张、缓存一张、重新贴图；
  票据就绪或失效后调 `finish`。
- **失效**：`invalidate=True` 时对缓存调 `invalidate()`，并把返回的票据全部置 `cancel`。
  失效后格子保留旧图，直到新结果到达（与现状一致）。
  触发点只有以下调用点：`update_preview_photo`（换照片）、`brand_var` 的 trace（换品牌）、
  `_on_grade_template` 与 `_on_grade_strength`（改调色）、`open_settings` 保存返回后（改设置）。
  切视图、切单个样式、勾选样式、窗口缩放一律不失效。
- **重新贴图**：`_request_redisplay()` 把当前视图需要的（样式, 缓存图）和画布尺寸打包成最新一帧
  并唤醒 `_fit_worker`。全部视图的画布尺寸沿用 `pv_grid_canvas_w - 10`、`max(80, pv_grid_canvas_h - 5)`；
  单个视图取 `_apply_preview_layout` 配置的宽高，存入 `pv_state['single_box']`，初值 620×560。
  后台线程 `_fit_worker` 循环取最新一帧，逐格 `fit_preview_image`，结果写入 `out[帧号]`。
  主线程 `_poll_redisplay` 每 15ms 取最新完成的一帧贴到画布，每格只做 `PhotoImage` 加 `itemconfig`；
  期间又有新请求就继续追。单个视图只贴与当前单个样式一致的帧。
- **触发点**：`_apply_preview_layout()` 更新完画布尺寸后调 `_request_redisplay()`，所以拖动缩放
  只走“几何 + 贴图”，不再排 250ms 刷新。
- **图注**：`_update_captions()` 按缓存状态刷新，`cached` 深蓝，`failed` 清图并标红，`pending` 不动。
- **删除**：`_do_main_render`、`_show_main_preview_all`、`_show_main_preview_single`、
  `pv_state['seq']`、`pv_state['inflight']`、`_fit_state['job']`、`pv_placeholder_ids`。

线程约束：后台线程不碰 tkinter；缓存对象只在主线程改写；跨线程只传递普通字典
（票据的 `results`、缩放线程的 `out`）。渲染线程（每张票据一个）和缩放线程（常驻一个）
都是 daemon，随进程退出。

## 不在范围

全屏预览的 ◀▶ 切换、设置窗口里的预览、首次出图速度（每个样式约 0.4 秒的固定开销另有原因）。
`make_preview_photoimage` 保留给全屏预览使用。

## 验证

- pytest 纯函数：`PreviewRenderCache`（缺失计算、收结果的三种返回、失效后旧票据作废、取消、失败重试）、
  `fit_preview_image`（与 `thumbnail` 尺寸一致、不放大、异常入参）、`preview_render_long_side`
  （横图、竖图、未知比例、上限）。
- pytest 主窗口，沿用 `test_main_*` 的做法（替换 `tk.Tk.mainloop` 后调 `select_paths_gui`，
  `render_preview` 换成计数的假实现）：
  - 初次每个样式渲染一次，`max_size` 等于缓存长边；
  - 改窗口尺寸不触发渲染，各格图片随画布变化；
  - 切视图、切单个样式不新增渲染；
  - 新勾选只渲染该样式；
  - 改品牌后全部重渲；
  - 假实现返回 `None` 时图注标红，下次刷新重试。
- `devtests/layout_shot_grid.py` 增加“拉大窗口不触发渲染、图片贴合新画布”检查。
- 真实窗口实测：拖动缩放的渲染次数为 0，记录贴图帧数、松手到最后一帧的延迟和 6 格缓存的内存占用。
- 同步更新 `devdocs/预览功能设计.md` 的渲染流程与核心函数，以及 `devdocs/架构与模块.md`
  中涉及主窗口预览流程的描述。
