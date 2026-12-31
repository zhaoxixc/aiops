"""Exercise the native WinForms UI with the real backend and isolated data."""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import exe_test as native
from webview2_test import free_port, wait_for
from webview2_memory_test import memory_sample
from webview2_foreground_memory import make_image

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "dist" / "原生管理端"
HOST = APP / "管理端回归测试.exe"
CLIENT = APP / "Windows AI助手-客户端.exe"


def run(mode):
    with tempfile.TemporaryDirectory(prefix="itexe_native_test_", ignore_cleanup_errors=True) as folder:
        work = Path(folder); data = work / "data"; data.mkdir(); client_data = work / "client-data"; client_data.mkdir()
        procs = []; plan = {"mode": mode, "result": str(work / "result.json"), "progress": str(work / "progress.txt")}
        try:
            if mode == "functional":
                mock_port, agent_port = free_port(), free_port(); code = "NAT3-1234-5678"
                config = {"llm": {"base_url": f"http://127.0.0.1:{mock_port}/v1", "api_key": "", "model": "mock-model", "timeout": 90}}
                (data / "config.json").write_text(json.dumps(config), encoding="utf-8")
                (data / "history.json").write_text(json.dumps([{"role":"user","content":"旧版用户消息"},{"role":"assistant","content":"旧版回复"}],ensure_ascii=False),encoding="utf-8")
                (data / "ui_state.json").write_text('{"active_device":"local","hide_thinking":true}',encoding="utf-8")
                doc = work / "diagnostic.txt"; doc.write_text("测试附件：旧版数据正常", encoding="utf-8")
                png = work / "sample.png"; png.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR5cAAAAASUVORK5CYII="))
                plan.update(address=f"127.0.0.1:{agent_port}",code=code,document=str(doc),image=str(png),client_copy=str(work / "client.exe"),script_copy=str(work / "agent.zip"),report=str(work / "report.md"))
                procs.append(subprocess.Popen([sys.executable,str(ROOT / "tests/mock_llm.py"),str(mock_port)],stdout=subprocess.DEVNULL))
                client_env = os.environ.copy(); client_env["ITEXE_DATA_DIR"]=str(client_data); client_env["ITEXE_AGENT_TEST_AUTO_PAIR"]="1"; client_env["ITEXE_AUTOSTART_DISABLE"]="1"
                procs.append(subprocess.Popen([str(CLIENT),"--no-elevate","--port",str(agent_port),"--code",code],env=client_env,cwd=APP))
                assert native.wait_port(mock_port) and native.wait_port(agent_port)
            elif mode=="stress":
                images=[]
                for i in range(12):
                    p=work/f"image-{i}.png";make_image(p,i);images.append(str(p))
                plan["images"]=images
                from PIL import Image
                webp=work/"preview.webp"
                with Image.open(images[0]) as im:im.save(webp,"WEBP")
                plan["webp"]=str(webp)
            elif mode == "dialogs":
                plan["dialog_dir"] = str(ROOT / "build" / "native-dialog-previews")
            else:
                picture=work/"preview.png";make_image(picture,1);plan.update(visual_image=str(picture),welcome_preview=str(ROOT/"build/native-welcome-layout.png"),chat_preview=str(ROOT/"build/native-chat-layout.png"))
            plan_path=work/"plan.json";plan_path.write_text(json.dumps(plan,ensure_ascii=False),encoding="utf-8")
            env=os.environ.copy();env.update(ITEXE_ALLOW_MULTI="1",ITEXE_DATA_DIR=str(data),ITEXE_STARTUP_LOG=str(work/"startup.json"),ITEXE_NATIVE_TEST_PLAN=str(plan_path),
                                            ITEXE_QUICK_TOOLS_DRY_RUN="1",ITEXE_OPEN_URL_DRY_RUN="1")
            start=time.perf_counter();host=subprocess.Popen([str(HOST),"--allow-multi"],env=env,cwd=APP);procs.append(host)
            assert wait_for((work/"startup.json").exists,35),f"未启动，exit={host.poll()}"
            startup=json.loads((work/"startup.json").read_text());startup["external_ms"]=round((time.perf_counter()-start)*1000);print("startup",startup,flush=True)
            samples=[];phases=[];seen=0;peak=0.0;peak_details={};deadline=time.monotonic()+int(os.environ.get("ITEXE_NATIVE_TEST_TIMEOUT","300"));last_sample=0.0
            while time.monotonic()<deadline:
                if (work/"progress.txt").exists():
                    lines=(work/"progress.txt").read_text(encoding="utf-8-sig",errors="replace").splitlines()
                    for line in lines[seen:]:
                        print(line,flush=True);row=memory_sample(host.pid);phases.append({"phase":line,**row}); print("memory",{k:v for k,v in row.items() if k!="processes"},flush=True)
                    seen=len(lines)
                if host.poll() is None and time.monotonic()-last_sample>.18:
                    row=memory_sample(host.pid)
                    if row.get("working_set_mib",0)>peak:peak=row["working_set_mib"];peak_details=row
                    samples.append({"elapsed_ms":round((time.perf_counter()-start)*1000),"working_set_mib":row.get("working_set_mib"),"private_working_set_mib":row.get("private_working_set_mib")});last_sample=time.monotonic()
                if (work/"result.json").exists() or host.poll() is not None:break
                time.sleep(.07)
            if (work/"progress.txt").exists():
                lines=(work/"progress.txt").read_text(encoding="utf-8-sig",errors="replace").splitlines()
                for line in lines[seen:]:
                    print(line,flush=True);phases.append({"phase":line})
                seen=len(lines)
            assert (work/"result.json").exists(),f"测试未完成 exit={host.poll()}"
            result=json.loads((work/"result.json").read_text());print("result",result,flush=True);print("peak total working set",peak,flush=True)
            evidence={"startup":startup,"phases":phases,"peak_working_set_mib":peak,"peak_details":peak_details,"samples":samples,"result":result}
            (ROOT/"build"/f"native-{mode}-test.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf-8")
            host.wait(timeout=15)
            assert result["ok"],result
            if mode=="functional":assert Path(plan["client_copy"]).read_bytes()==CLIENT.read_bytes()
            return evidence
        finally:
            for p in reversed(procs):native.kill_tree(p)


if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("mode",choices=("functional","stress","visual","dialogs"));args=ap.parse_args();run(args.mode)
