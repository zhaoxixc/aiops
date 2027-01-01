"""数据可靠性与发布元数据回归：release_meta 单一数据源 / SHA256 清单 / 数据备份还原 / schema 迁移 / 审计哈希链 / 新接口。

覆盖：
- release_meta.json 与 version.json 一致，README / CHANGELOG / build_native 钩子 / dist 使用说明同步校验；
  release_meta.py --write 幂等；
- release_manifest.write_manifest 生成 SHA256SUMS.txt + release_manifest.json，可选外部签名命令；
- data_backup 创建 / 清单 / SHA256 校验 / 路径安全 / 还原（含 pre-restore 安全备份）/ 保留份数轮转；
- state.ensure_schema 从 v1 升级到 v2：迁移前自动备份、记录迁移历史、规范化错误类型的数据文件、幂等；
- audit 哈希链写入 / 跨轮转文件连续 / 篡改与截断检测 / clear 重置；
- HTTP：/api/data/backups|backup|restore|backup/download、/api/fixes?since=&limit=&offset=、
  /api/chat/history?since=&offset=、/api/remote/audit integrity。

用法: python tests/data_reliability_test.py
"""
from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_reliability_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"

from app import audit, data_backup, fixes, remote_crypto, state, util  # noqa: E402
import release_meta  # noqa: E402
import release_manifest  # noqa: E402
import server  # noqa: E402

passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def _http_call(port, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        headers = {}
        payload = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, raw
    finally:
        conn.close()


def test_release_metadata():
    print("== 1. 发布元数据单一数据源与 SHA256 清单 ==")
    meta = json.loads((ROOT / "release_meta.json").read_text(encoding="utf-8"))
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    check("release_meta.json 版本与 version.json 一致，且保留 v3.0.58 / v1.48 增补说明",
          meta.get("native") == version["native"] == "3.0.58" and meta.get("app") == version["app"] == "1.48"
          and meta.get("webview2") == "2.0.2"
          and any("安全与可靠性增补" in str(a.get("title")) for a in meta.get("addenda") or []),
          str(meta.get("addenda", [{}])[0].get("title")))
    latest = meta.get("latest") or {}
    check("release_meta.json 最新产物名由版本号派生",
          latest.get("installer") == "Windows AI助手-Setup-3.0.58.exe"
          and latest.get("webview2_installer") == "Windows AI助手-Setup-2.0.2.exe"
          and latest.get("desktop_zip") == "Windows AI助手-v1.48-免安装版.zip"
          and latest.get("fast_zip") == "Windows AI助手-v1.48-快速启动版.zip", str(latest))
    errors = release_meta.check()
    check("release_meta.check() 校验 README / CHANGELOG / build_native 钩子 / dist 使用说明 / WebView2 版本一致",
          errors == [], str(errors))
    before = {p: p.read_bytes() for p in (ROOT / "README.md", ROOT / "CHANGELOG.md")}
    changed = release_meta.apply()
    after = {p: p.read_bytes() for p in (ROOT / "README.md", ROOT / "CHANGELOG.md")}
    check("release_meta.py --write 幂等：已同步时不再改动文档", changed == [] and before == after, str(changed))
    guide = release_meta.guide_release_notes()
    check("guide_release_notes() 输出增补说明并包含测试 / 版本保持段落",
          "安全与可靠性增补（v3.0.58" in guide and "tests/security_test.py" in guide
          and "版本号保持为原生 v3.0.58" in guide, guide[:200])
    build_src = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    check("tools/build_native.py 通过 release_meta.guide_release_notes() 追加发布说明（单一数据源）",
          "import release_meta" in build_src
          and "GUIDE_RELEASE_NOTES = GUIDE_RELEASE_NOTES + release_meta.guide_release_notes()" in build_src)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    check("README / CHANGELOG 含 RELEASE_META 区块且保留旧版本历史锚点",
          "<!-- RELEASE_META:START -->" in readme and "<!-- RELEASE_META:END -->" in readme
          and "安全与可靠性增补" in readme and "安全与可靠性增补" in changelog
          and "v3.0.57 原生管理端安装版（历史版本" in changelog
          and "Design Tokens" in changelog)

    with tempfile.TemporaryDirectory(prefix="itexe_manifest_") as folder:
        dist = Path(folder)
        for index, name in enumerate(release_manifest.artifact_names()):
            (dist / name).write_bytes(f"artifact-{index}-{name}".encode("utf-8"))
        signer = ('"' + sys.executable.replace("\\", "/") + '" -c "import pathlib,sys; '
                  'pathlib.Path(sys.argv[1] + \'.sig\').write_text(\'SIGNED\')"')
        manifest = release_manifest.write_manifest(dist_dir=dist, sign_cmd=signer)
        sums = (dist / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
        saved = json.loads((dist / "release_manifest.json").read_text(encoding="utf-8"))
        first_name = release_manifest.artifact_names()[0]
        first_sha = hashlib.sha256((dist / first_name).read_bytes()).hexdigest()
        check("write_manifest 生成 SHA256SUMS.txt / release_manifest.json 且哈希正确",
              len(manifest["files"]) == len(release_manifest.artifact_names())
              and any(line == f"{first_sha}  {first_name}" for line in sums)
              and saved["hash_algorithm"] == "SHA-256" and not saved["missing"]
              and saved["native"] == "3.0.58" and saved["app"] == "1.48", str(saved)[:200])
        check("可选外部签名命令执行成功并记录签名状态与签名文件",
              manifest.get("signed") is True and manifest.get("signature_file") == "SHA256SUMS.txt.sig"
              and (dist / "SHA256SUMS.txt.sig").read_text(encoding="utf-8") == "SIGNED"
              and saved.get("sign_command_configured") is True, str(manifest)[:200])
        # 篡改产物后哈希变化（删除旧签名文件后无签名命令时 signed=False）
        (dist / first_name).write_bytes(b"changed")
        (dist / "SHA256SUMS.txt.sig").unlink()
        manifest2 = release_manifest.write_manifest(dist_dir=dist, sign_cmd="")
        item2 = next(x for x in manifest2["files"] if x["name"] == first_name)
        check("产物内容变化后清单 SHA256 随之变化", item2["sha256"] != first_sha and manifest2["signed"] is False,
              item2["sha256"])


def test_data_backup():
    print("== 2. 数据目录 ZIP 备份 / 列表 / 校验还原 / 保留轮转 ==")
    (DATA_DIR / "config.json").write_text(json.dumps({"llm": {"base_url": "http://127.0.0.1/v1", "api_key": ""}}), encoding="utf-8")
    (DATA_DIR / "devices.json").write_text(json.dumps([{"id": "dev-a", "name": "A"}], ensure_ascii=False), encoding="utf-8")
    (DATA_DIR / "fixes.json").write_text(json.dumps([{"id": "fix-a", "title": "T", "status": "done"}], ensure_ascii=False), encoding="utf-8")
    (DATA_DIR / "client_id").write_text("a" * 32, encoding="utf-8")
    (DATA_DIR / "notes").mkdir(exist_ok=True)
    (DATA_DIR / "notes" / "a.md").write_text("# 笔记 A", encoding="utf-8")
    (DATA_DIR / "device_history").mkdir(exist_ok=True)
    (DATA_DIR / "device_history" / "h1.json").write_text('[{"role":"user","content":"hi"}]', encoding="utf-8")
    (DATA_DIR / "screenshots").mkdir(exist_ok=True)
    (DATA_DIR / "screenshots" / "x.png").write_bytes(b"PNG" * 100)
    (DATA_DIR / "remote_audit.log").write_text("log-line\n", encoding="utf-8")
    (DATA_DIR / "tmp").mkdir(exist_ok=True)
    (DATA_DIR / "tmp" / "t.bin").write_bytes(b"tmp")

    info = data_backup.create_backup(label="unit test")
    zip_path = data_backup.DATA_BACKUP_DIR / info["name"]
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    check("create_backup 生成 data-backup-*.zip，包含顶层 JSON / client_id / notes / device_history 与 manifest",
          info["name"].startswith("data-backup-") and info["name"].endswith("-unit-test.zip")
          and {"manifest.json", "config.json", "devices.json", "fixes.json", "client_id",
               "notes/a.md", "device_history/h1.json"} <= names
          and manifest.get("kind") == "itexe-data-backup" and manifest.get("label") == "unit-test"
          and manifest.get("data_schema_version") == data_backup._schema_version(),
          str(sorted(names)))
    check("备份排除截图 / 临时目录 / 审计日志 / 备份目录本身",
          not any(n.startswith(("screenshots/", "tmp/", "data_backups/")) for n in names)
          and "remote_audit.log" not in names, str(sorted(names)))
    mfiles = {f["path"]: f for f in manifest.get("files") or []}
    check("manifest 逐文件记录字节数与 SHA256 且与内容一致",
          mfiles["notes/a.md"]["sha256"] == hashlib.sha256("# 笔记 A".encode("utf-8")).hexdigest()
          and mfiles["config.json"]["bytes"] == (DATA_DIR / "config.json").stat().st_size
          and len(mfiles) == len(manifest["files"]) and info["files"] == len(manifest["files"]),
          str(mfiles.get("notes/a.md")))
    listed = data_backup.list_backups()
    check("list_backups 返回最新在前且含标签 / 文件数 / schema 版本",
          listed["keep"] == data_backup.BACKUP_KEEP
          and any(b["name"] == info["name"] and b["valid"] and b["label"] == "unit-test"
                  and b["files"] >= 6 for b in listed["backups"]), str(listed)[:300])

    # 修改与删除数据后还原
    original_config = (DATA_DIR / "config.json").read_text(encoding="utf-8")
    (DATA_DIR / "config.json").write_text('{"llm": {"model": "changed"}}', encoding="utf-8")
    (DATA_DIR / "notes" / "a.md").unlink()
    (DATA_DIR / "notes" / "new.md").write_text("keep me", encoding="utf-8")
    result = data_backup.restore_backup(info["name"])
    check("restore_backup 校验 SHA256 后还原文件并默认创建 pre-restore 安全备份",
          result.get("restored", 0) >= 6 and result.get("safety_backup", "").startswith("data-backup-")
          and (DATA_DIR / "config.json").read_text(encoding="utf-8") == original_config
          and (DATA_DIR / "notes" / "a.md").read_text(encoding="utf-8") == "# 笔记 A"
          and (DATA_DIR / "notes" / "new.md").read_text(encoding="utf-8") == "keep me",
          str(result)[:240])
    safety = data_backup.DATA_BACKUP_DIR / result["safety_backup"]
    with zipfile.ZipFile(safety) as zf:
        safety_names = set(zf.namelist())
    check("pre-restore 安全备份包含还原前的变更数据",
          "notes/new.md" in safety_names and "config.json" in safety_names, str(sorted(safety_names))[:200])

    # 篡改备份内容 → 校验失败且不改动数据
    bad_name = "data-backup-20990101_000000_tampered.zip"
    with zipfile.ZipFile(data_backup.DATA_BACKUP_DIR / bad_name, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("config.json", '{"tampered": true}')
        zf.writestr("manifest.json", json.dumps({
            "schema": 1, "kind": "itexe-data-backup", "created_at": "2099-01-01 00:00:00", "label": "tampered",
            "data_schema_version": 2,
            "files": [{"path": "config.json", "bytes": 17,
                       "sha256": hashlib.sha256(b'{"original":true}').hexdigest()}]}, ensure_ascii=False))
    bad_err = ""
    try:
        data_backup.restore_backup(bad_name)
    except ValueError as exc:
        bad_err = str(exc)
    check("备份条目内容与清单 SHA256 不符时拒绝还原且不覆盖当前数据",
          "校验失败" in bad_err and (DATA_DIR / "config.json").read_text(encoding="utf-8") == original_config, bad_err)

    # 路径穿越备份条目被拒绝
    evil_name = "data-backup-20990101_000001-evil.zip"
    with zipfile.ZipFile(data_backup.DATA_BACKUP_DIR / evil_name, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("../evil.json", "{}")
        zf.writestr("manifest.json", json.dumps({
            "schema": 1, "kind": "itexe-data-backup", "created_at": "2099-01-01 00:00:00", "label": "evil",
            "data_schema_version": 2,
            "files": [{"path": "../evil.json", "bytes": 2,
                       "sha256": hashlib.sha256(b"{}").hexdigest()}]}, ensure_ascii=False))
    evil_err = ""
    try:
        data_backup.restore_backup(evil_name)
    except ValueError as exc:
        evil_err = str(exc)
    check("备份条目路径穿越（../）在写盘前被拒绝",
          "路径不安全" in evil_err and not (DATA_DIR.parent / "evil.json").exists(), evil_err)
    for bad in ("../x.zip", "data-backup-a/../x.zip", "other.zip", ""):
        try:
            data_backup.resolve_backup_file(bad)
            check("非法备份名被拒绝", False, bad)
        except ValueError:
            pass
    check("非法备份文件名（路径穿越 / 非 data-backup 前缀 / 空名）被拒绝", True)
    try:
        data_backup.resolve_backup_file("data-backup-20990101_000002-missing.zip")
        missing_ok = False
    except FileNotFoundError:
        missing_ok = True
    check("不存在的备份名返回 FileNotFoundError", missing_ok)

    # 保留份数轮转
    with patch.object(data_backup, "BACKUP_KEEP", 3):
        names = [data_backup.create_backup(label=f"k{i}")["name"] for i in range(5)]
        after = data_backup.list_backups()["backups"]
    check("数据备份按 BACKUP_KEEP 轮转，仅保留最新 N 份",
          len(after) <= 3 and any(b["name"] == names[-1] for b in after), str([b["name"] for b in after]))


def test_data_backup_enhancements():
    print("== 2b. 数据备份增强：差异预览 / 导出 / 导入 / 删除 / 自动备份状态 / 周期任务 ==")
    (DATA_DIR / "config.json").write_text('{"llm":{"model":"v1"}}', encoding="utf-8")
    (DATA_DIR / "notes").mkdir(exist_ok=True)
    (DATA_DIR / "notes" / "diff.md").write_text("version-1", encoding="utf-8")
    info = data_backup.create_backup(label="preview")
    name = info["name"]
    pv0 = data_backup.preview_restore(name)
    check("preview_restore 内容一致时 modified=0 / added=0 / unchanged=文件总数",
          pv0.get("name") == name and pv0.get("modified_count") == 0 and pv0.get("added_count") == 0
          and pv0.get("unchanged") == pv0.get("total") and pv0.get("total", 0) >= 2, str(pv0)[:220])
    (DATA_DIR / "config.json").write_text('{"llm":{"model":"v2"}}', encoding="utf-8")
    (DATA_DIR / "notes" / "diff.md").unlink()
    (DATA_DIR / "extra_new.json").write_text('{"extra":true}', encoding="utf-8")
    pv = data_backup.preview_restore(name)
    check("preview_restore 列出将更新 config.json / 将新增 notes/diff.md，并标记当前多余文件不受影响",
          [x["path"] for x in pv.get("modified") or []] == ["config.json"]
          and [x["path"] for x in pv.get("added") or []] == ["notes/diff.md"]
          and [x["path"] for x in pv.get("untouched") or []] == ["extra_new.json"]
          and pv.get("modified_count") == 1 and pv.get("added_count") == 1 and pv.get("untouched_count") == 1
          and pv.get("data_schema_version") == data_backup._schema_version(), str(pv)[:300])

    export_path = DATA_DIR.parent / "exported-backup.zip"
    ex = data_backup.export_backup(name, str(export_path))
    check("export_backup 复制 ZIP 到指定绝对路径并返回 SHA256",
          export_path.is_file() and ex.get("sha256") == hashlib.sha256(export_path.read_bytes()).hexdigest()
          and ex.get("bytes") == export_path.stat().st_size and ex.get("name") == name, str(ex)[:220])
    rel_rejected = False
    try:
        data_backup.export_backup(name, "relative.zip")
    except ValueError:
        rel_rejected = True
    check("export_backup 拒绝相对路径 / 目录路径", rel_rejected)

    imp = data_backup.import_backup(str(export_path))
    imp_name = imp.get("name", "")
    check("import_backup 校验外部 ZIP 并落盘为 data-backup-*-import.zip",
          imp.get("imported") is True and imp_name.endswith("-import.zip") and imp.get("label") == "import"
          and (data_backup.DATA_BACKUP_DIR / imp_name).is_file(), str(imp)[:220])
    pv_imp = data_backup.preview_restore(imp_name)
    check("导入后的备份可继续做还原差异预览", pv_imp.get("name") == imp_name and pv_imp.get("total") == pv.get("total"))

    bad_zip = DATA_DIR.parent / "bad-backup.zip"
    with zipfile.ZipFile(bad_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("config.json", '{"tampered": true}')
        zf.writestr("manifest.json", json.dumps({
            "schema": 1, "kind": "itexe-data-backup", "created_at": "2099-01-01 00:00:00", "label": "bad",
            "data_schema_version": 2,
            "files": [{"path": "config.json", "bytes": 17,
                       "sha256": hashlib.sha256(b'{"original":true}').hexdigest()}]}, ensure_ascii=False))
    bad_msg = ""
    try:
        data_backup.import_backup(str(bad_zip))
    except ValueError as exc:
        bad_msg = str(exc)
    check("import_backup 对 SHA256 不符的 ZIP 拒绝导入", "校验失败" in bad_msg, bad_msg)

    up = data_backup.import_uploaded_backup("browser-upload.zip", export_path.read_bytes())
    check("import_uploaded_backup 支持浏览器上传字节流导入",
          up.get("imported") is True and up.get("name", "").endswith("-import.zip"), str(up)[:200])
    empty_rejected = False
    try:
        data_backup.import_uploaded_backup("empty.zip", b"")
    except ValueError:
        empty_rejected = True
    check("import_uploaded_backup 拒绝空文件", empty_rejected)

    deleted = data_backup.delete_backup(imp_name)
    check("delete_backup 删除指定备份文件",
          deleted.get("deleted") == imp_name and not (data_backup.DATA_BACKUP_DIR / imp_name).exists(), str(deleted))

    from app import maintenance  # noqa: E402
    maintenance.save_policy({"data_backup_enabled": 1, "data_backup_interval_hours": 12})
    auto = data_backup.auto_status(data_backup.list_backups()["backups"])
    check("list_backups().auto 返回开关 / 间隔 / 上次时间 / 下次约剩余小时",
          auto.get("enabled") is True and abs(float(auto.get("interval_hours")) - 12.0) < 0.01
          and bool(auto.get("last_backup_at")) and auto.get("hours_remaining") is not None
          and auto.get("due") is False, str(auto)[:240])
    maintenance.save_policy({"data_backup_enabled": 0, "data_backup_interval_hours": 12})
    auto_off = data_backup.auto_status(data_backup.list_backups()["backups"])
    check("自动备份关闭时 auto.enabled=false 且 due=false",
          auto_off.get("enabled") is False and auto_off.get("due") is False, str(auto_off))
    maintenance.save_policy({"data_backup_enabled": 1, "data_backup_interval_hours": 24})
    with patch.object(data_backup, "latest_backup_mtime", lambda: 0.0):
        due = maintenance.run_due_tasks()
    check("maintenance.run_due_tasks 到期时自动创建 auto 备份并返回结果结构",
          due.get("data_backup", {}).get("created") is True
          and due["data_backup"].get("name", "").endswith("-auto.zip")
          and "audit_anchor" in due, str(due)[:240])


def test_schema_migration():
    print("== 3. 数据 schema v2/v3 迁移与迁移前自动备份 ==")
    # 构造 v1 数据目录：部分顶层文件类型损坏
    state.SCHEMA_PATH.write_text(json.dumps({"version": 1, "updated_at": "2026-01-01 00:00:00"}), encoding="utf-8")
    (DATA_DIR / "devices.json").write_text("{}", encoding="utf-8")
    (DATA_DIR / "ui_state.json").write_text("[]", encoding="utf-8")
    (DATA_DIR / "fixes.json").write_text(json.dumps([{"id": "keep-fix", "title": "保留", "status": "done"}], ensure_ascii=False), encoding="utf-8")
    (DATA_DIR / "device_history").mkdir(exist_ok=True)
    (DATA_DIR / "device_history" / "broken.json").write_text('{"not": "list"}', encoding="utf-8")
    before_backups = {b["name"] for b in data_backup.list_backups()["backups"]}
    info = state.ensure_schema()
    after_backups = {b["name"] for b in data_backup.list_backups()["backups"]}
    new_backups = after_backups - before_backups
    history = info.get("migration_history") or []
    last = history[-1] if history else {}
    v2_entry = next((h for h in history if h.get("version") == 2), {})
    check("ensure_schema 从 v1 升级到 v3 并记录 migrated_from / migration_history / 自动备份",
          info.get("version") == 3 and info.get("migrated_from") == 1
          and info.get("backup", "").endswith("-schema-v1.zip") and len(new_backups) >= 1
          and last.get("version") == 3 and "storage" in (last.get("detail") or {})
          and "normalized" in (v2_entry.get("detail") or {}),
          str(info)[:320])
    normalized = (v2_entry.get("detail") or {}).get("normalized") or {}
    check("迁移规范化类型错误的顶层文件并保留合法数据",
          "devices.json" in normalized and "ui_state.json" in normalized
          and "device_history/broken.json" in normalized
          and json.loads((DATA_DIR / "devices.json").read_text(encoding="utf-8")) == []
          and json.loads((DATA_DIR / "ui_state.json").read_text(encoding="utf-8")) == {}
          and json.loads((DATA_DIR / "device_history" / "broken.json").read_text(encoding="utf-8")) == []
          and any(f.get("id") == "keep-fix" for f in json.loads((DATA_DIR / "fixes.json").read_text(encoding="utf-8"))),
          str(normalized))
    backup_zip = data_backup.DATA_BACKUP_DIR / info.get("backup", "")
    with zipfile.ZipFile(backup_zip) as zf:
        raw_devices = zf.read("devices.json").decode("utf-8")
    check("迁移前备份保留迁移前的原始文件内容", raw_devices == "{}", raw_devices)
    info2 = state.ensure_schema()
    check("ensure_schema 再次调用幂等（不重复迁移 / 不新增备份）",
          info2.get("version") == 3 and info2.get("migration_history") == history
          and len({b["name"] for b in data_backup.list_backups()["backups"]}) == len(after_backups), str(info2)[:200])
    # 全新数据目录直接为 v3
    fresh = Path(tempfile.mkdtemp(prefix="itexe_schema_fresh_"))
    try:
        with patch.object(state, "SCHEMA_PATH", fresh / "data_schema.json"):
            fresh_info = state.ensure_schema()
        check("全新数据目录 ensure_schema 直接写入 schema v3",
              fresh_info.get("version") == 3 and (fresh / "data_schema.json").exists(), str(fresh_info))
    finally:
        shutil.rmtree(fresh, ignore_errors=True)


def test_audit_chain():
    print("== 4. 审计日志哈希链与完整性校验 ==")
    probe = DATA_DIR / "file-signature-probe.txt"
    probe.write_text("A" * 256, encoding="utf-8")
    sig_a = util.file_signature(probe)
    probe.write_text("B" * 256, encoding="utf-8")
    sig_b = util.file_signature(probe)
    check("file_signature 含内容采样摘要，同尺寸快速改写也能区分",
          sig_a is not None and sig_b is not None and len(sig_a) == 5 and sig_a[4] != sig_b[4],
          "%r / %r" % (sig_a, sig_b))
    probe.unlink()
    audit.clear_events()
    recs = [audit.log_event("remote_call", device_id="dev-chain", method="ping", ok=True, seq=i) for i in range(5)]
    links_ok = recs[0].get("chain_prev") == "" and all(
        recs[i].get("chain_prev") == recs[i - 1].get("chain_hash") for i in range(1, len(recs)))
    check("审计记录写入 HMAC-SHA256 哈希链（首条 prev 为空，后续 prev 链接前一条 hash；密钥 DPAPI 保护）",
          all(len(str(r.get("chain_hash") or "")) == 64 for r in recs) and links_ok
          and all(r.get("chain_alg") == "hmac-sha256-v2" for r in recs)
          and audit.CHAIN_KEY_PATH.exists()
          and "dpapi:v1:" in audit.CHAIN_KEY_PATH.read_text(encoding="utf-8"), str(recs[0])[:240])
    v1 = audit.verify_chain()
    check("verify_chain 校验通过并返回 checked=%d / legacy=0 / head_matches=True / hmac_checked=5" % len(recs),
          v1.get("ok") is True and v1.get("checked") == 5 and v1.get("legacy") == 0
          and v1.get("broken") == 0 and v1.get("head_matches") is True
          and v1.get("hmac_checked") == 5 and v1.get("unverified") == 0, str(v1))
    anchor = audit.create_anchor("unit-test")
    anchor_status = audit.verify_anchors()
    check("create_anchor 导出审计锚点（链头/条数/时间/HMAC）并可被 verify_anchors 校验",
          anchor.get("head") == audit._read_chain_head() and anchor.get("checked") == 5
          and anchor.get("valid") is True and anchor_status.get("ok") is True
          and anchor_status.get("latest_matched") is True
          and any(a.get("name") == anchor.get("name") for a in audit.list_anchors()),
          str(anchor)[:220])
    v_anchor = audit.verify_chain()
    check("verify_chain 结果附带 anchors 统计且最新锚点与当前链匹配",
          (v_anchor.get("anchors") or {}).get("count", 0) >= 1
          and (v_anchor.get("anchors") or {}).get("latest_matched") is True, str(v_anchor.get("anchors")))
    page = audit.query_events(limit=10, device_id="dev-chain")
    check("query_events 返回带 chain_hash 的记录且缓存命中结果一致",
          page.get("total") == 5 and all(len(str(e.get("chain_hash") or "")) == 64 for e in page.get("entries", []))
          and audit.query_events(limit=10, device_id="dev-chain") == page, str(page)[:200])

    # 篡改中间一条记录 → hash 校验失败
    original_text = audit.AUDIT_PATH.read_text(encoding="utf-8")
    lines = original_text.splitlines()
    tampered = json.loads(lines[2])
    tampered["event"] = "tampered_event"
    lines2 = list(lines)
    lines2[2] = json.dumps(tampered, ensure_ascii=False, separators=(",", ":"))
    audit.AUDIT_PATH.write_text("\n".join(lines2) + "\n", encoding="utf-8")
    v2 = audit.verify_chain()
    check("篡改审计记录内容被哈希链检测（broken>0 且 ok=False）",
          v2.get("ok") is False and v2.get("broken", 0) >= 1
          and (v2.get("first_broken") or {}).get("reason") in ("hash", "link"), str(v2))

    # 删除中间一行 → 链断裂
    audit.AUDIT_PATH.write_text("\n".join(lines[:2] + lines[3:]) + "\n", encoding="utf-8")
    v3 = audit.verify_chain()
    check("删除中间审计记录导致链断电（link 失败）被检测",
          v3.get("ok") is False and v3.get("broken", 0) >= 1, str(v3))

    # 尾部截断 → head 不匹配
    audit.AUDIT_PATH.write_text("\n".join(lines[:4]) + "\n", encoding="utf-8")
    v4 = audit.verify_chain()
    check("尾部截断审计日志被 head_matches=False 检测",
          v4.get("ok") is False and v4.get("head_matches") is False, str(v4))

    # 恢复原文件后跨轮转文件验证
    audit.AUDIT_PATH.write_text(original_text, encoding="utf-8")
    rotated = audit.AUDIT_PATH.with_name(audit.AUDIT_PATH.name + ".1")
    os.replace(audit.AUDIT_PATH, rotated)
    audit.AUDIT_PATH.write_text("", encoding="utf-8")
    audit.log_event("remote_call", device_id="dev-chain", method="ping", ok=True, seq=5)
    audit.log_event("remote_call", device_id="dev-chain", method="ping", ok=True, seq=6)
    v5 = audit.verify_chain()
    check("历史 .1 轮转文件 + 当前日志跨文件哈希链连续且校验通过",
          v5.get("ok") is True and v5.get("checked") == 7 and v5.get("broken") == 0, str(v5))
    audit.clear_events()
    v6 = audit.verify_chain()
    check("clear_events 重置哈希链与校验缓存（ok=True / checked=0）",
          v6.get("ok") is True and v6.get("checked") == 0 and audit._read_chain_head() == "", str(v6))

    # 密钥不可用（例如换机 / 密钥文件缺失）：HMAC 记录计 unverified 而非 broken
    for i in range(3):
        audit.log_event("remote_call", device_id="dev-key", seq=i)
    key_backup = audit.CHAIN_KEY_PATH.read_text(encoding="utf-8")
    audit.CHAIN_KEY_PATH.unlink()
    try:
        v_nokey = audit.verify_chain()
        check("审计链密钥不可用时 HMAC 记录计 unverified 而非 broken（ok 仍为 True）",
              v_nokey.get("ok") is True and v_nokey.get("checked") == 3 and v_nokey.get("broken") == 0
              and v_nokey.get("unverified") == 3 and v_nokey.get("hmac_checked") == 0, str(v_nokey))
    finally:
        audit.CHAIN_KEY_PATH.write_text(key_backup, encoding="utf-8")
    v_keyback = audit.verify_chain()
    check("恢复密钥文件后 HMAC 链重新校验通过（hmac_checked=3）",
          v_keyback.get("ok") is True and v_keyback.get("hmac_checked") == 3
          and v_keyback.get("unverified") == 0, str(v_keyback))
    audit.clear_events()


def test_http_apis():
    print("== 5. HTTP：数据备份 / 还原、操作记录 revision 条件查询与分页、历史 since/offset、审计完整性 ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    httpd.desktop_token = ""
    httpd.web_token = ""
    port = httpd.server_port
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        # ---- 操作记录 revision / since / 分页
        stamp = util.now_str()
        state.save_fixes([
            {"id": "f1", "title": "方案1", "status": "done", "created_at": stamp, "finished_at": stamp},
            {"id": "f2", "title": "方案2", "status": "skipped", "created_at": stamp, "finished_at": stamp},
            {"id": "f3", "title": "方案3", "status": "pending", "created_at": stamp},
        ])
        st, raw = _http_call(port, "GET", "/api/fixes")
        r = json.loads(raw)
        rev1 = r.get("revision") or ""
        check("GET /api/fixes 返回 fixes 列表与 16 位 revision（unchanged=false）",
              st == 200 and len(r.get("fixes") or []) == 3 and len(rev1) == 16
              and r.get("unchanged") is False and r.get("total") == 3, str(r)[:200])
        st, raw = _http_call(port, "GET", "/api/fixes?since=" + rev1)
        r2 = json.loads(raw)
        check("GET /api/fixes?since=<当前 revision> 返回 unchanged=true 且不重复下发 fixes",
              st == 200 and r2.get("unchanged") is True and r2.get("fixes") == []
              and r2.get("revision") == rev1 and r2.get("total") == 3, str(r2)[:200])
        st, raw = _http_call(port, "GET", "/api/fixes?limit=2&offset=0")
        pg = json.loads(raw)
        st2, raw2 = _http_call(port, "GET", "/api/fixes?limit=2&offset=2")
        pg2 = json.loads(raw2)
        check("GET /api/fixes?limit=&offset= 从最新往前分页并返回 total / has_more",
              st == 200 and [f["id"] for f in pg.get("fixes") or []] == ["f2", "f3"]
              and pg.get("total") == 3 and pg.get("has_more") is True and pg.get("limit") == 2
              and [f["id"] for f in pg2.get("fixes") or []] == ["f1"]
              and pg2.get("has_more") is False, str(pg) + " / " + str(pg2))
        state.update_fix("f3", {"status": "done"})
        st, raw = _http_call(port, "GET", "/api/fixes?since=" + rev1)
        r3 = json.loads(raw)
        check("操作记录变化后 revision 改变，旧 since 返回完整列表",
              r3.get("unchanged") is False and r3.get("revision") != rev1
              and len(r3.get("fixes") or []) == 3 and r3["fixes"][-1]["status"] == "done", str(r3)[:200])
        rev2 = r3.get("revision")

        # ---- 历史 revision / since / offset（含投影缓存）
        state.reset_history()
        messages = [{"role": "user", "content": f"问题{i}"} for i in range(1, 6)]
        combined = []
        for m in messages:
            combined.append(m)
            combined.append({"role": "assistant", "content": "回答" + m["content"]})
        state.set_history(combined)
        st, raw = _http_call(port, "GET", "/api/chat/history?limit=200&device_id=local")
        h1 = json.loads(raw)
        hrev = h1.get("revision") or ""
        check("GET /api/chat/history 返回投影消息、total 与 revision",
              st == 200 and h1.get("total") == 10 and len(h1.get("messages") or []) == 10
              and len(hrev) == 16 and h1.get("truncated") is False, str(h1)[:200])
        st, raw = _http_call(port, "GET", "/api/chat/history?limit=200&device_id=local&since=" + hrev)
        h2 = json.loads(raw)
        check("GET /api/chat/history?since=<当前 revision> 返回 unchanged=true 与空消息列表",
              st == 200 and h2.get("unchanged") is True and h2.get("messages") == []
              and h2.get("total") == 10 and h2.get("revision") == hrev, str(h2)[:200])
        st, raw = _http_call(port, "GET", "/api/chat/history?limit=3&offset=2&device_id=local")
        h3 = json.loads(raw)
        st_b, raw_b = _http_call(port, "GET", "/api/chat/history?limit=3&offset=0&device_id=local")
        h3b = json.loads(raw_b)
        check("GET /api/chat/history?limit=&offset= 从最新往前分页并返回 has_more",
              [m["text"] for m in h3.get("messages") or []] == ["回答问题3", "问题4", "回答问题4"]
              and h3.get("has_more") is True and h3.get("total") == 10 and h3.get("truncated") is True
              and [m["text"] for m in h3b.get("messages") or []] == ["回答问题4", "问题5", "回答问题5"]
              and h3b.get("has_more") is True, str(h3)[:200] + " / " + str(h3b)[:200])

        # ---- 数据备份 / 还原 HTTP
        st, raw = _http_call(port, "POST", "/api/data/backup", {"label": "http-test"})
        bk = json.loads(raw)
        name = (bk.get("backup") or {}).get("name") or ""
        check("POST /api/data/backup 创建备份并返回备份信息与最新列表",
              st == 200 and bk.get("ok") and name.endswith("-http-test.zip")
              and any(b["name"] == name for b in bk.get("backups") or []), str(bk)[:200])
        st, raw = _http_call(port, "GET", "/api/data/backups")
        bl = json.loads(raw)
        check("GET /api/data/backups 返回备份列表、目录、保留份数与操作记录归档概况",
              st == 200 and bl.get("ok") and any(b["name"] == name for b in bl.get("backups") or [])
              and bl.get("dir") == "data/data_backups" and isinstance(bl.get("archive"), dict)
              and "entries" in bl.get("archive", {}), str(bl)[:200])
        st, raw = _http_call(port, "GET", "/api/data/backup/download?name=" + name)
        dl_ok = raw[:2] == b"PK"
        st_bad, raw_bad = _http_call(port, "GET", "/api/data/backup/download?name=../evil.zip")
        check("GET /api/data/backup/download 返回 zip 字节并拒绝非法备份名",
              st == 200 and dl_ok and st_bad == 400, f"st={st} bad={st_bad}")
        st, raw = _http_call(port, "POST", "/api/data/restore", {"name": name})
        check("POST /api/data/restore 未带 confirm=true 被 400 拒绝", st == 400 and b"confirm" in raw, str(raw)[:120])
        st, raw = _http_call(port, "POST", "/api/data/restore", {"name": "../evil.zip", "confirm": True})
        check("POST /api/data/restore 非法备份名被 400 拒绝", st == 400, str(raw)[:160])
        (DATA_DIR / "ui_state.json").write_text('{"changed": true}', encoding="utf-8")
        st, raw = _http_call(port, "POST", "/api/data/restore", {"name": name, "confirm": True})
        rs = json.loads(raw)
        ui_after = json.loads((DATA_DIR / "ui_state.json").read_text(encoding="utf-8")) if (DATA_DIR / "ui_state.json").exists() else None
        check("POST /api/data/restore 校验还原成功并创建 pre-restore 安全备份，返回 audit_integrity 与 storage 重建结果",
              st == 200 and rs.get("ok") and (rs.get("result") or {}).get("restored", 0) >= 1
              and (rs.get("result") or {}).get("safety_backup", "").startswith("data-backup-")
              and isinstance((rs.get("result") or {}).get("audit_integrity"), dict)
              and (rs.get("result") or {}).get("audit_integrity", {}).get("ok") is True
              and isinstance((rs.get("result") or {}).get("storage"), dict)
              and ui_after == {}, str(rs)[:300] + " ui=" + str(ui_after))
        st, raw = _http_call(port, "POST", "/api/data/restore/preview", {"name": name})
        pvh = json.loads(raw)
        check("POST /api/data/restore/preview 返回还原差异预览（added/modified/unchanged/untouched）",
              st == 200 and pvh.get("ok") and isinstance(pvh.get("preview"), dict)
              and "modified_count" in pvh["preview"] and "untouched_count" in pvh["preview"], str(pvh)[:220])
        export_target = DATA_DIR.parent / "http-export.zip"
        st, raw = _http_call(port, "POST", "/api/data/backups/export", {"name": name, "target": str(export_target)})
        exh = json.loads(raw)
        check("POST /api/data/backups/export 导出 ZIP 到指定路径",
              st == 200 and exh.get("ok") and export_target.is_file()
              and (exh.get("export") or {}).get("name") == name, str(exh)[:220])
        st, raw = _http_call(port, "POST", "/api/data/backup/import", {"source": str(export_target)})
        imh = json.loads(raw)
        imp_http = (imh.get("backup") or {}).get("name", "")
        check("POST /api/data/backup/import 导入外部 ZIP 并返回最新列表",
              st == 200 and imh.get("ok") and imp_http.endswith("-import.zip")
              and any(b["name"] == imp_http for b in imh.get("backups") or []), str(imh)[:220])
        import base64 as _b64
        blob = _b64.b64encode(export_target.read_bytes()).decode("ascii")
        st, raw = _http_call(port, "POST", "/api/data/backup/upload", {"filename": "web.zip", "data": blob})
        uph = json.loads(raw)
        check("POST /api/data/backup/upload 接受 Base64 上传并导入",
              st == 200 and uph.get("ok") and (uph.get("backup") or {}).get("name", "").endswith("-import.zip")
              and isinstance(uph.get("auto"), dict), str(uph)[:220])
        st, raw = _http_call(port, "POST", "/api/data/backups/delete", {"name": imp_http})
        dlh = json.loads(raw)
        check("POST /api/data/backups/delete 删除指定备份",
              st == 200 and dlh.get("ok") and (dlh.get("deleted") or {}).get("deleted") == imp_http
              and all(b["name"] != imp_http for b in dlh.get("backups") or []), str(dlh)[:220])
        st, raw = _http_call(port, "POST", "/api/data/backup/upload", {"filename": "x.zip", "data": "not-base64!!"})
        check("POST /api/data/backup/upload 拒绝非法 Base64（400）", st == 400, str(raw)[:160])

        # ---- 审计完整性字段
        audit.clear_events()
        audit.log_event("remote_call", device_id="dev-http", method="ping", ok=True)
        st, raw = _http_call(port, "GET", "/api/remote/audit?limit=10")
        au = json.loads(raw)
        check("GET /api/remote/audit 返回 integrity 哈希链校验结果（ok=true / checked=1）",
              st == 200 and au.get("ok") and (au.get("integrity") or {}).get("ok") is True
              and (au.get("integrity") or {}).get("checked") == 1
              and len(au.get("entries") or []) == 1, str(au)[:260])

        # ---- 远程传输安全设置接口
        st, raw = _http_call(port, "GET", "/api/remote/security")
        sec = json.loads(raw)
        check("GET /api/remote/security 返回 v4/v3/v2 协议与回退设置 / AES-GCM 实现",
              st == 200 and sec.get("ok") and sec.get("preferred_protocol") == "v4"
              and sec.get("allow_legacy_v2") is True and sec.get("aes_gcm_backend") in ("cng", "python")
              and "v4" in (sec.get("protocols") or []) and "v2" in (sec.get("protocols") or []), str(sec)[:220])
        st, raw = _http_call(port, "POST", "/api/remote/security", {"allow_legacy_v2": False})
        sec2 = json.loads(raw)
        st2, raw2 = _http_call(port, "GET", "/api/config")
        cfg_after = json.loads(raw2)
        check("POST /api/remote/security 保存 allow_legacy_v2=false 到设置项并可读回",
              st == 200 and sec2.get("allow_legacy_v2") is False and sec2.get("require_v3") is True
              and ((cfg_after.get("remote") or {}).get("allow_legacy_v2") is False), str(sec2)[:200])
        st, raw = _http_call(port, "POST", "/api/remote/security", {"allow_legacy_v2": True})
        check("POST /api/remote/security 可恢复 allow_legacy_v2=true", st == 200 and json.loads(raw).get("allow_legacy_v2") is True)

        # ---- 审计锚点接口
        st, raw = _http_call(port, "POST", "/api/remote/audit/anchor", {"label": "http-anchor"})
        an = json.loads(raw)
        check("POST /api/remote/audit/anchor 导出锚点并返回列表与校验状态",
              st == 200 and an.get("ok") and (an.get("anchor") or {}).get("head") == audit._read_chain_head()
              and (an.get("anchor") or {}).get("valid") is True
              and (an.get("status") or {}).get("latest_matched") is True
              and any(a.get("name") == (an.get("anchor") or {}).get("name") for a in an.get("anchors") or []),
              str(an)[:240])
        st, raw = _http_call(port, "GET", "/api/remote/audit/anchor")
        an2 = json.loads(raw)
        check("GET /api/remote/audit/anchor 返回锚点列表与 verify_anchors 状态",
              st == 200 and an2.get("ok") and len(an2.get("anchors") or []) >= 1
              and (an2.get("status") or {}).get("ok") is True, str(an2)[:200])
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_sqlite_storage():
    print("== 6. SQLite 存储层（操作记录 / 按主机历史 / 审计索引）/ 外部改动检测 / 备份还原 ==")
    from app import storage  # noqa: E402
    state.ensure_schema()
    check("schema v3 迁移生成 data/itexe.db 并记录元数据",
          storage.DB_PATH.exists() and storage.db_info().get("bytes", 0) > 0
          and storage.db_info().get("schema") == storage.DB_SCHEMA_VERSION, str(storage.db_info()))

    # 操作记录：写入后 SQLite 可读；外部直接改 JSON 文件时重新导入
    state.save_fixes([{"id": "s1", "title": "第一项", "status": "done"}])
    via_db = storage.load_fixes(state.FIXES_PATH, state._fixes_file_sig())
    check("操作记录写入 JSON 镜像同时同步 SQLite（load_fixes 返回一致）",
          len(via_db) == 1 and via_db[0].get("id") == "s1", str(via_db))
    state.FIXES_PATH.write_text(json.dumps([{"id": "ext1", "title": "外部编辑"}, {"id": "ext2", "title": "外部2"}],
                                           ensure_ascii=False), encoding="utf-8")
    state.reset_caches()
    ext = state.load_fixes()
    via_db2 = storage.load_fixes(state.FIXES_PATH, state._fixes_file_sig())
    check("外部直接修改 fixes.json 被签名对比检测并重新导入 SQLite",
          [f.get("id") for f in ext] == ["ext1", "ext2"] and [f.get("id") for f in via_db2] == ["ext1", "ext2"])

    # 本机历史
    state.reset_history()
    msgs = [{"role": "user", "content": "问题一"}, {"role": "assistant", "content": "回答一"}]
    state.set_history(msgs)
    state.reset_caches()
    check("本机历史写入后从 SQLite / 镜像恢复一致",
          state.get_history() == msgs
          and storage.load_history(state.HISTORY_PATH, state._history_file_sig("local")) == msgs)
    state.HISTORY_PATH.write_text(json.dumps([{"role": "user", "content": "外部历史"}], ensure_ascii=False),
                                  encoding="utf-8")
    state.reset_caches()
    check("外部修改 history.json 后重新导入 SQLite 并反映到 get_history",
          state.get_history() == [{"role": "user", "content": "外部历史"}])

    # 按主机历史
    did = "dev-sql-1"
    dev_msgs = [{"role": "user", "content": "远程问题"}, {"role": "assistant", "content": "远程回答"}]
    state.set_history(dev_msgs, device_id=did)
    state.reset_caches()
    dpath = state._device_history_path(did)
    check("按主机历史独立写入 device_history 并同步 SQLite",
          dpath.exists() and state.get_history(device_id=did) == dev_msgs
          and storage.load_history(dpath, state._history_file_sig(did)) == dev_msgs)
    dpath.write_text(json.dumps(dev_msgs + [{"role": "user", "content": "追加"}], ensure_ascii=False),
                     encoding="utf-8")
    state.reset_caches()
    check("外部修改 device_history 文件后重新导入", len(state.get_history(device_id=did)) == 3)

    # 审计日志 SQLite 索引
    audit.clear_events()
    for i in range(6):
        audit.log_event("remote_call", device_id="dev-sql", method="run_json", ok=True, seq=i)
    db_events = storage.audit_load_events(audit._audit_paths(), audit._file_sigs())
    api_events = audit.query_events(limit=20, device_id="dev-sql").get("entries") or []
    check("审计日志写入后 SQLite 索引与 query_events 结果一致（最新在前）",
          len(db_events) == 6 and [e.get("seq") for e in db_events] == [5, 4, 3, 2, 1, 0]
          and [e.get("seq") for e in api_events] == [5, 4, 3, 2, 1, 0],
          str([e.get("seq") for e in db_events]))
    for i in range(6, 10):
        audit.log_event("remote_call", device_id="dev-sql", method="run_json", ok=True, seq=i)
    db_events2 = storage.audit_load_events(audit._audit_paths(), audit._file_sigs())
    check("审计日志追加后 SQLite 增量同步保持顺序与总数",
          len(db_events2) == 10 and db_events2[0].get("seq") == 9 and db_events2[-1].get("seq") == 0,
          str([e.get("seq") for e in db_events2])[:120])
    text = audit.AUDIT_PATH.read_text(encoding="utf-8")
    lines = text.splitlines()
    rec = json.loads(lines[0])
    rec["event"] = "tampered_sql"
    lines[0] = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
    audit.AUDIT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    db_events3 = storage.audit_load_events(audit._audit_paths(), audit._file_sigs())
    check("直接改写审计日志文件后 SQLite 索引重建并反映改动",
          db_events3[-1].get("event") == "tampered_sql" and audit.verify_chain().get("broken", 0) >= 1,
          str(db_events3[-1])[:120])

    # 备份包含 SQLite / 锚点 / 密钥；还原后重建索引并返回 audit_integrity
    audit.clear_events()
    audit.log_event("remote_call", device_id="dev-sql", method="ping", ok=True)
    audit.create_anchor("backup-anchor")
    info = data_backup.create_backup(label="sqlite")
    with zipfile.ZipFile(data_backup.DATA_BACKUP_DIR / info["name"]) as zf:
        names = set(zf.namelist())
    check("数据备份包含 itexe.db / audit_anchors 锚点 / remote_audit_chain_key.dat / remote_audit_chain.json",
          {"itexe.db", "remote_audit_chain_key.dat", "remote_audit_chain.json"} <= names
          and any(n.startswith("audit_anchors/anchor-") for n in names), str(sorted(names))[:200])
    res = data_backup.restore_backup(info["name"])
    check("还原后按镜像重建 SQLite 并返回 audit_integrity（HMAC 链校验通过）",
          (res.get("storage") or {}).get("storage") == "sqlite"
          and (res.get("audit_integrity") or {}).get("ok") is True
          and (res.get("audit_integrity") or {}).get("checked", 0) >= 1, str(res)[:260])


def main():
    try:
        test_release_metadata()
        test_data_backup()
        test_data_backup_enhancements()
        test_schema_migration()
        test_audit_chain()
        test_http_apis()
        test_sqlite_storage()
        print(f"\n数据可靠性与发布元数据测试全部通过：{passed} 项检查")
    finally:
        if not os.environ.get("ITEXE_KEEP_TEST_DATA"):
            shutil.rmtree(DATA_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
