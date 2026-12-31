"""读取 Windows 剪贴板中的图片并转换为 PNG（纯标准库：ctypes + struct + zlib）。

背景：
- PowerShell / 截图工具把图片放进剪贴板时，常见格式是 CF_DIBV5(17) / CF_DIB(8) / CF_BITMAP(2)，
  并不一定注册 PNG 格式；Tk 的 clipboard_get(type="image/png") 在 Windows 上读不到这些格式。
- 这里直接用 ctypes 调用 user32/kernel32/gdi32：
  1) 优先读取已注册的 PNG 格式（"PNG" / "image/png"）；
  2) 其次读取 CF_DIBV5 / CF_DIB（BITMAPINFOHEADER / BITMAPV4/V5HEADER，支持 32/24/16/8 位、BI_RGB 与 BI_BITFIELDS）；
  3) 最后用 CF_BITMAP + GetDIBits 兜底；
  4) 解析出 RGBA 后用 zlib 编码成 PNG 字节（不依赖 Pillow）。
"""
from __future__ import annotations

import ctypes
import os
import struct
import time
import zlib

CF_BITMAP = 2
CF_DIB = 8
CF_DIBV5 = 17
BI_RGB = 0
BI_BITFIELDS = 3
BI_JPEG = 4
BI_PNG = 5
BI_ALPHABITFIELDS = 6
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

_IS_WINDOWS = os.name == "nt"

if _IS_WINDOWS:
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.CloseClipboard.argtypes = []
    _user32.CloseClipboard.restype = wintypes.BOOL
    _user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    _user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    _user32.GetClipboardData.argtypes = [wintypes.UINT]
    _user32.GetClipboardData.restype = wintypes.HANDLE
    _user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    _user32.RegisterClipboardFormatW.restype = wintypes.UINT
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int

    _kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalLock.restype = wintypes.LPVOID
    _kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL
    _kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalSize.restype = ctypes.c_size_t

    class _BITMAP(ctypes.Structure):
        _fields_ = [
            ("bmType", wintypes.LONG),
            ("bmWidth", wintypes.LONG),
            ("bmHeight", wintypes.LONG),
            ("bmWidthBytes", wintypes.LONG),
            ("bmPlanes", wintypes.WORD),
            ("bmBitsPixel", wintypes.WORD),
            ("bmBits", ctypes.c_void_p),
        ]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    _gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
    _gdi32.GetObjectW.restype = ctypes.c_int
    _gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HANDLE, wintypes.UINT, wintypes.UINT,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
    ]
    _gdi32.GetDIBits.restype = ctypes.c_int
else:  # pragma: no cover - 非 Windows 环境仅用于导入/单测纯函数
    _user32 = _kernel32 = _gdi32 = None


# ================================================================ PNG 编码 / 解析
def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def encode_png(width: int, height: int, rgba: bytes, level: int = 6) -> bytes:
    """把 RGBA（top-down，每像素 4 字节）编码为 PNG（filter 0，8-bit RGBA）。"""
    if width <= 0 or height <= 0:
        raise ValueError("无效的图片尺寸")
    stride = width * 4
    if len(rgba) < stride * height:
        raise ValueError("RGBA 数据长度不足")
    raw = bytearray((stride + 1) * height)
    for y in range(height):
        dst = y * (stride + 1)
        raw[dst + 1:dst + 1 + stride] = rgba[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (PNG_SIGNATURE + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", zlib.compress(bytes(raw), level)) + _png_chunk(b"IEND", b""))


def trim_png(data: bytes) -> bytes:
    """校验 PNG 签名并截断到 IEND 块末尾（GlobalSize 可能包含尾部填充 0）；无效返回 b""。"""
    if not data or not data.startswith(PNG_SIGNATURE):
        return b""
    pos, n = 8, len(data)
    while pos + 8 <= n:
        length, tag = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + length
        if end > n:
            return b""
        if tag == b"IEND":
            return data[:end]
        pos = end
    return b""


def png_size(png: bytes) -> tuple[int, int]:
    """从 PNG 的 IHDR 读取宽高；无效返回 (0, 0)。"""
    if len(png) >= 24 and png[:8] == PNG_SIGNATURE and png[12:16] == b"IHDR":
        w, h = struct.unpack_from(">II", png, 16)
        return int(w), int(h)
    return 0, 0


# ================================================================ DIB 解析
def _mask_shift(mask: int) -> tuple[int, int]:
    if not mask:
        return 0, 0
    shift = (mask & -mask).bit_length() - 1
    maxv = mask >> shift
    return shift, maxv


def _extract(val: int, mask: int, shift: int, maxv: int) -> int:
    if not mask or maxv <= 0:
        return 0
    return ((val & mask) >> shift) * 255 // maxv


def _triple(mask: int) -> tuple[int, int, int]:
    if not mask:
        return (0, 0, 0)
    shift, maxv = _mask_shift(mask)
    return (mask, shift, maxv)


def _parse_masks(data: bytes, hdr_size: int, compression: int) -> tuple[list[tuple[int, int, int]], int, int]:
    """返回 ([(mask, shift, maxv) x 4] 对应 R,G,B,A, 调色板偏移, 像素偏移)。"""
    masks_rgba = [0, 0, 0, 0]
    mask_bytes = 0
    if hdr_size >= 52 and len(data) >= 56:
        masks_rgba = list(struct.unpack_from("<IIII", data, 40))
    elif compression in (BI_BITFIELDS, BI_ALPHABITFIELDS) and len(data) >= hdr_size + 12:
        vals = struct.unpack_from("<" + "I" * (4 if compression == BI_ALPHABITFIELDS else 3), data, hdr_size)
        masks_rgba[0] = vals[0]
        masks_rgba[1] = vals[1]
        masks_rgba[2] = vals[2]
        if compression == BI_ALPHABITFIELDS and len(vals) > 3:
            masks_rgba[3] = vals[3]
        mask_bytes = 12 if compression == BI_BITFIELDS else 16
    return [_triple(m) for m in masks_rgba], hdr_size + mask_bytes, hdr_size + mask_bytes


def dib_to_rgba(data: bytes) -> tuple[int, int, bytes]:
    """解析 Windows DIB（CF_DIB / CF_DIBV5 数据）为 (width, height, RGBA top-down)。"""
    if len(data) < 40:
        raise ValueError("DIB 数据过短")
    hdr_size = struct.unpack_from("<I", data, 0)[0]
    if hdr_size < 40 or hdr_size > len(data):
        raise ValueError("无效的 DIB 头")
    w, h, planes, bpp, compression, size_image, _xppm, _yppm, clr_used, _clr_imp = struct.unpack_from(
        "<iiHHIIiiII", data, 4)
    if w <= 0 or h == 0:
        raise ValueError("无效的图片尺寸")
    if w > 30000 or abs(h) > 30000:
        raise ValueError("图片尺寸过大")
    if planes != 1:
        raise ValueError("不支持的 DIB 平面数")
    if compression in (BI_JPEG, BI_PNG):
        raise ValueError("DIB 内嵌压缩图像需按 PNG/JPEG 处理")
    if compression not in (BI_RGB, BI_BITFIELDS, BI_ALPHABITFIELDS):
        raise ValueError(f"不支持的 DIB 压缩方式：{compression}")
    top_down = h < 0
    height = abs(h)

    masks, pal_off, pix_off = _parse_masks(data, hdr_size, compression)
    stride = ((w * bpp + 31) // 32) * 4
    need = stride * height
    if bpp <= 8:
        ncolors = clr_used or (1 << bpp)
        pal_off = pix_off
        pix_off = pal_off + ncolors * 4
    if pix_off + need > len(data):
        raise ValueError("DIB 像素数据不完整")

    def src_row(y: int) -> int:
        return pix_off + (y if top_down else (height - 1 - y)) * stride

    out = bytearray(w * height * 4)
    if bpp == 32 and compression == BI_RGB:
        # 快速路径：BGRX → RGBA；若 alpha 全为 0 则视为不透明（很多截图工具/系统 DIB 不带 alpha）
        alpha_used = False
        for y in range(height):
            off = src_row(y)
            row = data[off:off + w * 4]
            if not alpha_used and any(row[3::4]):
                alpha_used = True
        for y in range(height):
            off = src_row(y)
            row = bytearray(data[off:off + w * 4])
            row[0::4], row[2::4] = row[2::4], row[0::4]
            if not alpha_used:
                row[3::4] = b"\xff" * w
            out[y * w * 4:(y + 1) * w * 4] = row
        return w, height, bytes(out)

    if bpp == 32 and compression in (BI_BITFIELDS, BI_ALPHABITFIELDS):
        if masks[0][0] == 0:
            masks = [_triple(0x00FF0000), _triple(0x0000FF00), _triple(0x000000FF), _triple(0xFF000000)]
        # 常见布局（BGRA / BGRX，逐字节对应）走快速路径：按行切片交换 B/R 通道
        if ([masks[0][0], masks[1][0], masks[2][0]] == [0x00FF0000, 0x0000FF00, 0x000000FF]
                and masks[3][0] in (0, 0xFF000000)):
            amask = masks[3][0]
            alpha_used = False
            if amask == 0xFF000000:
                for y in range(height):
                    off = src_row(y)
                    if any(data[off + 3:off + w * 4:4]):
                        alpha_used = True
                        break
            for y in range(height):
                off = src_row(y)
                row = bytearray(data[off:off + w * 4])
                row[0::4], row[2::4] = row[2::4], row[0::4]
                if not alpha_used:
                    row[3::4] = b"\xff" * w
                out[y * w * 4:(y + 1) * w * 4] = row
            return w, height, bytes(out)
        has_alpha = masks[3][0] != 0
        alpha_used = bool(has_alpha)
        if has_alpha:
            # 若全图 alpha 都为 0，则视为不透明（很多 DIB 的 alpha 通道未使用）
            alpha_used = False
            amask, ashift, amax = masks[3]
            if amask == 0xFF000000 and ashift == 24:
                for y in range(height):
                    off = src_row(y)
                    if any(data[off + 3:off + w * 4:4]):
                        alpha_used = True
                        break
            else:
                for y in range(height):
                    off = src_row(y)
                    for x in range(w):
                        val = struct.unpack_from("<I", data, off + x * 4)[0]
                        if ((val & amask) >> ashift) > 0:
                            alpha_used = True
                            break
                    if alpha_used:
                        break
        for y in range(height):
            off = src_row(y)
            dst = y * w * 4
            for x in range(w):
                val = struct.unpack_from("<I", data, off + x * 4)[0]
                r = _extract(val, masks[0][0], masks[0][1], masks[0][2])
                g = _extract(val, masks[1][0], masks[1][1], masks[1][2])
                b = _extract(val, masks[2][0], masks[2][1], masks[2][2])
                a = _extract(val, masks[3][0], masks[3][1], masks[3][2]) if alpha_used else 255
                out[dst + x * 4:dst + x * 4 + 4] = bytes((r, g, b, a))
        return w, height, bytes(out)

    if bpp == 24:
        for y in range(height):
            off = src_row(y)
            dst = y * w * 4
            row = data[off:off + w * 3]
            out[dst:dst + w * 4:4] = row[2::3]
            out[dst + 1:dst + 1 + w * 4:4] = row[1::3]
            out[dst + 2:dst + 2 + w * 4:4] = row[0::3]
            out[dst + 3:dst + 3 + w * 4:4] = b"\xff" * w
        return w, height, bytes(out)

    if bpp == 16:
        if masks[0][0] == 0:
            # BI_RGB 16bpp 默认 5-5-5
            masks = [_triple(0x7C00), _triple(0x03E0), _triple(0x001F), (0, 0, 0)]
        for y in range(height):
            off = src_row(y)
            dst = y * w * 4
            for x in range(w):
                val = struct.unpack_from("<H", data, off + x * 2)[0]
                r = _extract(val, masks[0][0], masks[0][1], masks[0][2])
                g = _extract(val, masks[1][0], masks[1][1], masks[1][2])
                b = _extract(val, masks[2][0], masks[2][1], masks[2][2])
                out[dst + x * 4:dst + x * 4 + 4] = bytes((r, g, b, 255))
        return w, height, bytes(out)

    if bpp == 8:
        palette = data[pal_off:pal_off + 256 * 4]
        for y in range(height):
            off = src_row(y)
            dst = y * w * 4
            for x in range(w):
                idx = data[off + x]
                p = idx * 4
                if p + 3 <= len(palette):
                    out[dst + x * 4:dst + x * 4 + 4] = bytes((palette[p + 2], palette[p + 1], palette[p], 255))
                else:
                    out[dst + x * 4:dst + x * 4 + 4] = b"\x00\x00\x00\xff"
        return w, height, bytes(out)

    raise ValueError(f"不支持的 DIB 位深：{bpp}")


def dib_to_png(data: bytes) -> tuple[bytes, int, int]:
    """把 CF_DIB / CF_DIBV5 数据转换成 PNG 字节；返回 (png, width, height)。"""
    if len(data) >= 24 and data.startswith(PNG_SIGNATURE):
        png = trim_png(data)
        if png:
            w, h = png_size(png)
            return png, w, h
    if len(data) >= 40:
        hdr_size = struct.unpack_from("<I", data, 0)[0]
        compression = struct.unpack_from("<I", data, 16)[0] if len(data) >= 20 else 0
        if compression == BI_PNG and 40 <= hdr_size <= len(data):
            # BITMAPINFOHEADER 后直接跟 PNG 流
            png = trim_png(data[hdr_size:])
            if png:
                w, h = png_size(png)
                return png, w, h
            # 部分实现会在后面填充额外内容：寻找 PNG 签名
            idx = data.find(PNG_SIGNATURE, hdr_size)
            if idx >= 0:
                png = trim_png(data[idx:])
                if png:
                    w, h = png_size(png)
                    return png, w, h
    w, h, rgba = dib_to_rgba(data)
    return encode_png(w, h, rgba), w, h


# ================================================================ Windows 剪贴板访问
def _read_hglobal(handle) -> bytes:
    if not handle:
        return b""
    size = int(_kernel32.GlobalSize(handle))
    if size <= 0:
        return b""
    ptr = _kernel32.GlobalLock(handle)
    if not ptr:
        return b""
    try:
        return ctypes.string_at(ptr, size)
    finally:
        _kernel32.GlobalUnlock(handle)


def _bitmap_handle_to_png(hbitmap) -> tuple[bytes, int, int]:
    """CF_BITMAP（GDI HBITMAP）→ 32 位 DIB → PNG。"""
    bm = _BITMAP()
    if not _gdi32.GetObjectW(hbitmap, ctypes.sizeof(bm), ctypes.byref(bm)):
        raise ValueError("无法读取剪贴板位图")
    w, h = int(bm.bmWidth), int(bm.bmHeight)
    if w <= 0 or h <= 0 or w > 30000 or h > 30000:
        raise ValueError("无效的位图尺寸")
    hdc = _user32.GetDC(None)
    if not hdc:
        raise ValueError("无法获取设备上下文")
    try:
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # 负数 = top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        buf = (ctypes.c_ubyte * (w * h * 4))()
        lines = _gdi32.GetDIBits(hdc, hbitmap, 0, h, ctypes.byref(buf), ctypes.byref(bmi), 0)
        if lines <= 0:
            raise ValueError("GetDIBits 读取位图失败")
        raw = bytes(buf)
    finally:
        _user32.ReleaseDC(None, hdc)
    # GetDIBits 得到 BGRA（top-down，alpha 通常为 0 → 当作不透明）
    out = bytearray(raw)
    out[0::4], out[2::4] = out[2::4], out[0::4]
    out[3::4] = b"\xff" * (w * h)
    return encode_png(w, h, bytes(out)), w, h


def _registered_png_formats() -> list[int]:
    ids: list[int] = []
    if not _IS_WINDOWS:
        return ids
    for name in ("PNG", "image/png"):
        try:
            fid = int(_user32.RegisterClipboardFormatW(name))
        except Exception:  # noqa: BLE001
            fid = 0
        if fid and fid not in ids:
            ids.append(fid)
    return ids


def _open_clipboard(retries: int = 8, delay: float = 0.03) -> bool:
    for _ in range(max(1, retries)):
        if _user32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def read_clipboard_image() -> dict:
    """读取剪贴板图片。

    返回 dict：{"png": bytes|None, "width": int, "height": int, "source": str, "error": str}。
    - 剪贴板里没有图片时：png=None 且 error=""（调用方可回退为普通文本粘贴）；
    - 剪贴板被占用或图片格式无法解析时：png=None 且 error 为中文原因。
    """
    empty = {"png": None, "width": 0, "height": 0, "source": "", "error": ""}
    if not _IS_WINDOWS:
        return empty
    png_fmts = _registered_png_formats()
    if not _open_clipboard():
        return {**empty, "error": "剪贴板正被其他程序占用，请稍后重试"}
    try:
        last_err = ""
        # 1) 已注册的 PNG 格式
        for fid in png_fmts:
            if _user32.IsClipboardFormatAvailable(fid):
                data = _read_hglobal(_user32.GetClipboardData(fid))
                png = trim_png(data)
                if png:
                    w, h = png_size(png)
                    return {"png": png, "width": w, "height": h, "source": "png", "error": ""}
        # 2) CF_DIBV5（优先，带 alpha 掩码）→ CF_DIB
        for fmt, name in ((CF_DIBV5, "dibv5"), (CF_DIB, "dib")):
            if _user32.IsClipboardFormatAvailable(fmt):
                data = _read_hglobal(_user32.GetClipboardData(fmt))
                if data:
                    try:
                        png, w, h = dib_to_png(data)
                        return {"png": png, "width": w, "height": h, "source": name, "error": ""}
                    except Exception as exc:  # noqa: BLE001
                        last_err = str(exc)
        # 3) CF_BITMAP 兜底
        if _user32.IsClipboardFormatAvailable(CF_BITMAP):
            hbmp = _user32.GetClipboardData(CF_BITMAP)
            if hbmp:
                try:
                    png, w, h = _bitmap_handle_to_png(hbmp)
                    return {"png": png, "width": w, "height": h, "source": "bitmap", "error": ""}
                except Exception as exc:  # noqa: BLE001
                    last_err = str(exc)
        if last_err:
            return {**empty, "error": f"无法解析剪贴板图片：{last_err}"}
        return empty
    finally:
        try:
            _user32.CloseClipboard()
        except Exception:  # noqa: BLE001
            pass
