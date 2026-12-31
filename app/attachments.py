"""附件读取与文档文本提取（纯标准库，零第三方依赖）。

桌面端「添加文件」与 Ctrl+V 粘贴文件都会调用这里：
- 图片（PNG/JPG/JPEG/BMP/GIF/WEBP）：读取为 data URL 供模型 vision 查看；
- 文档（PDF / DOCX / XLSX / PPTX / RTF，以及 TXT/MD/CSV/JSON/XML/HTML/日志/ini/yaml
  和常见源码、脚本、配置等文本格式）：提取文本（超过 max_chars 截断）随用户消息
  一并发给模型。
- 扫描版/图片型 PDF 在提取不到足够文本时，自动调用 Windows 10/11 内置 OCR
  （Windows.Data.Pdf 渲染 + Windows.Media.Ocr 识别，离线、无需第三方依赖）。
- 旧版二进制 Office（.doc/.xls/.ppt）不支持，提示用户另存为新格式或 PDF。
"""
from __future__ import annotations

import base64
import io
import mimetypes
import re
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
LEGACY_OFFICE_EXTS = {".doc", ".xls", ".ppt"}
TEXT_EXTS = {
    # 文本 / 标记 / 数据
    ".txt", ".text", ".md", ".markdown", ".rst", ".adoc", ".tex", ".nfo", ".log",
    ".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".xml", ".xaml", ".html", ".htm",
    ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".properties", ".env",
    ".srt", ".vtt",
    # 配置 / 脚本 / 常见源码
    ".reg", ".inf", ".bat", ".cmd", ".ps1", ".psm1", ".sh", ".bash", ".zsh",
    ".py", ".pyw", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".vue",
    ".css", ".scss", ".less", ".java", ".kt", ".kts", ".c", ".h", ".cpp", ".hpp",
    ".cs", ".go", ".rs", ".php", ".rb", ".pl", ".lua", ".r", ".swift", ".dart",
    ".sql", ".gradle", ".groovy", ".proto", ".graphql", ".gql", ".diff", ".patch",
}
OFFICE_EXTS = {".docx", ".xlsx", ".pptx"}
DOCUMENT_EXTS = {".pdf", ".rtf"} | TEXT_EXTS | OFFICE_EXTS

MAX_ATTACHMENTS = 4
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_DOC_BYTES = 20 * 1024 * 1024
MAX_DOC_CHARS = 20000
PROMPT_TOTAL_CHARS = 40000
OCR_MAX_PAGES = 30
OCR_MIN_CHARS = 16

SUPPORTED_DOC_HINT = (
    "PDF、Word(.docx)、Excel(.xlsx)、PPT(.pptx)、RTF，以及 txt/md/csv/json/xml/html/"
    "日志/代码/配置等文本格式"
)
UNSUPPORTED_DOCUMENT_MESSAGE = (
    "不支持的文件类型（{ext}）：{name}；支持图片、PDF（扫描版自动 OCR）、Word(.docx)、"
    "Excel(.xlsx)、PPT(.pptx)、RTF 及文本/代码/配置/日志等格式"
)

_IMAGE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"GIF87a", "image/gif", ".gif"),
    (b"GIF89a", "image/gif", ".gif"),
    (b"BM", "image/bmp", ".bmp"),
)


class AttachmentError(ValueError):
    """附件读取/解析失败（message 为中文原因，可直接展示给用户）。"""


def _fmt_mb(n: int) -> str:
    return f"{n / 1048576:.1f} MB"


def _sniff_image(data: bytes) -> str:
    for magic, mime, _ext in _IMAGE_MAGIC:
        if data.startswith(magic):
            return mime
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _normalize_text(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]+", "", text)
    return text.strip()


def _truncate(text: str, max_chars: int) -> tuple[str, bool]:
    text = _normalize_text(text)
    if max_chars > 0 and len(text) > max_chars:
        return text[:max_chars] + f"\n…（内容过长，已截断：仅包含前 {max_chars} 字，原文共 {len(text)} 字）", True
    return text, False


def _decode_text_bytes(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", "replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    for enc in ("utf-8", "gb18030", "big5"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", "replace")


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("script", "style", "noscript"):
            self._skip += 1
        elif tag.lower() in ("br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "td", "th"):
            self.parts.append("\n" if tag.lower() not in ("td", "th") else "\t")

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        elif tag.lower() in ("p", "div", "li", "tr", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip and data:
            self.parts.append(data)


def _html_to_text(text: str) -> str:
    p = _HTMLText()
    try:
        p.feed(text)
        p.close()
    except Exception:  # noqa: BLE001
        return text
    return "".join(p.parts)


# ================================================================ DOCX / XLSX / PPTX
def _local(tag: str) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _docx_para_text(p) -> str:
    parts: list[str] = []
    for el in p.iter():
        tag = _local(el.tag)
        if tag == "t":
            parts.append(el.text or "")
        elif tag == "tab":
            parts.append("\t")
        elif tag in ("br", "cr"):
            parts.append("\n")
    return "".join(parts)


def _extract_docx(data: bytes) -> dict:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "word/document.xml" not in names:
                raise AttachmentError("Word 文档缺少 word/document.xml（不是有效的 .docx 文件）")
            lines: list[str] = []

            def parse_xml(xml_bytes: bytes):
                root = ET.fromstring(xml_bytes)
                body = root
                for child in root:
                    if _local(child.tag) == "body":
                        body = child
                        break
                for child in body:
                    tag = _local(child.tag)
                    if tag == "p":
                        line = _docx_para_text(child).strip()
                        if line:
                            lines.append(line)
                    elif tag == "tbl":
                        for tr in child:
                            if _local(tr.tag) != "tr":
                                continue
                            cells = []
                            for tc in tr:
                                if _local(tc.tag) != "tc":
                                    continue
                                cell_lines = [_docx_para_text(p).strip() for p in tc.iter()
                                              if _local(p.tag) == "p"]
                                cells.append(" ".join(x for x in cell_lines if x))
                            if any(cells):
                                lines.append(" | ".join(cells))

            parse_xml(zf.read("word/document.xml"))
            extras = sorted(n for n in names if re.match(r"word/(header|footer)\d+\.xml$", n))
            for extra in extras:
                before = len(lines)
                try:
                    parse_xml(zf.read(extra))
                except Exception:  # noqa: BLE001
                    pass
                if len(lines) > before:
                    lines.insert(before, "【页眉/页脚】")
            return {"text": "\n".join(lines)}
    except AttachmentError:
        raise
    except zipfile.BadZipFile:
        raise AttachmentError("Word 文档解析失败（不是有效的 .docx 文件）") from None
    except Exception as exc:  # noqa: BLE001
        raise AttachmentError(f"Word 文档解析失败：{exc}") from None


def _extract_xlsx(data: bytes) -> dict:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in sroot:
                    if _local(si.tag) != "si":
                        continue
                    shared.append("".join(t.text or "" for t in si.iter() if _local(t.tag) == "t"))
            sheet_list: list[tuple[str, str]] = []
            if "xl/workbook.xml" in names:
                try:
                    wb = ET.fromstring(zf.read("xl/workbook.xml"))
                    rels: dict[str, str] = {}
                    if "xl/_rels/workbook.xml.rels" in names:
                        rroot = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
                        for rel in rroot:
                            rid = rel.attrib.get("Id") or ""
                            target = rel.attrib.get("Target") or ""
                            if rid and target:
                                rels[rid] = target
                    for el in wb.iter():
                        if _local(el.tag) != "sheet":
                            continue
                        sname = el.attrib.get("name") or f"Sheet{len(sheet_list) + 1}"
                        rid = ""
                        for k, v in el.attrib.items():
                            if k.endswith("}id") or k == "r:id":
                                rid = v
                        target = rels.get(rid, "")
                        if target:
                            target = target.lstrip("/")
                            if not target.startswith("xl/"):
                                target = "xl/" + target
                            if target in names:
                                sheet_list.append((sname, target))
                except Exception:  # noqa: BLE001
                    pass
            if not sheet_list:
                cands = []
                for n in names:
                    m = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", n)
                    if m:
                        cands.append((int(m.group(1)), n))
                for idx, n in sorted(cands):
                    sheet_list.append((f"Sheet{idx}", n))
            if not sheet_list:
                raise AttachmentError("Excel 文档中未找到工作表（不是有效的 .xlsx 文件）")
            blocks: list[str] = []
            for sname, path in sheet_list:
                root = ET.fromstring(zf.read(path))
                rows_out: list[str] = []
                for row in root.iter():
                    if _local(row.tag) != "row":
                        continue
                    vals: list[str] = []
                    for c in row:
                        if _local(c.tag) != "c":
                            continue
                        ctype = c.attrib.get("t") or ""
                        val = ""
                        for child in c:
                            ctag = _local(child.tag)
                            if ctag == "v":
                                val = child.text or ""
                            elif ctag == "is":
                                val = "".join(t.text or "" for t in child.iter() if _local(t.tag) == "t")
                        if ctype == "s":
                            try:
                                val = shared[int(val)]
                            except Exception:  # noqa: BLE001
                                pass
                        elif ctype == "b":
                            val = "TRUE" if str(val).strip() == "1" else "FALSE"
                        val = str(val).replace("\n", " ").strip()
                        if val:
                            vals.append(val)
                    if vals:
                        rows_out.append(" | ".join(vals))
                blocks.append(f"【工作表：{sname}】\n" + ("\n".join(rows_out) if rows_out else "（空工作表）"))
            return {"text": "\n\n".join(blocks), "sheets": len(sheet_list)}
    except AttachmentError:
        raise
    except zipfile.BadZipFile:
        raise AttachmentError("Excel 文档解析失败（不是有效的 .xlsx 文件）") from None
    except Exception as exc:  # noqa: BLE001
        raise AttachmentError(f"Excel 文档解析失败：{exc}") from None


def _extract_pptx(data: bytes) -> dict:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = zf.namelist()
            slides: list[tuple[int, str]] = []
            for n in names:
                m = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", n)
                if m:
                    slides.append((int(m.group(1)), n))
            if not slides:
                raise AttachmentError("PowerPoint 文档中未找到幻灯片（不是有效的 .pptx 文件）")
            notes: dict[int, str] = {}
            for n in names:
                m = re.fullmatch(r"ppt/notesSlides/notesSlide(\d+)\.xml", n)
                if not m:
                    continue
                try:
                    nroot = ET.fromstring(zf.read(n))
                    nlines = []
                    for p in nroot.iter():
                        if _local(p.tag) != "p":
                            continue
                        txt = "".join(t.text or "" for t in p.iter() if _local(t.tag) == "t").strip()
                        if txt and txt != str(int(m.group(1))):
                            nlines.append(txt)
                    if nlines:
                        notes[int(m.group(1))] = "\n".join(nlines)
                except Exception:  # noqa: BLE001
                    pass
            blocks: list[str] = []
            for num, n in sorted(slides):
                root = ET.fromstring(zf.read(n))
                lines: list[str] = []
                for p in root.iter():
                    if _local(p.tag) != "p":
                        continue
                    txt = "".join(t.text or "" for t in p.iter() if _local(t.tag) == "t").strip()
                    if txt:
                        lines.append(txt)
                block = f"【幻灯片 {num}】\n" + ("\n".join(lines) if lines else "（无文本）")
                if num in notes:
                    block += f"\n【备注 {num}】{notes[num]}"
                blocks.append(block)
            return {"text": "\n\n".join(blocks), "slides": len(slides)}
    except AttachmentError:
        raise
    except zipfile.BadZipFile:
        raise AttachmentError("PowerPoint 文档解析失败（不是有效的 .pptx 文件）") from None
    except Exception as exc:  # noqa: BLE001
        raise AttachmentError(f"PowerPoint 文档解析失败：{exc}") from None


# ================================================================ RTF
def _rtf_to_text(data: bytes) -> str:
    s = data.decode("latin-1", "replace")
    # 跳过常见非正文目标组：{\*\...}、fonttbl/colortbl/stylesheet/info/pict/object
    skip_dests = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "listtable",
                  "listoverridetable", "rsidtbl", "generator", "xmlnstbl", "themedata", "colorschememapping"}
    out: list[str] = []
    byte_buf = bytearray()

    def flush_bytes():
        if byte_buf:
            raw = bytes(byte_buf)
            byte_buf.clear()
            try:
                out.append(raw.decode("gb18030"))
            except Exception:  # noqa: BLE001
                out.append(raw.decode("cp1252", "replace"))

    stack: list[tuple[int, bool]] = []
    skip = False
    i = 0
    n = len(s)
    uc_skip = 1
    while i < n:
        ch = s[i]
        if ch == "{":
            flush_bytes()
            stack.append((len(out), skip))
            i += 1
            if s.startswith("\\*", i):
                skip = True
                i += 2
            continue
        if ch == "}":
            flush_bytes()
            if stack:
                _pos, old_skip = stack.pop()
                skip = old_skip
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                break
            nxt = s[i + 1]
            if nxt in "\\{}":
                if not skip:
                    out.append(nxt)
                i += 2
                continue
            if nxt == "'":
                hx = s[i + 2:i + 4]
                i += 4
                if not skip:
                    try:
                        byte_buf.append(int(hx, 16))
                    except ValueError:
                        pass
                continue
            if nxt == "~":
                if not skip:
                    out.append(" ")
                i += 2
                continue
            if nxt == "-":
                i += 2
                continue
            m = re.match(r"([a-zA-Z]+)(-?\d+)? ?", s[i + 1:])
            if not m:
                i += 2
                continue
            word = m.group(1)
            arg = m.group(2)
            i += 1 + len(m.group(0))
            if word in skip_dests:
                skip = True
                continue
            if skip:
                continue
            if word == "uc" and arg is not None:
                try:
                    uc_skip = int(arg)
                except ValueError:
                    uc_skip = 1
            elif word == "u" and arg is not None:
                try:
                    code = int(arg)
                    if code < 0:
                        code += 65536
                    out.append(chr(code))
                except ValueError:
                    pass
                # 跳过替代字符
                j = i
                skipped = 0
                while j < n and skipped < uc_skip and s[j] not in "\\{}":
                    j += 1
                    skipped += 1
                i = j
                continue
            elif word in ("par", "line"):
                out.append("\n")
            elif word == "tab":
                out.append("\t")
            continue
        if ch in "\r\n":
            i += 1
            continue
        if not skip:
            byte_buf.append(ord(ch) & 0xFF)
        i += 1
    flush_bytes()
    return "".join(out)


# ================================================================ PDF（纯标准库尽力提取文本）
def _pdf_unescape_literal(raw: bytes) -> bytes:
    out = bytearray()
    i = 0
    n = len(raw)
    simple = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
    while i < n:
        c = raw[i]
        if c == 0x5C and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in simple:
                out.append(simple[nxt])
                i += 2
                continue
            if nxt in b"()\\":
                out.append(nxt)
                i += 2
                continue
            if 48 <= nxt <= 55:
                j = i + 1
                val = 0
                cnt = 0
                while j < n and cnt < 3 and 48 <= raw[j] <= 55:
                    val = val * 8 + (raw[j] - 48)
                    j += 1
                    cnt += 1
                out.append(val & 0xFF)
                i = j
                continue
            if nxt in (10, 13):
                i += 2
                if nxt == 13 and i < n and raw[i] == 10:
                    i += 1
                continue
            out.append(nxt)
            i += 2
            continue
        out.append(c)
        i += 1
    return bytes(out)


def _pdf_hex_bytes(h: str) -> bytes:
    h = re.sub(r"\s+", "", h or "")
    if len(h) % 2:
        h += "0"
    try:
        return bytes.fromhex(h)
    except ValueError:
        return b""


def _pdf_cmap_unicode(h: str) -> str:
    b = _pdf_hex_bytes(h)
    if not b:
        return ""
    try:
        return b.decode("utf-16-be")
    except Exception:  # noqa: BLE001
        return b.decode("latin-1", "replace")


def _parse_pdf_cmap(text: str) -> dict[bytes, str]:
    cmap: dict[bytes, str] = {}
    for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
        for src, dst in re.findall(r"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>", block):
            sb = _pdf_hex_bytes(src)
            if sb:
                cmap[sb] = _pdf_cmap_unicode(dst)
    for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
        pat = re.compile(r"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>\s*(?:<([0-9A-Fa-f\s]+)>|\[([^\]]*)\])", re.S)
        for m in pat.finditer(block):
            sb = _pdf_hex_bytes(m.group(1))
            eb = _pdf_hex_bytes(m.group(2))
            if not sb or not eb:
                continue
            nbytes = len(sb)
            sval = int.from_bytes(sb, "big")
            eval_ = int.from_bytes(eb, "big")
            if eval_ < sval or eval_ - sval > 65535:
                continue
            if m.group(3):
                db = _pdf_hex_bytes(m.group(3))
                if not db:
                    continue
                base = db.decode("utf-16-be", "replace")
                if not base:
                    continue
                prefix, last = base[:-1], ord(base[-1])
                for off in range(eval_ - sval + 1):
                    cmap[(sval + off).to_bytes(nbytes, "big")] = prefix + chr(last + off)
            else:
                items = re.findall(r"<([0-9A-Fa-f\s]+)>", m.group(4) or "")
                for off, it in enumerate(items[: eval_ - sval + 1]):
                    cmap[(sval + off).to_bytes(nbytes, "big")] = _pdf_cmap_unicode(it)
    return cmap


def _decode_pdf_text(bs: bytes, cmap: dict[bytes, str] | None) -> str:
    if not bs:
        return ""
    if not cmap:
        if bs[:2] == b"\xfe\xff":
            return bs[2:].decode("utf-16-be", "replace")
        try:
            return bs.decode("utf-8")
        except UnicodeDecodeError:
            return bs.decode("cp1252", "replace")
    lengths = sorted({len(k) for k in cmap}, reverse=True)
    out: list[str] = []
    i = 0
    n = len(bs)
    while i < n:
        hit = False
        for ln in lengths:
            key = bs[i:i + ln]
            if len(key) == ln and key in cmap:
                out.append(cmap[key])
                i += ln
                hit = True
                break
        if not hit:
            b = bs[i]
            out.append(chr(b) if 32 <= b < 127 else "")
            i += 1
    return "".join(out)


def _pdf_content_text(stream: bytes, font_maps: dict[str, dict], fallback: dict | None) -> str:
    n = len(stream)
    i = 0
    operands: list[tuple[str, object]] = []
    out: list[str] = []
    current_font: str | None = None
    last_y: float | None = None

    def cmap():
        if current_font is not None and current_font in font_maps:
            return font_maps[current_font]
        return fallback

    def read_literal(j: int) -> tuple[bytes, int]:
        depth = 1
        k = j + 1
        start = k
        while k < n and depth > 0:
            if stream[k] == 0x5C:
                k += 2
                continue
            if stream[k] == 0x28:
                depth += 1
            elif stream[k] == 0x29:
                depth -= 1
            k += 1
        raw = stream[start:max(start, k - 1)]
        return _pdf_unescape_literal(raw), k

    def read_hex(j: int) -> tuple[bytes, int]:
        k = stream.find(b">", j + 1)
        if k < 0:
            return b"", n
        hx = re.sub(rb"\s+", b"", stream[j + 1:k])
        if len(hx) % 2:
            hx += b"0"
        try:
            return bytes.fromhex(hx.decode("ascii")), k + 1
        except Exception:  # noqa: BLE001
            return b"", k + 1

    while i < n:
        c = stream[i]
        if c in b" \t\r\n\f\x00":
            i += 1
            continue
        if c == 0x25:  # % 注释
            j = stream.find(b"\n", i)
            i = n if j < 0 else j + 1
            continue
        if c == 0x28:  # ( 字面字符串
            b, i = read_literal(i)
            operands.append(("str", b))
            continue
        if c == 0x3C:
            if i + 1 < n and stream[i + 1] == 0x3C:
                i += 2
                continue
            b, i = read_hex(i)
            operands.append(("str", b))
            continue
        if c == 0x3E and i + 1 < n and stream[i + 1] == 0x3E:
            i += 2
            continue
        if c == 0x5B:  # [ ... ] TJ 数组
            j = i + 1
            items: list[object] = []
            while j < n:
                cj = stream[j]
                if cj in b" \t\r\n\f":
                    j += 1
                    continue
                if cj == 0x5D:
                    j += 1
                    break
                if cj == 0x28:
                    b, j = read_literal(j)
                    items.append(b)
                    continue
                if cj == 0x3C and not (j + 1 < n and stream[j + 1] == 0x3C):
                    b, j = read_hex(j)
                    items.append(b)
                    continue
                if cj == 0x2F:
                    k = j + 1
                    while k < n and stream[k] not in b" \t\r\n\f[]<>()/%":
                        k += 1
                    j = max(k, j + 1)
                    continue
                k = j
                while k < n and stream[k] not in b" \t\r\n\f[]<>()/%":
                    k += 1
                if k == j:
                    j += 1
                    continue
                tok = stream[j:k]
                j = k
                try:
                    items.append(float(tok))
                except ValueError:
                    pass
            operands.append(("arr", items))
            i = j
            continue
        if c == 0x2F:  # /Name
            j = i + 1
            while j < n and stream[j] not in b" \t\r\n\f[]<>()/%":
                j += 1
            operands.append(("name", stream[i + 1:j].decode("latin-1", "replace")))
            i = j
            continue
        j = i
        while j < n and stream[j] not in b" \t\r\n\f[]<>()/%":
            j += 1
        if j == i:
            i += 1
            continue
        tok = stream[i:j]
        i = j
        if re.fullmatch(rb"[+-]?(?:\d+\.?\d*|\.\d+)", tok):
            try:
                operands.append(("num", float(tok)))
            except ValueError:
                pass
            continue
        op = tok.decode("latin-1", "replace")
        if op == "Tf":
            for kind, val in reversed(operands):
                if kind == "name":
                    current_font = str(val)
                    break
        elif op in ("Tj", "'", '"'):
            if op in ("'", '"'):
                out.append("\n")
            for kind, val in reversed(operands):
                if kind == "str":
                    out.append(_decode_pdf_text(val, cmap()))  # type: ignore[arg-type]
                    break
        elif op == "TJ":
            for kind, val in reversed(operands):
                if kind == "arr":
                    for it in val:  # type: ignore[union-attr]
                        if isinstance(it, bytes):
                            out.append(_decode_pdf_text(it, cmap()))
                        elif isinstance(it, float) and it <= -120:
                            out.append(" ")
                    break
        elif op in ("Td", "TD", "Tm", "T*"):
            nums = [v for k, v in operands if k == "num"]
            if op == "T*":
                out.append("\n")
            elif op == "Tm" and len(nums) >= 6:
                y = float(nums[5])
                if last_y is not None and abs(y - last_y) > 0.5:
                    out.append("\n")
                last_y = y
            elif op in ("Td", "TD") and len(nums) >= 2:
                if abs(float(nums[-1])) > 0.5:
                    out.append("\n")
                elif float(nums[-2]) > 2:
                    out.append(" ")
        elif op == "ET":
            out.append("\n")
        operands = []
    return "".join(out)


def _decode_pdf_stream(dict_bytes: bytes, raw: bytes) -> bytes | None:
    filters = re.findall(rb"/([A-Za-z0-9]+Decode)", dict_bytes)
    if not filters:
        return raw
    if any(f != b"FlateDecode" for f in filters):
        # 复杂的多重过滤（DCT/JBIG2 等图片流）跳过；仅处理 FlateDecode
        if b"FlateDecode" not in filters:
            return None
        return None
    try:
        return zlib.decompress(raw)
    except Exception:  # noqa: BLE001
        try:
            return zlib.decompressobj().decompress(raw)
        except Exception:  # noqa: BLE001
            return None


def _meaningful_chars(text: str) -> int:
    # 统计有效字符（中文/字母/数字），用于判断 PDF 文本层是否有可用内容
    return len(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]", text or ""))


def _ocr_pdf_fallback(data: bytes, max_chars: int) -> dict:
    """扫描版/图片型 PDF：尝试用 Windows 内置 OCR 识别（离线、零第三方依赖）。"""
    if not data or len(data) > MAX_DOC_BYTES:
        return {"ok": False, "text": "", "error": "PDF 内容为空或超过大小限制"}
    try:
        from . import ocr  # 延迟导入：未安装 OCR 环境时不影响其他格式解析
    except Exception:  # noqa: BLE001
        return {"ok": False, "text": "", "error": "Windows 内置 OCR 组件不可用"}
    if not ocr.win_ocr_available():
        return {"ok": False, "text": "", "error": "当前环境未启用 Windows 内置 OCR"}
    try:
        return ocr.ocr_pdf_bytes(data, max_pages=OCR_MAX_PAGES, max_chars=max_chars)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "text": "", "error": f"OCR 识别失败：{exc}"}


def _extract_pdf_text(data: bytes, max_chars: int = MAX_DOC_CHARS) -> dict:
    note = ""
    if b"/Encrypt" in data[:65536] or re.search(rb"/Encrypt\s+\d+\s+\d+\s+R", data):
        return {"text": "", "pages": 0, "note": "PDF 已加密，无法提取文本；可截图后作为图片发送。"}
    objs: dict[int, bytes] = {}
    streams: dict[int, tuple[bytes, bytes]] = {}
    pos = 0
    total = len(data)
    while pos < total:
        m = re.search(rb"(\d+)\s+(\d+)\s+obj\b", data[pos:])
        if not m:
            break
        num = int(m.group(1))
        obj_start = pos + m.end()
        sm = re.search(rb"\bstream\r?\n", data[obj_start:])
        em = data.find(b"endobj", obj_start)
        if sm is not None and (em < 0 or obj_start + sm.start() < em):
            dict_bytes = data[obj_start:obj_start + sm.start()]
            stream_start = obj_start + sm.end()
            lm = re.search(rb"/Length\s+(\d+)(?!\s+\d+\s+R)", dict_bytes)
            if lm:
                stream_end = min(total, stream_start + int(lm.group(1)))
            else:
                e2 = data.find(b"endstream", stream_start)
                stream_end = e2 if e2 >= 0 else total
                if stream_end > 0 and data[stream_end - 2:stream_end] == b"\r\n":
                    stream_end -= 2
                elif stream_end > 0 and data[stream_end - 1:stream_end] in (b"\n", b"\r"):
                    stream_end -= 1
            streams[num] = (dict_bytes, data[stream_start:stream_end])
            end_pos = data.find(b"endobj", stream_end)
        else:
            end_pos = em
            objs[num] = data[obj_start:em if em >= 0 else total]
        pos = end_pos + 6 if end_pos is not None and end_pos >= 0 else total

    decoded: dict[int, tuple[bytes, bytes]] = {}
    for num, (db, raw) in streams.items():
        dec = _decode_pdf_stream(db, raw)
        if dec is not None:
            decoded[num] = (db, dec)

    # 展开 PDF 1.5 对象流（/Type /ObjStm），里面的字体字典/ToUnicode 引用也能被读到
    for num, (db, dec) in list(decoded.items()):
        if b"/ObjStm" not in db:
            continue
        nm = re.search(rb"/N\s+(\d+)", db)
        fm = re.search(rb"/First\s+(\d+)", db)
        if not (nm and fm):
            continue
        n_objs = int(nm.group(1))
        first = int(fm.group(1))
        try:
            nums = [int(x) for x in dec[:first].split()]
        except ValueError:
            continue
        pairs = [(nums[i], nums[i + 1]) for i in range(0, min(len(nums), n_objs * 2) - 1, 2)]
        for idx, (onum, off) in enumerate(pairs):
            start = first + off
            end = first + pairs[idx + 1][1] if idx + 1 < len(pairs) else len(dec)
            if start < len(dec):
                objs[onum] = dec[start:end]

    # 字体对象 → ToUnicode CMap
    obj_cmaps: dict[int, dict[bytes, str]] = {}
    all_dicts: list[bytes] = list(objs.values()) + [db for db, _ in decoded.values()]
    for db in all_dicts:
        if b"/Font" not in db or b"/ToUnicode" not in db:
            continue
        tm = re.search(rb"/ToUnicode\s+(\d+)\s+\d+\s+R", db)
        if not tm:
            continue
        tnum = int(tm.group(1))
        if tnum not in decoded:
            continue
        try:
            cm_text = decoded[tnum][1].decode("latin-1", "replace")
        except Exception:  # noqa: BLE001
            continue
        if "bfchar" in cm_text or "bfrange" in cm_text:
            cm = _parse_pdf_cmap(cm_text)
            if cm:
                # 找到该字体对象编号
                for onum, odb in list(objs.items()) + [(n, d) for n, (d, _s) in decoded.items()]:
                    if odb == db:
                        obj_cmaps[onum] = cm
                        break
    font_maps: dict[str, dict[bytes, str]] = {}
    for db in all_dicts:
        for fm in re.finditer(rb"/Font\s*<<(.*?)>>", db, re.S):
            for nm, onum in re.findall(rb"/([^\s/<>\[\]()]+)\s+(\d+)\s+\d+\s+R", fm.group(1)):
                fobj = int(onum)
                if fobj in obj_cmaps:
                    font_maps[nm.decode("latin-1", "replace")] = obj_cmaps[fobj]
    fallback: dict[bytes, str] = {}
    if not font_maps:
        for cm in obj_cmaps.values():
            fallback.update(cm)

    pieces: list[str] = []
    for _num, (db, dec) in decoded.items():
        if b"BT" not in dec or not (b"Tj" in dec or b"TJ" in dec or b"' " in dec):
            continue
        if b"begincmap" in dec or b"beginbfchar" in dec or b"beginbfrange" in dec:
            continue
        try:
            t = _pdf_content_text(dec, font_maps, fallback or None)
        except Exception:  # noqa: BLE001
            continue
        if t.strip():
            pieces.append(t)
    text = "\n".join(pieces)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()
    pages = len(re.findall(rb"/Type\s*/Page\b(?!s)", data))
    ocr_note = ""
    orig_chars = _meaningful_chars(text)
    if orig_chars < OCR_MIN_CHARS:
        # 没有文本层（或文本极少）：使用 Windows 内置 OCR 识别扫描版/图片型 PDF。
        # 文本层为空时接受任何 OCR 结果；文本层已有少量文字时仅在 OCR 明显更完整时替换，
        # 避免把可靠的文本层替换成识别误差。
        ocr = _ocr_pdf_fallback(data, max_chars)
        ocr_text = str(ocr.get("text") or "").strip() if ocr.get("ok") else ""
        ocr_chars = _meaningful_chars(ocr_text)
        accept_ocr = bool(ocr.get("ok") and ocr_chars > 0 and (
            orig_chars == 0 or (ocr_chars >= max(OCR_MIN_CHARS, orig_chars * 2) and len(ocr_text) > len(text))
        ))
        if accept_ocr:
            total_pages = max(pages, int(ocr.get("total_pages") or 0))
            processed = int(ocr.get("pages") or 0)
            engine = str(ocr.get("engine") or "")
            label = f"已通过 Windows 内置 OCR 识别（{processed} 页"
            if total_pages and processed < total_pages:
                label += f"，共 {total_pages} 页"
            if engine:
                label += f"，引擎 {engine}"
            label += "）"
            return {
                "text": ocr_text,
                "pages": total_pages or pages,
                "note": label,
                "ocr": True,
                "ocr_pages": processed,
                "ocr_engine": engine,
            }
        if not text:
            if ocr and not ocr.get("ok"):
                ocr_note = str(ocr.get("error") or "Windows 内置 OCR 不可用")
            elif ocr and ocr.get("ok") and not ocr_text:
                ocr_note = "Windows 内置 OCR 未识别到文字"
    if not text:
        if ocr_note:
            note = f"未能从 PDF 中提取到文本；已尝试 Windows 内置 OCR：{ocr_note}。可截屏后作为图片发送给 AI。"
        else:
            note = "未能从 PDF 中提取到文本（可能是扫描版/图片型 PDF 或加密文件）；可截屏后作为图片发送给 AI。"
    return {"text": text, "pages": pages, "note": note}


# ================================================================ 对外接口
def extract_document(name: str, data: bytes, max_chars: int = MAX_DOC_CHARS) -> dict:
    """从文档字节提取文本。返回 {"text","chars","truncated","note", ...}。"""
    ext = Path(name or "").suffix.lower()
    meta: dict = {}
    if ext == ".docx":
        res = _extract_docx(data)
        raw_text = res.get("text") or ""
    elif ext == ".xlsx":
        res = _extract_xlsx(data)
        raw_text = res.get("text") or ""
        meta["sheets"] = res.get("sheets", 0)
    elif ext == ".pptx":
        res = _extract_pptx(data)
        raw_text = res.get("text") or ""
        meta["slides"] = res.get("slides", 0)
    elif ext == ".pdf":
        res = _extract_pdf_text(data, max_chars=max_chars)
        raw_text = res.get("text") or ""
        meta["pages"] = res.get("pages", 0)
        if res.get("note"):
            meta["note"] = res["note"]
        if res.get("ocr"):
            meta["ocr"] = True
            meta["ocr_pages"] = res.get("ocr_pages", 0)
            meta["ocr_engine"] = res.get("ocr_engine", "")
    elif ext == ".rtf":
        raw_text = _rtf_to_text(data)
    elif ext in TEXT_EXTS:
        raw_text = _decode_text_bytes(data)
        if ext in (".html", ".htm"):
            raw_text = _html_to_text(raw_text)
    else:
        raise AttachmentError(f"不支持的文档格式：{ext or '未知类型'}")
    text, truncated = _truncate(raw_text, max_chars)
    out = {"text": text, "chars": len(text), "truncated": truncated, **meta}
    if not text and not out.get("note"):
        out["note"] = "文档中没有可提取的文本内容。"
    return out


def document_from_bytes(name: str, data: bytes, max_doc_chars: int = MAX_DOC_CHARS) -> dict:
    """把上传的文档字节解析成文档附件对象（供 Web 版上传接口使用）。失败抛 AttachmentError。"""
    pname = Path(str(name or "附件")).name
    ext = Path(pname).suffix.lower()
    if not data:
        raise AttachmentError(f"文件为空（0 字节）：{pname}")
    if ext in IMAGE_EXTS or _sniff_image(data[:16]):
        raise AttachmentError(f"这是图片文件，无需按文档解析：{pname}")
    if ext in LEGACY_OFFICE_EXTS:
        raise AttachmentError(
            f"暂不支持旧版 Office 二进制格式（{ext}）：{pname}；请另存为 .docx / .xlsx / .pptx 或 PDF 后再添加")
    if ext not in DOCUMENT_EXTS:
        raise AttachmentError(UNSUPPORTED_DOCUMENT_MESSAGE.format(ext=ext or "无扩展名", name=pname))
    if len(data) > MAX_DOC_BYTES:
        raise AttachmentError(f"文档过大（{_fmt_mb(len(data))}，限 20MB）：{pname}")
    info = extract_document(pname, data, max_chars=max_doc_chars)
    mime = mimetypes.guess_type(pname)[0] or "application/octet-stream"
    return {
        "kind": "document", "name": pname, "size": len(data), "ext": ext, "mime": mime,
        "text": info.get("text") or "", "chars": info.get("chars", 0),
        "truncated": bool(info.get("truncated")), "note": info.get("note") or "",
        "pages": info.get("pages", 0), "sheets": info.get("sheets", 0), "slides": info.get("slides", 0),
        "ocr": bool(info.get("ocr")),
        "ocr_pages": info.get("ocr_pages", 0), "ocr_engine": info.get("ocr_engine", ""),
    }


def read_attachment(path, max_doc_chars: int = MAX_DOC_CHARS) -> dict:
    """读取本地文件为附件对象（图片 data URL 或文档文本）。失败抛 AttachmentError。"""
    p = Path(str(path))
    if not p.exists():
        raise AttachmentError(f"文件不存在：{p.name}")
    if not p.is_file():
        raise AttachmentError(f"不是文件：{p.name}")
    size = p.stat().st_size
    ext = p.suffix.lower()
    if size <= 0:
        raise AttachmentError(f"文件为空（0 字节）：{p.name}")
    head = b""
    try:
        with open(p, "rb") as f:
            head = f.read(16)
    except Exception as exc:  # noqa: BLE001
        raise AttachmentError(f"读取文件失败：{exc}") from None
    magic_mime = _sniff_image(head)
    is_image = ext in IMAGE_EXTS or bool(magic_mime)
    if is_image:
        if size > MAX_IMAGE_BYTES:
            raise AttachmentError(f"图片过大（{_fmt_mb(size)}，限 8MB）：{p.name}")
        try:
            data = p.read_bytes()
        except Exception as exc:  # noqa: BLE001
            raise AttachmentError(f"读取图片失败：{exc}") from None
        mime = magic_mime or (mimetypes.guess_type(str(p))[0] or "image/png")
        if not mime.startswith("image/"):
            mime = "image/png"
        return {
            "kind": "image", "name": p.name, "size": size, "mime": mime,
            "data": f"data:{mime};base64," + base64.b64encode(data).decode("ascii"),
        }
    if ext in LEGACY_OFFICE_EXTS:
        raise AttachmentError(
            f"暂不支持旧版 Office 二进制格式（{ext}）：{p.name}；请另存为 .docx / .xlsx / .pptx 或 PDF 后再添加")
    if ext not in DOCUMENT_EXTS:
        raise AttachmentError(UNSUPPORTED_DOCUMENT_MESSAGE.format(ext=ext or "无扩展名", name=p.name))
    if size > MAX_DOC_BYTES:
        raise AttachmentError(f"文档过大（{_fmt_mb(size)}，限 20MB）：{p.name}")
    try:
        data = p.read_bytes()
    except Exception as exc:  # noqa: BLE001
        raise AttachmentError(f"读取文档失败：{exc}") from None
    return document_from_bytes(p.name, data, max_doc_chars=max_doc_chars)


def format_documents_for_prompt(files: list[dict], total_limit: int = 0) -> str:
    """把文档附件列表整理成给模型看的文本块（含文件名/格式/大小/截断说明）。"""
    blocks: list[str] = []
    used = 0
    for idx, f in enumerate(files, 1):
        if not isinstance(f, dict):
            continue
        name = str(f.get("name") or f"文件{idx}")
        ext = str(f.get("ext") or Path(name).suffix or "").lower()
        size = int(f.get("size") or 0)
        text = _normalize_text(str(f.get("text") or ""))
        note = str(f.get("note") or "").strip()
        extra = []
        if f.get("pages"):
            extra.append(f"{int(f.get('pages'))} 页")
        if f.get("sheets"):
            extra.append(f"{int(f.get('sheets'))} 个工作表")
        if f.get("slides"):
            extra.append(f"{int(f.get('slides'))} 张幻灯片")
        if f.get("ocr"):
            extra.append("OCR 识别")
        if size:
            extra.append(f"{size / 1024:.1f} KB")
        if f.get("truncated"):
            extra.append("内容已截断")
        head = f"【附件 {idx}：{name}（{ext.lstrip('.').upper() or '文件'} · {'，'.join(extra) or '文档'}）】"
        body = text or f"（未提取到文本内容。{note}）".strip()
        if note and text:
            body += f"\n（说明：{note}）"
        if total_limit > 0 and used + len(body) > total_limit:
            remain = max(0, total_limit - used)
            body = body[:remain] + "\n…（总附件内容超过长度上限，后续内容已截断）" if remain > 0 else "（总附件内容超过长度上限，已省略）"
        blocks.append(f"{head}\n{body}\n【附件 {idx} 结束】")
        used += len(body)
    return "\n\n".join(blocks)
