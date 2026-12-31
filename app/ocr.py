"""Windows 内置 OCR 封装（离线、零第三方依赖）。

通过系统自带的 PowerShell 5.1 调用 Windows 10/11 的 WinRT 接口：
- Windows.Media.Ocr：系统 OCR 引擎（需已安装中文/英文等识别语言）；
- Windows.Data.Pdf：把 PDF 每页渲染为图片，再交给 OCR（用于扫描版/图片型 PDF）。

不联网、不下载模型、不依赖 Office 或 Python 第三方库。仅在 Windows 上可用；
若系统未安装 OCR 语言包或脚本缺失，函数返回 ``ok=False`` 与中文原因，由调用方
决定是否继续走原来的文本提取/提示逻辑。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_SCRIPT_SOURCE = Path(__file__).resolve().parent / "win_ocr.ps1"
_IS_WINDOWS = os.name == "nt"
_CREATE_NO_WINDOW = 0x08000000

_CJK = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_CJK_PUNCT = r"\u3000-\u303f\uff00-\uffef"


def _script_path() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        return base / "app" / "win_ocr.ps1"
    return _SCRIPT_SOURCE


def _powershell_path() -> str:
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    candidate = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    return shutil.which("powershell.exe") or ""


def win_ocr_available() -> bool:
    """当前系统是否具备运行 Windows 内置 OCR 的基本条件。"""
    return bool(_IS_WINDOWS and _powershell_path() and _script_path().is_file())


def clean_ocr_text(text: str) -> str:
    """整理 Windows OCR 输出：去掉中文字符/标点之间多余的空格，保留英文词间空格。"""
    if not text:
        return ""
    value = str(text).replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    value = re.sub(rf"(?<=[{_CJK}{_CJK_PUNCT}])[ \t]+", "", value)
    value = re.sub(rf"[ \t]+(?=[{_CJK}{_CJK_PUNCT}])", "", value)
    value = re.sub(r"[ \t]+\n", "\n", value)
    value = re.sub(r"\n[ \t]+", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def _friendly_error(detail: str) -> str:
    low = (detail or "").lower()
    if "recognizer language" in low or "no windows ocr" in low:
        return "本机未安装 Windows OCR 识别语言包（可在 设置 → 时间和语言 → 语言和区域 中为中文或英文添加“光学字符识别”功能）"
    if "password" in low or "encrypted" in low or "encrypt" in low:
        return "文件已加密，无法使用 OCR 识别"
    if "0x80070005" in low or "access is denied" in low:
        return "无法访问待识别的文件"
    if "timeout" in low:
        return "OCR 识别超时"
    return "Windows 内置 OCR 不可用或识别失败"


def _run(mode: str, path: Path, *, max_pages: int = 30, max_chars: int = 20000,
         lang: str = "", render_width: int = 1800, timeout: int = 120) -> dict:
    result = {"ok": False, "text": "", "error": "", "engine": "", "pages": 0, "total_pages": 0}
    if not _IS_WINDOWS:
        result["error"] = "OCR 仅支持 Windows 系统"
        return result
    ps = _powershell_path()
    script = _script_path()
    if not ps or not script.is_file():
        result["error"] = "当前环境缺少 Windows OCR 组件（powershell.exe 或 win_ocr.ps1）"
        return result
    if not path.is_file():
        result["error"] = "待识别的文件不存在"
        return result

    with tempfile.TemporaryDirectory(prefix="itexe-ocr-") as tmp:
        out_path = Path(tmp) / "result.json"
        cmd = [
            ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(script),
            "-Mode", mode, "-Path", str(path), "-Out", str(out_path),
            "-MaxPages", str(max(1, int(max_pages))),
            "-MaxChars", str(max(1, int(max_chars))),
            "-RenderWidth", str(max(600, int(render_width))),
        ]
        if lang:
            cmd += ["-Lang", lang]
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = _CREATE_NO_WINDOW
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout,
                                  stdin=subprocess.DEVNULL, **kwargs)
        except subprocess.TimeoutExpired:
            result["error"] = _friendly_error("timeout")
            return result
        except Exception as exc:  # noqa: BLE001
            result["error"] = _friendly_error(str(exc))
            result["detail"] = str(exc)
            return result

        data = None
        if out_path.is_file():
            try:
                data = json.loads(out_path.read_text(encoding="utf-8-sig"))
            except Exception:  # noqa: BLE001
                data = None
        if not isinstance(data, dict):
            detail = (proc.stderr or b"").decode("utf-8", "replace").strip()
            if not detail:
                detail = f"PowerShell 退出码 {proc.returncode}"
            result["error"] = _friendly_error(detail)
            result["detail"] = detail[:300]
            return result

        result["ok"] = bool(data.get("ok"))
        result["text"] = clean_ocr_text(str(data.get("text") or ""))
        result["engine"] = str(data.get("engine") or "")
        result["pages"] = int(data.get("pages") or 0)
        result["total_pages"] = int(data.get("total_pages") or 0)
        if not result["ok"]:
            raw = str(data.get("error") or "")
            result["error"] = _friendly_error(raw)
            result["detail"] = raw[:300]
            return result
        result["error"] = ""
        return result


def ocr_image(path, *, lang: str = "", timeout: int = 60) -> dict:
    """识别单张图片（PNG/JPG/BMP/GIF/WEBP/TIFF 等 WIC 可解码格式）中的文字。"""
    return _run("image", Path(str(path)), lang=lang, timeout=timeout)


def ocr_pdf(path, *, max_pages: int = 30, max_chars: int = 20000,
            lang: str = "", render_width: int = 1800, timeout: int = 120) -> dict:
    """识别 PDF（逐页用 Windows.Data.Pdf 渲染后 OCR，适合扫描版/图片型 PDF）。"""
    return _run("pdf", Path(str(path)), max_pages=max_pages, max_chars=max_chars,
                lang=lang, render_width=render_width, timeout=timeout)


def ocr_pdf_bytes(data: bytes, *, max_pages: int = 30, max_chars: int = 20000,
                  suffix: str = ".pdf", timeout: int = 120) -> dict:
    """接收内存中的 PDF 字节：写入临时文件后调用 Windows OCR。"""
    if not data:
        return {"ok": False, "text": "", "error": "PDF 内容为空", "engine": "", "pages": 0, "total_pages": 0}
    tmp_dir = tempfile.mkdtemp(prefix="itexe-ocr-src-")
    try:
        source = Path(tmp_dir) / ("document" + (suffix or ".pdf"))
        source.write_bytes(data)
        return ocr_pdf(source, max_pages=max_pages, max_chars=max_chars, timeout=timeout)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def ocr_image_bytes(data: bytes, name: str = "image.png", *, lang: str = "", timeout: int = 60) -> dict:
    """接收内存中的图片字节并识别其中的文字。"""
    if not data:
        return {"ok": False, "text": "", "error": "图片内容为空", "engine": "", "pages": 0, "total_pages": 0}
    suffix = Path(str(name or "")).suffix.lower() or ".png"
    tmp_dir = tempfile.mkdtemp(prefix="itexe-ocr-src-")
    try:
        source = Path(tmp_dir) / ("image" + suffix)
        source.write_bytes(data)
        return ocr_image(source, lang=lang, timeout=timeout)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
