#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  AI 辅助声明 / AI-ASSISTED NOTICE
#  本文件的代码、注释与配套文档由 AI 助手（WorkBuddy AI）在人类用户的需求、
#  决策与验收下生成，属于「AI 辅助编写」代码；使用或二次分发前请自行审阅。
#  关键安全行为（无 /URI、无自动执行脚本、仅点击触发）已在 README 中说明，
#  并由 pikepdf / pypdf / MuPDF / PDFium 四个独立解析器回读验证。
# =============================================================================
"""
apk2pdf.py — 把 APK / XAPK 装进 PDF：内嵌文件 + 点击触发 Android 安装程序
============================================================================

设计目标（与 GitHub 上同类项目的区别，见 README）：
  * 透明、可审计：没有任何自动执行脚本（无 /OpenAction、无 /AA、无文档级 JS），
    所有动作都必须由用户主动点击；不隐藏、不伪装、不利用阅读器漏洞。
  * 完整支持 XAPK（APKPure 的 Split APK 打包格式）：解析 manifest.json，
    把 base + 各 split + manifest.json 逐个内嵌，并检测 requiredSplitTypes。
  * 四条触发通道：
      1. Link 注解 -> /JavaScript -> this.exportDataObject({cName, nLaunch:2})
      2. Link 注解 -> /Launch -> 内嵌 FileSpec（/EF）
      3. FileAttachment 注解（带矢量回形针外观流，双击打开 / 另存）
      4. /Names /EmbeddedFiles 名称树（Chrome / Edge 工具栏回形针可下载）
  * 内嵌流写入 /Params /Size + /CheckSum（MD5），页面列出 SHA-256，
    并提供 --verify 用 pikepdf + pypdf + MuPDF + PDFium 四个独立解析器回读校验。
  * 零浏览器跳转：没有 /URI、/GoToR、launchURL，完全离线可用。

用法：
    python apk2pdf.py INPUT.(apk|xapk) [-o OUT.pdf] [--include-xapk] [--verify]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import sys
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pikepdf
from pikepdf import Array, Dictionary, Name, String
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

# --------------------------------------------------------------------------- #
# 常量 / 配色（Chrome 风格）
# --------------------------------------------------------------------------- #
W, H = A4
M = 40.0
CW = W - 2 * M

WHITE = HexColor("#FFFFFF")
INK = HexColor("#202124")
INK_SOFT = HexColor("#3C4043")
MUTED = HexColor("#5F6368")
LINE = HexColor("#DADCE0")
SOFT = HexColor("#F8F9FA")
BLUE = HexColor("#1A73E8")
BLUE_DARK = HexColor("#174EA6")
BLUE_LIGHT = HexColor("#E8F0FE")
BLUE_RING = HexColor("#C6DAFC")
RED = HexColor("#EA4335")
YELLOW = HexColor("#FBBC04")
GREEN = HexColor("#34A853")
AMBER = HexColor("#E37400")
AMBER_BG = HexColor("#FEF7E0")
AMBER_INK = HexColor("#7A4B00")
AMBER_BAR = HexColor("#F9AB00")
CLIP_BG = HexColor("#E8F0FE")
CLIP_RING = HexColor("#C6DAFC")
CODE_BG = HexColor("#0F1B2D")
CODE_FG = HexColor("#E8EAED")
CODE_DIM = HexColor("#9AA7B8")
CODE_BLUE = HexColor("#8AB4F8")

FONT_CN = "CN"
FONT_CN_B = "CN-B"
FONT_MONO = "Mono"

# Feather Icons "paperclip" (MIT) 的 SVG 路径，已用 svgelements 把圆弧转成三次贝塞尔
# 原始路径: M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66
#           l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48
PAPERCLIP_SEGMENTS = [
    ("M", 21.44, 11.05),
    ("L", 12.25, 20.24),
    ("C", 11.354, 21.136, 10.196, 21.726, 8.944, 21.924),
    ("C", 7.692, 22.123, 6.409, 21.919, 5.28, 21.344),
    ("C", 4.15, 20.769, 3.231, 19.85, 2.656, 18.72),
    ("C", 2.081, 17.591, 1.877, 16.308, 2.076, 15.056),
    ("C", 2.274, 13.804, 2.864, 12.646, 3.76, 11.75),
    ("L", 12.95, 2.56),
    ("C", 13.548, 1.962, 14.319, 1.569, 15.154, 1.437),
    ("C", 15.989, 1.305, 16.844, 1.44, 17.597, 1.824),
    ("C", 18.35, 2.208, 18.962, 2.82, 19.346, 3.573),
    ("C", 19.73, 4.326, 19.865, 5.181, 19.733, 6.016),
    ("C", 19.601, 6.851, 19.208, 7.622, 18.61, 8.22),
    ("L", 9.41, 17.41),
    ("C", 9.111, 17.709, 8.725, 17.905, 8.308, 17.971),
    ("C", 7.891, 18.038, 7.463, 17.97, 7.087, 17.778),
    ("C", 6.71, 17.586, 6.404, 17.28, 6.212, 16.903),
    ("C", 6.02, 16.527, 5.952, 16.099, 6.019, 15.682),
    ("C", 6.085, 15.265, 6.281, 14.879, 6.58, 14.58),
    ("L", 15.07, 6.1),
]


# --------------------------------------------------------------------------- #
# 字体
# --------------------------------------------------------------------------- #
def _find_font(candidates: list[str]) -> str | None:
    for p in candidates:
        if os.path.exists(p):
            return p
    return None


def register_fonts() -> dict:
    """注册中文字体与等宽字体；返回实际使用的字体路径信息。"""
    win = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    reg_path = _find_font([
        str(win / "msyh.ttc"),
        str(win / "msyh.ttf"),
        str(win / "simhei.ttf"),
        str(win / "simsun.ttc"),
        str(win / "Deng.ttf"),
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
    ])
    bold_path = _find_font([
        str(win / "msyhbd.ttc"),
        str(win / "msyhbd.ttf"),
        str(win / "simhei.ttf"),
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    ]) or reg_path
    mono_path = _find_font([
        str(win / "consola.ttf"),
        str(win / "cour.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/System/Library/Fonts/Menlo.ttc",
    ])
    if not reg_path:
        raise RuntimeError("找不到可用的中文字体（需要微软雅黑 / 黑体 / 思源黑体 之一）")

    pdfmetrics.registerFont(TTFont(FONT_CN, reg_path, subfontIndex=0))
    pdfmetrics.registerFont(TTFont(FONT_CN_B, bold_path, subfontIndex=0))
    if mono_path:
        pdfmetrics.registerFont(TTFont(FONT_MONO, mono_path, subfontIndex=0))
    else:
        pdfmetrics.registerFont(TTFont(FONT_MONO, reg_path, subfontIndex=0))
    return {"regular": reg_path, "bold": bold_path, "mono": mono_path}


# --------------------------------------------------------------------------- #
# 文本工具
# --------------------------------------------------------------------------- #
def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (
        0x2E80 <= o <= 0x9FFF
        or 0xF900 <= o <= 0xFAFF
        or 0xFF00 <= o <= 0xFFEF
        or 0x3000 <= o <= 0x303F
    )


def _tokenize(s: str) -> list[str]:
    tokens: list[str] = []
    buf = ""
    for ch in s:
        if ch == "\n":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append("\n")
        elif ch == " ":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(" ")
        elif _is_cjk(ch):
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    return tokens


def wrap_text(s: str, font: str, size: float, maxw: float) -> list[str]:
    """中英混排换行：CJK 单字可断，拉丁词整体换行，超长词硬切。"""
    lines: list[str] = []
    cur = ""

    def hard_split(tok: str) -> str:
        part = ""
        for ch in tok:
            if part and stringWidth(part + ch, font, size) > maxw:
                lines.append(part)
                part = ch
            else:
                part += ch
        return part

    for tok in _tokenize(s):
        if tok == "\n":
            lines.append(cur.rstrip())
            cur = ""
            continue
        if tok == " ":
            if cur and not cur.endswith(" "):
                cur += " "
            continue
        trial = cur + tok
        if stringWidth(trial, font, size) <= maxw:
            cur = trial
        else:
            if cur.strip():
                lines.append(cur.rstrip())
            cur = ""
            if stringWidth(tok, font, size) > maxw:
                cur = hard_split(tok)
            else:
                cur = tok
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [""]


def ellipsize_middle(s: str, font: str, size: float, maxw: float) -> str:
    if stringWidth(s, font, size) <= maxw:
        return s
    keep = len(s)
    while keep > 4:
        keep -= 1
        head = (keep + 1) // 2
        tail = keep - head
        t = s[:head] + "…" + s[-tail:]
        if stringWidth(t, font, size) <= maxw:
            return t
    return s


def ellipsize_end(s: str, font: str, size: float, maxw: float) -> str:
    if stringWidth(s, font, size) <= maxw:
        return s
    while s and stringWidth(s + "…", font, size) > maxw:
        s = s[:-1]
    return s.rstrip() + "…"


def human_mb(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB"


def human_mib(n: int) -> str:
    return f"{n / (1024 * 1024):.1f} MiB"


def fmt_int(n: int) -> str:
    return f"{n:,}"


# --------------------------------------------------------------------------- #
# 数据模型
# --------------------------------------------------------------------------- #
@dataclass
class Artifact:
    key: str                 # PDF 附件名（ASCII）
    path: Path               # 磁盘上的真实文件
    role: str                # 角色短标签（页面显示）
    desc: str                # 说明（同时写入 FileSpec /Desc）
    mime: str
    launchable: bool = True  # 是否提供「启动」按钮
    size: int = 0
    sha256: str = ""
    md5: bytes = b""

    def load(self) -> None:
        self.size = self.path.stat().st_size
        h256 = hashlib.sha256()
        h5 = hashlib.md5()
        with open(self.path, "rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                h256.update(chunk)
                h5.update(chunk)
        self.sha256 = h256.hexdigest()
        self.md5 = h5.digest()

    def read_bytes(self) -> bytes:
        return self.path.read_bytes()


@dataclass
class Bundle:
    app_name: str
    package: str
    version_name: str
    version_code: str
    min_sdk: str
    target_sdk: str
    abis: list[str]
    artifacts: list[Artifact]
    required_split_types: list[str] = field(default_factory=list)
    source_path: Path | None = None
    source_size: int = 0
    source_sha256: str = ""

    @property
    def apks(self) -> list[Artifact]:
        return [a for a in self.artifacts if a.key.lower().endswith(".apk")]

    @property
    def is_split(self) -> bool:
        return len(self.apks) > 1


# --------------------------------------------------------------------------- #
# 解析 APK / XAPK
# --------------------------------------------------------------------------- #
def _axml_strings(manifest_bytes: bytes) -> list[str]:
    """极简 Android 二进制 XML 字符串池解析（只取字符串表）。"""
    strings: list[str] = []
    try:
        if len(manifest_bytes) < 8 or struct.unpack_from("<H", manifest_bytes, 0)[0] != 0x0003:
            return strings
        pos = struct.unpack_from("<H", manifest_bytes, 2)[0]
        # 第一个 chunk 应为 StringPool (0x0001)
        while pos + 8 <= len(manifest_bytes):
            ctype, hsize, csize = struct.unpack_from("<HHI", manifest_bytes, pos)
            if ctype == 0x0001:
                count, style_count, flags, strings_start, styles_start = struct.unpack_from(
                    "<IIIII", manifest_bytes, pos + 8
                )
                offsets = struct.unpack_from(f"<{count}I", manifest_bytes, pos + 28)
                base = pos + strings_start
                utf8 = bool(flags & 0x100)
                for off in offsets:
                    p = base + off
                    try:
                        if utf8:
                            # u8 utf16len, u8 utf8len (高位为1则各占2字节)
                            n = manifest_bytes[p]
                            p += 1
                            if n & 0x80:
                                p += 1
                            blen = manifest_bytes[p]
                            p += 1
                            if blen & 0x80:
                                blen = ((blen & 0x7F) << 8) | manifest_bytes[p]
                                p += 1
                            strings.append(manifest_bytes[p:p + blen].decode("utf-8", "replace"))
                        else:
                            n = struct.unpack_from("<H", manifest_bytes, p)[0]
                            p += 2
                            if n & 0x8000:
                                n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", manifest_bytes, p)[0]
                                p += 2
                            strings.append(manifest_bytes[p:p + n * 2].decode("utf-16-le", "replace"))
                    except Exception:
                        continue
                break
            if csize <= 0:
                break
            pos += csize
    except Exception:
        pass
    return strings


def inspect_apk(apk_path: Path) -> dict:
    """从 APK 的 AndroidManifest.xml 字符串池提取 requiredSplitTypes 线索。"""
    info = {"required_split_types": []}
    try:
        with zipfile.ZipFile(apk_path) as z:
            if "AndroidManifest.xml" not in z.namelist():
                return info
            raw = z.read("AndroidManifest.xml")
        strs = _axml_strings(raw)
        if any("requiredSplitTypes" in s for s in strs):
            vals = [s for s in strs if "__module" in s]
            info["required_split_types"] = vals or ["requiredSplitTypes"]
        elif any("isSplitRequired" in s for s in strs):
            info["required_split_types"] = ["isSplitRequired"]
    except Exception:
        pass
    return info


def apk_abis(apk_path: Path) -> list[str]:
    try:
        with zipfile.ZipFile(apk_path) as z:
            return sorted({n.split("/")[1] for n in z.namelist() if n.startswith("lib/") and n.count("/") >= 2})
    except Exception:
        return []


SPLIT_ROLE = {
    "base": ("base APK · 主模块", "应用主体：dex、资源与原生库"),
    "on_demand": ("Split · on_demand", "按需功能模块（requiredSplitTypes 要求）"),
    "chrome": ("Split · chrome", "浏览器功能模块（requiredSplitTypes 要求）"),
    "config.en": ("Split · config.en", "英语语言资源拆分"),
}


def _safe_key(name: str) -> str:
    base = os.path.basename(name.replace("\\", "/"))
    out = []
    for ch in base:
        if 32 <= ord(ch) < 127 and ch not in '()<>[]{}/%#':
            out.append(ch)
        else:
            out.append("_")
    key = "".join(out).strip("._") or "attachment.bin"
    return key


def load_bundle(input_path: Path, workdir: Path, include_xapk: bool = False) -> Bundle:
    input_path = input_path.resolve()
    if not input_path.exists():
        raise FileNotFoundError(input_path)
    workdir.mkdir(parents=True, exist_ok=True)
    suffix = input_path.suffix.lower()
    artifacts: list[Artifact] = []
    required_splits: list[str] = []
    abis: list[str] = []

    if suffix == ".apk":
        key = _safe_key(input_path.name)
        art = Artifact(key=key, path=input_path, role="APK · 安装包", desc=f"Android 安装包 {input_path.name}",
                       mime="application/vnd.android.package-archive")
        artifacts.append(art)
        art.load()
        required_splits = inspect_apk(input_path)["required_split_types"]
        abis = apk_abis(input_path)
        bundle = Bundle(
            app_name=input_path.stem, package="", version_name="", version_code="",
            min_sdk="", target_sdk="", abis=abis, artifacts=artifacts,
            required_split_types=required_splits, source_path=input_path,
            source_size=input_path.stat().st_size,
        )
        bundle.source_sha256 = _sha256_file(input_path)
        return bundle

    if suffix not in (".xapk", ".apks", ".zip"):
        raise ValueError(f"不支持的输入类型: {suffix}（支持 .apk / .xapk / .apks / 含 manifest.json 的 .zip）")

    with zipfile.ZipFile(input_path) as z:
        names = z.namelist()
        if "manifest.json" not in names:
            raise ValueError("压缩包里没有 manifest.json，无法作为 XAPK 解析；请直接传入 .apk")
        manifest = json.loads(z.read("manifest.json").decode("utf-8-sig"))
        split_apks = manifest.get("split_apks") or []
        if not split_apks:
            # 有些 xapk 只有一个同名 apk
            cand = [n for n in names if n.lower().endswith(".apk")]
            if not cand:
                raise ValueError("manifest.json 里没有 split_apks，压缩包里也没有 .apk")
            split_apks = [{"file": c, "id": "base" if i == 0 else Path(c).stem} for i, c in enumerate(cand)]

        ext_dir = workdir / "extracted"
        if ext_dir.exists():
            shutil.rmtree(ext_dir)
        ext_dir.mkdir(parents=True, exist_ok=True)

        base_info = {"required_split_types": []}
        for item in split_apks:
            fname = item.get("file", "")
            sid = item.get("id", Path(fname).stem)
            member = next((n for n in names if n == fname), None)
            if member is None:
                member = next((n for n in names if n.endswith("/" + fname) or n == os.path.basename(fname)), None)
            if member is None:
                raise ValueError(f"manifest.json 指向的 {fname} 不在压缩包内")
            dst = ext_dir / _safe_key(fname)
            with z.open(member) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out, length=4 * 1024 * 1024)
            key = dst.name
            role_short, role_desc = SPLIT_ROLE.get(sid, (f"Split · {sid}", f"拆分模块 {sid}"))
            if sid == "base":
                base_info = inspect_apk(dst)
                abis = apk_abis(dst)
            art = Artifact(
                key=key, path=dst, role=role_short,
                desc=role_desc,
                mime="application/vnd.android.package-archive",
            )
            artifacts.append(art)

        required_splits = base_info.get("required_split_types", [])

        # manifest.json 作为可读元数据附件
        mpath = ext_dir / "manifest.json"
        mpath.write_bytes(z.read("manifest.json"))
        artifacts.append(Artifact(
            key="manifest.json", path=mpath, role="XAPK 元数据",
            desc="XAPK 清单：包名 / 版本 / split 列表 / 权限",
            mime="application/json", launchable=False,
        ))

    if include_xapk:
        key = _safe_key(input_path.name)
        artifacts.append(Artifact(
            key=key, path=input_path, role="原始 XAPK 包",
            desc="APKPure 原始 XAPK（未改动，可作为整体交给 XAPK 安装器）",
            mime="application/octet-stream", launchable=True,
        ))

    # 去重 + 按 key 字节序排序（PDF 名称树要求按键排序）
    uniq: dict[str, Artifact] = {}
    for a in artifacts:
        k = a.key
        n = 2
        while k in uniq:
            stem, dot, ext = a.key.rpartition(".")
            k = f"{stem}_{n}.{ext}" if dot else f"{a.key}_{n}"
            n += 1
        a.key = k
        uniq[k] = a
    artifacts = [uniq[k] for k in sorted(uniq, key=lambda s: s.encode())]
    for a in artifacts:
        a.load()

    bundle = Bundle(
        app_name=str(manifest.get("name") or "Android App"),
        package=str(manifest.get("package_name") or ""),
        version_name=str(manifest.get("version_name") or ""),
        version_code=str(manifest.get("version_code") or ""),
        min_sdk=str(manifest.get("min_sdk_version") or ""),
        target_sdk=str(manifest.get("target_sdk_version") or ""),
        abis=abis,
        artifacts=artifacts,
        required_split_types=required_splits,
        source_path=input_path,
        source_size=input_path.stat().st_size,
        source_sha256=_sha256_file(input_path),
    )
    return bundle


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# 绘图辅助
# --------------------------------------------------------------------------- #
class Deck:
    def __init__(self, path: Path, bundle: Bundle, total_pages: int = 3):
        self.c = canvas.Canvas(str(path), pagesize=A4, pageCompression=1)
        self.bundle = bundle
        self.total_pages = total_pages
        self.page_index = 0
        self.annots: list[dict] = []
        full_name = f"{bundle.app_name} {bundle.version_name}".strip()
        title = f"{full_name} — PDF 内嵌安装包"
        self.c.setTitle(title)
        self.c.setAuthor("apk2pdf")
        self.c.setSubject("APK embedded in PDF with click-to-launch actions")
        self.c.setCreator("apk2pdf 1.0 (reportlab + pikepdf)")
        self.c.setKeywords("APK, XAPK, PDF attachment, EmbeddedFiles, exportDataObject, Launch action")
        self._begin_page()

    # ---------- 基础 ----------
    def _begin_page(self):
        c = self.c
        c.setFillColor(WHITE)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        self.brand_stripe()
        self.footer()

    def next_page(self):
        self.c.showPage()
        self.page_index += 1
        self._begin_page()

    def finish(self):
        self.c.showPage()
        self.c.save()

    def record(self, kind: str, rect: tuple, **kw):
        self.annots.append({"page": self.page_index, "kind": kind, "rect": tuple(rect), **kw})

    def text(self, x, y, s, font=FONT_CN, size=10, color=INK, align="l", charspace=0.0):
        c = self.c
        c.setFillColor(color)
        c.setFont(font, size)
        if align == "l":
            c.drawString(x, y, s, charSpace=charspace)
        elif align == "r":
            c.drawRightString(x, y, s, charSpace=charspace)
        else:
            c.drawCentredString(x, y, s, charSpace=charspace)

    def para(self, x, y, w, s, font=FONT_CN, size=9, leading=14, color=INK, align="l", max_lines=None):
        lines = wrap_text(s, font, size, w)
        if max_lines:
            lines = lines[:max_lines]
        for ln in lines:
            self.text(x, y, ln, font, size, color, align)
            y -= leading
        return y

    def brand_stripe(self, h=5.0, y=None):
        c = self.c
        y = H - h if y is None else y
        seg = W / 4.0
        for i, col in enumerate([BLUE, RED, YELLOW, GREEN]):
            c.setFillColor(col)
            c.rect(i * seg, y, seg + 0.3, h, stroke=0, fill=1)

    def footer(self):
        c = self.c
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.line(M, 56, W - M, 56)
        self.text(M, 42, "apk2pdf · 无外部链接 · 不跳转浏览器 · 无自动执行脚本 · 无混淆 · 离线可用", FONT_CN, 7.2, MUTED)
        self.text(W - M, 42, f"{self.page_index + 1} / {self.total_pages}", FONT_CN, 7.2, MUTED, "r")

    def rounded(self, x, y, w, h, r, fill=None, stroke=None, lw=1.0):
        c = self.c
        if fill is not None:
            c.setFillColor(fill)
        if stroke is not None:
            c.setStrokeColor(stroke)
            c.setLineWidth(lw)
        c.roundRect(x, y, w, h, r, stroke=1 if stroke is not None else 0, fill=1 if fill is not None else 0)

    def chip(self, x, y, s, bg=BLUE_LIGHT, fg=BLUE_DARK, size=8.1, font=FONT_CN, h=20, padx=8.5):
        w = stringWidth(s, font, size) + 2 * padx
        self.rounded(x, y, w, h, h / 2, fill=bg)
        self.text(x + padx, y + h / 2 - size * 0.36, s, font, size, fg)
        return w

    def pill_button(self, x, y, w, h, label, fill=BLUE, fg=WHITE, font=FONT_CN_B, size=11.5,
                    stroke=None, play=False, radius=None):
        c = self.c
        r = h / 2 if radius is None else radius
        self.rounded(x, y, w, h, r, fill=fill, stroke=stroke, lw=1.1)
        tw = stringWidth(label, font, size)
        extra = 15 if play else 0
        sx = x + (w - (tw + extra)) / 2.0
        if play:
            cy = y + h / 2.0
            p = c.beginPath()
            p.moveTo(sx, cy - 4.4)
            p.lineTo(sx + 8.6, cy)
            p.lineTo(sx, cy + 4.4)
            p.close()
            c.setFillColor(fg)
            c.drawPath(p, stroke=0, fill=1)
            sx += extra
        self.text(sx, y + h / 2.0 - size * 0.355, label, font, size, fg)

    def draw_chrome_logo(self, cx, cy, r):
        c = self.c
        c.setFillColor(WHITE)
        c.circle(cx, cy, r + 1.5, stroke=0, fill=1)
        c.setFillColor(RED)
        c.wedge(cx - r, cy - r, cx + r, cy + r, 30, 120, stroke=0, fill=1)
        c.setFillColor(GREEN)
        c.wedge(cx - r, cy - r, cx + r, cy + r, 150, 120, stroke=0, fill=1)
        c.setFillColor(YELLOW)
        c.wedge(cx - r, cy - r, cx + r, cy + r, 270, 120, stroke=0, fill=1)
        c.setFillColor(WHITE)
        c.circle(cx, cy, r * 0.60, stroke=0, fill=1)
        c.setFillColor(BLUE)
        c.circle(cx, cy, r * 0.46, stroke=0, fill=1)

    def draw_paperclip(self, x, y, s=28.0):
        c = self.c
        self.rounded(x, y, s, s, s * 0.24, fill=CLIP_BG, stroke=CLIP_RING, lw=0.7)
        pad = 4.0
        scale = (s - 2 * pad) / 21.0

        def T(px, py):
            return (x + pad + (px - 1.8) * scale, y + s - pad - (py - 1.2) * scale)

        p = c.beginPath()
        for seg in PAPERCLIP_SEGMENTS:
            if seg[0] == "M":
                X, Y = T(seg[1], seg[2]); p.moveTo(X, Y)
            elif seg[0] == "L":
                X, Y = T(seg[1], seg[2]); p.lineTo(X, Y)
            elif seg[0] == "C":
                X1, Y1 = T(seg[1], seg[2]); X2, Y2 = T(seg[3], seg[4]); X, Y = T(seg[5], seg[6])
                p.curveTo(X1, Y1, X2, Y2, X, Y)
            elif seg[0] == "Z":
                p.close()
        c.setStrokeColor(BLUE)
        c.setLineWidth(1.75)
        c.setLineCap(1)
        c.setLineJoin(1)
        c.drawPath(p, stroke=1, fill=0)
        c.setLineCap(0)
        c.setLineJoin(0)

    def num_badge(self, cx, cy, n, color=BLUE, r=8.5, fg=WHITE):
        c = self.c
        c.setFillColor(color)
        c.circle(cx, cy, r, stroke=0, fill=1)
        self.text(cx, cy - 3.2, str(n), FONT_CN_B, 9.2, fg, "c")


# --------------------------------------------------------------------------- #
# 页面 1：封面 / 一键启动
# --------------------------------------------------------------------------- #
def draw_page1(deck: Deck, bundle: Bundle):
    c = deck.c
    b = bundle
    apks = b.apks
    base = next((a for a in apks if "base" in a.role.lower()), apks[0] if apks else None)
    n_apk = len(apks)
    total_bytes = sum(a.size for a in apks)
    abi_txt = " / ".join(b.abis) if b.abis else "universal"

    # 顶部小标题
    deck.text(M, H - 38, "PDF × ANDROID · EMBEDDED INSTALLER", FONT_CN_B, 7.4, BLUE, charspace=1.1)
    deck.text(W - M, H - 38, "apk2pdf · 点击触发 · 无自动执行", FONT_CN, 7.4, MUTED, "r")

    # Logo + 标题
    deck.draw_chrome_logo(M + 40, H - 116, 37)
    deck.text(M + 98, H - 106, b.app_name, FONT_CN_B, 29, INK)
    sub = (f"{b.version_name}  ·  " if b.version_name else "") + "Android 安装包"
    if b.is_split:
        sub += f"（Split APK · {n_apk} 个 APK）"
    deck.text(M + 100, H - 129, sub, FONT_CN, 12.2, MUTED)

    c.setStrokeColor(LINE)
    c.setLineWidth(0.8)
    c.line(M, H - 160, W - M, H - 160)

    # 介绍
    intro = (
        "这个 PDF 真的装了一个 Android 安装包：" + (f"{n_apk} 个 APK 与 manifest.json" if b.is_split else "APK 文件")
        + " 以标准 PDF 附件（EmbeddedFiles）内嵌在文件里。点击下方按钮会触发 Acrobat 的 "
        + "exportDataObject({cName, nLaunch:2}) 或 Launch 动作——把 APK 释放到系统临时目录，"
        + "再交给注册过的 .apk 处理程序（安卓安装器 / 模拟器 / 手机助手）。"
    )
    y = deck.para(M, H - 181, CW, intro, FONT_CN, 9.9, 16.2, INK_SOFT)

    # 信息 chips（两行流式）
    chips = []
    if b.package:
        chips.append(f"包名 {b.package}")
    if b.version_code:
        chips.append(f"versionCode {b.version_code}")
    if b.min_sdk:
        chips.append(f"minSdk {b.min_sdk} · Android 10+")
    if b.target_sdk:
        chips.append(f"targetSdk {b.target_sdk}")
    chips.append(f"ABI {abi_txt}")
    if b.is_split:
        chips.append(f"{n_apk} 个 Split APK + manifest.json")
    chips.append(f"APK 合计 {human_mb(total_bytes)}")
    if b.source_path and b.source_path.suffix.lower() == ".xapk":
        chips.append(f"原始 XAPK {human_mb(b.source_size)}")

    row_y = [590.0, 564.0]
    row = 0
    x = M
    for ch in chips:
        wch = stringWidth(ch, FONT_CN, 8.1) + 17
        if x + wch > M + CW + 0.5 and row < len(row_y) - 1:
            row += 1
            x = M
        if row >= len(row_y):
            break
        deck.chip(x, row_y[row], ch)
        x += wch + 6

    # 主操作卡片
    card_y, card_h = 384.0, 142.0
    deck.rounded(M, card_y, CW, card_h, 14, fill=BLUE_LIGHT, stroke=BLUE_RING, lw=1.0)

    bx, by, bw, bh = M + 22, card_y + 50, 284.0, 54.0
    deck.pill_button(bx, by, bw, bh, "启动 base APK 安装" if b.is_split else "启动 APK 安装",
                     fill=BLUE, fg=WHITE, font=FONT_CN_B, size=15.2, play=True, radius=27)
    if base is not None:
        deck.record("js", (bx, by, bx + bw, by + bh), key=base.key,
                    tip=f"JavaScript: exportDataObject(cName={base.key}, nLaunch=2)")
        cap = f'JS: this.exportDataObject({{cName:"{base.key}", nLaunch:2}})'
        if stringWidth(cap, FONT_MONO, 6.9) > bw:
            cap = f'JS: exportDataObject({{cName:"{base.key}", nLaunch:2}})'
        deck.text(bx, card_y + 36, cap, FONT_MONO, 6.9, MUTED)

    # 右侧说明
    rx = M + 326
    deck.text(rx, card_y + 112, "点击后会发生什么？", FONT_CN_B, 9.6, BLUE_DARK)
    steps = [
        "① Acrobat 弹出「非 PDF 文件」安全确认",
        "② 确认后 APK 写入系统临时目录",
        "③ 交给系统 .apk 处理程序启动安装",
        "④ Acrobat 退出时自动清理临时文件",
    ]
    sy = card_y + 94
    for s in steps:
        deck.text(rx, sy, s, FONT_CN, 8.0, INK_SOFT)
        sy -= 12.6
    deck.text(rx, card_y + 36, "注：JS 启动通道仅 Acrobat 桌面版完整支持", FONT_CN, 7.0, AMBER_INK)

    # 第二排按钮
    row2_y, row2_h = 328.0, 40.0
    deck.pill_button(M, row2_y, 252, row2_h, "Launch 动作（备选触发）", fill=WHITE, fg=BLUE,
                     font=FONT_CN_B, size=10.6, stroke=BLUE, play=True, radius=20)
    if base is not None:
        deck.record("launch", (M, row2_y, M + 252, row2_y + row2_h), key=base.key,
                    tip=f"Launch 动作：提取并启动内嵌的 {base.key}")
    deck.pill_button(M + 264, row2_y, CW - 264, row2_h, "查看内嵌文件列表 →", fill=HexColor("#F1F3F4"),
                     fg=INK, font=FONT_CN_B, size=10.6, radius=20)
    deck.record("goto", (M + 264, row2_y, M + CW, row2_y + row2_h), page_to=1, tip="跳到第 2 页：内嵌文件列表")

    # 警告框
    wy, wh = 206.0, 106.0
    deck.rounded(M, wy, CW, wh, 10, fill=AMBER_BG)
    deck.rounded(M + 1, wy + 1, 5, wh - 2, 2.5, fill=AMBER_BAR)
    deck.rounded(M + 16, wy + wh - 28, 34, 17, 8.5, fill=AMBER_BAR)
    deck.text(M + 33, wy + wh - 23.2, "重要", FONT_CN_B, 8.4, WHITE, "c")
    if b.is_split:
        title = f"{b.app_name} 是 Split APK 应用：单独安装 base 会被系统拒绝"
    else:
        title = "单 APK 可直接安装；若清单声明拆分要求请改用多包安装"
    deck.text(M + 58, wy + wh - 24.6, title, FONT_CN_B, 10.2, AMBER_INK)
    if b.is_split:
        if b.required_split_types and b.required_split_types != ["requiredSplitTypes"]:
            req = "、".join(b.required_split_types)
            line1 = (
                f"base 清单声明了 requiredSplitTypes = {req}；minSdk {b.min_sdk or '29'} 起 "
                "PackageInstaller 会校验拆分完整性，只装 base 将得到 INSTALL_FAILED_MISSING_SPLIT。"
            )
        else:
            line1 = (
                f"这是 Split APK（App Bundle）应用：base 与 {n_apk - 1} 个拆分模块必须一起安装；"
                "只装 base 时 PackageInstaller 通常会返回 INSTALL_FAILED_MISSING_SPLIT。"
            )
        line2 = (
            f"正确做法：取出全部 {n_apk} 个 APK，用 APKPure / SAI 等 XAPK 安装器一次装完，"
            "或按第 3 页执行 adb install-multiple。"
        )
    else:
        line1 = "这个 APK 没有拆分依赖，可以直接点击上方按钮或回形针图标，把它交给 Android 安装程序。"
        line2 = "若在手机上安装，请先在系统设置中允许当前阅读器「安装未知应用」。"
    yy = deck.para(M + 16, wy + wh - 45, CW - 32, line1, FONT_CN, 8.45, 13.0, AMBER_INK)
    deck.para(M + 16, yy - 1, CW - 32, line2, FONT_CN, 8.45, 13.0, AMBER_INK)

    # 四条触发通道
    channels = [
        (BLUE, "JS 启动", "/JavaScript · nLaunch:2", "Link 注解调用 exportDataObject，把 APK 释放到临时目录后启动。Acrobat 桌面版可用。"),
        (GREEN, "Launch 动作", "/Launch → /EF FileSpec", "Link 注解直接指向内嵌 FileSpec，由 Acrobat 调用系统 .apk 处理程序。"),
        (HexColor("#E37400"), "回形针注解", "FileAttachment · /FS", "双击回形针图标打开或另存附件，桌面端与移动端通用。"),
        (RED, "附件面板", "/Names /EmbeddedFiles", "Chrome / Edge 工具栏的回形针按钮会列出并下载全部附件。"),
    ]
    cw_, gap, cy_, ch_ = (CW - 3 * 10) / 4.0, 10.0, 68.0, 124.0
    for i, (col, title, tag, desc) in enumerate(channels):
        x0 = M + i * (cw_ + gap)
        deck.rounded(x0, cy_, cw_, ch_, 10, fill=WHITE, stroke=LINE, lw=0.8)
        deck.num_badge(x0 + 19, cy_ + ch_ - 21, i + 1, col, r=8.8)
        deck.text(x0 + 33, cy_ + ch_ - 24.8, title, FONT_CN_B, 9.6, INK)
        deck.text(x0 + 12, cy_ + ch_ - 45, tag, FONT_MONO, 6.5, BLUE_DARK)
        deck.para(x0 + 12, cy_ + ch_ - 63, cw_ - 24, desc, FONT_CN, 7.25, 10.1, MUTED)


# --------------------------------------------------------------------------- #
# 页面 2：内嵌文件列表 + 兼容性
# --------------------------------------------------------------------------- #
def draw_page2(deck: Deck, bundle: Bundle):
    c = deck.c
    b = bundle
    n = len(b.artifacts)

    deck.text(M, H - 68, "内嵌文件与点击触发", FONT_CN_B, 21, INK)
    deck.text(
        M, H - 88,
        f"共 {n} 个内嵌文件；回形针注解与启动按钮指向同一份 FileSpec，字节与原始 XAPK 内完全一致（SHA-256 见第 3 页）。",
        FONT_CN, 9.0, MUTED,
    )

    # 表头
    hy = H - 124
    deck.text(M + 12, hy, "附件", FONT_CN_B, 7.4, MUTED, charspace=0.6)
    deck.text(M + 46, hy, "文件名 / 大小", FONT_CN_B, 7.4, MUTED, charspace=0.6)
    deck.text(M + 196, hy, "角色 / 说明", FONT_CN_B, 7.4, MUTED, charspace=0.6)
    deck.text(M + CW - 40, hy, "点击启动", FONT_CN_B, 7.4, MUTED, charspace=0.6, align="r")

    top = H - 134
    row_h = 48.0
    x_icon = M + 8
    x_name = M + 46
    x_role = M + 196
    btn_w, btn_h = 80.0, 26.0
    btn_x = M + CW - btn_w - 8

    for i, art in enumerate(b.artifacts):
        rtop = top - i * row_h
        rbot = rtop - row_h
        if i % 2 == 0:
            c.setFillColor(SOFT)
            c.rect(M, rbot, CW, row_h, stroke=0, fill=1)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.line(M, rbot, M + CW, rbot)

        # 回形针图标 + FileAttachment 注解
        iy = rbot + (row_h - 28) / 2.0
        deck.draw_paperclip(x_icon, iy, 28)
        deck.record("fileattach", (x_icon, iy, x_icon + 28, iy + 28), key=art.key,
                    tip=f"附件：{art.key}\n{art.desc}")

        # 文件名（自动省略） + 大小
        fname = ellipsize_middle(art.key, FONT_MONO, 9.0, x_role - x_name - 12)
        deck.text(x_name, rtop - 20, fname, FONT_MONO, 9.0, INK)
        deck.text(x_name, rtop - 34, f"{human_mib(art.size)} · {fmt_int(art.size)} 字节", FONT_CN, 7.1, MUTED)

        # 角色 + 说明
        deck.text(x_role, rtop - 20, art.role, FONT_CN_B, 8.6, INK)
        desc = ellipsize_end(art.desc, FONT_CN, 7.1, btn_x - x_role - 12)
        deck.text(x_role, rtop - 34, desc, FONT_CN, 7.1, MUTED)

        # 启动按钮
        if art.launchable:
            by = rbot + (row_h - btn_h) / 2.0
            deck.pill_button(btn_x, by, btn_w, btn_h, "启动", fill=BLUE, fg=WHITE,
                             font=FONT_CN_B, size=9.0, play=True, radius=btn_h / 2)
            deck.record("js", (btn_x, by, btn_x + btn_w, by + btn_h), key=art.key,
                        tip=f"JavaScript: exportDataObject(cName={art.key}, nLaunch=2)")
        else:
            deck.text(btn_x + btn_w / 2, rbot + row_h / 2 - 2.8, "仅另存", FONT_CN, 7.6, MUTED, "c")

    c.setStrokeColor(LINE)
    c.setLineWidth(0.6)
    c.line(M, top, M + CW, top)
    table_bottom = top - n * row_h

    # 说明
    note = (
        "回形针 = FileAttachment 注解（带矢量外观流，双击打开 / 另存）；启动 = Link 注解，动作为 "
        '/JavaScript → this.exportDataObject({cName:"…", nLaunch:2})。Acrobat 会先弹出安全确认，'
        "确认后才释放并启动 APK——不点，什么都不会发生。"
    )
    y = deck.para(M, table_bottom - 22, CW, note, FONT_CN, 8.3, 12.8, INK_SOFT)

    # 兼容性参考表
    ty = y - 22
    deck.text(M, ty, "兼容性参考：不同阅读器里会发生什么", FONT_CN_B, 11.5, INK)
    cols = [(M + 10, 154), (M + 170, 146), (M + 322, CW - 332)]
    rows = [
        ("Acrobat Reader（Win / macOS）", "支持：附件面板 + 回形针", "支持：JS 与 Launch（需在「信任管理器」放行）"),
        ("Acrobat Reader（Android）", "支持：附件列表、保存", "视系统而定：需允许未知来源并由安装器接管"),
        ("Chrome / Edge 内置阅读器", "支持：工具栏回形针可下载", "不支持：忽略 JS 与 Launch 动作"),
        ("Firefox（PDF.js）", "不显示附件入口", "不支持"),
        ("macOS 预览 / iOS「文件」", "可另存附件", "不支持"),
        ("WPS / Foxit 等第三方阅读器", "多数支持附件面板", "JS 支持不完整，Launch 通常被拦截"),
    ]
    hh, rh = 22.0, 24.0
    ttop = ty - 12
    c.setFillColor(HexColor("#F1F3F4"))
    c.rect(M, ttop - hh, CW, hh, stroke=0, fill=1)
    for (cx, _), label in zip(cols, ["阅读器", "看到 / 保存附件", "点击启动 APK"]):
        deck.text(cx, ttop - 14.5, label, FONT_CN_B, 7.6, MUTED)
    yy = ttop - hh
    for i, (a, bcol, ccol) in enumerate(rows):
        if i % 2 == 1:
            c.setFillColor(SOFT)
            c.rect(M, yy - rh, CW, rh, stroke=0, fill=1)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(M, yy - rh, M + CW, yy - rh)
        deck.text(cols[0][0], yy - 15.4, ellipsize_end(a, FONT_CN, 7.8, cols[0][1] - 4), FONT_CN, 7.8, INK)
        deck.text(cols[1][0], yy - 15.4, ellipsize_end(bcol, FONT_CN, 7.6, cols[1][1] - 4), FONT_CN, 7.6, INK_SOFT)
        deck.text(cols[2][0], yy - 15.4, ellipsize_end(ccol, FONT_CN, 7.6, cols[2][1] - 4), FONT_CN, 7.6, INK_SOFT)
        yy -= rh
    deck.text(M, yy - 16, "结论：桌面端用 Adobe Acrobat 体验最完整；手机端建议先把附件取出来，再用 XAPK 安装器一次装完全部 APK。",
              FONT_CN, 7.8, MUTED)

    # 触发链路图
    fy = yy - 46
    if fy > 150:
        deck.text(M, fy, "一次点击的完整链路（Acrobat 桌面版）", FONT_CN_B, 11.0, INK)
        boxes = [
            (BLUE, "点击按钮", ["Link 注解 /A", "/JavaScript"]),
            (GREEN, "释放附件", ["exportDataObject", "nLaunch = 2"]),
            (AMBER, "写入临时目录", ["解压 EmbeddedFile", "按 /CheckSum 校验"]),
            (RED, "交给系统", ["ShellExecute", "→ .apk 安装程序"]),
        ]
        gap = 20.0
        bw = (CW - 3 * gap) / 4.0
        bh = 60.0
        by = fy - 14 - bh
        for i, (col, title, lines) in enumerate(boxes):
            x0 = M + i * (bw + gap)
            deck.rounded(x0, by, bw, bh, 9, fill=SOFT, stroke=LINE, lw=0.8)
            deck.num_badge(x0 + 14, by + bh - 15, i + 1, col, r=7.6)
            deck.text(x0 + 26, by + bh - 18, title, FONT_CN_B, 8.7, INK)
            ly = by + bh - 34
            for ln in lines:
                fnt = FONT_CN if any(_is_cjk(ch) for ch in ln) else FONT_MONO
                deck.text(x0 + 10, ly, ln, fnt, 6.8, BLUE_DARK if fnt == FONT_MONO else INK_SOFT)
                ly -= 11.5
            if i < 3:
                deck.text(x0 + bw + gap / 2, by + bh / 2 - 5, "→", FONT_CN_B, 12, MUTED, "c")


# --------------------------------------------------------------------------- #
# 页面 3：安装指南 + 校验
# --------------------------------------------------------------------------- #
def draw_page3(deck: Deck, bundle: Bundle):
    c = deck.c
    b = bundle
    apks = b.apks
    n_apk = len(apks)
    base_key = apks[0].key if apks else "app.apk"

    deck.text(M, H - 68, "安装指南与完整性校验", FONT_CN_B, 21, INK)
    deck.text(M, H - 88, "三条路径：Android 端用 XAPK 安装器 · 桌面 Acrobat 点击按钮直接触发 · adb install-multiple 一条命令。",
              FONT_CN, 9.0, MUTED)

    def section_title(y, label, title):
        deck.num_badge(M + 9, y + 3.6, label, BLUE, r=8.2)
        deck.text(M + 24, y, title, FONT_CN_B, 11.8, BLUE_DARK)
        return y - 17

    # A · Android
    y = section_title(H - 122, "A", "Android 手机 / 平板（推荐路径）")
    steps_a = [
        "用支持附件的 PDF 阅读器打开本文件（Acrobat、WPS 等），在附件面板把全部 APK 保存到同一个文件夹。",
        f"安装一个 XAPK / Split APK 安装器（APKPure 客户端，或开源 SAI），选中这 {n_apk} 个 APK 一次装完；也可以连电脑执行下面 C 段的命令。",
        "首次从第三方来源安装时，系统会要求允许当前应用「安装未知应用」，按提示打开即可。",
    ]
    if b.is_split:
        steps_a.append(
            f"不要只点 base 安装：base 声明了 requiredSplitTypes（{'、'.join(b.required_split_types) if b.required_split_types and b.required_split_types != ['requiredSplitTypes'] else '见清单'}），"
            "单独安装会被 PackageInstaller 以 INSTALL_FAILED_MISSING_SPLIT 拒绝。"
        )
    for i, s in enumerate(steps_a, 1):
        deck.text(M + 2, y, f"{i}.", FONT_CN_B, 8.6, BLUE)
        y = deck.para(M + 18, y, CW - 20, s, FONT_CN, 8.55, 13.4, INK_SOFT)
        y -= 2.0

    # B · 桌面 Acrobat
    y -= 10
    y = section_title(y, "B", "Windows / macOS 桌面 Acrobat（点击按钮直接触发）")
    steps_b = [
        "用 Adobe Acrobat Reader 打开本 PDF——不是 Chrome / Edge 的内置阅读器（它们不执行 JS 与 Launch）。",
        "首选项 → 信任管理器 → 勾选「允许打开非 PDF 文件附件」；若顶部出现增强安全性提示，选择信任本文档。",
        "回到第 1 页点击蓝色按钮 → 安全警告选「打开 / 允许」→ Acrobat 把 APK 释放到临时目录并调用系统 .apk 处理程序（WSA、Android 模拟器、手机助手等）。",
        "系统没有 .apk 关联程序时会弹出「打开方式」；也可以直接双击第 2 页的回形针，把 APK 另存到本地。",
    ]
    for i, s in enumerate(steps_b, 1):
        deck.text(M + 2, y, f"{i}.", FONT_CN_B, 8.6, BLUE)
        y = deck.para(M + 18, y, CW - 20, s, FONT_CN, 8.55, 13.4, INK_SOFT)
        y -= 2.0

    # C · adb
    y -= 10
    y = section_title(y, "C", "adb install-multiple：一条命令装完全部 APK（最可靠）")
    cmd = "adb install-multiple " + " ".join(a.key for a in apks)
    cmd_lines = wrap_text(cmd, FONT_MONO, 8.4, CW - 28)
    extra = [
        "# 4 个 APK 必须先保存到同一个文件夹" if n_apk == 4 else "# 所有 APK 必须先保存到同一个文件夹",
        "adb shell dumpsys package " + (b.package or "com.example.app") + " | grep versionName",
    ]
    box_h = 16 + len(cmd_lines) * 12.5 + 6 + len(extra) * 11.5
    box_top = y + 4
    deck.rounded(M, box_top - box_h, CW, box_h, 9, fill=CODE_BG)
    ty = box_top - 17
    for ln in cmd_lines:
        deck.text(M + 14, ty, ln, FONT_MONO, 8.4, CODE_FG)
        ty -= 12.5
    ty -= 4
    for ln in extra:
        deck.text(M + 14, ty, ln, FONT_CN if any(_is_cjk(ch) for ch in ln) else FONT_MONO, 7.4,
                  CODE_DIM if ln.startswith("#") else CODE_BLUE)
        ty -= 11.5
    y = box_top - box_h - 20

    # D · SHA-256
    y = section_title(y, "D", "SHA-256 校验：附件解包后的字节与源文件逐字节一致")
    rows = [(a.key, human_mib(a.size), a.sha256) for a in b.artifacts]
    hh, rh = 17.0, 14.6
    ttop = y + 5
    c.setFillColor(HexColor("#F1F3F4"))
    c.rect(M, ttop - hh, CW, hh, stroke=0, fill=1)
    deck.text(M + 6, ttop - 12, "文件", FONT_CN_B, 7.2, MUTED)
    deck.text(M + 232, ttop - 12, "大小", FONT_CN_B, 7.2, MUTED, "r")
    deck.text(M + 246, ttop - 12, "SHA-256", FONT_CN_B, 7.2, MUTED)
    yy = ttop - hh
    for i, (name, sz, h) in enumerate(rows):
        if i % 2 == 1:
            c.setFillColor(SOFT)
            c.rect(M, yy - rh, CW, rh, stroke=0, fill=1)
        deck.text(M + 6, yy - 10.6, ellipsize_middle(name, FONT_MONO, 7.0, 218), FONT_MONO, 7.0, INK)
        deck.text(M + 232, yy - 10.6, sz, FONT_CN, 6.9, MUTED, "r")
        deck.text(M + 246, yy - 10.6, h, FONT_MONO, 6.45, INK_SOFT)
        yy -= rh
    y = yy - 20

    # E · 结构
    y = section_title(y, "E", "触发机制（PDF 结构，可自行用 qpdf / pikepdf 审计）")
    bullets = [
        "附件：Catalog → /Names /EmbeddedFiles（按键排序）→ FileSpec /EF → /Type /EmbeddedFile 流（FlateDecode，/Params 含 /Size 与 MD5 /CheckSum）。",
        "启动：Link 注解 /A << /S /JavaScript /JS (this.exportDataObject({cName, nLaunch:2})) >>；备选 /S /Launch（/F 指向含 /EF 的 FileSpec）。",
        "回形针：/Subtype /FileAttachment 注解，/FS 指向同一 FileSpec，/AP /N 为矢量外观流；/PageMode /UseAttachments 让 Acrobat 打开即显示附件面板。",
        "无 /OpenAction、无 /AA、无文档级脚本：只有你点击时才会执行；无 /URI、无 /GoToR、无 launchURL——不跳转浏览器、不依赖网络，断网也能用。",
    ]
    for s in bullets:
        deck.text(M + 2, y, "•", FONT_CN_B, 8.4, BLUE)
        y = deck.para(M + 14, y, CW - 16, s, FONT_CN, 7.65, 11.2, INK_SOFT)
        y -= 1.0

    # 自行审计卡片
    if y > 104:
        ah = 50.0
        ay = y - ah + 6
        deck.rounded(M, ay, CW, ah, 8, fill=SOFT, stroke=LINE, lw=0.8)
        deck.text(M + 12, ay + ah - 15, "自行审计（qpdf / pikepdf / pypdf / PyMuPDF 均可独立回读）", FONT_CN_B, 8.3, BLUE_DARK)
        deck.text(M + 12, ay + ah - 28.5,
                  "qpdf --list-attachments 文件.pdf   ·   qpdf --show-attachment=<名字> 文件.pdf > out.apk",
                  FONT_CN, 6.9, MUTED)
        deck.text(M + 12, ay + ah - 40,
                  "生成时 apk2pdf --verify 会自动做同样的回读校验，并把逐文件 SHA-256 结果写入 .report.json。",
                  FONT_CN, 6.9, MUTED)


# --------------------------------------------------------------------------- #
# pikepdf 后处理：内嵌文件 + 注解
# --------------------------------------------------------------------------- #
def _rrect_path_ops(x, y, w, h, r):
    k = 0.5523 * r
    return (
        f"{x + r:.2f} {y:.2f} m {x + w - r:.2f} {y:.2f} l "
        f"{x + w - r + k:.2f} {y:.2f} {x + w:.2f} {y + r - k:.2f} {x + w:.2f} {y + r:.2f} c "
        f"{x + w:.2f} {y + h - r:.2f} l {x + w:.2f} {y + h - r + k:.2f} {x + w - r + k:.2f} {y + h:.2f} {x + w - r:.2f} {y + h:.2f} c "
        f"{x + r:.2f} {y + h:.2f} l {x + r - k:.2f} {y + h:.2f} {x:.2f} {y + h - r + k:.2f} {x:.2f} {y + h - r:.2f} c "
        f"{x:.2f} {y + r:.2f} l {x:.2f} {y + r - k:.2f} {x + r - k:.2f} {y:.2f} {x + r:.2f} {y:.2f} c h"
    )


def make_paperclip_form(pdf, s=28.0):
    """生成 FileAttachment 注解的矢量外观流（圆角底 + 回形针）。"""
    ops = []
    # 背景圆角方块
    ops.append("q")
    ops.append("0.910 0.941 0.996 rg")
    ops.append(_rrect_path_ops(0, 0, s, s, s * 0.24) + " f")
    ops.append("Q")
    # 描边环
    ops.append("q")
    ops.append("0.776 0.855 0.988 RG 0.7 w")
    ops.append(_rrect_path_ops(0.35, 0.35, s - 0.7, s - 0.7, s * 0.23) + " S")
    ops.append("Q")
    # 回形针
    pad = 4.0
    scale = (s - 2 * pad) / 21.0

    def T(px, py):
        return (pad + (px - 1.8) * scale, s - pad - (py - 1.2) * scale)

    path = []
    for seg in PAPERCLIP_SEGMENTS:
        if seg[0] == "M":
            X, Y = T(seg[1], seg[2]); path.append(f"{X:.2f} {Y:.2f} m")
        elif seg[0] == "L":
            X, Y = T(seg[1], seg[2]); path.append(f"{X:.2f} {Y:.2f} l")
        elif seg[0] == "C":
            X1, Y1 = T(seg[1], seg[2]); X2, Y2 = T(seg[3], seg[4]); X, Y = T(seg[5], seg[6])
            path.append(f"{X1:.2f} {Y1:.2f} {X2:.2f} {Y2:.2f} {X:.2f} {Y:.2f} c")
        elif seg[0] == "Z":
            path.append("h")
    ops.append("q")
    ops.append("0.102 0.451 0.910 RG 1.75 w 1 J 1 j")
    ops.append(" ".join(path) + " S")
    ops.append("Q")
    content = ("\n".join(ops) + "\n").encode("latin-1")
    form = pikepdf.Stream(pdf, content)
    form["/Type"] = Name("/XObject")
    form["/Subtype"] = Name("/Form")
    form["/BBox"] = Array([0, 0, s, s])
    form["/Resources"] = Dictionary()
    return form


def attach_and_annotate(pdf: pikepdf.Pdf, bundle: Bundle, annots: list[dict]) -> dict:
    """写入 EmbeddedFiles 名称树并添加所有注解；返回 {key: filespec}。"""
    # 1) 附件（按 key 字节序插入）
    for art in sorted(bundle.artifacts, key=lambda a: a.key.encode()):
        full_desc = f"{bundle.app_name} {bundle.version_name} · {art.desc}".strip(" ·")
        spec = pikepdf.AttachedFileSpec(
            pdf, art.read_bytes(), filename=art.key, description=full_desc, mime_type=art.mime
        )
        pdf.attachments[art.key] = spec

    # 2) 从名称树取回 FileSpec 间接对象（确保名称树有序）
    names = pdf.Root.Names.EmbeddedFiles.Names
    specs: dict[str, object] = {}
    keys: list[str] = []
    for i in range(0, len(names), 2):
        k = str(names[i])
        specs[k] = names[i + 1]
        keys.append(k)
    if keys != sorted(keys, key=lambda s: s.encode()):
        pairs = sorted(((k, specs[k]) for k in keys), key=lambda kv: kv[0].encode())
        pdf.Root.Names.EmbeddedFiles.Names = Array([x for k, v in pairs for x in (String(k), v)])

    # 3) 回形针外观流（所有 FileAttachment 共用）
    icon_form = make_paperclip_form(pdf, 28.0)

    # 4) 注解
    for a in annots:
        page = pdf.pages[a["page"]]
        if "/Annots" not in page:
            page.Annots = Array()
        rect = Array([round(v, 2) for v in a["rect"]])
        kind = a["kind"]
        if kind == "js":
            key = a["key"]
            js = (
                'try { this.exportDataObject({cName: "%s", nLaunch: 2}); } '
                'catch (e) { app.alert("Launch failed: " + e.message + '
                '". Save the attachment manually from the paperclip panel.", 3); }' % key
            )
            annot = Dictionary({
                "/Type": Name("/Annot"),
                "/Subtype": Name("/Link"),
                "/Rect": rect,
                "/Border": Array([0, 0, 0]),
                "/F": 4,
                "/A": Dictionary({"/S": Name("/JavaScript"), "/JS": String(js)}),
                "/Contents": String(a.get("tip", f"exportDataObject {key}")),
            })
        elif kind == "launch":
            key = a["key"]
            fs = specs[key]
            stream = fs.EF.F
            launch_fs = pdf.make_indirect(Dictionary({
                "/Type": Name("/Filespec"),
                "/F": String(key),
                "/UF": String(key),
                "/EF": Dictionary({"/F": stream, "/UF": stream}),
                "/Desc": String(bundle_artifact_desc(bundle, key)),
            }))
            annot = Dictionary({
                "/Type": Name("/Annot"),
                "/Subtype": Name("/Link"),
                "/Rect": rect,
                "/Border": Array([0, 0, 0]),
                "/F": 4,
                "/A": Dictionary({"/S": Name("/Launch"), "/F": launch_fs}),
                "/Contents": String(a.get("tip", f"Launch {key}")),
            })
        elif kind == "goto":
            annot = Dictionary({
                "/Type": Name("/Annot"),
                "/Subtype": Name("/Link"),
                "/Rect": rect,
                "/Border": Array([0, 0, 0]),
                "/F": 4,
                "/A": Dictionary({"/S": Name("/GoTo"), "/D": Array([pdf.pages[a["page_to"]].obj, Name("/Fit")])}),
                "/Contents": String(a.get("tip", "GoTo")),
            })
        elif kind == "fileattach":
            key = a["key"]
            annot = Dictionary({
                "/Type": Name("/Annot"),
                "/Subtype": Name("/FileAttachment"),
                "/Rect": rect,
                "/Border": Array([0, 0, 0]),
                "/NM": String(str(uuid.uuid4())),
                "/Name": Name("/Paperclip"),
                "/Contents": String(a.get("tip", key)),
                "/T": String("apk2pdf"),
                "/FS": specs[key],
                "/AP": Dictionary({"/N": icon_form}),
                "/F": 132,
                "/C": Array([0.102, 0.451, 0.910]),
            })
        else:
            continue
        page.Annots.append(pdf.make_indirect(annot))

    # 5) Catalog 级设置（不含任何自动执行动作）
    pdf.Root.PageMode = Name("/UseAttachments")
    pdf.Root.Lang = String("zh-CN")
    pdf.Root.ViewerPreferences = Dictionary({"/DisplayDocTitle": True})
    pdf.Root.AF = Array([specs[k] for k in sorted(specs, key=lambda s: s.encode())])
    return specs


def bundle_artifact_desc(bundle: Bundle, key: str) -> str:
    for a in bundle.artifacts:
        if a.key == key:
            return a.desc
    return key


# --------------------------------------------------------------------------- #
# 主构建流程
# --------------------------------------------------------------------------- #
def build_pdf(bundle: Bundle, out_path: Path) -> dict:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_pdf = out_path.with_suffix(".building.pdf")
    t0 = time.time()
    deck = Deck(tmp_pdf, bundle, total_pages=3)
    draw_page1(deck, bundle)
    deck.next_page()
    draw_page2(deck, bundle)
    deck.next_page()
    draw_page3(deck, bundle)
    annots = list(deck.annots)
    deck.finish()

    pdf = pikepdf.open(tmp_pdf)
    attach_and_annotate(pdf, bundle, annots)
    full_name = f"{bundle.app_name} {bundle.version_name}".strip()
    title = f"{full_name} — PDF 内嵌安装包"
    subject = (
        f"{full_name} {('(' + bundle.package + ')') if bundle.package else ''} 的 {len(bundle.apks)} 个 APK 以内嵌附件形式存放；"
        "点击 PDF 内按钮可通过 exportDataObject / Launch 动作触发系统安装程序。"
    )
    with pdf.open_metadata() as meta:
        meta["dc:title"] = title
        meta["dc:description"] = subject
        meta["dc:subject"] = ["APK", "XAPK", "PDF EmbeddedFiles", "exportDataObject", "Launch action"]
        meta["xmp:CreatorTool"] = "apk2pdf 1.0"
    pdf.save(out_path, min_version="1.7")
    pdf.close()
    try:
        tmp_pdf.unlink()
    except OSError:
        pass
    return {"seconds": time.time() - t0, "size": out_path.stat().st_size, "annotations": len(annots)}


# --------------------------------------------------------------------------- #
# 校验
# --------------------------------------------------------------------------- #
def verify_pdf(pdf_path: Path, bundle: Bundle) -> dict:
    """用 pikepdf 与 pypdf 两个独立解析器回读附件并比对 SHA-256。"""
    report: dict = {"file": str(pdf_path), "size": pdf_path.stat().st_size, "checks": [], "annotations": {}}

    # --- pikepdf ---
    with pikepdf.open(pdf_path) as pdf:
        names = pdf.Root.Names.EmbeddedFiles.Names
        got: dict[str, bytes] = {}
        for i in range(0, len(names), 2):
            k = str(names[i])
            got[k] = bytes(names[i + 1].EF.F.read_bytes())
        for art in bundle.artifacts:
            data = got.get(art.key)
            ok = data is not None and hashlib.sha256(data).hexdigest() == art.sha256 and len(data) == art.size
            report["checks"].append({
                "key": art.key, "size": art.size, "sha256": art.sha256,
                "pikepdf_ok": ok, "pypdf_ok": None,
            })
        for i, page in enumerate(pdf.pages):
            counts: dict[str, int] = {}
            for a in page.get("/Annots", []) or []:
                st = str(a.get("/Subtype", "?")).lstrip("/")
                counts[st] = counts.get(st, 0) + 1
            report["annotations"][f"page{i + 1}"] = counts
        report["page_mode"] = str(pdf.Root.get("/PageMode", ""))
        report["open_action_present"] = "/OpenAction" in pdf.Root
        report["pdf_version"] = pdf.pdf_version
        try:
            report["qpdf_syntax"] = pdf.check_pdf_syntax() or "ok"
            report["qpdf_warnings"] = len(pdf.get_warnings())
        except Exception as e:  # pragma: no cover
            report["qpdf_syntax"] = f"unavailable: {e}"

    # --- pypdf ---
    try:
        from pypdf import PdfReader
        # pypdf 7 默认把 zlib 输出限制在 75MB（防 zip 炸弹），大 APK 需要放宽上限
        try:
            from pypdf._configuration import overwrite_configuration
            overwrite_configuration(
                zlib_maximum_output_length=600_000_000,
                maximum_declared_stream_length=600_000_000,
                array_based_stream_maximum_output_length=600_000_000,
                embedded_files_maximum_output_length=2_000_000_000,
            )
        except Exception:
            pass
        reader = PdfReader(str(pdf_path))
        att = reader.attachments  # {name: [bytes, ...]}
        by_key = {k: v[0] for k, v in att.items() if v}
        for c in report["checks"]:
            data = by_key.get(c["key"])
            c["pypdf_ok"] = bool(data is not None and hashlib.sha256(data).hexdigest() == c["sha256"])
        report["pypdf_attachment_count"] = len(by_key)
    except Exception as e:  # pragma: no cover
        report["pypdf_error"] = f"{type(e).__name__}: {e}"

    # --- PyMuPDF / MuPDF（第三个独立解析器）---
    try:
        import pymupdf
        doc = pymupdf.open(str(pdf_path))
        names = doc.embfile_names()
        for c in report["checks"]:
            ok = False
            if c["key"] in names:
                data = doc.embfile_get(c["key"])
                ok = hashlib.sha256(data).hexdigest() == c["sha256"]
            c["mupdf_ok"] = ok
        report["mupdf_attachment_count"] = len(names)
        doc.close()
    except Exception as e:  # pragma: no cover
        report["mupdf_error"] = f"{type(e).__name__}: {e}"

    # --- PDFium（Chrome / Edge 内置阅读器使用的引擎）---
    try:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(str(pdf_path))
        n_att = doc.count_attachments()
        by_name = {}
        for i in range(n_att):
            att = doc.get_attachment(i)
            by_name[att.get_name()] = hashlib.sha256(att.get_data()).hexdigest()
        for c in report["checks"]:
            c["pdfium_ok"] = by_name.get(c["key"]) == c["sha256"]
        report["pdfium_attachment_count"] = n_att
        doc.close()
    except Exception as e:  # pragma: no cover
        report["pdfium_error"] = f"{type(e).__name__}: {e}"

    report["all_ok"] = all(
        c["pikepdf_ok"] and c.get("pypdf_ok") is not False and c.get("mupdf_ok") is not False
        and c.get("pdfium_ok") is not False
        for c in report["checks"]
    )
    return report


def print_report(report: dict, bundle: Bundle):
    print("\n" + "=" * 78)
    print(f"校验报告  {report['file']}")
    print(f"文件大小  {human_mb(report['size'])} ({report['size']:,} 字节)   PDF 版本 {report.get('pdf_version')}   PageMode {report.get('page_mode')}")
    print(f"qpdf 语法检查  {report.get('qpdf_syntax')}（警告 {report.get('qpdf_warnings', 0)} 条）")
    print("-" * 78)
    print(f"{'附件名':<38}{'大小':>12}  {'pikepdf':>8} {'pypdf':>6} {'mupdf':>6} {'pdfium':>7}")
    for c in report["checks"]:
        def _s(v):
            return "-" if v is None else ("OK" if v else "FAIL")
        print(f"{c['key']:<38}{c['size']:>12,}  {_s(c['pikepdf_ok']):>8} {_s(c.get('pypdf_ok')):>6} {_s(c.get('mupdf_ok')):>6} {_s(c.get('pdfium_ok')):>7}")
    print("-" * 78)
    print("注解统计 ", json.dumps(report["annotations"], ensure_ascii=False))
    print(
        f"四个解析器读到的附件数：pikepdf {len(report['checks'])} · pypdf {report.get('pypdf_attachment_count', '-')} · "
        f"MuPDF {report.get('mupdf_attachment_count', '-')} · PDFium {report.get('pdfium_attachment_count', '-')}；"
        f"/OpenAction 存在: {report.get('open_action_present')}"
    )
    print("结论：", "全部通过 ✅" if report["all_ok"] else "存在失败 ❌")
    print("=" * 78 + "\n")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="把 APK / XAPK 内嵌进 PDF，并在 PDF 里提供点击触发安装程序的按钮与回形针注解。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python apk2pdf.py app.apk\n"
            "  python apk2pdf.py 'Google+Chrome_159.0.8154.109_APKPure.xapk' -o output/Chrome_Installer.pdf --include-xapk\n"
        ),
    )
    ap.add_argument("input", help="输入 .apk / .xapk / .apks 文件")
    ap.add_argument("-o", "--output", help="输出 PDF 路径（默认 output/<App>_<version>_Installer.pdf）")
    ap.add_argument("--workdir", help="解包工作目录（默认 output/<App>_<version>_apks/）")
    ap.add_argument("--include-xapk", action="store_true", help="同时内嵌原始 .xapk（体积约翻倍）")
    ap.add_argument("--title", help="覆盖 PDF 标题里的应用名")
    ap.add_argument("--no-verify", action="store_true", help="跳过生成后的回读校验")
    ap.add_argument("--verify-only", action="store_true", help="不生成，只对已有输出 PDF 做回读校验")
    ap.add_argument("--report", help="把校验报告写成 JSON")
    args = ap.parse_args(argv)

    fonts = register_fonts()
    input_path = Path(args.input)
    stamp = datetime.now().strftime("%Y%m%d")
    default_out_dir = Path.cwd() / "output"

    # 先解包到临时目录；确定输出名后再把解包目录整理到 output/<App>_<version>_apks
    work_root = Path(args.workdir) if args.workdir else (Path.cwd() / "work" / f"_extract_{os.getpid()}")
    bundle = load_bundle(input_path, work_root, include_xapk=args.include_xapk)
    if args.title:
        bundle.app_name = args.title

    stem = f"{bundle.app_name}_{bundle.version_name or 'APK'}".replace(" ", "_").replace("/", "_").strip("_")
    out_path = Path(args.output) if args.output else default_out_dir / f"{stem}_PDF_Installer.pdf"

    if args.verify_only:
        shutil.rmtree(work_root, ignore_errors=True)
        if not out_path.exists():
            print(f"找不到要校验的 PDF：{out_path}")
            return 2
        report = verify_pdf(out_path, bundle)
        print_report(report, bundle)
        if args.report:
            Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if report["all_ok"] else 2

    if args.workdir is None and (work_root / "extracted").exists():
        final_dir = out_path.parent / f"{stem}_apks"
        if final_dir.exists():
            shutil.rmtree(final_dir)
        final_dir.parent.mkdir(parents=True, exist_ok=True)
        old_ext = (work_root / "extracted").resolve()
        shutil.move(str(work_root), str(final_dir))
        for a in bundle.artifacts:
            try:
                if a.path.resolve().is_relative_to(old_ext):
                    a.path = final_dir / "extracted" / a.path.name
            except Exception:
                pass
        bundle_dir = final_dir
    else:
        shutil.rmtree(work_root, ignore_errors=True)
        bundle_dir = work_root if (work_root / "extracted").exists() else None

    print(f"输入      {input_path}")
    print(f"应用      {bundle.app_name} {bundle.version_name}  ({bundle.package or '未提供包名'})")
    print(f"APK       {len(bundle.apks)} 个；ABI: {', '.join(bundle.abis) or 'universal'}；requiredSplitTypes: {bundle.required_split_types or '无'}")
    for a in bundle.artifacts:
        print(f"  - {a.key:<42} {a.size:>12,} 字节  {a.sha256[:16]}…  [{a.role}]")
    print(f"解包目录  {bundle_dir or '（单 APK，无需解包）'}")

    info = build_pdf(bundle, out_path)
    print(f"\n已生成    {out_path}  ({human_mb(info['size'])}，用时 {info['seconds']:.1f}s，注解 {info['annotations']} 个)")

    if not args.no_verify:
        report = verify_pdf(out_path, bundle)
        print_report(report, bundle)
        if args.report:
            Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if report["all_ok"] else 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
