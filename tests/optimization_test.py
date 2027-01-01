"""Focused regressions for portable image history and responsive desktop startup."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def pump(root, condition, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if condition():
            return True
        time.sleep(0.02)
    return False


def main():
    with tempfile.TemporaryDirectory(prefix="itexe_optimization_") as directory:
        os.environ["ITEXE_DATA_DIR"] = directory
        from app import llm, state
        from app.desktop import agent as desktop_agent, controller, theme
        from app.desktop.theme import cancel_window_timers

        image = "data:image/png;base64," + "A" * 2_000_000
        messages = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": image, "detail": "low"}}]},
                    {"role": "assistant", "content": "ok"}]
        state.HISTORY_PATH.write_text(json.dumps(messages), encoding="utf-8")
        compact = state.get_history(compact=True)
        assert state.HISTORY_PATH.stat().st_size < 1000
        assert state.get_history() == messages
        assert state.set_history(compact) == compact
        assert len(list(state.HISTORY_IMAGES.glob("*.url"))) == 1
        config = {"llm": {"base_url": "http://127.0.0.1/v1", "model": "mock", "context_window": 2048}}
        _, payload, _ = llm._build_payload(config, compact)
        assert payload["messages"] == messages
        # A reference outside the context must never be opened, even if its attachment is unavailable.
        old_file = next(state.HISTORY_IMAGES.glob("*.url"))
        old_file.unlink()
        newer = [{"role": "user", "content": "中" * 1800}]
        _, payload, _ = llm._build_payload(config, compact + newer, max_tokens=256)
        assert payload["messages"] == newer
        state.set_history(messages)
        state.reset_history()
        assert state.get_history() == [] and not list(state.HISTORY_IMAGES.glob("*.url"))
        print("PASS: legacy migration, deduplication, context hydration, reset")

        # 历史缓存 + 文件签名失效检测 + 紧凑原子写入 + 内容未变跳过写盘
        writes = []
        original_save_history_locked = state._save_history_locked

        def counting_save(history):
            writes.append(len(history))
            original_save_history_locked(history)

        with patch.object(state, "_save_history_locked", counting_save):
            state.reset_history()
            after_reset = len(writes)
            small = [{"role": "user", "content": "缓存测试"}]
            returned = state.set_history(small)
            assert len(writes) == after_reset + 1 and returned == small
            raw = state.HISTORY_PATH.read_text(encoding="utf-8")
            assert raw == '[{"role":"user","content":"缓存测试"}]', raw
            assert not list(state.DATA_DIR.glob("history.json.*.tmp"))
            # 相同内容（新列表对象）再次写入：命中缓存，跳过写盘
            state.set_history([{"role": "user", "content": "缓存测试"}])
            assert len(writes) == after_reset + 1, writes
            assert state.get_history() == small
            assert len(writes) == after_reset + 1
            # 外部直接改写文件后签名失效：重新读取并更新缓存；随后相同内容写入不再落盘
            external = [{"role": "user", "content": "外部修改"}]
            state.HISTORY_PATH.write_text(json.dumps(external, ensure_ascii=False), encoding="utf-8")
            assert state.get_history() == external
            assert state.set_history([{"role": "user", "content": "外部修改"}]) == external
            assert len(writes) == after_reset + 1, writes
        state.reset_history()
        print("PASS: history cache, file signature invalidation, compact atomic write and unchanged-skip")

        root = controller.tk.Tk()
        root.withdraw()
        root.attributes("-alpha", 0.0)
        # GitHub Windows Runner 桌面分辨率可能较小（如 1024x768），Tk 默认 maxsize 会限制在屏幕尺寸；
        # 放宽上限并按布局阈值动态选择宽屏/窄屏宽度，避免环境差异导致非紧凑分支被压缩。
        root.maxsize(max(4096, root.winfo_screenwidth()), max(3000, root.winfo_screenheight()))
        with patch.object(controller.ControllerApp, "_init_tray"), patch.object(controller.ControllerApp, "_init_load"), patch.object(controller.ControllerApp, "_schedule_polls"):
            app = controller.ControllerApp(root)
            threshold = app._left_width + app._right_width + round(560 * app._layout_scale)
            wide_width = threshold + 80
            narrow_width = max(480, threshold - 80)
            root.geometry("%dx720" % wide_width)
            root.update()
            width = app.main_frame.winfo_width()
            app.toggle_right_panel()
            root.update()
            assert app.main_frame.winfo_width() - width == app._right_width
            app.toggle_right_panel()
            app.toggle_left_panel()
            root.update()
            assert app.main_frame.winfo_width() - width == app._left_width
            app.toggle_left_panel()
            root.geometry("%dx640" % narrow_width)
            root.update()
            assert not app.right_visible and app.left_visible
            app.toggle_right_panel()
            root.update()
            assert app.right_visible and not app.left_visible
            app.toggle_right_panel()
            assert app.left_visible and not app.right_visible
            pump(root, lambda: False, timeout=0.25)
            with patch.object(theme, "repaint_window", wraps=theme.repaint_window) as repaint:
                root.iconify()
                assert pump(root, lambda: str(root.state()) == "iconic")
                root.deiconify()
                assert pump(root, lambda: repaint.call_count == 1)
                pump(root, lambda: False, timeout=0.25)
                assert repaint.call_count == 1
                root.event_generate("<FocusIn>")
                pump(root, lambda: False, timeout=0.25)
                assert repaint.call_count == 1
                root.withdraw()
                root.update()
                app.restore_from_tray()
                assert pump(root, lambda: repaint.call_count == 2)
                pump(root, lambda: False, timeout=0.25)
                assert repaint.call_count == 2
            with patch.object(app, "refresh_fixes") as rf, patch.object(app, "refresh_devices") as rd:
                app.devices = [{"id": "local"}]
                app._polls_paused = True
                root.withdraw()
                root.update()
                assert app._polls_should_pause() is True
                app.restore_from_tray()
                assert app._polls_paused is False
                rf.assert_called_once_with(force=True)
                rd.assert_called_once_with(True)
                app.devices = []
            cancel_window_timers(root)
            root.destroy()
        print("PASS: responsive layout; one repaint per minimize/tray restoration, none on focus")

        # Tk 隐藏（withdrawn / iconic）时暂停设备与方案轮询，恢复后立即补一次刷新
        from types import SimpleNamespace

        class FakeRoot:
            def __init__(self, name):
                self.state_name = name
                self.calls = []

            def state(self):
                return self.state_name

            def after(self, ms, fn):
                self.calls.append((ms, fn))

        fake_root = FakeRoot("withdrawn")
        ref_calls = []
        fake = SimpleNamespace(root=fake_root, _closing=False, _polls_paused=False, devices=[{"id": "dev-1"}],
                               refresh_fixes=lambda force=False: ref_calls.append(("fixes", force)),
                               refresh_devices=lambda ping=False: ref_calls.append(("devices", ping)))
        fake._polls_should_pause = lambda: controller.ControllerApp._polls_should_pause(fake)
        controller.ControllerApp._schedule_polls(fake)
        poll_fixes = next(fn for ms, fn in fake_root.calls if ms == 2500)
        poll_devices = next(fn for ms, fn in fake_root.calls if ms == 5000)
        assert fake._polls_should_pause() is True
        poll_fixes()
        poll_devices()
        assert ref_calls == [] and fake._polls_paused is True
        assert sum(1 for ms, _fn in fake_root.calls if ms == 2500) == 2
        assert sum(1 for ms, _fn in fake_root.calls if ms == 5000) == 2
        fake_root.state_name = "iconic"
        next(fn for ms, fn in reversed(fake_root.calls) if ms == 2500)()
        assert ref_calls == []
        fake_root.state_name = "normal"
        next(fn for ms, fn in reversed(fake_root.calls) if ms == 2500)()
        assert ref_calls == [("fixes", True)] and fake._polls_paused is False
        next(fn for ms, fn in reversed(fake_root.calls) if ms == 5000)()
        assert ref_calls == [("fixes", True), ("devices", True)]
        print("PASS: Tk polls pause while withdrawn/iconic and resume with one refresh")

        root = controller.tk.Tk()
        root.withdraw()
        root.attributes("-alpha", 0.0)
        root.tk.call("tk", "scaling", 2.0)
        with patch.object(controller.ControllerApp, "_init_tray"), patch.object(controller.ControllerApp, "_init_load"), patch.object(controller.ControllerApp, "_schedule_polls"):
            app = controller.ControllerApp(root)
            root.geometry("1280x720")
            root.update()
            assert app._left_width >= 390 and not app.right_visible
            brand = app.sidebar.winfo_children()[0]
            title_frame = next(w for w in brand.winfo_children() if isinstance(w, controller.tk.Frame))
            assert title_frame.winfo_width() >= title_frame.winfo_reqwidth()
            assert app.btn_send.winfo_width() >= app.btn_send.winfo_reqwidth()
            cancel_window_timers(root)
            root.destroy()
        print("PASS: simulated 150% DPI preserves brand and input controls")

        root = controller.tk.Tk()
        root.withdraw()
        root.attributes("-alpha", 0.0)
        root.tk.call("tk", "scaling", 4 / 3)
        started = threading.Event()
        release = threading.Event()
        original_create = desktop_agent.AgentApp._create_core

        def delayed(app):
            started.set()
            assert release.wait(5)
            return original_create(app)

        with patch.object(desktop_agent.AgentApp, "_init_tray"), patch.object(desktop_agent.AgentApp, "_create_core", delayed), patch.object(desktop_agent.AgentCore, "start"), patch.object(desktop_agent.AgentCore, "stop"), patch.object(desktop_agent, "get_ips", return_value=[f"192.0.2.{i}" for i in range(1, 6)]):
            app = desktop_agent.AgentApp(root, 28900, "ABCD-1234-EF56", mac="00:11:22:33:44:55")
            try:
                assert started.wait(1) and app.core is None and not hasattr(app, "code_lbl")
                assert str(root.state()) == "withdrawn"
                release.set()
                assert pump(root, lambda: app.core is not None and hasattr(app, "code_lbl"))
                assert str(root.state()) == "normal"
                assert app.code_lbl.cget("text") == "ABCD-1234-EF56"
                root.geometry("620x540")
                root.update()
                buttons = []

                def collect(widget):
                    if isinstance(widget, desktop_agent.PillButton):
                        buttons.append(widget)
                    for child in widget.winfo_children():
                        collect(child)

                collect(root)
                exit_button = next(b for b in buttons if b._text == "退出")
                assert exit_button.winfo_ismapped()
                assert exit_button.winfo_rooty() + exit_button.winfo_height() <= root.winfo_rooty() + root.winfo_height()
                assert len(app._addr_labels) == 5 and not hasattr(app, "addr_scroll")
                _rows = app.addr_rows.winfo_children()
                assert all(w.winfo_ismapped() for w in _rows)
                assert _rows[-1].winfo_rooty() + _rows[-1].winfo_height() <= app.addr_rows.winfo_rooty() + app.addr_rows.winfo_height() + 1
            finally:
                release.set()
                app.on_close()
        print("PASS: client stays hidden during initialization and displays completed UI")


if __name__ == "__main__":
    main()
