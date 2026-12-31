"""Test the isolated native installer, WebView2 upgrade and data migration."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import subprocess
import tempfile
import time
from ctypes import wintypes as wt
from pathlib import Path

import exe_test as native
from webview2_install_test import hashes
from webview2_test import wait_for
from webview2_memory_test import memory_sample

ROOT=Path(__file__).resolve().parent.parent
SETUP=ROOT/"dist"/"Windows AI助手-Setup-Native-Test.exe"
OLD_SETUP=ROOT/"build"/"Windows AI助手-Setup-Test.exe"
OLD_NATIVE_SETUP=ROOT/"build"/"Windows AI助手-Setup-Native-Test-3.0.2.exe"


def exit_installed(host, hwnd):
    u=native._user32_typed();u.EnumChildWindows.argtypes=[wt.HWND,ctypes.c_void_p,wt.LPARAM]
    u.GetWindowTextW.argtypes=[wt.HWND,wt.LPWSTR,ctypes.c_int];buttons=[]
    @ctypes.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
    def child(handle,_):
        name=ctypes.create_unicode_buffer(256);u.GetWindowTextW(handle,name,len(name))
        if name.value=="退出程序" and u.IsWindowVisible(handle):buttons.append(handle)
        return True
    u.EnumChildWindows(hwnd,child,0);assert buttons,"退出程序按钮未找到"
    u.PostMessageW(buttons[0],0x00f5,0,0)
    def confirm():
        for handle,title,*_ in native.list_windows():
            if title=="退出程序" and native._window_pid(handle)==host.pid:
                buttons.clear()
                @ctypes.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
                def find_confirm(candidate,_):
                    name=ctypes.create_unicode_buffer(256);u.GetWindowTextW(candidate,name,len(name))
                    if name.value=="确定退出" and u.IsWindowVisible(candidate):buttons.append(candidate)
                    return True
                u.EnumChildWindows(handle,find_confirm,0)
                if buttons:
                    u.PostMessageW(buttons[0],0x00f5,0,0);return True
        return False
    assert wait_for(confirm,8),"退出确认窗口未显示";host.wait(timeout=15)


def installed_publisher(target):
    import winreg
    base=r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    found=[]
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,base) as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                name=winreg.EnumKey(root,i)
                try:
                    with winreg.OpenKey(root,name) as key:
                        loc=winreg.QueryValueEx(key,"InstallLocation")[0]
                        if Path(str(loc).strip('"')).resolve()==target.resolve():
                            found.append(str(winreg.QueryValueEx(key,"Publisher")[0]))
                except OSError:
                    pass
    except OSError:
        pass
    return found[-1] if found else ""


def launch(target,work):
    metrics=work/"startup.json";env=os.environ.copy();env.update(ITEXE_DATA_DIR=str(target/"data"),ITEXE_ALLOW_MULTI="1",ITEXE_STARTUP_LOG=str(metrics))
    host=subprocess.Popen([str(target/"Windows AI助手-管理端.exe"),"--allow-multi"],env=env,cwd=target)
    try:
        assert wait_for(metrics.exists,35);details=json.loads(metrics.read_text());assert details["d2d_frames"]>0,details
        window=native.wait_window(lambda title,w,h:title=="Windows AI助手-管理端",10,host.pid);assert window
        memory=memory_sample(host.pid);assert all("webview2" not in p["name"].lower() for p in memory["processes"]);assert memory["working_set_mib"]<200
        exit_installed(host,window[0]);print(f"PASS actual installed native app started, Direct2D frames={details['d2d_frames']}, memory={memory['working_set_mib']} MiB, no WebView2, normal exit",flush=True)
    finally:native.kill_tree(host)


def run(actual_data=False,upgrade=False,from_native=False):
    if actual_data and upgrade:raise ValueError("actual data migration and upgrade launch must use independent scenarios")
    setup=SETUP if SETUP.exists() else ROOT/"build"/f"Windows AI助手-Setup-Native-Test-{json.loads((ROOT/'version.json').read_text(encoding='utf-8'))['native']}.exe"
    with tempfile.TemporaryDirectory(prefix="itexe_install_native_",ignore_cleanup_errors=True) as temp:
        work=Path(temp);target=work/"installed";source=ROOT/"dist/data" if actual_data else work/"legacy-data"
        if not actual_data:
            (source/"history_images").mkdir(parents=True)
            for name,content in {"config.json":'{"llm":{"api_key":"SYNTHETIC-KEEP","model":"old"}}',"history.json":'[{"role":"user","content":"旧历史"}]',"ui_state.json":'{"hide_thinking":true}',"report.json":"[]","history_images/test.url":"data:image/png;base64,abc"}.items():(source/name).write_text(content,encoding="utf-8")
        original=hashes(source);assert original and "config.json" in original
        def install(executable):
            subprocess.run([str(executable),"/VERYSILENT","/SUPPRESSMSGBOXES","/SP-","/NORESTART","/NOICONS",f"/DIR={target}",f"/IMPORTDATA={source}",f"/LOG={work/'install.log'}"],check=True,timeout=120)
        try:
            if upgrade:
                install(OLD_NATIVE_SETUP if from_native else OLD_SETUP)
                assert hashes(target/"data")==original
                assert (target/"Microsoft.Web.WebView2.Core.dll").exists() != from_native
                print("PASS previous native v3.0.2 installed to isolated directory" if from_native else "PASS WebView2 v2.0.2 installed to isolated directory")
                (target/"data/config.json").write_text('{"llm":{"api_key":"SYNTHETIC-UPGRADE","model":"upgrade"}}',encoding="utf-8")
            expected=hashes(target/"data") if upgrade else original;install(setup)
            assert hashes(target/"data")==expected;assert hashes(source)==original
            assert not (target/"Microsoft.Web.WebView2.Core.dll").exists()
            assert (target/"backend/pythonw.exe").is_file();assert (target/"Windows AI助手-客户端.exe").read_bytes()==(ROOT/"dist/Windows AI助手-客户端.exe").read_bytes()
            publisher=installed_publisher(target);assert publisher=="一颗种子",f"控制面板发布者为空或异常: {publisher!r}";print("PASS Control Panel publisher=一颗种子",flush=True)
            print(f"PASS {'upgrade retained' if upgrade else 'migration preserved'} all {len(expected)} files with identical SHA-256; source unchanged",flush=True)
            install(setup);assert hashes(target/"data")==expected;print("PASS native reinstall preserves installed data")
            if not actual_data:launch(target,work)
        finally:
            uninstall=next(target.glob("unins*.exe"),None)
            if uninstall:
                subprocess.run([str(uninstall),"/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART"],check=True,timeout=120)
                assert (target/"data/history.json").exists();print("PASS uninstall retained history")


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--actual-data",action="store_true");p.add_argument("--upgrade",action="store_true");p.add_argument("--from-native",action="store_true");a=p.parse_args();run(a.actual_data,a.upgrade or a.from_native,a.from_native)
