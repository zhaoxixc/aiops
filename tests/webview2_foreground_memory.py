"""Measure foreground memory across several full-resolution image conversations."""
from __future__ import annotations

import argparse
import base64
import json
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

import exe_test as native
from webview2_memory_test import memory_sample
from webview2_test import ROOT, attach, free_port, start_host, wait_for


def make_image(path: Path, number: int):
    with Image.new("RGB", (3840, 2160), (17 + number * 7, 81, 102)) as img:
        draw = ImageDraw.Draw(img)
        for offset in range(0, 3840, 48):
            draw.rectangle((offset, 0, offset + 22, 2160), fill=(number * 13 % 256, offset % 256, 210))
        draw.text((120, 120), f"Full resolution test {number}", fill="white")
        img.save(path)


def run(optimized: bool):
    with tempfile.TemporaryDirectory(prefix="itexe_active_memory_", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        data = root / "data"
        data.mkdir()
        (data / "config.json").write_text('{"llm":{"base_url":"http://mock.local","model":"memory-test"}}', encoding="utf-8")
        pictures = []
        for index in range(12):
            file = root / f"image-{index}.png"
            make_image(file, index)
            pictures.append(file)
        metrics = root / "startup.json"
        port = free_port()
        host = start_host(data, port, metrics)
        try:
            with sync_playwright() as pw:
                browser = attach(pw, port)
                assert wait_for(metrics.exists, 35)
                page = browser.contexts[0].pages[0]
                page.on("dialog", lambda dialog: dialog.accept())
                expect(page.locator(".check-item")).to_have_count(10)
                time.sleep(3)
                result = {"initial": memory_sample(host.pid), "rounds": []}
                print("initial", {k: v for k, v in result['initial'].items() if k != 'processes'}, flush=True)
                response_images = []
                for image in pictures[6:]:
                    response_images.append("data:image/png;base64," + base64.b64encode(image.read_bytes()).decode("ascii"))
                round_index = 0

                def respond(route):
                    sent = route.request.post_data_json["images"]
                    expected = ["data:image/png;base64," + base64.b64encode(pictures[round_index * 2 + i].read_bytes()).decode("ascii") for i in range(2)]
                    assert sent == expected, "the model must receive the untouched full-size images"
                    events = [{"type": "image", "source": "screenshot", "name": f"test-{i}", "data": response_images[i]}
                              for i in range(round_index * 2, round_index * 2 + 2)]
                    events += [{"type": "final", "content": "## 图像检查完成\n**原图和缩略图测试**"}, {"type": "done"}]
                    body = "".join("event: " + event["type"] + "\ndata: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events)
                    route.fulfill(status=200, content_type="text/event-stream", body=body)

                page.route("**/api/chat", respond)
                for round_index in range(3):
                    page.locator("#fileInput").set_input_files([str(pictures[round_index * 2]), str(pictures[round_index * 2 + 1])])
                    expect(page.locator("#attachStrip img")).to_have_count(2)
                    page.locator("#input").fill(f"图像测试 {round_index + 1}")
                    start = time.perf_counter()
                    page.locator("#btnSend").click()
                    expect(page.locator(".msg.assistant .md h2")).to_have_count(round_index + 1)
                    expect(page.locator("#btnSend")).to_be_enabled()
                    imgs = page.locator("#feed .user-images img, #feed .image-card img")
                    expect(imgs).to_have_count((round_index + 1) * 4)
                    assert wait_for(lambda: imgs.evaluate_all("imgs => imgs.every(img => img.complete && img.naturalWidth > 0)"), 15)
                    ready_ms = round((time.perf_counter() - start) * 1000)
                    if optimized:
                        assert imgs.evaluate_all("imgs => imgs.every(img => img.naturalWidth <= 1200 && img.naturalHeight <= 800)")
                    time.sleep(3)
                    row = {"response_ms": ready_ms, **memory_sample(host.pid)}
                    print("round", round_index + 1, {k: v for k, v in row.items() if k != 'processes'}, flush=True)
                    result["rounds"].append(row)

                start = time.perf_counter()
                page.locator("#feed .image-card img").last.click()
                preview = page.locator("#imagePreview img")
                if optimized:
                    expect(page.locator("#showOriginalImage")).to_be_visible()
                    assert preview.evaluate("img => img.naturalWidth") < 3840
                    result["fitted_preview"] = memory_sample(host.pid)
                    page.locator("#closeImagePreview").click()
                    time.sleep(3)
                    result["fitted_preview_closed"] = memory_sample(host.pid)
                    start = time.perf_counter()
                    page.locator("#feed .image-card img").last.click()
                    expect(page.locator("#showOriginalImage")).to_be_visible()
                    page.locator("#showOriginalImage").click()
                assert wait_for(lambda: preview.evaluate("img => img.naturalWidth === 3840"), 15)
                expect(preview).to_be_visible()
                result["full_preview_ms"] = round((time.perf_counter() - start) * 1000)
                result["full_preview"] = memory_sample(host.pid)
                page.locator("#closeImagePreview").click()
                page.locator("#btnClear").click()
                expect(page.locator(".welcome")).to_be_visible()
                time.sleep(3)
                result["cleared"] = memory_sample(host.pid)
                print("cleared", {k: v for k, v in result['cleared'].items() if k != 'processes'}, flush=True)
                page.evaluate("window.chrome.webview.postMessage({type:'exit'})")
                host.wait(timeout=15)
                return result
        finally:
            native.kill_tree(host)


def run_text():
    with tempfile.TemporaryDirectory(prefix="itexe_text_memory_", ignore_cleanup_errors=True) as directory:
        folder = Path(directory)
        (folder / "config.json").write_text('{"llm":{"base_url":"http://mock.local","model":"text-memory"}}', encoding="utf-8")
        port = free_port()
        metrics = folder / "startup.json"
        host = start_host(folder, port, metrics)
        try:
            with sync_playwright() as pw:
                browser = attach(pw, port)
                assert wait_for(metrics.exists, 35)
                page = browser.contexts[0].pages[0]
                markdown = "\n\n".join(f"## 检查结果 {i}\n**设备状态** 正常。\n\n| 项目 | 结果 |\n| --- | --- |\n| 驱动 | 正常 |\n| 网络 | 正常 |\n\n```powershell\nGet-Date\n```" for i in range(1, 81))
                events = [{"type": "assistant_delta", "text": markdown[i:i+16]} for i in range(0, len(markdown), 16)]
                events += [{"type": "final", "content": markdown}, {"type": "done"}]
                body = "".join("event: " + event["type"] + "\ndata: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events)
                page.route("**/api/chat", lambda route: route.fulfill(status=200, content_type="text/event-stream", body=body))
                time.sleep(2)
                result = {"initial": memory_sample(host.pid), "rounds": []}
                for i in range(5):
                    page.locator("#input").fill(f"文本压力测试 {i + 1}")
                    page.locator("#btnSend").click()
                    expect(page.locator(".msg.assistant .md h2")).to_have_count((i + 1) * 80)
                    expect(page.locator("#btnSend")).to_be_enabled()
                    time.sleep(1)
                    row = memory_sample(host.pid)
                    result["rounds"].append(row)
                    print(i + 1, {k: v for k, v in row.items() if k != "processes"}, flush=True)
                # Scroll back to an early table, then restore the last answer.
                first = page.locator(".msg.assistant .md h2").first
                first.scroll_into_view_if_needed()
                expect(first).to_be_in_viewport()
                expect(first).to_have_text("检查结果 1")
                last = page.locator(".msg.assistant .md h2").last
                last.scroll_into_view_if_needed()
                expect(last).to_be_in_viewport()
                expect(last).to_have_text("检查结果 80")
                page.evaluate("window.chrome.webview.postMessage({type:'exit'})")
                host.wait(timeout=15)
                return result
        finally:
            native.kill_tree(host)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", choices=("v2.0.1", "v2.0.2"))
    parser.add_argument("--text", action="store_true")
    args = parser.parse_args()
    result = run_text() if args.text else run(args.label == "v2.0.2")
    name = "foreground-text-memory" if args.text else "foreground-memory"
    path = ROOT / "build" / f"{name}-{args.label}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
