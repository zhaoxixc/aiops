"""新增能力测试：只读查询工具（文件/软件/硬件/进程/网络）+ 任意只读命令查询（run_readonly_query）
+ 模型设置（最大上下文裁剪 / 推理强度参数与自动降级）+ 流式 LLM 客户端 + Agent 流式事件。

用法: python tests/tools_test.py
（不创建窗口；需要 Windows 本机 PowerShell；mock LLM 使用端口 8852）
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(tempfile.mkdtemp(prefix="itexe_tools_test_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA)
os.environ["ITEXE_NO_ELEVATE"] = "1"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MOCK_PORT = 8852
passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def wait_port(port, timeout=25):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                return True
        except OSError:
            time.sleep(0.2)
    return False


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def same_path(a, b):
    """比较两个路径是否指向同一文件（兼容 Runner 下 8.3 短路径与长路径差异）。"""
    if not a or not b:
        return False
    try:
        if os.path.samefile(str(a), str(b)):
            return True
    except OSError:
        pass
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def make_png(w, h, rgba):
    """纯标准库生成 RGBA PNG（测试 read_image / 附件图片使用）。"""
    import struct
    import zlib
    raw = b"".join(b"\x00" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def make_bmp24(w, h, rgb=(30, 120, 220)):
    """纯标准库生成 24 位 BMP（用于测试 read_image 的格式转换）。"""
    import struct
    row = bytes([rgb[2], rgb[1], rgb[0]]) * w
    pad = b"\x00" * ((4 - (w * 3) % 4) % 4)
    rows = (row + pad) * h
    size = 54 + len(rows)
    hdr = b"BM" + struct.pack("<IHHI", size, 0, 0, 54)
    dib = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(rows), 2835, 2835, 0, 0)
    return hdr + dib + rows


def make_test_docx(path: Path, text: str = "系统蓝屏排查记录", code: str = "0x0000000A") -> Path:
    import zipfile
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><w:document {ns}><w:body>'
           f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
           '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>项目</w:t></w:r></w:p></w:tc>'
           '<w:tc><w:p><w:r><w:t>结果</w:t></w:r></w:p></w:tc></w:tr>'
           f'<w:tr><w:tc><w:p><w:r><w:t>错误码</w:t></w:r></w:p></w:tc>'
           f'<w:tc><w:p><w:r><w:t>{code}</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
           '<w:p><w:r><w:t>DOCX-OK</w:t></w:r></w:p></w:body></w:document>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", xml)
    return path


def make_test_xlsx(path: Path) -> Path:
    import zipfile
    ss = ('<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
          '<si><t>姓名</t></si><si><t>分数</t></si><si><t>张三</t></si></sst>')
    sheet = ('<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
             '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>95</v></c></row></sheetData></worksheet>')
    wb = ('<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
          '<sheets><sheet name="成绩表" sheetId="1" r:id="rId1"/></sheets></workbook>')
    rels = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/sharedStrings.xml", ss)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)
        zf.writestr("xl/workbook.xml", wb)
        zf.writestr("xl/_rels/workbook.xml.rels", rels)
    return path


def make_test_pptx(path: Path) -> Path:
    import zipfile
    slide = ('<?xml version="1.0"?><p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
             'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:cSld><p:spTree><p:sp><p:txBody>'
             '<a:p><a:r><a:t>年度汇报 PPT 标题</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ppt/slides/slide1.xml", slide)
    return path


def make_test_scanned_pdf(path: Path) -> Path:
    """生成只有图片、没有文本层的“扫描版” PDF，用于验证 Windows 内置 OCR 回退。"""
    jpg = path.with_suffix(".jpg")
    script = path.with_suffix(".ps1")
    text = "扫描件 OCR 测试 2026"
    ps = (
        "Add-Type -AssemblyName System.Drawing\n"
        "$bmp = New-Object System.Drawing.Bitmap 1200, 360\n"
        "$g = [System.Drawing.Graphics]::FromImage($bmp)\n"
        "$g.Clear([System.Drawing.Color]::White)\n"
        "$font = New-Object System.Drawing.Font('Microsoft YaHei', 34)\n"
        f"$g.DrawString('{text}', $font, [System.Drawing.Brushes]::Black, 40, 60)\n"
        "$g.DrawString('Error code 0x80070005 access denied', $font, [System.Drawing.Brushes]::Black, 40, 170)\n"
        "$g.Dispose()\n"
        f"$bmp.Save('{str(jpg)}', [System.Drawing.Imaging.ImageFormat]::Jpeg)\n"
        "$bmp.Dispose()\n"
    )
    script.write_text(ps, encoding="utf-8-sig")
    subprocess.run([r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "-NoProfile",
                    "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                   capture_output=True, timeout=60, check=True)
    jpeg = jpg.read_bytes()
    w, h = 1200, 360
    content = f"q {w} 0 0 {h} 0 0 cm /Im0 Do Q".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] /Resources << /XObject << /Im0 5 0 R >> >> /Contents 4 0 R >>".encode(),
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        (f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB "
         f"/BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpeg)} >>\nstream\n").encode() + jpeg + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode() + b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


def make_test_pdf(path: Path) -> Path:
    import zlib
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
            b"1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
            b"2 beginbfchar <0001> <4F60> <0002> <597D> endbfchar\n"
            b"1 beginbfrange <0003> <0004> <0041> endbfrange\n"
            b"endcmap end end")
    body = zlib.compress(b"BT /F1 12 Tf <00010002> Tj 0 -14 Td <00030004> Tj ET")
    cm = zlib.compress(cmap)
    data = b"".join([
        b"%PDF-1.4\n",
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 6 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"6 0 obj\n<< /Type /Font /Subtype /Type0 /BaseFont /SimSun /ToUnicode 7 0 R >>\nendobj\n",
        b"5 0 obj\n<< /Length " + str(len(body)).encode() + b" /Filter /FlateDecode >>\nstream\n" + body + b"\nendstream\nendobj\n",
        b"7 0 obj\n<< /Length " + str(len(cm)).encode() + b" /Filter /FlateDecode >>\nstream\n" + cm + b"\nendstream\nendobj\n%%EOF\n",
    ])
    path.write_bytes(data)
    return path


def main():
    from app import __version__ as APP_VERSION, agent, llm, probes, state, tools

    # ============================================================ 1. 新只读工具（真实探测）
    print("== 1. 只读查询工具：文件与目录 ==")
    tmp = tempfile.mkdtemp(prefix="itexe_probe_")
    try:
        p = Path(tmp)
        (p / "big.bin").write_bytes(b"\x00" * (2 * 1024 * 1024))
        (p / "small.txt").write_text("你好 hello\nline2", encoding="utf-8")
        (p / "sub" / "deep").mkdir(parents=True)
        (p / "sub" / "nested.log").write_bytes(b"x" * (3 * 1024 * 1024))
        (p / "sub" / "deep" / "other.txt").write_text("other file", encoding="utf-8")

        r = probes.probe_list_directory(tmp, sort_by="size")
        names = [it["Name"] for it in r.get("Items") or []]
        check("list_directory：列出文件+文件夹并按大小排序",
              r.get("Exists") is True and r.get("TotalFiles") == 2 and r.get("TotalDirs") == 1
              and names[:2] == ["big.bin", "small.txt"] and "sub" in names, str(names))
        r = probes.probe_list_directory(tmp, recursive=True, pattern="*.txt")
        rec_names = sorted(it["Name"] for it in r.get("Items") or [])
        check("list_directory：递归 + 文件名通配符", rec_names == ["other.txt", "small.txt"], str(rec_names))

        r = probes.probe_find_large_files(tmp, top=2)
        items = r.get("Items") or []
        check("find_large_files：按大小倒序返回最大的文件（路径/大小/时间）",
              r.get("Count") == 4 and len(items) == 2 and items[0]["Name"] == "nested.log"
              and items[0]["SizeMB"] >= 2.9 and items[1]["Name"] == "big.bin"
              and items[0]["Path"].endswith("nested.log") and bool(items[0]["Modified"]), str(items)[:200])
        r = probes.probe_find_large_files(tmp, min_size_mb=2.5)
        check("find_large_files：min_size_mb 过滤", [it["Name"] for it in r.get("Items") or []] == ["nested.log"],
              str(r.get("Items"))[:200])
        r = probes.probe_find_large_files(tmp, pattern="*.txt")
        check("find_large_files：pattern 过滤", all(it["Name"].endswith(".txt") for it in r.get("Items") or [])
              and r.get("Count") == 2)
        r = probes.probe_find_large_files(str(p / "big.bin"))
        check("find_large_files：路径不是目录时返回明确错误", r.get("Exists") is False and "目录" in (r.get("Error") or ""))

        r = probes.probe_search_files("*.log", path=tmp)
        check("search_files：按通配符递归搜索", [it["Name"] for it in r.get("Items") or []] == ["nested.log"],
              str(r)[:200])
        r = probes.probe_search_files("other", path=tmp, days=5)
        check("search_files：关键字自动加通配符 + 最近 N 天过滤",
              [it["Name"] for it in r.get("Items") or []] == ["other.txt"], str(r)[:200])
        r = probes.probe_search_files("", path=tmp)
        check("search_files：缺少 pattern 返回错误", bool(r.get("Error")))

        r = probes.probe_folder_sizes(tmp)
        folders = r.get("Folders") or []
        check("folder_sizes：robocopy /MT:32 扫描子文件夹占用倒序（sub 3MB 在前，含 Partial/Unreadable/ElapsedSec 字段）",
              folders and folders[0]["Name"] == "sub" and folders[0]["SizeMB"] >= 2.9 and r.get("TotalMB", 0) >= 4.9
              and r.get("Partial") is False and isinstance(r.get("ElapsedSec"), (int, float))
              and r.get("PendingCount") == 0 and r.get("UnreadableCount") == 0 and r.get("Unreadable") == [],
              str(r)[:300])
        res_fs, summ_fs = tools.execute_tool("folder_sizes", {"path": tmp, "top": 5})
        check("工具分发：folder_sizes 摘要（文件夹数 / 合计 GB）", res_fs.get("ok") is True and "个文件夹" in summ_fs, summ_fs)
        fs_desc = next(t["function"]["description"] for t in tools.TOOL_SPECS if t["function"]["name"] == "folder_sizes")
        check("folder_sizes 工具描述说明 /MT:32 多线程加速与 Unreadable（无权限目录不计入 Pending）",
              "/MT:32" in fs_desc and "Unreadable" in fs_desc)

        r = probes.probe_read_text_file(str(p / "small.txt"))
        check("read_text_file：读取文本内容（中文正常）", r.get("Exists") is True and "你好 hello" in (r.get("Content") or ""))
        r = probes.probe_read_text_file(str(p / "small.txt"), max_chars=200, tail=True)
        check("read_text_file：tail 取末尾片段", (r.get("Content") or "").endswith("line2"), str(r)[:160])
        r = probes.probe_read_text_file(str(p / "big.bin"))
        check("read_text_file：二进制文件被识别并拒绝", "二进制" in (r.get("Error") or ""))
        r = probes.probe_read_text_file(str(p / "nope.txt"))
        check("read_text_file：文件不存在返回错误", r.get("Exists") is False and "不存在" in (r.get("Error") or ""))

        import tempfile as _tempfile
        temp_candidates = {
            os.path.normcase(os.path.abspath(os.environ.get(key) or ""))
            for key in ("TEMP", "TMP")
        }
        temp_candidates.add(os.path.normcase(os.path.abspath(_tempfile.gettempdir())))
        local_app_data = os.environ.get("LOCALAPPDATA") or ""
        if local_app_data:
            temp_candidates.add(os.path.normcase(os.path.abspath(os.path.join(local_app_data, "Temp"))))
        temp_candidates.discard(os.path.normcase(os.path.abspath("")))
        def _is_temp_path(value):
            norm = os.path.normcase(os.path.abspath(value or ""))
            return norm in temp_candidates or norm.rstrip(os.sep).endswith(os.sep + "temp")
        home_norm = os.path.normcase(os.path.abspath(os.environ.get("USERPROFILE") or ""))
        r = probes.probe_list_directory("temp", max_items=1)
        check("路径别名：temp → 系统临时目录", _is_temp_path(r.get("Path")), f"{r.get('Path')} expected={sorted(temp_candidates)}")
        r = probes.probe_list_directory("~", max_items=1)
        check("路径别名：~ / home → 用户目录", os.path.normcase(r.get("Path") or "") == home_norm, str(r.get("Path")))
        r = probes.probe_list_directory("下载", max_items=1)
        check("路径别名：下载 → Downloads 目录",
              os.path.normcase(r.get("Path") or "").endswith(os.path.normcase("\\downloads")) or "downloads" in (r.get("Path") or "").lower(),
              str(r.get("Path")))
        r = probes.probe_list_directory("%TEMP%", max_items=1)
        check("路径变量：%TEMP% 可展开", _is_temp_path(r.get("Path")), f"{r.get('Path')} expected={sorted(temp_candidates)}")
        r = probes.probe_list_directory(str(p / "not-exist-dir-xyz"))
        check("不存在的目录返回明确错误", r.get("Exists") is False and "不存在" in (r.get("Error") or ""))

        res, summ = tools.execute_tool("find_large_files", {"path": tmp, "top": 3, "min_size_mb": 1})
        check("工具分发：find_large_files 摘要与结果",
              res.get("ok") is True and "找到" in summ and "MB" in summ
              and [it["Name"] for it in res["data"]["Items"]] == ["nested.log", "big.bin"], f"{summ} {str(res)[:160]}")
        res, summ = tools.execute_tool("list_directory", {"path": tmp})
        check("工具分发：list_directory", res.get("ok") is True and res["data"]["Count"] == 3, summ)
        res, summ = tools.execute_tool("read_text_file", {"path": str(p / "small.txt")})
        check("工具分发：read_text_file", res.get("ok") is True and "读取" in summ, summ)

        # ---- 读图工具（read_image）：PNG / BMP 转换 / 错误格式 / 工具分发给模型的内容
        png_bytes = make_png(32, 24, bytes([0, 128, 255, 255]) * (32 * 24))
        img_path = p / "截图 test.png"
        img_path.write_bytes(png_bytes)
        r_img = probes.probe_read_image(str(img_path))
        check("read_image 探测：读取 PNG 返回 PNG Base64 与尺寸（可直接给模型看图）",
              r_img.get("Ok") is True and r_img.get("Width") == 32 and r_img.get("Height") == 24
              and r_img.get("Mime") == "image/png" and str(r_img.get("Base64") or "").startswith("iVBORw0KGgo")
              and r_img.get("Converted") is False,
              str({k: r_img.get(k) for k in ("Ok", "Error", "Width", "Height", "Mime", "Converted")}))
        (p / "pic.bmp").write_bytes(make_bmp24(40, 20))
        r_bmp = probes.probe_read_image(str(p / "pic.bmp"))
        check("read_image 探测：BMP 自动转为 PNG 并返回原始尺寸/新尺寸（Converted=True）",
              r_bmp.get("Ok") is True and r_bmp.get("Mime") == "image/png" and r_bmp.get("Converted") is True
              and r_bmp.get("Width") == 40 and r_bmp.get("Height") == 20
              and str(r_bmp.get("Base64") or "").startswith("iVBORw0KGgo"),
              str({k: r_bmp.get(k) for k in ("Ok", "Error", "Width", "Height", "Mime", "Converted")}))
        r_txt = probes.probe_read_image(str(p / "small.txt"))
        check("read_image 探测：非图片文件返回明确错误（不支持的格式）",
              r_txt.get("Ok") is False and "图片格式" in (r_txt.get("Error") or ""), str(r_txt.get("Error")))
        r_miss = probes.probe_read_image(str(p / "不存在.png"))
        check("read_image 探测：文件不存在返回明确错误",
              r_miss.get("Ok") is False and "不存在" in (r_miss.get("Error") or ""), str(r_miss.get("Error")))
        pics_dir = probes.probe_list_directory("图片", max_items=1).get("Path") or ""
        r_alias = probes.probe_read_image("图片\\__no_such_file__.png")
        alias_expected = os.path.join(pics_dir, "__no_such_file__.png")
        check("路径别名：图片\\xxx.png 这类「别名\\文件」写法解析到图片目录（不会拼成 用户目录\\图片）",
              r_alias.get("Ok") is False and "不存在" in (r_alias.get("Error") or "")
              and os.path.normcase(str(r_alias.get("Path") or "")) == os.path.normcase(alias_expected),
              f"{r_alias.get('Path')} vs {alias_expected}")
        res_img, summ_img = tools.execute_tool("read_image", {"path": str(img_path)})
        img_res_list = res_img.get("images") or []
        img_res_path = str(img_res_list[0].get("path") or "") if img_res_list else ""
        check("工具分发：read_image 返回图片（data_url + 本地路径）与「读取图片」摘要",
              res_img.get("ok") is True and len(img_res_list) == 1
              and img_res_list[0].get("data_url", "").startswith("data:image/png;base64,")
              and same_path(img_res_path, img_path) and img_res_list[0].get("source") == "file"
              and "读取图片" in summ_img, f"{summ_img} path={img_res_path!r} expected={str(img_path)!r}")
        llm_view = tools.result_for_llm(res_img)
        check("result_for_llm：工具结果文本不包含图片 Base64，仅标记 attached_images 数量",
              "data:image" not in llm_view and '"images"' not in llm_view and "attached_images" in llm_view,
              llm_view[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("== 1.5 截屏工具：真实截屏并保存到 data\\screenshots ==")
    from app.util import SCREENSHOT_DIR as SHOT_DIR
    res_shot, summ_shot = tools.execute_tool("capture_screenshot", {})
    shot_data = res_shot.get("data") or {}
    shot_imgs = res_shot.get("images") or []
    shot_path = Path(shot_data.get("Path") or "")
    if bool(shot_data.get("Locked")) or "锁屏" in summ_shot:
        print("  [SKIP] capture_screenshot 真实截屏：当前桌面处于锁屏安全桌面，跳过真实截屏与结果文本检查（锁屏错误路径由后续模拟用例覆盖）")
    else:
        check("capture_screenshot：截取真实屏幕，PNG 保存到 data\\screenshots 并返回图片与尺寸/显示器数",
              res_shot.get("ok") is True and "截屏" in summ_shot and len(shot_imgs) == 1
              and int(shot_data.get("Width") or 0) > 0 and int(shot_data.get("Height") or 0) > 0
              and int(shot_data.get("MonitorCount") or 0) >= 1 and shot_path.is_file()
              and shot_path.parent.resolve() == SHOT_DIR.resolve()
              and shot_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
              and str(shot_data.get("Name") or "").startswith("截屏_")
              and shot_imgs[0].get("data_url", "").startswith("data:image/png;base64,")
              and shot_imgs[0].get("source") == "screenshot" and shot_imgs[0].get("path") == str(shot_path),
              f"{summ_shot} {str(shot_data)[:160]}")
        llm_shot = tools.result_for_llm(res_shot)
        check("截屏工具给模型的结果文本包含保存路径/尺寸但不含 Base64 图片数据",
              "data:image" not in llm_shot and "attached_images" in llm_shot and "Path" in llm_shot
              and "Width" in llm_shot, llm_shot[:200])

    from app.ps_runner import run_json as _ps_probe_json
    blank_probe = probes._PS_SHOT_BLANK_HELPER + r"""
Add-Type -AssemblyName System.Drawing
$black = New-Object System.Drawing.Bitmap 64, 36
$g = [System.Drawing.Graphics]::FromImage($black); $g.Clear([System.Drawing.Color]::Black); $g.Dispose()
$color = New-Object System.Drawing.Bitmap 64, 36
$g = [System.Drawing.Graphics]::FromImage($color); $g.Clear([System.Drawing.Color]::FromArgb(240, 244, 242))
$brush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(30, 60, 140))
$g.FillRectangle($brush, 0, 26, 64, 10); $brush.Dispose(); $g.Dispose()
[pscustomobject]@{ Blank = (Test-ItexeBitmapBlank $black); Normal = (Test-ItexeBitmapBlank $color) }
"""
    blank_res = _ps_probe_json(blank_probe, timeout=30)
    check("截屏空白检测：纯黑/纯色帧判定为空白（锁屏/息屏安全桌面），正常桌面画面不误判",
          blank_res.get("Blank") is True and blank_res.get("Normal") is False, str(blank_res))
    old_capture = probes.probe_capture_screenshot
    probes.probe_capture_screenshot = lambda *a, **k: {
        "Ok": False, "Locked": True,
        "Error": "目标主机当前处于锁屏状态，Windows 锁屏界面属于安全桌面，无法直接截屏，请先解锁主机后再试",
    }
    try:
        res_lock, sum_lock = tools.execute_tool("capture_screenshot", {})
    finally:
        probes.probe_capture_screenshot = old_capture
    check("锁屏截屏失败：不生成空白图片，错误摘要无重复前缀并明确提示锁屏",
          res_lock.get("ok") is False and not res_lock.get("images")
          and sum_lock.startswith("截屏失败：目标主机当前处于锁屏状态")
          and "截屏失败：截屏失败" not in sum_lock
          and (res_lock.get("data") or {}).get("Locked") is True, f"{sum_lock} {res_lock}")

    print("== 1.6 附件读取：图片与常见文档格式（PDF / DOCX / XLSX / PPTX / 文本 / RTF）==")
    from app import attachments as attach_mod
    atmp = Path(tempfile.mkdtemp(prefix="itexe_attach_"))
    try:
        md = atmp / "说明.md"
        md.write_text("# 标题\n这是中文测试文档内容 ABC-123", encoding="utf-8")
        r_md = attach_mod.read_attachment(md)
        check("附件读取：Markdown/文本文件提取正文（UTF-8 中文正常）",
              r_md.get("kind") == "document" and r_md.get("ext") == ".md"
              and "中文测试文档内容" in r_md.get("text", "") and r_md.get("chars", 0) > 0, str(r_md)[:160])

        docx_path = make_test_docx(atmp / "报告.docx")
        r_docx = attach_mod.read_attachment(docx_path)
        check("附件读取：DOCX 提取段落与表格文本（含中文/错误码）",
              r_docx.get("kind") == "document" and "系统蓝屏排查记录" in r_docx.get("text", "")
              and "错误码 | 0x0000000A" in r_docx.get("text", "") and "DOCX-OK" in r_docx.get("text", ""),
              r_docx.get("text", "")[:200])

        r_xlsx = attach_mod.read_attachment(make_test_xlsx(atmp / "成绩.xlsx"))
        check("附件读取：XLSX 提取共享字符串/数字与工作表名",
              "【工作表：成绩表】" in r_xlsx.get("text", "") and "张三 | 95" in r_xlsx.get("text", "")
              and r_xlsx.get("sheets") == 1, r_xlsx.get("text", "")[:160])
        r_pptx = attach_mod.read_attachment(make_test_pptx(atmp / "汇报.pptx"))
        check("附件读取：PPTX 提取幻灯片文本",
              "【幻灯片 1】" in r_pptx.get("text", "") and "年度汇报 PPT 标题" in r_pptx.get("text", "")
              and r_pptx.get("slides") == 1, r_pptx.get("text", "")[:160])
        r_pdf = attach_mod.read_attachment(make_test_pdf(atmp / "中文.pdf"))
        check("附件读取：PDF 解压 FlateDecode 流并按 ToUnicode CMap 还原中文（含页码）",
              "你好" in r_pdf.get("text", "") and "AB" in r_pdf.get("text", "")
              and r_pdf.get("pages") == 1, f"{r_pdf.get('text')!r} pages={r_pdf.get('pages')}")
        rtf = atmp / "doc.rtf"
        rtf.write_bytes(b"{\\rtf1\\ansi\\deff0 {\\fonttbl {\\f0 Arial;}} Hello \\'d6\\'d0\\'ce\\'c4 \\par World}")
        r_rtf = attach_mod.read_attachment(rtf)
        check("附件读取：RTF 去除控制字并还原中文",
              "Hello" in r_rtf.get("text", "") and "中文" in r_rtf.get("text", "") and "World" in r_rtf.get("text", ""),
              repr(r_rtf.get("text")))

        png_att = atmp / "图片.png"
        png_att.write_bytes(make_png(12, 8, bytes([255, 0, 0, 255]) * 96))
        r_png = attach_mod.read_attachment(png_att)
        check("附件读取：图片读取为 data URL（供模型直接查看）",
              r_png.get("kind") == "image" and r_png.get("mime") == "image/png"
              and str(r_png.get("data", "")).startswith("data:image/png;base64,"), str(r_png)[:120])
        legacy = atmp / "old.doc"
        legacy.write_bytes(b"junk")
        exe = atmp / "x.exe"
        exe.write_bytes(b"MZ")
        errs = []
        for bad in (legacy, exe):
            try:
                attach_mod.read_attachment(bad)
                errs.append("")
            except attach_mod.AttachmentError as exc:
                errs.append(str(exc))
        check("附件读取：旧版 .doc 与不支持的 .exe 返回明确中文提示",
              "旧版 Office" in errs[0] and "不支持的文件类型" in errs[1], str(errs))
        r_trunc = attach_mod.extract_document("long.txt", ("字" * 200).encode("utf-8"), max_chars=50)
        check("附件读取：超长文档按上限截断并标记 truncated",
              r_trunc.get("truncated") is True and "已截断" in r_trunc.get("text", "")
              and r_trunc.get("chars", 0) < 200, str(r_trunc)[:120])
        web_doc = attach_mod.document_from_bytes("网页.txt", "网页上传内容".encode("utf-8"))
        check("附件读取：document_from_bytes 供 Web 上传接口使用（文本提取 + 元信息）",
              web_doc.get("kind") == "document" and web_doc.get("text") == "网页上传内容"
              and web_doc.get("size") == len("网页上传内容".encode("utf-8")), str(web_doc)[:160])

        code_file = atmp / "demo.py"
        code_file.write_text("print('hello')\n# 中文注释\n", encoding="utf-8")
        r_code = attach_mod.read_attachment(code_file)
        check("附件读取：源码/脚本/配置等文本格式（.py 等）按纯文本读取",
              r_code.get("kind") == "document" and "print('hello')" in r_code.get("text", "")
              and "中文注释" in r_code.get("text", ""), str(r_code)[:160])

        from app import ocr as ocr_mod
        if ocr_mod.win_ocr_available():
            scan_pdf = make_test_scanned_pdf(atmp / "扫描件.pdf")
            r_scan = attach_mod.read_attachment(scan_pdf)
            scan_text = r_scan.get("text", "")
            prompt_block = attach_mod.format_documents_for_prompt([r_scan], 4000)
            check("附件读取：扫描版 PDF 无文本层时自动调用 Windows 内置 OCR 识别并标注 OCR",
                  r_scan.get("ocr") is True and r_scan.get("ocr_pages") == 1
                  and "80070005" in scan_text and "OCR" in scan_text
                  and "Windows 内置 OCR" in r_scan.get("note", "")
                  and "OCR 识别" in prompt_block, f"ocr={r_scan.get('ocr')} text={scan_text!r} note={r_scan.get('note')!r}")
            img_ocr = ocr_mod.ocr_image(scan_pdf.with_suffix(".jpg"))
            check("OCR：图片直接识别返回中文/英文与识别引擎，清理中文字符间多余空格",
                  img_ocr.get("ok") is True and bool(img_ocr.get("engine"))
                  and "80070005" in img_ocr.get("text", "") and " 扫 描" not in img_ocr.get("text", ""),
                  str(img_ocr)[:200])
        else:
            print("  [SKIP] Windows 内置 OCR 语言包不可用，跳过 OCR 测试")
    finally:
        shutil.rmtree(atmp, ignore_errors=True)

    print("== 2. 只读查询工具：软件 / 硬件 / 进程 / 服务 / 网络 / 无线 ==")
    res, summ = tools.execute_tool("installed_software", {"keyword": "Microsoft"})
    d = res.get("data") or {}
    check("installed_software：按关键字匹配已安装软件",
          res.get("ok") is True and d.get("TotalInstalled", 0) >= 5 and d.get("Count", 0) >= 1
          and all("microsoft" in ((it.get("Name") or "") + (it.get("Publisher") or "")).lower() for it in d.get("Items") or []),
          f"{summ} total={d.get('TotalInstalled')}")

    res, summ = tools.execute_tool("hardware_info", {})
    d = res.get("data") or {}
    sound_devices = d.get("SoundDevices")
    audio_endpoints = d.get("AudioEndpoints")
    def _hardware_items_ok(items, keys):
        return isinstance(items, list) and all(
            isinstance(it, dict) and all(k in it for k in keys) for it in items)
    check("hardware_info：BIOS/内存/硬盘/显卡/电池 + 声卡/音频端点（SoundDevices/AudioEndpoints）结构完整",
          res.get("ok") is True and isinstance(d.get("Bios"), dict) and d.get("MemoryTotalGB", 0) > 0
          and _hardware_items_ok(d.get("PhysicalDisks"), ("Name", "Health", "SizeGB"))
          and isinstance(d.get("Gpus"), list) and isinstance(d.get("Battery"), list)
          and _hardware_items_ok(sound_devices, ("Name", "Manufacturer", "Status", "DeviceID"))
          and _hardware_items_ok(audio_endpoints, ("Name", "Status", "InstanceId")),
          f"ok={res.get('ok')} mem={d.get('MemoryTotalGB')} bios={type(d.get('Bios')).__name__} "
          f"disks={len(d.get('PhysicalDisks') or [])} gpus={len(d.get('Gpus') or [])} "
          f"battery={len(d.get('Battery') or [])} sound={len(sound_devices) if isinstance(sound_devices, list) else sound_devices!r} "
          f"audio={len(audio_endpoints) if isinstance(audio_endpoints, list) else audio_endpoints!r} summ={summ[:80]}")

    res, summ = tools.execute_tool("disk_space", {})
    d = res.get("data") or {}
    rb_items = d.get("RecycleBinItems") or []
    check("disk_space：内置回收站项目数/条目（RecycleBinCount/RecycleBinItems），无需模型自己写 COM",
          res.get("ok") is True and isinstance(d.get("Caches"), list)
          and (d.get("RecycleBinCount") is None or (isinstance(d.get("RecycleBinCount"), int) and d.get("RecycleBinCount") >= 0))
          and isinstance(rb_items, list) and all("Name" in it for it in rb_items)
          and "RecycleBinError" in d and any(c.get("Name") == "回收站" for c in d.get("Caches") or []),
          str({k: d.get(k) for k in ("RecycleBinCount", "RecycleBinError")}) + f" items={len(rb_items)}")

    res, summ = tools.execute_tool("processes", {"top": 5, "sort": "mem"})
    d = res.get("data") or {}
    items = d.get("Items") or []
    mem_vals = [it.get("MemMB") or 0 for it in items]
    check("processes：按内存排序返回前 N 个（含 CPU%/路径字段）",
          res.get("ok") is True and 1 <= len(items) <= 5 and d.get("TotalProcesses", 0) > 10
          and mem_vals == sorted(mem_vals, reverse=True) and "CpuPct" in items[0] and "Path" in items[0],
          str(d)[:220])
    res, summ = tools.execute_tool("processes", {"keyword": "python", "top": 5, "sort": "cpu"})
    d = res.get("data") or {}
    check("processes：按名称关键字过滤（python 进程至少 1 个）",
          res.get("ok") is True and d.get("Count", 0) >= 1
          and all("python" in (it.get("Name") or "").lower() for it in d.get("Items") or []), str(d)[:200])

    res, summ = tools.execute_tool("services_status", {"keyword": "Spooler"})
    d = res.get("data") or {}
    check("services_status：按关键字查询服务状态",
          res.get("ok") is True and any((m.get("Name") or "").lower() == "spooler" for m in d.get("Matches") or [])
          and isinstance(d.get("AutoNotRunning"), list), str(d)[:200])
    res, summ = tools.execute_tool("services_status", {})
    check("services_status：无关键字时保持原行为", res.get("ok") is True and "AutoNotRunning" in (res.get("data") or {}))

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    open_port = listener.getsockname()[1]
    closed_port = free_port()
    try:
        res, summ = tools.execute_tool("network_diag", {"target": "127.0.0.1", "port": open_port})
        d = res.get("data") or {}
        check("network_diag：Ping + 开放端口可连通",
              res.get("ok") is True and d.get("PingOk") is True and "127.0.0.1" in (d.get("ResolvedIPs") or [])
              and d.get("PortOpen") is True and d.get("Port") == open_port, str(d)[:220])
        res, summ = tools.execute_tool("network_diag", {"target": f"http://127.0.0.1:{closed_port}/path"})
        d = res.get("data") or {}
        check("network_diag：支持网址并自动解析端口；未监听端口判定不可达",
              res.get("ok") is True and d.get("Target") == "127.0.0.1" and d.get("Port") == closed_port
              and d.get("PortOpen") is False and bool(d.get("PortError")), str(d)[:220])
        res, summ = tools.execute_tool("network_diag", {"target": ""})
        check("network_diag：空目标返回错误", bool((res.get("data") or {}).get("Error")) or res.get("ok") is False)
    finally:
        listener.close()

    res, summ = tools.execute_tool("wifi_status", {})
    d = res.get("data") or {}
    check("wifi_status：返回无线接口与已保存配置列表（无网卡时给出提示）",
          res.get("ok") is True and isinstance(d.get("Interfaces"), list) and isinstance(d.get("Profiles"), list),
          str(d)[:160])

    # ============================================================ 2.5 任意只读信息查询（run_readonly_query）
    print("== 2.5 任意只读信息查询：run_readonly_query（只读保护 + 真实查询）==")
    spec_names = [t["function"]["name"] for t in tools.TOOL_SPECS]
    check("工具清单包含 run_readonly_query / capture_screenshot / read_image（共 25 个只读工具 + propose_fix）",
          all(n in spec_names for n in ("run_readonly_query", "capture_screenshot", "read_image"))
          and len(spec_names) == 26
          and tools.TOOL_LABELS.get("run_readonly_query") == "只读命令查询"
          and tools.TOOL_LABELS.get("capture_screenshot") == "屏幕截屏"
          and tools.TOOL_LABELS.get("read_image") == "读取图片", str(len(spec_names)))

    allow_cases = [
        "Get-CimInstance Win32_Battery | Select-Object Name,EstimatedChargeRemaining",
        r"Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' | Select-Object ProductName,DisplayVersion",
        '[Environment]::GetFolderPath("UserProfile")',
        "Get-Process | Sort-Object CPU -Descending | Select-Object -First 3",
        "Get-Service | Where-Object { $_.Status -eq 'Stopped' } | Format-Table -AutoSize",
        "Get-Content C:\\logs\\setup.log 2>&1 | Select-String error",
        r"reg query HKCU\Environment", "netsh wlan show interfaces", "ipconfig /all", "systeminfo", "tasklist",
        "wevtutil qe System /c:3 /rd:true /f:text", "schtasks /query /fo LIST", "sc query spooler",
        "wmic os get caption",
        # 引号内字符串 / 注释 / 丢弃输出（$null）中的 > 不应被误判为「输出重定向到文件」
        r'''Get-ChildItem 'HKCU:\Software\Microsoft\Internet Explorer\LowRegistry\Audio' -ErrorAction SilentlyContinue | ForEach-Object { $v = (Get-ItemProperty $_.PSPath).'(default)'; if ($v -match 'x') { "$($_.PSChildName) => $v" } }''',
        r'reg query "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render" /s 2>$null | Select-Object -First 20',
        r"Get-Content C:\logs\a.log > $null",
        r"'a > b'",
        r"Get-Date # a > b",
        r"Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' | Select-Object ProductName # x > y",
        r'''$fx = Get-ItemProperty 'HKLM:\X'; $fx.PSObject.Properties | ForEach-Object { "$($_.Name) = $($_.Value)" }''',
        # 只读原生命令白名单：vssadmin list / manage-bde -status / bcdedit /enum / dism 只读查询 / net 列举 / netsh show
        "vssadmin list shadowstorage 2>&1 | Select-Object -First 30", "vssadmin list shadows", "vssadmin list writers",
        "manage-bde -status", "manage-bde -status C:", "manage-bde -protectors -get C:",
        "bcdedit /enum", "bcdedit /enum all", "bcdedit /enum {current} | Select-String description",
        "dism /online /get-drivers /format:table", "dism /online /get-features /format:table",
        "DISM /Online /Cleanup-Image /AnalyzeComponentStore", "dism /online /cleanup-image /scanhealth",
        "net share", "net share | Out-String", "net user", "net localgroup", "net localgroup administrators",
        "net use", "net accounts", "netsh advfirewall show allprofiles",
        "netsh advfirewall firewall show rule name=all",
    ]
    allow_bad = [(c, probes.check_readonly_command(c)) for c in allow_cases if probes.check_readonly_command(c)]
    check("只读保护：常见只读查询命令全部放行（含管道/过滤/格式化/原生命令）", not allow_bad, str(allow_bad)[:300])

    block_cases = [
        r"Set-Content C:\x.txt hi", r"Remove-Item C:\x.txt -Force", "Stop-Process -Name notepad",
        "Get-Process | Stop-Process", "Get-Content a | Out-File b.txt", "Get-Content a > b.txt",
        "Get-Content a >> b.txt", r"[IO.File]::Delete('C:\x')", 'Invoke-Expression "calc"', "iex calc",
        r"New-Item C:\x", "Start-Process notepad", "cmd /c dir", "powershell -c dir",
        r"reg add HKCU\Software\X /v Y /d Z", "net stop wuauserv", "sc stop spooler", "Restart-Service spooler",
        "Set-Service spooler -StartupType Disabled", "netsh advfirewall reset", "Format-Volume -DriveLetter D",
        "Clear-Disk -Number 1", "Add-Type -AssemblyName x", "& calc", r". .\evil.ps1",
        "schtasks /create /tn x", "taskkill /F /PID 1", "shutdown /r /t 0",
        "powercfg /change monitor-timeout-ac 1", "Get-Content a | Tee-Object b.txt",
        "Write-EventLog -LogName System", r"Set-ItemProperty HKCU:\X Y Z", "wmic process call create calc",
        "ipconfig /flushdns",
        # 写文件的重定向 / 合并 stderr 到文件仍必须拦截；双引号 $(...) 子表达式中的危险命令仍拦截
        r"Get-Content a 2> C:\err.txt", r"Get-Content a > $env:TEMP\out.txt",
        r'& "Set-ItemProperty"', r'Write-Output "$(Remove-Item C:\x.txt -Force)"',
        # 只读白名单只放行只读子命令/参数：同命令的修改类写法仍必须拦截
        "vssadmin delete shadows /all /quiet", "vssadmin resize shadowstorage /for=C: /on=C: /maxsize=5%",
        "vssadmin list shadows; vssadmin delete shadows /all", "vssadmin list shadows | Remove-Item C:\\x",
        "manage-bde -off C:", "manage-bde -on C:", "manage-bde -protectors -add C: -tpm",
        "bcdedit /set {default} safeboot minimal", "bcdedit /deletevalue {default} safeboot",
        "dism /online /add-package /packagepath:x.cab", "dism /online /enable-feature /featurename:NetFx3 /all",
        "dism /online /cleanup-image /startcomponentcleanup", "dism /online /cleanup-image /restorehealth",
        "dism /online /get-packages; dism /online /remove-package /packagename:x",
        "net share data=C:\\data", "net share data /delete", "net user bob P@ss /add",
        "net localgroup administrators bob /add", "net stop wuauserv", "netsh advfirewall reset",
        "netsh advfirewall set allprofiles state off",
    ]
    block_bad = [c for c in block_cases if not probes.check_readonly_command(c)]
    check(f"只读保护：修改/写入/启停/重定向/子进程类命令全部被拦截（{len(block_cases)} 条）", not block_bad, str(block_bad)[:300])

    allowed_str = (r'''Get-ChildItem 'HKCU:\Software' | ForEach-Object { "$($_.PSChildName) => $v" }''')
    check("只读保护不再误拦字符串里的 => 与 2>$null（实测：之前音频查询被误判为输出重定向）",
          probes.check_readonly_command(allowed_str) == ""
          and probes.check_readonly_command("Get-ItemProperty HKCU:\\X 2>$null | Select-Object -First 5") == ""
          and "重定向" in probes.check_readonly_command("Get-Content a > b.txt"))

    res, summ = tools.execute_tool("run_readonly_query", {
        "command": "Get-CimInstance Win32_OperatingSystem | Select-Object -ExpandProperty Caption"})
    d = res.get("data") or {}
    check("run_readonly_query：执行只读 PowerShell 查询并返回真实输出（Windows 系统名）",
          res.get("ok") is True and "Windows" in (d.get("Output") or "") and d.get("ExitCode") == 0
          and "只读查询" in summ, f"{summ} {str(d)[:200]}")
    res, summ = tools.execute_tool("run_readonly_query", {
        "command": '[Environment]::GetFolderPath("UserProfile")'})
    d = res.get("data") or {}
    check("run_readonly_query：可查询任意信息（用户目录路径）",
          res.get("ok") is True and os.path.normcase(os.path.abspath((d.get("Output") or "").strip()))
          == os.path.normcase(os.path.abspath(os.environ.get("USERPROFILE") or "")), str(d)[:200])
    res, summ = tools.execute_tool("run_readonly_query", {"command": "Get-Process | Sort-Object CPU -Descending | Select-Object -First 3 -Property ProcessName,Id | Format-Table -AutoSize"})
    d = res.get("data") or {}
    check("run_readonly_query：支持管道查询并返回表格文本（前 3 个进程）",
          res.get("ok") is True and bool((d.get("Output") or "").strip()) and d.get("ExitCode") == 0, str(d)[:200])

    res, summ = tools.execute_tool("run_readonly_query", {"command": r"Set-Content C:\temp\evil.txt hi"})
    check("run_readonly_query：修改类命令被拦截并返回明确原因（ok=False + blocked=True，不执行）",
          res.get("ok") is False and res.get("blocked") is True
          and "只读" in (res.get("error") or "") and "拦截" in (res.get("error") or ""),
          str(res)[:240])
    check("只读保护拦截的摘要精确为「只读保护已拦截：<原因>」而不是笼统「探测失败」",
          summ.startswith("只读保护已拦截：修改类 cmdlet"), summ)
    res, summ = tools.execute_tool("run_readonly_query", {"command": "Get-Content C:\\a.txt > C:\\b.txt"})
    check("run_readonly_query：输出重定向被拦截",
          res.get("ok") is False and res.get("blocked") is True and summ.startswith("只读保护已拦截：")
          and "拦截" in (res.get("error") or ""), summ)
    res, summ = tools.execute_tool("run_readonly_query", {"command": "New-Object -ComObject Shell.Application"})
    check("run_readonly_query：New-Object -ComObject 被拦截（回收站/音频请用内置工具）",
          res.get("ok") is False and res.get("blocked") is True and "New-Object" in summ, summ)
    res, summ = tools.execute_tool("run_readonly_query", {"command": ""})
    check("run_readonly_query：空命令返回错误", res.get("ok") is False and summ.startswith("只读保护已拦截："))
    # 白名单命令能通过只读保护进入执行阶段（vssadmin list 在标准用户下可能因权限失败，但不应是「被拦截」）
    res, summ = tools.execute_tool("run_readonly_query", {"command": "vssadmin list shadowstorage 2>&1 | Select-Object -First 5"})
    dv = res.get("data") or {}
    check("vssadmin list shadowstorage 不再被只读保护拦截（允许执行；无权限时如实返回退出码/错误，不显示为拦截）",
          res.get("blocked") is not True and "Command" in dv and not summ.startswith("只读保护已拦截")
          and (res.get("ok") is True or (dv.get("ExitCode") not in (0, None) and "失败（退出码" in summ)),
          f"{summ} {str(res)[:200]}")
    # 探测失败（非拦截）应带具体原因；模拟 probe 抛异常
    tools._DISPATCH["vssadmin_probe_stub"] = lambda _a: (_ for _ in ()).throw(RuntimeError("PowerShell 不可用"))
    try:
        res, summ = tools.execute_tool("vssadmin_probe_stub", {})
    finally:
        tools._DISPATCH.pop("vssadmin_probe_stub", None)
    check("探测异常时摘要为「探测失败：<原因>」且 blocked 不为 True",
          res.get("ok") is False and not res.get("blocked") and summ.startswith("探测失败：PowerShell 不可用"), summ)
    check("工具描述：run_readonly_query 列出只读原生命令白名单并禁止 New-Object -ComObject / Add-Type",
          (lambda d: "vssadmin list" in d and "bcdedit /enum" in d and "manage-bde -status" in d
           and "dism /online /get-*" in d and "New-Object -ComObject" in d)(next(
               t["function"]["description"] for t in tools.TOOL_SPECS if t["function"]["name"] == "run_readonly_query")))
    check("工具描述：disk_space / hardware_info 引导内置回收站与声卡音频查询（避免 COM/Add-Type）",
          (lambda dd, dh: "RecycleBinCount" in dd and "New-Object -ComObject" in dd and "SoundDevices" in dh
           and "AudioEndpoints" in dh and "Add-Type" in dh)(
              next(t["function"]["description"] for t in tools.TOOL_SPECS if t["function"]["name"] == "disk_space"),
              next(t["function"]["description"] for t in tools.TOOL_SPECS if t["function"]["name"] == "hardware_info")))
    check("SYSTEM_PROMPT 引导：回收站→disk_space、声卡/音频→hardware_info，禁止 COM/Add-Type，并说明「只读保护已拦截」不是工具故障",
          "RecycleBinCount" in agent.SYSTEM_PROMPT and "AudioEndpoints" in agent.SYSTEM_PROMPT
          and "不要用 `New-Object -ComObject Shell.Application`" in agent.SYSTEM_PROMPT
          and "只读保护已拦截" in agent.SYSTEM_PROMPT and "vssadmin list shadowstorage" in agent.SYSTEM_PROMPT)
    shot_desc = next(t["function"]["description"] for t in tools.TOOL_SPECS if t["function"]["name"] == "capture_screenshot")
    img_desc = next(t["function"]["description"] for t in tools.TOOL_SPECS if t["function"]["name"] == "read_image")
    check("工具描述与 SYSTEM_PROMPT：支持截屏与读图，不再说没有截屏工具/读不了图片内容",
          "截屏" in shot_desc and "Win+Shift+S" in shot_desc and "screenshots" in shot_desc
          and "图片会显示给用户" in img_desc and "不要声称" in img_desc
          and "capture_screenshot" in agent.SYSTEM_PROMPT and "read_image" in agent.SYSTEM_PROMPT
          and "没有截屏工具" in agent.SYSTEM_PROMPT and "Win+Shift+S" in agent.SYSTEM_PROMPT)

    # ============================================================ 2.6 最大上下文 + 推理强度（配置 / 裁剪 / 请求体）
    print("== 2.6 模型设置：最大上下文 context_window + 推理强度 reasoning_effort ==")
    cfg0 = state.get_config().get("llm") or {}
    check("配置默认值：context_window=128000、reasoning_effort 为空、max_rounds=0、默认 User-Agent 不含 Python-urllib",
          cfg0.get("context_window") == 128000 and cfg0.get("reasoning_effort") == ""
          and cfg0.get("max_rounds") == 0 and cfg0.get("user_agent") == llm.DEFAULT_USER_AGENT
          and str(cfg0.get("user_agent") or "").startswith("Windows-AI-Assistant/")
          and "Python-urllib" not in str(cfg0.get("user_agent") or ""), str(cfg0)[:200])
    c1 = state.update_config({"llm": {"reasoning_effort": "HIGH", "context_window": 450000, "max_rounds": 25,
                                       "user_agent": "MyTroubleshootBot/2.0"}})
    check("保存推理强度 / 最大上下文 / 最大分析轮数 / 自定义 User-Agent：大小写归一化，450000 与 25 可正常保存",
          c1["llm"]["reasoning_effort"] == "high" and c1["llm"]["context_window"] == 450000
          and c1["llm"]["max_rounds"] == 25 and c1["llm"]["user_agent"] == "MyTroubleshootBot/2.0", str(c1["llm"])[:200])
    c2 = state.update_config({"llm": {"reasoning_effort": "不存在的档位", "context_window": 99999999, "max_rounds": 99999,
                                       "user_agent": "Evil\r\nX-Injected: 1"}})
    check("非法推理强度归一为默认（不传）；最大上下文上限 2000000；最大分析轮数上限 200；User-Agent 去除换行",
          c2["llm"]["reasoning_effort"] == "" and c2["llm"]["context_window"] == 2000000
          and c2["llm"]["max_rounds"] == 200 and "\n" not in c2["llm"]["user_agent"]
          and c2["llm"]["user_agent"] == "Evil X-Injected: 1", str(c2["llm"])[:240])
    c2b = state.update_config({"llm": {"user_agent": "   "}})
    blank_ok = c2b["llm"]["user_agent"] == llm.DEFAULT_USER_AGENT
    c2c = state.update_config({"llm": {"user_agent": "PC-Troubleshoot-Assistant/0.9.0"}})
    c2d = state.update_config({"llm": {"user_agent": "Windows-AI-Assistant/1.0.0"}})
    c2e = state.update_config({"llm": {"user_agent": "Windows-AI-Assistant/1.3.0"}})
    check("User-Agent 留空时恢复默认、旧版默认 UA 自动迁移为新默认（PC-Troubleshoot-Assistant/x 与旧版 Windows-AI-Assistant/x → 当前版本）",
          blank_ok and c2c["llm"]["user_agent"] == llm.DEFAULT_USER_AGENT
          and c2d["llm"]["user_agent"] == llm.DEFAULT_USER_AGENT
          and c2e["llm"]["user_agent"] == llm.DEFAULT_USER_AGENT
          and llm.DEFAULT_USER_AGENT == f"Windows-AI-Assistant/{APP_VERSION}",
          f"blank={c2b['llm']['user_agent']} legacy={c2c['llm']['user_agent']} v100={c2d['llm']['user_agent']} v130={c2e['llm']['user_agent']}")
    c3 = state.update_config({"llm": {"context_window": 10, "max_rounds": -5}})
    check("最大上下文下限 2048；最大分析轮数负数归一为 0（不限制）",
          c3["llm"]["context_window"] == 2048 and c3["llm"]["max_rounds"] == 0)
    pa = state.normalize_profile({"id": "test-a", "name": "模型 A", "base_url": "http://127.0.0.1:8811/v1",
                                  "api_key": "key-a", "model": "model-a", "temperature": 0.1, "context_window": 64000})
    pb = state.normalize_profile({"id": "test-b", "name": "", "base_url": "http://127.0.0.1:8822/v1",
                                  "api_key": "key-b", "model": "model-b", "temperature": 0.8, "context_window": 450000,
                                  "reasoning_effort": "high", "max_tokens": 8192})
    cm = state.update_config({"models": [pa, pb], "active_model_id": "test-a", "llm": pa})
    check("多模型配置：可添加多个自定义模型并保存为当前模型",
          len(cm["models"]) == 2 and cm["active_model_id"] == "test-a" and cm["llm"]["model"] == "model-a"
          and cm["llm"]["base_url"] == "http://127.0.0.1:8811/v1" and cm["models"][0]["name"] == "模型 A"
          and cm["models"][1]["model"] == "model-b", str(cm)[:300])
    cm2 = state.update_config({"active_model_id": "test-b"})
    check("多模型切换：切换 active_model_id 后生效 llm 切换到对应模型，且各自参数独立",
          cm2["active_model_id"] == "test-b" and cm2["llm"]["model"] == "model-b"
          and cm2["llm"]["base_url"] == "http://127.0.0.1:8822/v1" and cm2["llm"]["api_key"] == "key-b"
          and cm2["llm"]["temperature"] == 0.8 and cm2["llm"]["context_window"] == 450000
          and cm2["llm"]["reasoning_effort"] == "high" and cm2["llm"]["max_tokens"] == 8192
          and cm2["models"][0]["model"] == "model-a" and cm2["models"][0]["temperature"] == 0.1, str(cm2)[:300])
    cm2b = state.update_config({"active_model_id": "no-such-model"})
    check("多模型切换：未知 active_model_id 不会破坏当前选择",
          cm2b["active_model_id"] == "test-b" and cm2b["llm"]["model"] == "model-b")
    cm3 = state.update_config({"llm": {"temperature": 0.35, "max_tokens": 4096}})
    check("多模型参数独立：编辑当前模型参数只更新当前模型，不影响其他已添加模型",
          abs(float(cm3["llm"]["temperature"]) - 0.35) < 1e-6 and cm3["llm"]["max_tokens"] == 4096
          and any(m["id"] == "test-b" and abs(float(m["temperature"]) - 0.35) < 1e-6 for m in cm3["models"])
          and any(m["id"] == "test-a" and abs(float(m["temperature"]) - 0.1) < 1e-6 for m in cm3["models"]),
          str(cm3["models"])[:280])
    disk_cfg = json.loads(state.CONFIG_PATH.read_text(encoding="utf-8"))
    check("多模型配置持久化到 config.json（llm + models + active_model_id 兼容旧字段）",
          len(disk_cfg.get("models") or []) == 2 and disk_cfg.get("active_model_id") == "test-b"
          and (disk_cfg.get("llm") or {}).get("model") == "model-b" and disk_cfg["models"][0]["model"] == "model-a")
    cm4 = state.update_config({"models": [], "active_model_id": "missing", "llm": {"temperature": 0.2}})
    check("多模型保护：空 models 列表不会清空已添加模型，至少保留一个模型配置",
          len(cm4["models"]) == 2 and cm4["active_model_id"] == "test-b" and cm4["llm"]["model"] == "model-b")
    state.update_config({"active_model_id": "test-a"})
    check("user_agent_from_cfg：自定义值生效、空/未配置回落默认 UA（不是 Python-urllib）",
          llm.user_agent_from_cfg({"llm": {"user_agent": "CustomUA/3.2"}}) == "CustomUA/3.2"
          and llm.user_agent_from_cfg({"llm": {}}) == llm.DEFAULT_USER_AGENT
          and llm.user_agent_from_cfg({}) == llm.DEFAULT_USER_AGENT
          and llm._headers("k", user_agent="CustomUA/3.2").get("User-Agent") == "CustomUA/3.2")

    base_llm = {"base_url": "http://127.0.0.1:1/v1", "model": "m", "context_window": 128000,
                "reasoning_effort": "", "max_tokens": 1024}
    _u, p0, _t = llm._build_payload({"llm": dict(base_llm)}, [{"role": "user", "content": "hi"}])
    check("reasoning_effort 为空时请求体不包含该字段", "reasoning_effort" not in p0 and "max_tokens" in p0)
    _u, p1, _t = llm._build_payload({"llm": dict(base_llm, reasoning_effort="high")}, [{"role": "user", "content": "hi"}])
    check("reasoning_effort=high 时请求体带上 reasoning_effort", p1.get("reasoning_effort") == "high")
    _u, p2, _t = llm._build_payload({"llm": dict(base_llm, reasoning_effort="max")}, [{"role": "user", "content": "hi"}])
    check("reasoning_effort=max 时请求体带上 reasoning_effort", p2.get("reasoning_effort") == "max")

    msgs = [
        {"role": "system", "content": "你是助手"},
        {"role": "user", "content": "旧问题 " * 200},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function",
                                                              "function": {"name": "x", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "x", "content": "x" * 4000},
        {"role": "assistant", "content": "旧回答"},
        {"role": "user", "content": "新问题"},
        {"role": "assistant", "content": "新回答"},
    ]
    trimmed = llm.trim_messages_to_context(msgs, 900, 200)
    check("最大上下文裁剪：超出时整轮丢弃最早对话，保留 system 与最后一轮（不超预算时原样返回）",
          [m["role"] for m in trimmed] == ["system", "user", "assistant"]
          and trimmed[1]["content"] == "新问题" and trimmed[2]["content"] == "新回答"
          and llm.trim_messages_to_context(msgs, 128000, 2048) is msgs, str([m["role"] for m in trimmed]))
    check("token 估算：中文约 1 字 1 token，英文约 3~4 字符 1 token",
          llm.estimate_tokens("你好世界") >= 4 and 2 <= llm.estimate_tokens("hello world") <= 6)
    _u, p_trim, _t = llm._build_payload({"llm": dict(base_llm, context_window=900, max_tokens=200)}, msgs)
    check("_build_payload 自动按 context_window 裁剪 messages",
          [m["role"] for m in p_trim["messages"]] == ["system", "user", "assistant"])

    big_rounds = [{"role": "system", "content": "sys"}]
    for i in range(5):
        big_rounds.append({"role": "user", "content": f"第{i}轮 " * 100})
        big_rounds.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": f"c{i}", "type": "function", "function": {"name": "t", "arguments": "{}"}}]})
        big_rounds.append({"role": "tool", "tool_call_id": f"c{i}", "name": "t", "content": ("结果" + str(i)) * 400})
        big_rounds.append({"role": "assistant", "content": f"回答{i}"})
    cut = llm.trim_messages_to_context(big_rounds, 2500, 256)

    def _orphan_tool(ms):
        for k, m in enumerate(ms):
            if m.get("role") != "tool":
                continue
            prev = ms[k - 1] if k > 0 else {}
            if prev.get("role") == "tool":
                continue
            if prev.get("role") == "assistant" and prev.get("tool_calls"):
                continue
            return True
        return False

    check("最大上下文裁剪：多轮工具对话整块裁剪，不产生孤立 tool 消息，保留 system + 当前轮",
          cut[0]["role"] == "system" and cut[-1]["role"] == "assistant" and not _orphan_tool(cut)
          and any(m.get("role") == "user" for m in cut) and len(cut) < len(big_rounds), f"kept={len(cut)}")
    state.update_config({"llm": {"context_window": 128000, "reasoning_effort": "", "max_rounds": 0}})

    # ============================================================ 3. 流式 LLM 客户端
    print("== 3. 流式 LLM 客户端（SSE 解析 + tool_calls 分片聚合）==")
    mock = subprocess.Popen([sys.executable, str(ROOT / "tests" / "mock_llm.py"), str(MOCK_PORT)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    try:
        check("mock LLM 启动", wait_port(MOCK_PORT), f"port {MOCK_PORT}")
        cfg = {"llm": {"base_url": f"http://127.0.0.1:{MOCK_PORT}/v1", "api_key": "", "model": "mock-model",
                       "temperature": 0.1, "max_tokens": 1024, "timeout": 30,
                       "context_window": 128000, "reasoning_effort": ""}}
        check("非流式 test_connection 仍正常", "正常" in llm.test_connection(cfg))

        sid0 = state.get_session_id()
        check("会话标识：32 位小写十六进制、持久化在 data/session.json、多次读取保持不变",
              bool(re.fullmatch(r"[0-9a-f]{32}", sid0)) and state.get_session_id() == sid0
              and (state.DATA_DIR / "session.json").is_file(), sid0)
        _u, p_sid, _t = llm._build_payload(cfg, [{"role": "user", "content": "hi"}], session_id=sid0)
        h_sid = llm._headers("k", session_id=sid0)
        _u2, p_nosid, _t2 = llm._build_payload(cfg, [{"role": "user", "content": "hi"}])
        meta_sid = p_sid.get("metadata") if isinstance(p_sid.get("metadata"), dict) else {}
        check("会话亲和标识：请求体带 prompt_cache_key / user / metadata（user_id、session_id、conversation_id）、请求头带 X-Session-Id（同值）；未传会话标识时不添加",
              p_sid.get("prompt_cache_key") == sid0 and p_sid.get("user") == sid0
              and meta_sid.get("user_id") == sid0 and meta_sid.get("session_id") == sid0
              and meta_sid.get("conversation_id") == sid0 and h_sid.get("X-Session-Id") == sid0
              and "prompt_cache_key" not in p_nosid and "user" not in p_nosid and "metadata" not in p_nosid
              and "X-Session-Id" not in llm._headers("k")
              and llm._clean_session_id(" a\nb\tc ") == "abc",
              f"pck={p_sid.get('prompt_cache_key')} user={p_sid.get('user')} meta={meta_sid} hdr={h_sid.get('X-Session-Id')}")
        old_sid = state.get_session_id()
        state.reset_history()
        new_sid = state.get_session_id()
        check("清屏（reset_history）会清空历史并换新会话标识（下个对话重新建立渠道亲和绑定）",
              state.get_history() == [] and bool(re.fullmatch(r"[0-9a-f]{32}", new_sid)) and new_sid != old_sid,
              f"{old_sid} -> {new_sid}")

        hist = [{"role": "user", "content": "电脑没声音了"}]
        for rnd in range(3):
            msgs = [{"role": "system", "content": "sys"}] + hist
            delta_text = ""
            reasoning_text = ""
            kinds = []
            msg = None
            for ev in llm.chat_completion_stream(cfg, msgs, tools=tools.TOOL_SPECS):
                kinds.append(ev["type"])
                if ev["type"] == "delta":
                    delta_text += ev["text"]
                elif ev["type"] == "reasoning":
                    reasoning_text += ev["text"]
                elif ev["type"] == "done":
                    msg = ev["message"]
            assert msg is not None
            tc = msg.get("tool_calls") or []
            if rnd == 0:
                check("流式第 1 轮：tool_calls 分片聚合出 2 个只读工具调用",
                      kinds.count("delta") == 0 and [t["function"]["name"] for t in tc] == ["system_overview", "device_errors"]
                      and all(t["function"]["arguments"] == "{}" for t in tc), str(tc)[:200])
            elif rnd == 1:
                args = json.loads(tc[0]["function"]["arguments"]) if tc else {}
                check("流式第 2 轮：多段 arguments 分片拼接成合法 JSON（propose_fix）",
                      len(tc) == 1 and tc[0]["function"]["name"] == "propose_fix"
                      and args.get("title") == "测试修复方案（mock，仅演练）" and "Write-Output" in args.get("commands", ""),
                      str(tc)[:200])
            else:
                check("流式第 3 轮：思考过程增量（reasoning）+ 多段正文增量且拼接一致",
                      kinds.count("reasoning") >= 2 and len(reasoning_text) >= 10
                      and kinds.count("delta") >= 5 and delta_text == msg.get("content")
                      and "一句话结论" in delta_text and "| --- |" in delta_text,
                      f"delta={kinds.count('delta')} reasoning={kinds.count('reasoning')}")
            hist.append({"role": "assistant", "content": msg.get("content") or "", **({"tool_calls": tc} if tc else {})})
            for t in tc:
                hist.append({"role": "tool", "tool_call_id": t["id"],
                             "content": json.dumps({"ok": True, "data": {}}, ensure_ascii=False)})
        try:
            for _ev in llm.chat_completion_stream({"llm": {"base_url": "http://127.0.0.1:1/v1", "model": "x", "timeout": 2}},
                                                  [{"role": "user", "content": "hi"}]):
                pass
            err_ok = False
        except llm.LLMError:
            err_ok = True
        check("流式调用连接失败抛出 LLMError", err_ok)

        # 网关忽略 stream=true 直接返回整段 JSON 的兼容
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Gateway(BaseHTTPRequestHandler):
            ua: list = []

            def log_message(self, *args):
                pass

            def do_POST(self):  # noqa: N802
                Gateway.ua.append(self.headers.get("User-Agent") or "")
                n = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(n)
                body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "正常"}}]},
                                  ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        gw = HTTPServer(("127.0.0.1", 0), Gateway)
        gw_port = gw.server_address[1]
        threading.Thread(target=gw.serve_forever, daemon=True).start()
        try:
            evs = list(llm.chat_completion_stream(
                {"llm": {"base_url": f"http://127.0.0.1:{gw_port}/v1", "model": "x", "timeout": 10}},
                [{"role": "user", "content": "hi"}]))
            check("网关忽略 stream 返回整段 JSON 时自动兼容为 delta + done，且默认 User-Agent 不是 Python-urllib",
                  any(e["type"] == "delta" and e["text"] == "正常" for e in evs)
                  and evs[-1]["type"] == "done" and evs[-1]["message"]["content"] == "正常"
                  and Gateway.ua == [llm.DEFAULT_USER_AGENT] and "Python-urllib" not in Gateway.ua[0],
                  str(evs)[:160] + f" ua={Gateway.ua}")
        finally:
            gw.shutdown()
            gw.server_close()

        # 会话标识（prompt_cache_key / X-Session-Id）透传 + 网关不支持该字段/流式时自动降级
        class SessionGateway(BaseHTTPRequestHandler):
            seen: list = []
            reject_pck = False
            reject_pck_status = 400
            reject_extra = False
            reject_stream = False

            def log_message(self, *args):
                pass

            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    body = {}
                SessionGateway.seen.append({
                    "body": body,
                    "pck": body.get("prompt_cache_key"),
                    "user": body.get("user"),
                    "metadata": body.get("metadata"),
                    "sid": self.headers.get("X-Session-Id"),
                })
                if SessionGateway.reject_pck and body.get("prompt_cache_key"):
                    payload = {"error": {"message": "Unrecognized request argument supplied: prompt_cache_key"}}
                    status = SessionGateway.reject_pck_status
                elif SessionGateway.reject_extra and ("metadata" in body or "user" in body):
                    payload = {"error": {"message": "body.metadata: Extra inputs are not permitted; body.user: Extra inputs are not permitted"}}
                    status = 422
                elif SessionGateway.reject_stream and body.get("stream"):
                    payload = {"error": {"message": "stream is not supported by this gateway"}}
                    status = 400
                else:
                    payload = {"choices": [{"message": {"role": "assistant", "content": "正常"}}]}
                    status = 200
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        sgw = HTTPServer(("127.0.0.1", 0), SessionGateway)
        sgw_port = sgw.server_address[1]
        threading.Thread(target=sgw.serve_forever, daemon=True).start()
        try:
            scfg = {"llm": {"base_url": f"http://127.0.0.1:{sgw_port}/v1", "model": "m", "timeout": 10}}
            SessionGateway.reject_pck = True
            SessionGateway.seen.clear()
            evs = list(llm.chat_completion_stream(scfg, [{"role": "user", "content": "hi"}], session_id="sess-stream-1"))
            check("网关不认识 prompt_cache_key（HTTP 400）时流式请求自动去掉该字段重试；X-Session-Id 请求头全程保留且同值",
                  any(e["type"] == "delta" and e["text"] == "正常" for e in evs)
                  and len(SessionGateway.seen) == 2
                  and SessionGateway.seen[0]["pck"] == "sess-stream-1" and SessionGateway.seen[0]["sid"] == "sess-stream-1"
                  and "prompt_cache_key" not in SessionGateway.seen[1]["body"]
                  and SessionGateway.seen[1]["sid"] == "sess-stream-1",
                  str([(x["pck"], x["sid"]) for x in SessionGateway.seen]))
            SessionGateway.seen.clear()
            SessionGateway.reject_pck_status = 422
            msg = llm.chat_completion(scfg, [{"role": "user", "content": "hi"}], session_id="sess-plain-1")
            check("非流式请求同样带 prompt_cache_key + X-Session-Id；网关不认识该字段（HTTP 422）时自动降级重试（保留 X-Session-Id）",
                  msg.get("content") == "正常" and len(SessionGateway.seen) == 2
                  and SessionGateway.seen[0]["pck"] == "sess-plain-1" and SessionGateway.seen[0]["sid"] == "sess-plain-1"
                  and "prompt_cache_key" not in SessionGateway.seen[1]["body"]
                  and SessionGateway.seen[1]["sid"] == "sess-plain-1",
                  str([(x["pck"], x["sid"]) for x in SessionGateway.seen]))
            SessionGateway.reject_pck = False
            SessionGateway.reject_pck_status = 400
            SessionGateway.reject_extra = True
            SessionGateway.reject_stream = False
            SessionGateway.seen.clear()
            msg2 = llm.chat_completion(scfg, [{"role": "user", "content": "hi"}], session_id="sess-extra-1")
            check("网关不认识 metadata / user（HTTP 422）时自动去掉这两个字段重试，仍保留 prompt_cache_key 与 X-Session-Id",
                  msg2.get("content") == "正常" and len(SessionGateway.seen) == 2
                  and SessionGateway.seen[0]["pck"] == "sess-extra-1"
                  and SessionGateway.seen[0]["user"] == "sess-extra-1"
                  and isinstance(SessionGateway.seen[0]["metadata"], dict)
                  and SessionGateway.seen[0]["sid"] == "sess-extra-1"
                  and "metadata" not in SessionGateway.seen[1]["body"] and "user" not in SessionGateway.seen[1]["body"]
                  and SessionGateway.seen[1]["pck"] == "sess-extra-1" and SessionGateway.seen[1]["sid"] == "sess-extra-1",
                  str([(x["pck"], x["user"], bool(x["metadata"]), x["sid"]) for x in SessionGateway.seen]))
            SessionGateway.reject_extra = False
            SessionGateway.reject_stream = True
            SessionGateway.seen.clear()
            evs2 = list(llm.chat_completion_stream(scfg, [{"role": "user", "content": "hi"}], session_id="sess-fallback-1"))
            check("网关不支持流式（HTTP 400 提及 stream）降级为非流式时，仍携带同一会话标识（prompt_cache_key + X-Session-Id）",
                  any(e["type"] == "delta" and e["text"] == "正常" for e in evs2)
                  and len(SessionGateway.seen) == 2
                  and all(x["pck"] == "sess-fallback-1" and x["sid"] == "sess-fallback-1" for x in SessionGateway.seen),
                  str([(x["pck"], x["sid"]) for x in SessionGateway.seen]))
        finally:
            sgw.shutdown()
            sgw.server_close()

        # 网关不支持 reasoning_effort：HTTP 400 时自动去掉该参数重试（流式 + 非流式）
        from http.server import BaseHTTPRequestHandler as _BH, HTTPServer as _HS

        class EffortGateway(_BH):
            seen: list = []
            ua: list = []

            def log_message(self, *args):
                pass

            def do_POST(self):  # noqa: N802
                EffortGateway.ua.append(self.headers.get("User-Agent") or "")
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    body = {}
                EffortGateway.seen.append(body)
                if "reasoning_effort" in body:
                    payload = {"error": {"message": "1 validation error: body.reasoning_effort "
                                                    "Input should be 'none', 'minimal', 'low', 'medium', 'high', 'xhigh' or 'max'"}}
                    self.send_response(400)
                else:
                    payload = {"choices": [{"message": {"role": "assistant", "content": "正常"}}]}
                    self.send_response(200)
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        egw = _HS(("127.0.0.1", 0), EffortGateway)
        eport = egw.server_address[1]
        threading.Thread(target=egw.serve_forever, daemon=True).start()
        try:
            ecfg = {"llm": {"base_url": f"http://127.0.0.1:{eport}/v1", "model": "m", "timeout": 10,
                            "reasoning_effort": "max", "max_tokens": 512, "context_window": 128000,
                            "user_agent": "MyEffortClient/2.0"}}
            EffortGateway.seen.clear()
            EffortGateway.ua.clear()
            evs = list(llm.chat_completion_stream(ecfg, [{"role": "user", "content": "hi"}]))
            check("推理强度不被网关识别（HTTP 400）时自动去掉 reasoning_effort 重试成功（流式），且请求头带自定义 User-Agent",
                  any(e["type"] == "delta" and e["text"] == "正常" for e in evs) and evs[-1]["type"] == "done"
                  and len(EffortGateway.seen) == 2 and "reasoning_effort" in EffortGateway.seen[0]
                  and "reasoning_effort" not in EffortGateway.seen[1]
                  and EffortGateway.ua == ["MyEffortClient/2.0", "MyEffortClient/2.0"],
                  str([list(p.keys()) for p in EffortGateway.seen])[:200] + f" ua={EffortGateway.ua}")
            EffortGateway.seen.clear()
            EffortGateway.ua.clear()
            msg = llm.chat_completion(ecfg, [{"role": "user", "content": "hi"}])
            check("推理强度不被网关识别时自动降级重试成功（非流式），User-Agent 同样为自定义值",
                  msg.get("content") == "正常" and len(EffortGateway.seen) == 2
                  and "reasoning_effort" in EffortGateway.seen[0]
                  and "reasoning_effort" not in EffortGateway.seen[1]
                  and EffortGateway.ua == ["MyEffortClient/2.0", "MyEffortClient/2.0"])
        finally:
            egw.shutdown()
            egw.server_close()

        # ============================================================ 4. Agent 主循环（流式事件）
        print("== 4. Agent 主循环流式事件（mock 模型 + 真实只读工具）==")
        state.update_config(cfg)
        events = list(agent.iter_agent_events("电脑没声音了，帮我看看"))
        types = [e.get("type") for e in events]
        delta_text = "".join(e.get("text") or "" for e in events if e.get("type") == "assistant_delta")
        reasoning_text = "".join(e.get("text") or "" for e in events if e.get("type") == "reasoning_delta")
        final_ev = next((e for e in events if e.get("type") == "final"), None)
        final_content = (final_ev or {}).get("content") or ""
        check("事件流顺序完整：tool_start/tool_end/proposal/assistant_delta/reasoning_delta/final/done",
              "tool_start" in types and "tool_end" in types and "proposal" in types
              and types.count("assistant_delta") >= 5 and types.count("reasoning_delta") >= 2
              and final_ev is not None and types[-1] == "done" and "error" not in types, str(types[:12]))
        check("流式增量拼接 == final 正文，且包含 Markdown 表格与结论",
              delta_text.strip() == final_content and "一句话结论" in final_content and "| --- |" in final_content
              and len(reasoning_text) >= 10, f"delta={len(delta_text)} final={len(final_content)}")
        check("报告写入用户/助手条目、方案写入 fixes.json",
              any(e.get("kind") == "user" for e in state.get_report_entries())
              and any(e.get("kind") == "assistant" and e.get("text") == final_content for e in state.get_report_entries())
              and len(state.load_fixes()) == 1)
        hist2 = state.get_history()
        last_assistant = next((m for m in reversed(hist2) if m.get("role") == "assistant" and not m.get("tool_calls")), None)
        check("历史记录保留完整助手回答与工具消息",
              last_assistant is not None and (last_assistant.get("content") or "").strip() == final_content
              and sum(1 for m in hist2 if m.get("role") == "tool") == 3, str(len(hist2)))

        # ============================================================ 4.5 Agent 健壮性：空回答自动恢复 + 最大分析轮数
        print("== 4.5 Agent 健壮性：空回答自动恢复 + 最大分析轮数（0 = 不限制）==")
        from http.server import BaseHTTPRequestHandler as _BH2, HTTPServer as _HS2

        class ScriptedGateway(_BH2):
            mode = "unlimited"
            seen: list = []
            sids: list = []
            target_path = ""

            def log_message(self, *args):
                pass

            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                except Exception:  # noqa: BLE001
                    body = {}
                ScriptedGateway.seen.append(body)
                _meta = body.get("metadata") if isinstance(body.get("metadata"), dict) else {}
                ScriptedGateway.sids.append((body.get("prompt_cache_key"), self.headers.get("X-Session-Id"),
                                             body.get("user"), _meta.get("user_id")))
                tools_on = bool(body.get("tools"))
                n_seen = len(ScriptedGateway.seen)
                mode = ScriptedGateway.mode
                if mode == "unlimited":
                    if tools_on and n_seen <= 11:
                        msg = {"role": "assistant", "content": "", "tool_calls": [
                            {"id": f"call_u{n_seen}", "type": "function",
                             "function": {"name": "no_such_tool", "arguments": "{}"}}]}
                        fr = "tool_calls"
                    else:
                        msg = {"role": "assistant", "content": "超过 10 轮后的最终回答"}
                        fr = "stop"
                elif mode == "limited":
                    if tools_on:
                        msg = {"role": "assistant", "content": "", "tool_calls": [
                            {"id": f"call_l{n_seen}", "type": "function",
                             "function": {"name": "no_such_tool", "arguments": "{}"}}]}
                        fr = "tool_calls"
                    else:
                        msg = {"role": "assistant", "content": "达到轮数上限后的总结回答"}
                        fr = "stop"
                elif mode == "empty_once":
                    if tools_on:
                        msg = {"role": "assistant", "content": "", "reasoning_content": "很长的思考过程……"}
                        fr = "length"
                    else:
                        msg = {"role": "assistant", "content": "自动重试后的最终回答"}
                        fr = "stop"
                elif mode == "image":
                    if tools_on and n_seen == 1:
                        msg = {"role": "assistant", "content": "", "tool_calls": [
                            {"id": "call_img1", "type": "function",
                             "function": {"name": "read_image",
                                          "arguments": json.dumps({"path": ScriptedGateway.target_path}, ensure_ascii=False)}}]}
                        fr = "tool_calls"
                    else:
                        msg = {"role": "assistant", "content": "图片内容已查看"}
                        fr = "stop"
                elif mode == "document":
                    msg = {"role": "assistant", "content": "附件内容已阅读"}
                    fr = "stop"
                else:  # empty_always
                    msg = {"role": "assistant", "content": "", "reasoning_content": "只有思考，没有正文"}
                    fr = "stop"
                payload = {"choices": [{"index": 0, "message": msg, "finish_reason": fr}]}
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        sgw = _HS2(("127.0.0.1", 0), ScriptedGateway)
        sport = sgw.server_address[1]
        threading.Thread(target=sgw.serve_forever, daemon=True).start()
        scfg = {"llm": {"base_url": f"http://127.0.0.1:{sport}/v1", "api_key": "", "model": "gm",
                        "temperature": 0.1, "max_tokens": 1024, "timeout": 30,
                        "context_window": 128000, "reasoning_effort": "high", "max_rounds": 0}}
        try:
            state.update_config(scfg)
            ScriptedGateway.mode = "unlimited"
            ScriptedGateway.seen.clear()
            ScriptedGateway.sids.clear()
            evs = list(agent.iter_agent_events("测试不限制轮数"))
            fin = (next((e for e in evs if e.get("type") == "final"), {}) or {}).get("content") or ""
            check("最大分析轮数默认 0 = 不限制：模型连续调用工具 11 轮后仍能继续并给出最终回答（不再写死 10 轮）",
                  fin == "超过 10 轮后的最终回答" and len(ScriptedGateway.seen) == 12
                  and "error" not in [e.get("type") for e in evs],
                  f"final={fin[:40]} requests={len(ScriptedGateway.seen)}")
            sid_agent = state.get_session_id()
            check("Agent 每次模型请求（含工具循环与最终总结）都携带同一会话标识（prompt_cache_key / user / metadata.user_id / X-Session-Id 同值）",
                  len(ScriptedGateway.sids) == 12
                  and all(p == sid_agent and h == sid_agent and u == sid_agent and m == sid_agent
                          for p, h, u, m in ScriptedGateway.sids),
                  str(ScriptedGateway.sids[:2]) + f" expect={sid_agent}")

            state.update_config({"llm": dict(scfg["llm"], max_rounds=2)})
            ScriptedGateway.mode = "limited"
            ScriptedGateway.seen.clear()
            evs = list(agent.iter_agent_events("测试最大轮数限制"))
            fin = (next((e for e in evs if e.get("type") == "final"), {}) or {}).get("content") or ""
            reqs = ScriptedGateway.seen
            check("设置最大分析轮数=2：只执行 2 轮工具调用，随后自动不带工具请求模型总结并输出最终回答",
                  fin == "达到轮数上限后的总结回答" and len(reqs) == 3
                  and bool(reqs[0].get("tools")) and bool(reqs[1].get("tools")) and not reqs[2].get("tools"),
                  f"final={fin[:40]} requests={len(reqs)}")

            state.update_config({"llm": dict(scfg["llm"], max_rounds=0, reasoning_effort="high")})
            ScriptedGateway.mode = "empty_once"
            ScriptedGateway.seen.clear()
            evs = list(agent.iter_agent_events("测试空回答自动恢复"))
            fin = (next((e for e in evs if e.get("type") == "final"), {}) or {}).get("content") or ""
            reqs = ScriptedGateway.seen
            hist_now = state.get_history()
            check("模型返回空正文（finish_reason=length）时自动不带工具重试并关闭思考，最终拿到正文且历史无空 assistant",
                  fin == "自动重试后的最终回答" and len(reqs) == 2 and bool(reqs[0].get("tools"))
                  and not reqs[1].get("tools") and reqs[1].get("reasoning_effort") == "none"
                  and hist_now[-1].get("role") == "assistant" and hist_now[-1].get("content") == fin
                  and not any(m.get("role") == "assistant" and not (m.get("content") or "").strip()
                              and not m.get("tool_calls") for m in hist_now),
                  f"final={fin[:40]} reqs={len(reqs)} effort2={reqs[-1].get('reasoning_effort') if reqs else None}")

            state.update_config({"llm": dict(scfg["llm"], max_rounds=0, reasoning_effort="high")})
            ScriptedGateway.mode = "empty_always"
            ScriptedGateway.seen.clear()
            evs = list(agent.iter_agent_events("测试一直空回答"))
            fin = (next((e for e in evs if e.get("type") == "final"), {}) or {}).get("content") or ""
            reqs = ScriptedGateway.seen
            check("模型只有思考没有正文时直接关闭思考重试；仍为空则给出明确原因提示（最大输出 tokens / 推理强度）",
                  "模型没有返回文字内容" in fin and "最大输出 tokens" in fin and "推理强度" in fin
                  and "已自动重试仍为空" not in fin and len(reqs) == 2
                  and not reqs[1].get("tools") and reqs[1].get("reasoning_effort") == "none",
                  f"final={fin[:80]} reqs={len(reqs)}")

            # ---- Agent 读图流程：工具返回图片 → 界面 image 事件 + 下一步模型请求带图片消息
            agent_img = DATA / "agent_view.png"
            agent_img.write_bytes(make_png(24, 18, bytes([10, 200, 30, 255]) * (24 * 18)))
            state.update_config({"llm": dict(scfg["llm"], max_rounds=0, reasoning_effort="high")})
            ScriptedGateway.mode = "image"
            ScriptedGateway.target_path = str(agent_img)
            ScriptedGateway.seen.clear()
            evs = list(agent.iter_agent_events("看一下这张图片里是什么"))
            fin = (next((e for e in evs if e.get("type") == "final"), {}) or {}).get("content") or ""
            reqs = ScriptedGateway.seen
            img_events = [e for e in evs if e.get("type") == "image"]
            req2_msgs = reqs[1].get("messages") if len(reqs) > 1 else []
            img_msg = next((m for m in req2_msgs if m.get("role") == "user" and isinstance(m.get("content"), list)), None)
            img_parts = [p for p in (img_msg or {}).get("content", []) if isinstance(p, dict) and p.get("type") == "image_url"]
            tool_msgs = [m for m in req2_msgs if m.get("role") == "tool"]
            ev_img_path = str(img_events[0].get("path") or "") if img_events else ""
            check("Agent 读图流程：图片事件推送给界面，下一步模型请求附带 user 图片消息（image_url），工具文本不含 Base64",
                  fin == "图片内容已查看" and len(reqs) == 2 and len(img_events) == 1
                  and str(img_events[0].get("data") or "").startswith("data:image/png;base64,")
                  and same_path(ev_img_path, agent_img) and img_events[0].get("source") == "file"
                  and img_msg is not None and len(img_parts) == 1
                  and str(img_parts[0]["image_url"]["url"]).startswith("data:image/png;base64,")
                  and bool(tool_msgs) and "data:image" not in (tool_msgs[-1].get("content") or "")
                  and "attached_images" in (tool_msgs[-1].get("content") or ""),
                  f"fin={fin} reqs={len(reqs)} img_ev={len(img_events)} parts={len(img_parts)} "
                  f"path={ev_img_path!r} expected={str(agent_img)!r}")
            rep_imgs = [e.get("images") for e in state.get_report_entries() if e.get("kind") == "assistant" and e.get("images")]
            check("报告助手条目记录本轮查看/截取的图片路径",
                  bool(rep_imgs) and any(same_path(item, agent_img) for item in rep_imgs[-1]),
                  str(rep_imgs)[:200] + f" expected={str(agent_img)!r}")

            # ---- Agent 文档附件：文档提取文本随用户消息发给模型；图片+文档组合消息同时带 image_url
            docx_file = make_test_docx(DATA / "测试报告.docx", text="系统蓝屏排查记录", code="0x0000000A")
            doc_att = attach_mod.read_attachment(docx_file)
            state.update_config({"llm": dict(scfg["llm"], max_rounds=0, reasoning_effort="high")})
            ScriptedGateway.mode = "document"
            ScriptedGateway.seen.clear()
            evs = list(agent.iter_agent_events("", documents=[doc_att]))
            fin = (next((e for e in evs if e.get("type") == "final"), {}) or {}).get("content") or ""
            reqs = ScriptedGateway.seen
            doc_user_msg = next((m for m in reversed(reqs[0].get("messages", [])) if m.get("role") == "user"), {}) if reqs else {}
            doc_user_txt = doc_user_msg.get("content") if isinstance(doc_user_msg.get("content"), str) else ""
            rep_users = [e for e in state.get_report_entries() if e.get("kind") == "user" and e.get("documents")]
            rep_doc = (rep_users[-1].get("documents") or [{}])[0] if rep_users else {}
            check("Agent 文档附件：提取文本拼入用户消息（含文件名/段落/表格），无文字时自动生成阅读提示",
                  fin == "附件内容已阅读" and len(reqs) == 1
                  and "【附件 1：测试报告.docx" in doc_user_txt
                  and "系统蓝屏排查记录" in doc_user_txt and "错误码 | 0x0000000A" in doc_user_txt
                  and "请阅读我上传的文档附件" in doc_user_txt
                  and "【附件 1 结束】" in doc_user_txt,
                  f"fin={fin} text={doc_user_txt[:160]!r}")
            check("报告用户条目记录文档附件元信息（文件名/类型/字数）",
                  rep_doc.get("name") == "测试报告.docx" and rep_doc.get("ext") == ".docx"
                  and int(rep_doc.get("chars") or 0) > 10 and rep_doc.get("truncated") is False,
                  str(rep_doc)[:200])

            img_data = "data:image/png;base64," + __import__("base64").b64encode(agent_img.read_bytes()).decode("ascii")
            ScriptedGateway.seen.clear()
            evs = list(agent.iter_agent_events("结合图片和文档分析", images=[img_data], documents=[doc_att]))
            reqs = ScriptedGateway.seen
            combo_msg = next((m for m in reversed(reqs[0].get("messages", [])) if m.get("role") == "user"), {}) if reqs else {}
            combo_parts = combo_msg.get("content") if isinstance(combo_msg.get("content"), list) else []
            combo_text = next((p.get("text", "") for p in combo_parts if isinstance(p, dict) and p.get("type") == "text"), "")
            combo_imgs = [p for p in combo_parts if isinstance(p, dict) and p.get("type") == "image_url"]
            check("Agent 图片 + 文档附件组合：同一条 user 消息同时带文档文本与 image_url 图片",
                  len(combo_imgs) == 1 and str(combo_imgs[0].get("image_url", {}).get("url", "")).startswith("data:image/png;base64,")
                  and "结合图片和文档分析" in combo_text and "系统蓝屏排查记录" in combo_text
                  and "【附件 1：测试报告.docx" in combo_text,
                  f"parts={len(combo_parts)} text={combo_text[:120]!r}")
        finally:
            sgw.shutdown()
            sgw.server_close()
    finally:
        try:
            mock.kill()
        except Exception:
            pass

    print("\n== 2.8 一键体检：应用崩溃记录清洗（WER P1 应用名 / 内核事件剔除 / 同分钟去重）==")
    raw_crashes = [
        {"Time": "12-20 20:17", "Minute": "2026-12-20 20:17", "Id": 1000, "Provider": "Application Error",
         "App": "python.exe", "P1": "", "EventName": "", "Message": "Faulting application name: python.exe"},
        {"Time": "12-20 20:17", "Minute": "2026-12-20 20:17", "Id": 1001, "Provider": "Windows Error Reporting",
         "App": "", "P1": "python.exe", "EventName": "BEX64", "Message": "Problem signature: P1: python.exe ..."},
        {"Time": "12-21 08:38", "Minute": "2026-12-21 08:38", "Id": 1001, "Provider": "Windows Error Reporting",
         "App": "", "P1": "C:\\Temp\\setup.exe", "EventName": "crashpad_log", "Message": "Problem signature: P1: setup.exe"},
        {"Time": "12-21 08:38", "Minute": "2026-12-21 08:38", "Id": 1001, "Provider": "Windows Error Reporting",
         "App": "", "P1": "setup.exe", "EventName": "crashpad_log", "Message": ""},
        {"Time": "12-19 17:30", "Minute": "2026-12-19 17:30", "Id": 1001, "Provider": "Windows Error Reporting",
         "App": "", "P1": "193", "EventName": "LiveKernelEvent", "Message": "Problem signature: P1: 193"},
        {"Time": "12-19 17:00", "Minute": "2026-12-19 17:00", "Id": 1001, "Provider": "Windows Error Reporting",
         "App": "", "P1": "0x1234567890", "EventName": "APPCRASH", "Message": ""},
    ]
    refined = probes._refine_crash_records(raw_crashes)
    check("一键体检-崩溃记录清洗：WER 从 P1 取应用名、路径归一为文件名、同分钟去重、LiveKernelEvent 等内核事件剔除",
          [c["App"] for c in refined] == ["python.exe", "setup.exe", ""],
          str([c["App"] for c in refined]))

    print("== 一键体检「收集主机信息」模块（10 个模块 / 本机收集 / 保存到管理端 / 已移除初始化工具） ==")
    from app import checks, hostinfo, remote as remote_mod
    mods = checks.CHECK_MODULES
    check("一键体检共 10 个模块（新增「收集主机信息」，id 唯一，分类/图标/说明齐全）",
          len(mods) == 10 and len({m["id"] for m in mods}) == 10
          and any(m["id"] == "host_info" and m["name"] == "收集主机信息" and m.get("category") == "常用"
                  and m.get("icon") == "info" and m.get("desc") for m in mods)
          and set(checks._RUNNERS) == {m["id"] for m in mods},
          str([m["id"] for m in mods]))
    import importlib.util as _ilu
    ps_agent_txt = (ROOT / "remote_agent" / "pc_remote_agent.ps1").read_text(encoding="utf-8-sig", errors="replace")
    check("已移除内嵌 Windows 初始化工具及 run_tool 协议：不再有 app.wininit / wininit 目录 / remote.run_tool_remote，"
          "PowerShell 协助端不再处理 run_tool",
          _ilu.find_spec("app.wininit") is None and not (ROOT / "wininit").exists()
          and not hasattr(remote_mod, "run_tool_remote") and "run_tool" not in ps_agent_txt
          and not (ROOT / "app" / "desktop" / "wininit_ui.py").exists(),
          f"spec={_ilu.find_spec('app.wininit')}")
    script_p = hostinfo.script_path()
    script_bytes = script_p.read_bytes()
    script_txt = script_p.read_text(encoding="utf-8-sig")
    body = hostinfo.build_body()
    check("主机信息脚本已移入 app/resources（UTF-8 BOM），支持 -NoSave 仅输出文本、不在目标电脑落盘",
          script_bytes[:3] == b"\xef\xbb\xbf" and script_p.parent == ROOT / "app" / "resources"
          and "-NoSave" in script_txt and "WinInitTool" not in script_txt
          and "} -NoPause -NoSave" in body and "if ($NoSave)" in body
          and "Write-Output $line" in script_txt and "报告结束" in script_txt,
          str(script_p))
    check("主机信息文件名安全处理与设备标签：远程优先用设备备注名、本机用计算机名，非法字符转下划线",
          hostinfo._safe_part('WIN:测试/机*?"<>|') == "WIN_测试_机"
          and hostinfo.target_label({"name": "财务部 电脑", "host": "1.2.3.4"}, "") == "财务部 电脑"
          and hostinfo.target_label(None, "  计算机名           : TEST-PC-01\n") == "TEST-PC-01")
    desktop_dir = Path(os.environ.get("USERPROFILE", "")) / "Desktop"
    desktop_before = {p.name for p in desktop_dir.glob("主机信息_*.txt")} if desktop_dir.exists() else set()
    t_hi = time.time()
    res_hi = checks.run_check("host_info")
    elapsed_hi = time.time() - t_hi
    saved = Path(str(res_hi.get("saved_path") or ""))
    desktop_after = {p.name for p in desktop_dir.glob("主机信息_*.txt")} if desktop_dir.exists() else set()
    saved_bytes = saved.read_bytes() if saved.is_file() else b""
    saved_txt = saved.read_text(encoding="utf-8-sig") if saved.is_file() else ""
    ev = {row.get("item"): row.get("value") for row in res_hi.get("evidence", [])}
    check(f"本机收集主机信息（{elapsed_hi:.1f}s）：返回 100 分，报告保存到管理端 data\\hostinfo 并带完整内容",
          res_hi.get("module") == "host_info" and res_hi.get("name") == "收集主机信息"
          and res_hi.get("score") == 100 and saved.is_file() and saved.parent == DATA / "hostinfo"
          and saved.name.startswith("主机信息_") and saved.suffix == ".txt"
          and saved_bytes[:3] == b"\xef\xbb\xbf" and saved_bytes.count(b"\r\n") > 100
          and all(k in saved_txt for k in ("主机信息收集报告", "[一、系统与主机]", "[二、CPU]", "[三、内存]",
                                           "[四、磁盘与分区]", "[五、网卡与网络（IP / MAC）]", "报告结束")),
          f"path={saved} size={len(saved_bytes)} head={saved_txt[:80]!r}")
    check("收集结果在体检卡片/证据/发现中显示管理端保存路径，并提取主机关键信息",
          any("保存到管理端" in (f.get("title") or "") and str(saved) in (f.get("detail") or "")
              for f in res_hi.get("findings", []))
          and ev.get("保存位置（管理端）") == str(saved)
          and bool(ev.get("计算机名")) and bool(ev.get("CPU")) and bool(ev.get("内存"))
          and bool(ev.get("操作系统")) and bool(ev.get("磁盘")) and bool(ev.get("网卡")),
          str(ev)[:300])
    check("收集主机信息不在目标电脑桌面写文件（报告只保存到管理端电脑）",
          not (desktop_after - desktop_before), str(sorted(desktop_after - desktop_before)))
    hist_file = DATA / "wininit_history.json"
    check("不再生成本地 WinInit 历史文件", not hist_file.exists())

    print("== 设备列表排序（在线优先；在线/离线各自按名称字母排序；缓存与探测不改变顺序）==")
    from app import devices as devices_mod
    old_items = devices_mod._load()
    old_cache = dict(devices_mod._ping_cache)
    old_ping = devices_mod.remote.ping
    old_fetch_info = devices_mod.remote.fetch_info
    old_fetch_info_paired = devices_mod.remote.fetch_info_paired
    try:
        base_dev = {"code": "ABCD-1234-5678", "code_type": "random", "code_mac": "", "group_id": "",
                    "info": {"os": "Windows 11", "hostname": "PC", "user": "u", "elevated": False, "port": 28765}}
        seeded = [
            dict(base_dev, id="dev-order-1", name="Zeta 在线", host="10.0.0.1", port=28765, disconnected=False),
            dict(base_dev, id="dev-order-2", name="beta 离线", host="10.0.0.2", port=28765, disconnected=True),
            dict(base_dev, id="dev-order-3", name="Alpha 在线", host="10.0.0.3", port=28765, disconnected=False),
            dict(base_dev, id="dev-order-4", name="Gamma 离线", host="10.0.0.4", port=28765, disconnected=False),
            dict(base_dev, id="dev-order-5", name="delta 在线", host="10.0.0.5", port=28765, disconnected=False),
        ]
        devices_mod._save(seeded)
        devices_mod._ping_cache.clear()
        now_ts = time.time()
        devices_mod._ping_cache["dev-order-3"] = (now_ts, devices_mod._cache_entry(True, data={"hostname": "PC3"}))
        devices_mod._ping_cache["dev-order-4"] = (now_ts, devices_mod._cache_entry(False, error_kind="offline", error="x"))
        devices_mod.remote.ping = lambda dev, timeout=2.0: {
            "hostname": dev.get("name", ""), "os": "Windows 11", "user": "u", "elevated": False, "port": 28765}
        expected_ids = ["dev-order-3", "dev-order-5", "dev-order-1", "dev-order-2", "dev-order-4"]
        ordered = [d["id"] for d in devices_mod.list_devices(ping=True)]
        check("设备列表排序：在线设备按名称字母顺序靠前（不区分大小写），离线设备在后并按名称排序",
              ordered == expected_ids, str(ordered))
        ordered_cached = [d["id"] for d in devices_mod.list_devices(ping=False)]
        check("设备列表排序稳定：缓存命中/未命中和并行探测先后不改变排序结果",
              ordered_cached == expected_ids, str(ordered_cached))
        fake_info = {"hostname": "PC4", "os": "Windows 11", "user": "u", "elevated": False, "port": 28765}
        devices_mod.remote.fetch_info = lambda probe, timeout=8: dict(fake_info)
        devices_mod.remote.fetch_info_paired = lambda probe, timeout=8, pair_timeout=65: dict(fake_info)
        devices_mod.add_device("10.0.0.4", 28765, "ABCD-1234-5678", "Gamma 离线改名", device_id="dev-order-4")
        stored = devices_mod._load()
        check("更新已有设备不会重复新增记录，名称与在线排序同步刷新",
              len(stored) == 5 and next(d for d in stored if d.get("id") == "dev-order-4").get("name") == "Gamma 离线改名"
              and [d["id"] for d in devices_mod.list_devices(ping=False)].count("dev-order-4") == 1,
              str([(d.get("id"), d.get("name")) for d in stored]))
    finally:
        devices_mod.remote.ping = old_ping
        devices_mod.remote.fetch_info = old_fetch_info
        devices_mod.remote.fetch_info_paired = old_fetch_info_paired
        devices_mod._save(old_items)
        devices_mod._ping_cache.clear()
        devices_mod._ping_cache.update(old_cache)

    print("== 操作记录清理：自动保留上限/天数 + 手动清空保留待确认与执行中 ==")
    from app import fixes as fixes_mod
    original_fixes = state.load_fixes()
    limit_before, age_before = fixes_mod.HISTORY_LIMIT, fixes_mod.HISTORY_MAX_AGE_DAYS
    try:
        check("操作记录自动清理默认保留最近 200 条 / 90 天",
              fixes_mod.HISTORY_LIMIT == 200 and fixes_mod.HISTORY_MAX_AGE_DAYS == 90)
        from datetime import datetime as _dt, timedelta as _td
        now_dt = _dt.now()
        def _stamp(minutes_ago=0):
            return (now_dt - _td(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S")
        old_stamp = _stamp(60 * 24 * 60)
        seeded_fixes = [
            {"id": "fix-seed-pending", "status": "pending", "title": "待确认", "created_at": _stamp(99)},
            {"id": "fix-seed-running", "status": "running", "title": "执行中", "created_at": _stamp(98)},
            {"id": "fix-seed-old", "status": "done", "title": "超过天数", "created_at": old_stamp,
             "finished_at": old_stamp},
            {"id": "fix-seed-new-1", "status": "done", "title": "最近1", "created_at": _stamp(3),
             "finished_at": _stamp(1)},
            {"id": "fix-seed-new-2", "status": "done", "title": "最近2", "created_at": _stamp(4),
             "finished_at": _stamp(2)},
            {"id": "fix-seed-new-3", "status": "skipped", "title": "最近3", "created_at": _stamp(5),
             "finished_at": _stamp(3)},
        ]
        state.save_fixes(seeded_fixes)
        fixes_mod.HISTORY_LIMIT, fixes_mod.HISTORY_MAX_AGE_DAYS = 2, 30
        kept = fixes_mod.list_fixes()
        kept_ids = {f.get("id") for f in kept}
        check("操作记录自动清理：按天数和最近条数裁剪历史记录，待确认/执行中始终保留",
              kept_ids == {"fix-seed-pending", "fix-seed-running", "fix-seed-new-1", "fix-seed-new-2"},
              str(sorted(kept_ids)))
        removed_count = fixes_mod.clear_history()
        remaining_ids = {f.get("id") for f in fixes_mod.list_fixes()}
        check("手动清空操作记录：删除已完成/跳过/已还原记录，保留待确认与执行中方案",
              removed_count == 2 and remaining_ids == {"fix-seed-pending", "fix-seed-running"},
              f"removed={removed_count} remaining={sorted(remaining_ids)}")
        delete_seed = [
            {"id": "del-pending", "status": "pending", "title": "待确认"},
            {"id": "del-running", "status": "running", "title": "执行中"},
            {"id": "del-rb", "status": "done", "rollback_status": "running", "title": "还原中"},
            {"id": "del-a", "status": "done", "title": "记录A"},
            {"id": "del-b", "status": "skipped", "title": "记录B"},
            {"id": "del-c", "status": "failed", "title": "记录C"},
        ]
        state.save_fixes(delete_seed)
        deleted = fixes_mod.delete_history(["del-a", "del-b", "del-pending", "del-running", "del-rb", "missing"])
        remaining_delete = {f.get("id") for f in state.load_fixes()}
        check("多选删除操作记录：仅删除选中且已结束的记录，保留待确认/执行中/还原中及其余记录",
              deleted == {"removed": 2, "skipped": 3}
              and remaining_delete == {"del-pending", "del-running", "del-rb", "del-c"},
              f"deleted={deleted} remaining={sorted(remaining_delete)}")
        empty_delete = fixes_mod.delete_history([])
        check("多选删除操作记录：空选择不修改记录", empty_delete == {"removed": 0, "skipped": 0}
              and {f.get("id") for f in state.load_fixes()} == {"del-pending", "del-running", "del-rb", "del-c"},
              str(empty_delete))
    finally:
        fixes_mod.HISTORY_LIMIT, fixes_mod.HISTORY_MAX_AGE_DAYS = limit_before, age_before
        state.save_fixes(original_fixes)

    print(f"\n新增能力测试全部通过：{passed} 项检查 ✅")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(DATA, ignore_errors=True)
