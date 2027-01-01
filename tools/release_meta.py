"""发布元数据单一数据源：release_meta.json 同步与一致性校验。

单一数据源：仓库根目录 release_meta.json（版本号必须与 version.json 一致）。
- README.md / CHANGELOG.md：在 `<!-- RELEASE_META:START -->` 与 `<!-- RELEASE_META:END -->` 之间生成增补说明；
- tools/build_native.py：通过 `release_meta.guide_release_notes()` 追加指南发布说明（不再手写重复文案）；
- dist/使用说明.txt：存在时同步 `v1.48 更新（原生管理端 v3.0.58：...）` 增补段落；
- 校验安装包名、WebView2 版本与文档 / 构建钩子一致。

用法：
  python tools/release_meta.py --check    # 只校验（默认）
  python tools/release_meta.py --write    # 把 release_meta.json 的增补说明写入 README / CHANGELOG / dist 使用说明
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
META_FILE = ROOT / "release_meta.json"
VERSION_FILE = ROOT / "version.json"
README_FILE = ROOT / "README.md"
CHANGELOG_FILE = ROOT / "CHANGELOG.md"
USAGE_FILE = ROOT / "dist" / "使用说明.txt"
BUILD_NATIVE_FILE = ROOT / "tools" / "build_native.py"
START_MARK = "<!-- RELEASE_META:START -->"
END_MARK = "<!-- RELEASE_META:END -->"


def load_meta() -> dict:
    try:
        data = json.loads(META_FILE.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"无法读取 {META_FILE.name}：{exc}") from None
    if not isinstance(data, dict):
        raise SystemExit("release_meta.json 必须是 JSON 对象")
    return data


def load_versions() -> dict:
    try:
        data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"无法读取 {VERSION_FILE.name}：{exc}") from None
    return {"native": str(data.get("native") or ""), "app": str(data.get("app") or "")}


def guide_release_notes() -> str:
    """返回 tools/build_native.py 指南发布说明的追加内容（每条增补的 guide_paragraphs 拼接）。"""
    meta = load_meta()
    parts: list[str] = []
    for item in meta.get("addenda") or []:
        for paragraph in item.get("guide_paragraphs") or []:
            text = str(paragraph or "")
            if text:
                parts.append(text if text.endswith("\n") else text + "\n")
    return "".join(parts)


def readme_block() -> str:
    meta = load_meta()
    lines: list[str] = []
    for item in meta.get("addenda") or []:
        title = str(item.get("title") or "").strip()
        summary = str(item.get("summary") or "").strip()
        if title and summary:
            lines.append(f"- **{title}**：{summary}")
    return "\n".join(lines)


def changelog_block() -> str:
    meta = load_meta()
    sections: list[str] = []
    for item in meta.get("addenda") or []:
        title = str(item.get("title") or "").strip()
        intro = str(item.get("changelog_intro") or "").strip()
        bullets = [str(b).strip() for b in (item.get("changelog_bullets") or []) if str(b).strip()]
        lines = [f"### {title}", ""]
        if intro:
            lines.extend([intro, ""])
        lines.extend(f"- {b}" for b in bullets)
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


def usage_block() -> str:
    meta = load_meta()
    blocks: list[str] = []
    for item in meta.get("addenda") or []:
        heading = str(item.get("usage_heading_line") or "").strip()
        bullets = [str(b).strip() for b in (item.get("usage_bullets") or []) if str(b).strip()]
        if not heading:
            continue
        lines = [heading] + [f"· {b}" for b in bullets]
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


def _read_doc(path: Path) -> str:
    return path.read_bytes().decode("utf-8-sig", "replace").replace("\r\n", "\n").replace("\r", "\n")


def _write_doc(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n").encode("utf-8"))


def _marked_block(inner: str) -> str:
    return f"{START_MARK}\n{inner}\n{END_MARK}"


def _replace_marked(text: str, inner: str, anchor: str) -> str:
    block = _marked_block(inner)
    start = text.find(START_MARK)
    end = text.find(END_MARK)
    if start >= 0 and end > start:
        return text[:start] + block + text[end + len(END_MARK):]
    idx = text.find(anchor)
    if idx < 0:
        return text.rstrip("\n") + "\n\n" + block + "\n"
    insert_at = idx + len(anchor)
    if not anchor.endswith("\n"):
        insert_at = text.find("\n", idx)
        if insert_at < 0:
            insert_at = len(text)
        else:
            insert_at += 1
    prefix = text[:insert_at]
    if not prefix.endswith("\n\n"):
        prefix = prefix.rstrip("\n") + "\n\n"
    suffix = text[insert_at:].lstrip("\n")
    return prefix + block + "\n\n" + suffix


def _sync_usage(text: str, block: str) -> str:
    """在 dist/使用说明.txt 中替换或插入增补段落（按 usage_heading_line 识别）。"""
    meta = load_meta()
    addenda = meta.get("addenda") or []
    if not addenda:
        return text
    heading = str(addenda[0].get("usage_heading_line") or "").strip()
    if not heading:
        return text
    lines = text.split("\n")
    start = next((i for i, line in enumerate(lines) if line.strip() == heading), -1)
    if start >= 0:
        end = start + 1
        while end < len(lines) and not re.match(r"^v1\.\d+ 更新", lines[end]):
            end += 1
        lines[start:end] = block.split("\n")
        return "\n".join(lines)
    anchor = next((i for i, line in enumerate(lines) if re.match(r"^v1\.\d+ 更新", line)), -1)
    if anchor < 0:
        return text.rstrip("\n") + "\n" + block + "\n"
    lines[anchor:anchor] = block.split("\n")
    return "\n".join(lines)


def apply() -> list[str]:
    changes: list[str] = []
    readme = _read_doc(README_FILE)
    new_readme = _replace_marked(readme, readme_block(), "当前最新版本：**原生管理端 v3.0.58 · 桌面版 v1.48**。\n")
    if new_readme != readme:
        _write_doc(README_FILE, new_readme)
        changes.append("README.md")
    changelog = _read_doc(CHANGELOG_FILE)
    marker = "> 返回 [README.md](./README.md)。\n\n---\n\n"
    new_changelog = _replace_marked(changelog, changelog_block(), marker)
    if new_changelog != changelog:
        _write_doc(CHANGELOG_FILE, new_changelog)
        changes.append("CHANGELOG.md")
    if USAGE_FILE.exists():
        usage = _read_doc(USAGE_FILE)
        new_usage = _sync_usage(usage, usage_block())
        if new_usage != usage:
            _write_doc(USAGE_FILE, new_usage)
            changes.append("dist/使用说明.txt")
    return changes


def check() -> list[str]:
    errors: list[str] = []
    try:
        meta = load_meta()
    except SystemExit as exc:
        return [str(exc)]
    versions = load_versions()
    for key in ("native", "app"):
        if str(meta.get(key) or "") != versions[key]:
            errors.append(f"release_meta.json 的 {key} 版本（{meta.get(key)!r}）与 version.json（{versions[key]!r}）不一致")
    updated = str(meta.get("updated_at") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", updated):
        errors.append("release_meta.json 的 updated_at 应为 YYYY-MM-DD")
    latest = meta.get("latest") if isinstance(meta.get("latest"), dict) else {}
    for key, value in latest.items():
        text = str(value or "")
        if not text:
            errors.append(f"release_meta.json 的 latest.{key} 为空")
            continue
        if key in ("installer", "desktop_zip", "fast_zip") and f"{versions['app'] if key != 'installer' else versions['native']}" not in text:
            errors.append(f"release_meta.json 的 latest.{key} 未包含当前版本号：{text}")
        if key == "webview2_installer" and str(meta.get("webview2") or "") not in text:
            errors.append(f"release_meta.json 的 latest.{key} 未包含 WebView2 版本号：{text}")
    addenda = meta.get("addenda") if isinstance(meta.get("addenda"), list) else []
    if not addenda:
        errors.append("release_meta.json 缺少 addenda 增补说明")
        return errors

    if not README_FILE.exists() or _marked_block(readme_block()) not in _read_doc(README_FILE):
        errors.append("README.md 的发布元数据区块（RELEASE_META 标记内）未与 release_meta.json 同步")
    if not CHANGELOG_FILE.exists() or _marked_block(changelog_block()) not in _read_doc(CHANGELOG_FILE):
        errors.append("CHANGELOG.md 的发布元数据区块（RELEASE_META 标记内）未与 release_meta.json 同步")
    if BUILD_NATIVE_FILE.exists():
        build_src = BUILD_NATIVE_FILE.read_bytes().decode("utf-8-sig", "replace")
        if "import release_meta" not in build_src or "GUIDE_RELEASE_NOTES = GUIDE_RELEASE_NOTES + release_meta.guide_release_notes()" not in build_src:
            errors.append("tools/build_native.py 未接入 release_meta.guide_release_notes() 单一数据源钩子")
    else:
        errors.append("缺少 tools/build_native.py")
    if USAGE_FILE.exists() and usage_block() not in _read_doc(USAGE_FILE):
        errors.append("dist/使用说明.txt 的增补段落未与 release_meta.json 同步")
    web = str(meta.get("webview2") or "")
    if web:
        for rel in ("tools/build_webview2.py", "packaging/webview2.iss"):
            path = ROOT / rel
            if path.exists() and web not in path.read_text(encoding="utf-8-sig", errors="replace"):
                errors.append(f"{rel} 未包含 release_meta.json 的 WebView2 版本号 {web}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="release_meta.json 发布元数据同步与校验")
    parser.add_argument("--write", action="store_true", help="把增补说明写入 README / CHANGELOG / dist 使用说明")
    parser.add_argument("--check", action="store_true", help="只校验（默认行为）")
    args = parser.parse_args()
    if args.write:
        changed = apply()
        print("已同步发布元数据区块：" + ("、".join(changed) if changed else "无变化"))
    errors = check()
    if errors:
        print("发布元数据校验失败：")
        for err in errors:
            print("  - " + err)
        return 1
    versions = load_versions()
    print(f"发布元数据一致：native={versions['native']} app={versions['app']} webview2={load_meta().get('webview2')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
