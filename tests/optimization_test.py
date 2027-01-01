"""Focused regressions for portable image history and responsive client startup."""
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
        old_file = next(state.HISTORY_IMAGES.glob("*.url"))
        old_file.unlink()
        newer = [{"role": "user", "content": "中" * 1800}]
        _, payload, _ = llm._build_payload(config, compact + newer, max_tokens=256)
        assert payload["messages"] == newer
        state.set_history(messages)
        state.reset_history()
        assert state.get_history() == [] and not list(state.HISTORY_IMAGES.glob("*.url"))
        print("PASS: legacy migration, deduplication, context hydration, reset")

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
            state.set_history([{"role": "user", "content": "缓存测试"}])
            assert len(writes) == after_reset + 1, writes
            assert state.get_history() == small
            external = [{"role": "user", "content": "外部修改"}]
            state.HISTORY_PATH.write_text(json.dumps(external, ensure_ascii=False), encoding="utf-8")
            assert state.get_history() == external
            assert state.set_history([{"role": "user", "content": "外部修改"}]) == external
            assert len(writes) == after_reset + 1, writes
        state.reset_history()
        print("PASS: history cache, file signature invalidation, compact atomic write and unchanged-skip")

        import tkinter as tk
        from app.desktop import agent as desktop_agent
        from app.desktop.theme import cancel_window_timers

        root = tk.Tk()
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
        try:
            cancel_window_timers(root)
            root.destroy()
        except Exception:  # noqa: BLE001
            pass
        print("PASS: client stays hidden during initialization and displays completed UI")


if __name__ == "__main__":
    main()
