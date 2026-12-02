# -*- coding: utf-8 -*-
"""构建「照片水印」内置中文字体（安卓 / 电脑版共用）。

用法:
    py -3 devtests/build_font_subsets.py <原字体目录> <输出目录>

    例如（缓存目录 -> 仓库字体目录）:
    py -3 devtests/build_font_subsets.py "C:/Users/LQL/AppData/Local/Temp/pw_fonts" "assets/fonts"

原字体目录需包含:
    SmileySans-Oblique.ttf    得意黑 2.0.1（原样复制，不裁剪）
    ZCOOLKuaiLe-Regular.ttf   站酷快乐体（原样复制，不裁剪）
    LXGWWenKai-Regular.ttf    霞鹜文楷 v1.530 Regular（裁剪到 GB2312）
    NotoSerifSC-VF.ttf        思源宋体可变字体（可选；目录里没有就自动取
                              C:\\Windows\\Fonts\\NotoSerifSC-VF.ttf）

输出（写入输出目录，日常用法即仓库根 assets/fonts/）:
    SmileySans-Oblique.ttf          原样字节复制。上游 OFL 声明保留名 <Smiley>/<得意黑>，
                                    保留名只约束修改版，未修改版本不受影响
    ZCOOLKuaiLe-Regular.ttf         原样字节复制。上游未声明保留名
    PWWenKai-GB2312.ttf             GB2312 裁剪版。霞鹜文楷声明保留名 '霞鹜'/'霞鶩'/
                                    '落霞孤鹜'/'落霞孤鶩'/'LXGW'，其附加许可只豁免
                                    「网页字体投递」用途的子集，App 内置不在豁免范围，
                                    故文件名与内部 name 表（除依 OFL 必须原样保留的
                                    nameID 0/13/14 外）一律改为项目自有名
                                    PW WenKai GB2312 / PWWenKai-GB2312-Regular
    NotoSerifSC-Regular-GB2312.ttf  GB2312 裁剪版。上游无保留名，内部名沿用原字体，
                                    仅因静态实例化把 wght 固定为 400，PostScript 名
                                    相应定为 NotoSerifSC-Regular，并去掉 STAT 残留

GB2312 取码: 用 Python 'gb2312' 编码枚举 A1A1-A9FE 等全部有效码位（682 符号 +
6763 汉字 = 7445 字）；同一批码位再取 CP936 映射，两表仅 A1A4/A1AA 两个槽位不同
（U+00B7 间隔号、U+2014 破折号与 U+30FB/U+2015 之别），并集保证真实中文输入的
标点齐全；最后并上 ASCII 可打印区 U+0020-U+007E，共 7575 字符。裁剪用
fontTools.subset: layout_features='*' 保留默认 GSUB/GPOS 排版特性，
notdef_outline=True 保留 .notdef 原字形，不使用任何会改动字形的选项。

生成后自动逐项校验: fontTools 可打开；cmap 对必需字符集逐字检查零缺字；
Pillow 加载并渲染「风景如画」且像素非空白；思源宋体成品无 fvar 表且
OS/2.usWeightClass == 400；霞鹜文楷成品 name 表除 0/13/14 外无保留名残留；
原样复制的两款与源文件 sha256 逐字节一致。
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from PIL import Image, ImageDraw, ImageFont

# 本机已装的思源宋体可变字体位置；原字体目录里没有时回退到这里。
NOTO_SYSTEM_PATH = Path(r"C:\Windows\Fonts\NotoSerifSC-VF.ttf")

# 霞鹜文楷 OFL 声明的保留字体名；'LXGW' 按 ASCII 大小写不敏感比对。
LXGW_RESERVED = ("霞鹜", "霞鶩", "落霞孤鹜", "落霞孤鶩")
LXGW_RESERVED_ASCII = "lxgw"

# 裁剪版霞鹜文楷改用的项目自有命名（保留名条款不允许沿用原名）。
WENKAI_FAMILY = "PW WenKai GB2312"
WENKAI_FULLNAME = "PW WenKai GB2312 Regular"
WENKAI_PSNAME = "PWWenKai-GB2312-Regular"

# 思源宋体静态实例化后的命名（上游无保留名，家族名沿用）。
NOTO_FAMILY = "Noto Serif SC"
NOTO_FULLNAME = "Noto Serif SC Regular"
NOTO_PSNAME = "NotoSerifSC-Regular"

# Pillow 渲染自检用的样字。
RENDER_TEXT = "风景如画"


def log(msg: str) -> None:
    print(msg, flush=True)


def collect_required_chars() -> set:
    """枚举必需字符集: GB2312 全部有效码位（gb2312 与 cp936 并集）+ ASCII 可打印区。

    gb2312 编码共 7445 个有效字（符号区 A1A1-A9FE 在内）；cp936 对同一批码位仅
    A1A4/A1AA 两处映射不同，并上之后真实中文标点（·—）两套口径都齐。
    """
    chars = set()
    for lead in range(0xA1, 0xF8):
        for trail in range(0xA1, 0xFF):
            pair = bytes((lead, trail))
            try:
                chars.add(pair.decode("gb2312"))
            except UnicodeDecodeError:
                continue
            try:  # 同一码位的 CP936 口径（若与 gb2312 不同则一并保留）
                chars.add(pair.decode("cp936"))
            except UnicodeDecodeError:
                pass
    chars.update(chr(code) for code in range(0x20, 0x7F))
    return chars


def make_subset_options() -> subset.Options:
    """裁剪选项: 只做减法，不改动任何保留字形的形状。"""
    opts = subset.Options()
    opts.layout_features = "*"   # 保留全部默认 GSUB/GPOS 排版特性
    opts.name_IDs = "*"          # 保留全部 name 记录（后续自行改名）
    opts.name_languages = "*"
    opts.name_legacy = True
    opts.notdef_outline = True   # 保留 .notdef 原字形轮廓
    opts.glyph_names = False     # 丢弃字形内部名，不影响形状、减小体积
    return opts


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_rfn_leak(font: TTFont) -> list:
    """检查 name 表中除 0/13/14 外是否还有保留名残留，返回违规条目列表。"""
    leaks = []
    for rec in font["name"].names:
        if rec.nameID in (0, 13, 14):
            continue  # 版权/许可声明依 OFL 必须原样保留，其中含保留名属正常署名
        try:
            text = rec.toUnicode()
        except UnicodeDecodeError:
            text = str(rec.string)
        low = text.lower()
        if any(r in text for r in LXGW_RESERVED) or LXGW_RESERVED_ASCII in low:
            leaks.append((rec.nameID, rec.platformID, rec.langID, text[:60]))
    return leaks


def rename_wenkai(font: TTFont) -> None:
    """把霞鹜文楷裁剪版的 name 表改成项目自有名（0/13/14 原样保留）。"""
    name = font["name"]
    version = name.getDebugName(5) or "Version 1.0"
    dropped = []
    for rec in list(name.names):
        nid = rec.nameID
        if nid in (0, 13, 14):
            continue
        if nid in (1, 16):
            rec.string = WENKAI_FAMILY
        elif nid in (2, 17):
            rec.string = "Regular"
        elif nid == 4:
            rec.string = WENKAI_FULLNAME
        elif nid == 6:
            rec.string = WENKAI_PSNAME
        elif nid == 3:
            rec.string = f"{version};{WENKAI_PSNAME}"
        else:
            # 其余条目（厂商、网址等）若含保留名则整条删除，避免伪造内容
            try:
                text = rec.toUnicode()
            except UnicodeDecodeError:
                text = ""
            low = text.lower()
            if any(r in text for r in LXGW_RESERVED) or LXGW_RESERVED_ASCII in low:
                dropped.append((nid, rec.platformID, rec.langID, text[:50]))
                name.removeNames(nameID=nid, platformID=rec.platformID,
                                 platEncID=rec.platEncID, langID=rec.langID)
    for nid, pid, lid, text in dropped:
        log(f"    删除含保留名的 name 条目: ID {nid} plat{pid} lang{lid} {text!r}")


def build_wenkai(src: Path, dst: Path, required: set) -> None:
    """霞鹜文楷: 裁剪到 GB2312 并改名（保留名条款）。"""
    font = TTFont(str(src))
    missing = [c for c in required if ord(c) not in font.getBestCmap()]
    if missing:
        raise SystemExit(f"[霞鹜文楷] 原字体缺 {len(missing)} 个必需字符, "
                         f"样例: {[hex(ord(c)) for c in missing[:10]]}")
    ss = subset.Subsetter(options=make_subset_options())
    ss.populate(unicodes=sorted(ord(c) for c in required))
    ss.subset(font)
    rename_wenkai(font)
    font.save(str(dst))
    font.close()


def build_noto(src: Path, dst: Path, required: set) -> None:
    """思源宋体: wght=400 静态实例化 + 裁剪到 GB2312。"""
    font = TTFont(str(src))
    missing = [c for c in required if ord(c) not in font.getBestCmap()]
    if missing:
        raise SystemExit(f"[思源宋体] 原字体缺 {len(missing)} 个必需字符, "
                         f"样例: {[hex(ord(c)) for c in missing[:10]]}")
    instancer.instantiateVariableFont(font, {"wght": 400}, inplace=True)
    if "fvar" in font:
        raise SystemExit("[思源宋体] 实例化后仍残留 fvar 表")
    # 静态字体不再需要 STAT 及其引用的实例名记录（nameID >= 256）
    opts = make_subset_options()
    opts.drop_tables = list(opts.drop_tables) + ["STAT"]
    ss = subset.Subsetter(options=opts)
    ss.populate(unicodes=sorted(ord(c) for c in required))
    ss.subset(font)
    # 上游无保留名，家族名沿用；仅把 ExtraLight 默认实例名改成 Regular 口径
    name = font["name"]
    for rec in list(name.names):
        if rec.nameID == 256:
            name.removeNames(nameID=256)  # 清掉 STAT 遗留的实例名记录
    name.setName(NOTO_FAMILY, 1, 3, 1, 0x409)
    name.setName("Regular", 2, 3, 1, 0x409)
    version = name.getDebugName(5) or "Version 1.0"
    name.setName(f"{version};{NOTO_PSNAME}", 3, 3, 1, 0x409)
    name.setName(NOTO_FULLNAME, 4, 3, 1, 0x409)
    name.setName(NOTO_PSNAME, 6, 3, 1, 0x409)
    name.setName(NOTO_FAMILY, 16, 3, 1, 0x409)
    name.setName("Regular", 17, 3, 1, 0x409)
    # 粗细与字重口径对齐 Regular
    if "OS/2" in font:
        font["OS/2"].usWeightClass = 400
        fs = font["OS/2"].fsSelection
        fs = (fs | 0x40) & ~0x20 & ~0x01  # 置 REGULAR, 清 BOLD/ITALIC
        font["OS/2"].fsSelection = fs
    if "head" in font:
        font["head"].macStyle &= ~0b11
    font.save(str(dst))
    font.close()


def verify_font(path: Path, required: set | None, expect_no_fvar: bool,
                expect_weight: int | None, compare_src: Path | None) -> dict:
    """对单个成品做全套校验，失败即抛异常终止。"""
    info = {"path": path, "size": path.stat().st_size}
    # 1) fontTools 可打开
    font = TTFont(str(path), lazy=True)
    # 2) cmap 覆盖必需字符集（逐字检查）
    if required is not None:
        cmap = font.getBestCmap()
        missing = [c for c in required if ord(c) not in cmap]
        if missing:
            font.close()
            raise SystemExit(f"[{path.name}] cmap 缺 {len(missing)} 个必需字符, "
                             f"样例: {[hex(ord(c)) for c in missing[:10]]}")
        info["covered"] = len(required)
    info["names"] = {nid: font["name"].getDebugName(nid) for nid in (1, 4, 6)}
    info["fvar"] = "fvar" in font
    info["weight"] = font["OS/2"].usWeightClass if "OS/2" in font else None
    if expect_no_fvar and info["fvar"]:
        font.close()
        raise SystemExit(f"[{path.name}] 不应存在 fvar 表")
    if expect_weight is not None and info["weight"] != expect_weight:
        font.close()
        raise SystemExit(f"[{path.name}] usWeightClass={info['weight']} != {expect_weight}")
    # 2b) 保留名残留检查（仅霞鹜文楷成品调用时传入）
    font.close()
    # 3) Pillow 能加载并渲染「风景如画」
    img = Image.new("L", (280, 72), 255)
    draw = ImageDraw.Draw(img)
    draw.text((6, 6), RENDER_TEXT, font=ImageFont.truetype(str(path), 48), fill=0)
    lo, _ = img.getextrema()
    if lo >= 128:
        raise SystemExit(f"[{path.name}] Pillow 渲染结果为空白")
    info["rendered"] = True
    # 4) 原样复制项核对逐字节一致
    if compare_src is not None:
        if sha256(compare_src) != sha256(path):
            raise SystemExit(f"[{path.name}] 与源文件 sha256 不一致")
        info["identical"] = True
    return info


def find_source(src: Path, filename: str) -> Path | None:
    """在源目录找原字体: 先看直接子项, 再递归搜索（兼容按字体分子目录的缓存布局）。"""
    direct = src / filename
    if direct.exists():
        return direct
    hits = sorted(p for p in src.rglob(filename))
    return hits[0] if hits else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="构建「照片水印」内置中文字体（得意黑/站酷快乐体原样复制, "
                    "霞鹜文楷与思源宋体裁剪到 GB2312）")
    ap.add_argument("src_dir", help="原字体文件所在目录")
    ap.add_argument("out_dir", help="输出目录（仓库内即 assets/fonts）")
    args = ap.parse_args(argv)

    src = Path(args.src_dir)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    files = {}
    for key, filename in (("smiley", "SmileySans-Oblique.ttf"),
                          ("kuaile", "ZCOOLKuaiLe-Regular.ttf"),
                          ("wenkai", "LXGWWenKai-Regular.ttf"),
                          ("noto", "NotoSerifSC-VF.ttf")):
        found = find_source(src, filename)
        if found:
            files[key] = found
        elif key == "noto":
            files[key] = NOTO_SYSTEM_PATH
            log(f"[思源宋体] 原字体目录无 NotoSerifSC-VF.ttf, 使用系统字体: {NOTO_SYSTEM_PATH}")
    for key, path in files.items():
        if not path.exists():
            raise SystemExit(f"缺少源文件: {path}")
    missing = [k for k in ("smiley", "kuaile", "wenkai", "noto") if k not in files]
    if missing:
        raise SystemExit(f"缺少源文件: {missing}")
    for key, path in files.items():
        if not path.exists():
            raise SystemExit(f"缺少源文件: {path}")

    required = collect_required_chars()
    log(f"必需字符集: GB2312(gb2312∪cp936) + ASCII, 共 {len(required)} 字")

    # 1) 得意黑 / 站酷快乐体: 原样字节复制
    plain = [("SmileySans-Oblique.ttf", files["smiley"], "得意黑"),
             ("ZCOOLKuaiLe-Regular.ttf", files["kuaile"], "站酷快乐体")]
    results = []
    for name, source, label in plain:
        dst = out / name
        shutil.copyfile(source, dst)
        info = verify_font(dst, required=None, expect_no_fvar=False,
                           expect_weight=None, compare_src=source)
        log(f"[{label}] 原样复制 {name} ({info['size'] / 1048576:.2f} MB, "
            f"sha256 与源一致, Pillow 渲染通过)")
        results.append((label, dst, info))

    # 2) 霞鹜文楷: 裁剪 + 改名
    dst = out / "PWWenKai-GB2312.ttf"
    log("[霞鹜文楷] 裁剪 GB2312 并按保留名条款改名 ...")
    build_wenkai(files["wenkai"], dst, required)
    info = verify_font(dst, required=required, expect_no_fvar=False,
                       expect_weight=None, compare_src=None)
    font = TTFont(str(dst), lazy=True)
    leaks = check_rfn_leak(font)
    font.close()
    if leaks:
        raise SystemExit(f"[PWWenKai-GB2312.ttf] name 表仍有保留名残留: {leaks}")
    info["rfn_clean"] = True
    log(f"[霞鹜文楷] 生成 PWWenKai-GB2312.ttf ({info['size'] / 1048576:.2f} MB, "
        f"family={info['names'][1]!r}, cmap {info['covered']}/{len(required)}, "
        f"Pillow 渲染通过, name 表无保留名残留)")
    results.append(("霞鹜文楷", dst, info))

    # 3) 思源宋体: 实例化 + 裁剪
    dst = out / "NotoSerifSC-Regular-GB2312.ttf"
    log("[思源宋体] wght=400 实例化并裁剪 GB2312 ...")
    build_noto(files["noto"], dst, required)
    info = verify_font(dst, required=required, expect_no_fvar=True,
                       expect_weight=400, compare_src=None)
    log(f"[思源宋体] 生成 NotoSerifSC-Regular-GB2312.ttf "
        f"({info['size'] / 1048576:.2f} MB, family={info['names'][1]!r}, "
        f"ps={info['names'][6]!r}, 无 fvar, usWeightClass={info['weight']}, "
        f"cmap {info['covered']}/{len(required)}, Pillow 渲染通过)")
    results.append(("思源宋体", dst, info))

    log("\n==== 汇总 ====")
    for label, path, info in results:
        log(f"{label}\t{path.name}\t{info['size']} 字节\t"
            f"family={info['names'][1]!r}\tfull={info['names'][4]!r}\t"
            f"ps={info['names'][6]!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
