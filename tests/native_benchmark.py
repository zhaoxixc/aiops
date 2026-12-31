"""Compare production native manager startup, restore and resident memory."""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

import exe_test as native
from webview2_test import wait_for
from webview2_memory_test import memory_sample
from webview2_benchmark import restore_time

ROOT=Path(__file__).resolve().parent.parent
HOST=ROOT/"dist"/"原生管理端"/"Windows AI助手-管理端.exe"
OLD_HOST=ROOT/"dist"/"WebView2管理端"/"Windows AI助手-管理端.exe"


def run():
    results={"WebView2-v2.0.2":[],"Native-v3.0":[]}
    for i in range(3):
        order=[("WebView2-v2.0.2",OLD_HOST),("Native-v3.0",HOST)]
        if i%2:order.reverse()
        for label,exe in order:
            with tempfile.TemporaryDirectory(prefix="itexe_native_benchmark_",ignore_cleanup_errors=True) as directory:
                folder=Path(directory);metrics=folder/"startup.json";env=os.environ.copy();env.update(ITEXE_DATA_DIR=str(folder),ITEXE_ALLOW_MULTI="1",ITEXE_STARTUP_LOG=str(metrics))
                begin=time.perf_counter();host=subprocess.Popen([str(exe),"--allow-multi"],env=env,cwd=exe.parent)
                try:
                    assert wait_for(metrics.exists,35);ready_ms=round((time.perf_counter()-begin)*1000);details=json.loads(metrics.read_text())
                    if label.startswith("Native"):assert details["d2d_frames"]>0
                    window=native.wait_window(lambda title,w,h:title=="Windows AI助手-管理端",10,host.pid);assert window;time.sleep(.5)
                    restore=restore_time(window[0]);time.sleep(.5);memory=memory_sample(host.pid)
                    row={"ready_ms":ready_ms,"restore_ms":restore,"backend_ms":details["backend_ms"],**memory};results[label].append(row);print(label,i+1,{k:v for k,v in row.items() if k!="processes"},flush=True)
                finally:native.kill_tree(host);time.sleep(.35)
    summary={"samples":results,"medians":{label:{key:statistics.median(r[key] for r in rows) for key in ("ready_ms","restore_ms","working_set_mib","private_working_set_mib")} for label,rows in results.items()}}
    (ROOT/"build"/"native-benchmark.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8");print(summary["medians"])


if __name__=="__main__":run()
