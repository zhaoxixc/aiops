"""v3.0.42 回归测试：笔记粘贴图片修复（CF_DIBV5 全 0 alpha 不透明、剪贴板占用重试、图元文件 / HTML 图片兜底、主窗体 Ctrl+V 图片优先粘贴）。

覆盖：
- 版本号同步（当前 native 3.0.43 / app 1.33，app/__init__.py 回退版本、version_sync 文档）；
- 原生 NotesDialog：主窗体 ProcessCmdKey 捕获 Ctrl+V 优先粘贴剪贴板图片；CF_DIBV5 / 32bpp DIB 未定义 alpha 强制不透明、
  标准 alpha 全 0 视为不透明、真实半透明保留；剪贴板被占用重试；CF_ENHMETAFILE / CF_METAFILEPICT 与 HTML data URI / file:// 兜底；
- 原生 RegressionDialogs：VerifyNotesDialog 覆盖 V5 全 0 alpha、PasteClipboardImageOnly 快捷路径与 HTML data URI 兜底；
- Tk clipboard_image.dib_to_rgba 对 CF_DIBV5 全 0 alpha 与真实半透明 alpha 的处理与原生一致；
- C# 5 语法约束、禁用词 / 缺字字符、源码 UTF-8 无 BOM + LF 编码规范；
- 文档 / 指南记录 v3.0.42 粘贴图片修复说明。

用法: python tests/v3042_test.py
"""
from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.desktop.clipboard_image import dib_to_rgba  # noqa: E402

passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def make_v5_dib(width: int, height: int, alpha: int, alpha_mask: int = 0xFF000000) -> bytes:
    """构造 32bpp BITMAPV5HEADER DIB（BI_BITFIELDS，BGRA 像素，蓝色）。"""
    header = bytearray(124)
    struct.pack_into("<IiiHHII", header, 0, 124, width, height, 1, 32, 3, width * height * 4)
    struct.pack_into("<IIII", header, 40, 0x00FF0000, 0x0000FF00, 0x000000FF, alpha_mask & 0xFFFFFFFF)
    struct.pack_into("<I", header, 56, 0x73524742)
    pixels = bytearray()
    for _ in range(width * height):
        pixels += bytes((255, 0, 0, alpha & 0xFF))  # BGR + A
    return bytes(header) + bytes(pixels)


def main():
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync,
          str(version))

    nat_notes = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8")
    nat_rich = (ROOT / "windows_native" / "NotesRich.cs").read_text(encoding="utf-8")
    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")

    print("== 1. 原生 Ctrl+V 图片快捷路径 ==")
    check("主窗体 ProcessCmdKey 在笔记视图捕获 Ctrl+V 并委托 PasteFromShortcut → PasteClipboard（优先剪贴板图片，无图片时粘贴文字）",
          "internal bool PasteNotesImageFromShortcut()" in nat_notes
          and "keyData == (Keys.Control | Keys.V) && notesController.PasteFromShortcut()" in nat_notes
          and "internal bool PasteFromShortcut()" in nat_notes
          and "return notesController.PasteClipboardImageOnly();" in nat_notes
          and "if (editor == null || editor.ReadOnly) return false;" in nat_notes
          and "string imageUri = ClipboardImageDataUri();" in nat_notes
          and "if (imageUri.Length == 0) return false;" in nat_notes
          and "InsertClipboardImage(imageUri);" in nat_notes)
    check("PasteClipboard 与 PasteClipboardImageOnly 共用 InsertClipboardImage：先校验片段再替换选区，失败给出明确中文提示",
          "private bool InsertClipboardImage(string imageUri)" in nat_notes
          and "string frag = NotesRich.BuildImageRtfFragment(imageUri);" in nat_notes
          and nat_notes.index("if (frag.Length == 0)", nat_notes.index("private bool InsertClipboardImage")) <
              nat_notes.index("editor.SelectedText = \"\";", nat_notes.index("private bool InsertClipboardImage"))
          and "剪贴板图片无法转换为笔记图片" in nat_notes
          and "无法把剪贴板图片写入笔记编辑区" in nat_notes
          and "editor.ScrollToCaret();" in nat_notes)

    print("== 2. CF_DIBV5 / 32bpp DIB alpha 处理 ==")
    dib_fn = nat_notes[nat_notes.find("private static byte[] DibToPng"):nat_notes.find("private static byte[] PngFromImage")]
    check("DibToPng 新增 AllAlphaZero 辅助：未定义 alpha（BI_RGB / bV5AlphaMask=0）一律补 0xFF，标准 alpha 掩码下全 0 也补不透明",
          "private static bool AllAlphaZero(byte[] dib, int pixelOffset)" in nat_notes
          and "bool alphaUndefined = compression == 0 || alphaMask == 0;" in dib_fn
          and "bool standardAlphaAllZero = alphaMask == unchecked((int)0xFF000000) && AllAlphaZero(dib, pixelOffset);" in dib_fn
          and "if (alphaUndefined || standardAlphaAllZero)" in dib_fn
          and "for (int a = pixelOffset + 3; a < body.Length; a += 4) body[a] = 0xFF;" in dib_fn
          and "else if (headerSize == 40 && compression == 6 && dib.Length >= 56) alphaMask = BitConverter.ToInt32(dib, 52);" in dib_fn)
    check("DibToPng 保留真实透明通道（带非 0 alpha 的标准掩码图不强制改 0xFF），并继续支持 CF_DIBV5 / CF_DIB / 24bpp",
          "if (bitCount == 32 && (compression == 0 || compression == 3 || compression == 6))" in dib_fn
          and "body = (byte[])dib.Clone();" in dib_fn
          and "for (int a = pixelOffset + 3; a < body.Length; a += 4) body[a] = 0xFF;" in dib_fn
          and "if (headerSize == 40 && compression == 3) extra = 12;" in dib_fn)

    print("== 3. 剪贴板重试 / 图元文件 / HTML 图片兜底 ==")
    check("ClipboardImagePng 外层对剪贴板被占用（ExternalException）重试 5 次，内层读取遇占用向上抛出以触发重试",
          "internal static byte[] ClipboardImagePng()" in nat_notes
          and "for (int attempt = 0; attempt < 5; attempt++)" in nat_notes
          and "catch (System.Runtime.InteropServices.ExternalException)" in nat_notes
          and "System.Threading.Thread.Sleep(35);" in nat_notes
          and "private static byte[] ClipboardImagePngOnce()" in nat_notes
          and nat_notes.count("catch (System.Runtime.InteropServices.ExternalException) { throw; }") >= 4)
    check("ClipboardImagePng 保留多格式读取顺序：注册 PNG / image/png → 图片文件 → CF_DIBV5/CF_DIB/CF_BITMAP 原始字节 → Clipboard.GetImage",
          'new[] { "PNG", "image/png" }' in nat_notes
          and "Clipboard.ContainsFileDropList()" in nat_notes
          and 'new[] { "Format17", "DeviceIndependentBitmapV5", DataFormats.Dib, "DeviceIndependentBitmap" }' in nat_notes
          and "using (Image img = Clipboard.GetImage())" in nat_notes)
    check("新增 ClipboardMetafilePng：把 CF_ENHMETAFILE / CF_METAFILEPICT 矢量图渲染为位图再转 PNG（最大 1600px）",
          "private static byte[] ClipboardMetafilePng()" in nat_notes
          and "Clipboard.GetData(DataFormats.EnhancedMetafile);" in nat_notes
          and "Clipboard.GetData(DataFormats.MetafilePict);" in nat_notes
          and "int max = 1600;" in nat_notes
          and "g.DrawImage(mf, new Rectangle(0, 0, w, h));" in nat_notes)
    check("新增 ClipboardHtmlImagePng：仅提供 HTML 时提取 data:image base64 或 file:/// 本地图片兜底",
          "private static byte[] ClipboardHtmlImagePng()" in nat_notes
          and "Clipboard.GetData(DataFormats.Html);" in nat_notes
          and "data:image/(?:png|jpe?g|gif|bmp);base64,([^\\\"']+)" in nat_notes
          and "file:///([^\\\"']+)" in nat_notes
          and "Uri.UnescapeDataString(fm.Groups[1].Value).Replace('/', '\\\\');" in nat_notes
          and "Clipboard.GetDataObject() == null" in nat_notes)

    print("== 4. 原生回归 VerifyNotesDialog ==")
    check("VerifyNotesDialog 覆盖 CF_DIBV5 全 0 alpha 不透明、PasteClipboardImageOnly 快捷路径插入保存、HTML data URI 兜底",
          "CF_DIBV5 全 0 alpha 未按不透明处理" in reg_dialogs
          and "notesController.PasteClipboardImageOnly()" in reg_dialogs
          and "笔记 Ctrl+V 图片快捷粘贴未识别剪贴板图片" in reg_dialogs
          and "笔记 Ctrl+V 图片快捷粘贴未插入图片" in reg_dialogs
          and "Clipboard.GetData(DataFormats.Html)" not in reg_dialogs
          and 'dh.SetData(DataFormats.Html, false, "<html><body><img src=\\"" + pngUri + "\\"></body></html>");' in reg_dialogs
          and "剪贴板 HTML data URI 图片兜底失败" in reg_dialogs
          and "PASS 笔记内嵌视图（v3.0.42）" in reg_dialogs)

    print("== 5. Tk 剪贴板 DIBV5 alpha 处理一致性 ==")
    w, h, rgba_zero = dib_to_rgba(make_v5_dib(2, 2, 0))
    check("Tk clipboard_image.dib_to_rgba：CF_DIBV5 32bpp 全 0 alpha 视为不透明（与原生一致，不产生空白图）",
          (w, h) == (2, 2) and rgba_zero[3::4] == b"\xff" * 4 and rgba_zero[0:3] == bytes((0, 0, 255)),
          repr(rgba_zero[:8]))
    w2, h2, rgba_half = dib_to_rgba(make_v5_dib(2, 2, 128))
    check("Tk clipboard_image.dib_to_rgba：真实半透明 CF_DIBV5 保留 alpha=128",
          (w2, h2) == (2, 2) and rgba_half[3::4] == bytes((128, 128, 128, 128)),
          repr(rgba_half[:8]))
    w3, h3, rgba_nomask = dib_to_rgba(make_v5_dib(2, 2, 37, alpha_mask=0))
    check("Tk clipboard_image.dib_to_rgba：bV5AlphaMask=0 的 32bpp DIB 忽略未定义 alpha 字节，按不透明处理",
          (w3, h3) == (2, 2) and rgba_nomask[3::4] == b"\xff" * 4,
          repr(rgba_nomask[:8]))

    print("== 6. C# 5 语法约束 / 静态锚点兼容 / 指南说明 ==")
    bad_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    check("NotesDialog.cs / NotesRich.cs / RegressionDialogs.cs 保持 C# 5 语法约束（无字符串插值 / 空传播 / nameof / out var / out _）",
          not any(tok in nat_notes for tok in bad_tokens)
          and not any(tok in nat_rich for tok in bad_tokens)
          and not any(tok in reg_dialogs for tok in bad_tokens))
    check("NotesRich.PictToDataUri 修复 RichTextBox EMF 1px 白边：按 (w+1)×(h+1) 渲染再裁回 w×h（右下角像素完整）",
          "using (var bmp = new Bitmap(w + 1, h + 1, PixelFormat.Format24bppRgb))" in nat_rich
          and "g.DrawImage(mf, 0, 0, w + 1, h + 1);" in nat_rich
          and "using (var cropped = bmp.Clone(new Rectangle(0, 0, w, h), PixelFormat.Format24bppRgb))" in nat_rich
          and "CF_DIBV5 全 0 alpha 粘贴并序列化后图片空白或右下边缘丢失" in reg_dialogs
          and "lbmp.GetPixel(lbmp.Width - 1, lbmp.Height - 1)" in reg_dialogs)
    check("v3.0.41 既有静态锚点仍保留（DibToPng / ClipboardImagePng / editor.SelectedRtf = frag / 纯文本粘贴改 SelectedText 插入）",
          "DibToPng" in nat_notes and "internal static byte[] ClipboardImagePng()" in nat_notes
          and "editor.SelectedRtf = frag" in nat_notes
          and "editor.SelectedText = text;" in nat_notes
          and "notesController.PasteClipboard();" in reg_dialogs)
    check("build_native.py 指南发布说明包含 v3.0.42 粘贴图片修复与 v3.0.42 / v1.32 版本记录",
          "v3.0.42" in build_native and "CF_DIBV5" in build_native and "v1.32" in build_native
          and "粘贴图片" in build_native and "v3.0.42" in ((ROOT / "README.md").read_text(encoding="utf-8")
                                                            + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")))

    print("== 7. 禁用词 / 缺字字符 / 文件编码检查 ==")
    changed = ("windows_native/NotesDialog.cs", "windows_native/NotesRich.cs", "windows_native/RegressionDialogs.cs",
               "tests/v3042_test.py", "version.json", "app/__init__.py", "tools/version_sync.py")
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = [rel for rel in changed
           if "\u540c\u4e8b" in (ROOT / rel).read_text(encoding="utf-8")
           or any(g in (ROOT / rel).read_text(encoding="utf-8") for g in banned_glyphs)]
    check("v3.0.42 改动源码无禁用词、无缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))
    enc_bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    check("v3.0.42 改动源码编码规范：UTF-8 无 BOM + LF", not enc_bad, str(enc_bad))

    print(f"\nv3.0.42 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
