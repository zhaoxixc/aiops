"""视觉回归截图比对工具（v3.0.58 第 7 项：125% / 150% 缩放与多显示器场景）。

用法：
  python tools/visual_regression.py compare --candidate build/native-dialog-previews --baseline tests/visual_baselines
  python tools/visual_regression.py compare --candidate build/native-dialog-previews --baseline tests/visual_baselines --update
  python tools/visual_regression.py compare --candidate build/native-dialog-previews --baseline tests/visual_baselines --only maintenance.png --only visual-scale/maintenance-125.png

比对规则（容忍抗锯齿 / 字体光栅化的极小差异）：
  - 两张图尺寸必须一致，尺寸不一致直接判失败；
  - 逐像素比较 RGB 三通道，任一通道差值 > tolerance（默认 12）记为差异像素；
  - 差异像素占比 <= max_ratio（默认 0.005，即 0.5%）视为通过；
  - 失败时在 --report-dir（默认 build/visual-diff）输出差异高亮图（红色标注差异像素）与 JSON 报告；
  - --update 时把候选截图复制为基线（仅用于首次建立基线或确认 UI 改动后更新）；
  - --mask REL=x,y,w,h（可重复，REL 为截图相对路径或 * 代表全部）忽略动态区域（如备份时间戳），
    坐标可为像素或百分比（如 40%,20%,30%,10%）；被掩码区域不计入差异统计；
  - 基线目录下的 masks.json（{相对路径: ["x,y,w,h", ...]}）会在 compare_dirs 时自动生效，用于屏蔽带时间戳等动态区域。

零第三方依赖：仅使用 Pillow（项目已用于测试截图解码）。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

try:
    from PIL import Image, ImageChops
except Exception as exc:  # pragma: no cover - Pillow 缺失时给出清晰错误
    Image = None
    ImageChops = None
    _PIL_ERROR = exc
else:
    _PIL_ERROR = None

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASELINE = ROOT / "tests" / "visual_baselines"
DEFAULT_REPORT_DIR = ROOT / "build" / "visual-diff"
DEFAULT_TOLERANCE = 12
DEFAULT_MAX_RATIO = 0.005


def _require_pil():
    if Image is None or ImageChops is None:
        raise RuntimeError(f"视觉回归需要 Pillow（PIL）：{_PIL_ERROR}")


def _open_rgb(path: Path):
    _require_pil()
    with Image.open(path) as im:
        return im.convert("RGB")


def parse_mask(spec, width: int, height: int):
    """把 'x,y,w,h'（像素或带 % 的百分比）解析并裁剪为图像内的 (x, y, w, h) 像素矩形；无效返回 None。"""
    try:
        if isinstance(spec, (tuple, list)):
            parts = list(spec)
        else:
            parts = [p.strip() for p in str(spec or "").split(",")]
        if len(parts) != 4:
            return None
        vals = []
        for i, raw in enumerate(parts):
            text_v = str(raw).strip()
            if text_v.endswith("%"):
                base = width if i in (0, 2) else height
                vals.append(int(round(float(text_v[:-1]) / 100.0 * base)))
            else:
                vals.append(int(round(float(text_v))))
        x, y, w, h = vals
        x = max(0, min(width, x))
        y = max(0, min(height, y))
        w = max(0, min(width - x, w))
        h = max(0, min(height - y, h))
        if w <= 0 or h <= 0:
            return None
        return (x, y, w, h)
    except Exception:  # noqa: BLE001
        return None


def compare_images(candidate, baseline, tolerance: int = DEFAULT_TOLERANCE,
                   max_ratio: float = DEFAULT_MAX_RATIO, diff_path=None, masks=None) -> dict:
    """比较两张截图，返回比对结果字典（ok / diff_pixels / diff_ratio / max_diff / reason）。"""
    _require_pil()
    cand_path = Path(candidate)
    base_path = Path(baseline)
    result = {
        "ok": False, "candidate": str(cand_path), "baseline": str(base_path),
        "width": 0, "height": 0, "total_pixels": 0, "diff_pixels": 0,
        "diff_ratio": 0.0, "max_diff": 0, "mean_diff": 0.0,
        "tolerance": int(tolerance), "max_ratio": float(max_ratio),
        "reason": "", "diff_image": "", "masked_pixels": 0, "masks": [],
    }
    if not cand_path.is_file():
        result["reason"] = "缺少候选截图"
        return result
    if not base_path.is_file():
        result["reason"] = "缺少基线截图"
        return result
    try:
        a = _open_rgb(cand_path)
        b = _open_rgb(base_path)
    except Exception as exc:  # noqa: BLE001
        result["reason"] = f"读取截图失败：{exc}"
        return result
    result["width"], result["height"] = a.size
    if a.size != b.size:
        result["reason"] = f"尺寸不一致：候选 {a.size[0]}x{a.size[1]} / 基线 {b.size[0]}x{b.size[1]}"
        a.close()
        b.close()
        return result
    total = a.size[0] * a.size[1]
    result["total_pixels"] = total
    if total <= 0:
        result["reason"] = "空图片"
        a.close()
        b.close()
        return result
    diff = ImageChops.difference(a, b)
    r, g, bl = diff.split()
    max_band = ImageChops.lighter(ImageChops.lighter(r, g), bl)
    extrema = max_band.getextrema()
    result["max_diff"] = int(extrema[1]) if extrema else 0
    hist = max_band.histogram()
    mean_sum = 0
    for value, count in enumerate(hist):
        if count:
            mean_sum += value * count
    result["mean_diff"] = round(mean_sum / float(total), 4)
    cut = int(tolerance)
    mask = max_band.point(lambda v, _cut=cut: 255 if v > _cut else 0)
    effective_total = total
    if masks:
        try:
            from PIL import ImageDraw
            covered = Image.new("L", a.size, 0)
            cover_draw = ImageDraw.Draw(covered)
            fill_draw = ImageDraw.Draw(mask)
            for spec in masks:
                rect = parse_mask(spec, a.size[0], a.size[1])
                if rect is None:
                    result["masks"].append({"spec": str(spec), "applied": False})
                    continue
                mx, my, mw, mh = rect
                fill_draw.rectangle([mx, my, mx + mw - 1, my + mh - 1], fill=0)
                cover_draw.rectangle([mx, my, mx + mw - 1, my + mh - 1], fill=255)
                result["masks"].append({"spec": str(spec), "applied": True, "rect": [mx, my, mw, mh]})
            result["masked_pixels"] = int(covered.histogram()[255])
            effective_total = max(1, total - result["masked_pixels"])
            covered.close()
        except Exception:  # noqa: BLE001
            pass
    diff_pixels = int(mask.histogram()[255])
    result["diff_pixels"] = diff_pixels
    result["diff_ratio"] = round(diff_pixels / float(effective_total), 6)
    ok = result["diff_ratio"] <= float(max_ratio)
    result["ok"] = ok
    if ok:
        result["reason"] = "一致" if diff_pixels == 0 else f"在容忍范围内（差异 {result['diff_ratio'] * 100:.3f}%）"
        if result["masked_pixels"]:
            result["reason"] += f"（已忽略掩码区域 {result['masked_pixels']} 像素）"
    else:
        result["reason"] = (f"差异超出阈值：差异像素 {diff_pixels}/{effective_total}（{result['diff_ratio'] * 100:.3f}%），"
                            f"允许 <= {float(max_ratio) * 100:.3f}%，最大通道差 {result['max_diff']}")
    if diff_path is not None and diff_pixels > 0:
        out = Path(diff_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        faded = Image.blend(b, Image.new("RGB", b.size, (255, 255, 255)), 0.45)
        red = Image.new("RGB", b.size, (230, 30, 30))
        marked = Image.composite(red, faded, mask)
        # 用 3x3 膨胀让细小差异更醒目
        try:
            from PIL import ImageFilter
            marked = Image.composite(red, Image.composite(marked, faded, mask), mask.filter(ImageFilter.MaxFilter(3)))
        except Exception:  # noqa: BLE001
            pass
        marked.save(out, "PNG")
        result["diff_image"] = str(out)
    a.close()
    b.close()
    diff.close()
    return result


def _rel_pngs(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.png") if p.is_file())


def _normalize_masks(masks) -> dict:
    """把掩码配置归一化为 {相对路径或 *: [spec, ...]}（支持 dict、'rel=spec' 字符串列表或 (rel, spec) 元组列表）。"""
    out: dict = {}
    if not masks:
        return out
    if isinstance(masks, dict):
        for rel, specs in masks.items():
            key = str(rel).replace("\\", "/").lstrip("./") or "*"
            items = specs if isinstance(specs, (list, tuple)) and not (len(specs) == 4 and all(isinstance(x, (int, float)) for x in specs)) else [specs]
            for spec in items:
                if isinstance(spec, (list, tuple)) and len(spec) == 4:
                    out.setdefault(key, []).append(",".join(str(x) for x in spec))
                elif str(spec).strip():
                    out.setdefault(key, []).append(str(spec).strip())
        return out
    for item in masks:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            rel, spec = item
            key = str(rel or "*").replace("\\", "/").lstrip("./") or "*"
            if isinstance(spec, (list, tuple)) and len(spec) == 4:
                out.setdefault(key, []).append(",".join(str(x) for x in spec))
            else:
                out.setdefault(key, []).append(str(spec))
            continue
        raw = str(item or "").strip()
        if not raw:
            continue
        if "=" in raw:
            rel, spec = raw.split("=", 1)
            key = rel.strip().replace("\\", "/").lstrip("./") or "*"
            out.setdefault(key, []).append(spec.strip())
        else:
            out.setdefault("*", []).append(raw)
    return out


def load_masks_config(baseline_root) -> dict:
    """读取基线目录下的 masks.json（{相对路径: [矩形说明, ...]}）；不存在或格式错误时返回空字典。"""
    path = Path(baseline_root) / "masks.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def compare_dirs(candidate_dir, baseline_dir, tolerance: int = DEFAULT_TOLERANCE,
                 max_ratio: float = DEFAULT_MAX_RATIO, report_dir=None,
                 update: bool = False, only=None, masks=None) -> dict:
    """按基线目录中的全部 PNG 逐张比对（或 --update 时复制候选为基线）；masks 支持按路径忽略动态区域。"""
    _require_pil()
    cand_root = Path(candidate_dir)
    base_root = Path(baseline_dir)
    report_path = Path(report_dir) if report_dir else DEFAULT_REPORT_DIR
    mask_map = _normalize_masks(load_masks_config(base_root))
    for key, specs in _normalize_masks(masks).items():
        mask_map.setdefault(key, []).extend(specs)
    only_set = None
    if only:
        only_set = {str(x).replace("\\", "/").lstrip("./") for x in only if str(x).strip()}
    report = {"ok": True, "mode": "update" if update else "compare",
              "candidate_dir": str(cand_root), "baseline_dir": str(base_root),
              "tolerance": int(tolerance), "max_ratio": float(max_ratio),
              "results": [], "missing": [], "updated": [], "skipped": [],
              "masks": {k: list(v) for k, v in mask_map.items()}}

    if update:
        names = _rel_pngs(cand_root)
        if only_set is not None:
            names = [n for n in names if n in only_set]
        if not names:
            report["ok"] = False
            report["error"] = f"候选目录没有可更新的 PNG：{cand_root}"
            return report
        for rel in names:
            src = cand_root / rel
            dst = base_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            report["updated"].append(rel)
        return report

    baseline_names = _rel_pngs(base_root)
    if only_set is not None:
        baseline_names = [n for n in baseline_names if n in only_set]
    if not baseline_names:
        report["ok"] = False
        report["error"] = f"基线目录没有可比对的 PNG：{base_root}"
        return report
    failed = 0
    for rel in baseline_names:
        cand = cand_root / rel
        base = base_root / rel
        diff_out = report_path / (rel[:-4] + ".diff.png") if rel.lower().endswith(".png") else report_path / (rel + ".diff.png")
        rel_masks = []
        if "*" in mask_map:
            rel_masks.extend(mask_map["*"])
        if rel in mask_map:
            rel_masks.extend(mask_map[rel])
        row = compare_images(cand, base, tolerance=tolerance, max_ratio=max_ratio, diff_path=diff_out,
                             masks=rel_masks or None)
        row["name"] = rel
        if not row["ok"] and row["reason"] == "缺少候选截图":
            report["missing"].append(rel)
        report["results"].append(row)
        if not row["ok"]:
            failed += 1
    # 候选目录里多出的截图（基线未收录）仅记录，不判失败，方便新增探针逐步补基线
    extra = [n for n in _rel_pngs(cand_root) if n not in set(baseline_names)]
    if only_set is not None:
        extra = [n for n in extra if n in only_set]
    report["extra"] = extra
    report["total"] = len(baseline_names)
    report["failed"] = failed
    report["ok"] = failed == 0
    return report


def write_report(report: dict, path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def _print_report(report: dict, verbose: bool = False) -> None:
    mode = report.get("mode", "compare")
    if mode == "update":
        print(f"[visual] 更新基线：{len(report.get('updated') or [])} 张 -> {report.get('baseline_dir')}")
        for rel in report.get("updated") or []:
            print(f"  UPDATED {rel}")
        if not report.get("ok"):
            print(f"[visual] 失败：{report.get('error', '')}")
        return
    total = report.get("total", 0)
    failed = report.get("failed", 0)
    print(f"[visual] 比对 {total} 张截图，通过 {total - failed}，失败 {failed}（tolerance={report.get('tolerance')}，max_ratio={report.get('max_ratio')}）")
    for row in report.get("results") or []:
        if verbose or not row.get("ok"):
            mark = "PASS" if row.get("ok") else "FAIL"
            print(f"  {mark} {row.get('name')}: {row.get('reason')}")
            if not row.get("ok") and row.get("diff_image"):
                print(f"       差异图：{row.get('diff_image')}")
    extra = report.get("extra") or []
    if extra and verbose:
        print(f"  未纳入基线的新截图：{', '.join(extra)}")
    print(f"[visual] {'通过' if report.get('ok') else '存在视觉差异'}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="visual_regression.py", description="视觉回归截图比对（125% / 150% 缩放与多显示器场景）")
    sub = ap.add_subparsers(dest="command")
    for name in ("compare", "update"):
        p = sub.add_parser(name)
        p.add_argument("--candidate", required=True, help="候选截图目录（如 build/native-dialog-previews）")
        p.add_argument("--baseline", default=str(DEFAULT_BASELINE), help="基线截图目录（默认 tests/visual_baselines）")
        p.add_argument("--tolerance", type=int, default=DEFAULT_TOLERANCE, help="单通道差值容忍（默认 12）")
        p.add_argument("--max-ratio", type=float, default=DEFAULT_MAX_RATIO, help="允许差异像素占比（默认 0.005）")
        p.add_argument("--report-dir", default=str(DEFAULT_REPORT_DIR), help="差异高亮图输出目录")
        p.add_argument("--report-json", default="", help="JSON 报告输出路径")
        p.add_argument("--only", action="append", default=None, help="仅比对/更新指定相对路径（可重复）")
        p.add_argument("--mask", action="append", default=None, metavar="REL=x,y,w,h",
                       help="忽略动态区域（可重复；REL 为相对路径或 *；坐标支持像素或百分比）")
        p.add_argument("--verbose", action="store_true")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if not args.command:
        build_parser().print_help()
        return 2
    update = args.command == "update"
    if update and args.report_json == "":
        args.report_json = ""
    try:
        report = compare_dirs(args.candidate, args.baseline, tolerance=args.tolerance,
                              max_ratio=args.max_ratio, report_dir=args.report_dir,
                              update=update, only=args.only, masks=args.mask)
    except Exception as exc:  # noqa: BLE001
        print(f"[visual] 运行失败：{exc}", file=sys.stderr)
        return 2
    if args.report_json:
        write_report(report, args.report_json)
    _print_report(report, verbose=args.verbose)
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
