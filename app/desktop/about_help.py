"""托盘右键菜单「关于」「帮助」对话框（管理端 / 客户端共用，纯 tkinter）。"""
from __future__ import annotations

import tkinter as tk

from .. import __version__
from .dialogs import DialogHero, dialog_card, primary_button
from .theme import (C, F, PillButton, apply_window_icon, center_window, draw_brand_logo, show_window)

DEVELOPER_NAME = "一颗种子"
CONTACT_EMAIL = "fudanwuxi@126.com"
DEFAULT_APP_NAME = "Windows AI助手"
ROLE_APP_NAMES = {"controller": "Windows AI助手-管理端", "agent": "Windows AI助手-客户端"}
ABOUT_TITLE = f"关于 {DEFAULT_APP_NAME}"
HELP_TITLE = f"使用帮助 - {DEFAULT_APP_NAME}"
APP_SUBTITLE = "Windows 电脑排障、信息查询与远程协助工具"

# (root, kind) -> 当前打开的对话框；关闭后自动清理
_DIALOGS: dict[tuple, tk.Toplevel] = {}


def display_version(version: str | None = None) -> str:
    """返回带 v 前缀的版本号（如 v1.09）。"""
    v = str(__version__ if version is None else version).strip() or "1.09"
    if not v.lower().startswith("v"):
        v = "v" + v
    return v


def about_lines(version: str | None = None, app_name: str | None = None) -> list[str]:
    """关于对话框的信息行（逐行显示）：应用名称、版本信息、开发者、联系方式。"""
    app = str(app_name or DEFAULT_APP_NAME).strip() or DEFAULT_APP_NAME
    return [
        app,
        f"版本信息：{display_version(version)}",
        f"开发者：{DEVELOPER_NAME}",
        f"联系方式：{CONTACT_EMAIL}",
    ]


def help_text(role: str = "controller", version: str | None = None, app_name: str | None = None) -> str:
    """常规使用帮助文本：管理端与客户端各自只包含本角色相关的内容。"""
    app = str(app_name or ROLE_APP_NAMES.get(role) or DEFAULT_APP_NAME).strip() or DEFAULT_APP_NAME
    lines = [
        f"{app} {display_version(version)} · 常规使用帮助",
        "",
    ]
    if role == "agent":
        lines[0] = f"{app} {display_version(version)} · 使用帮助"
        lines += [
            "把窗口里的连接地址和配对码发给对方，对方即可远程协助本机。",
            "一、连接与配对",
            "1. 点「复制全部连接信息」发给对方。",
            "2. 需要更换时点「更换配对码」，重新复制发给对方。",
            "二、远程协助",
            "1. 默认只读检查；任何修改都需对方在管理端批准后才会在本机执行。",
            "2. 部分修复需要管理员权限，可点左下角「以管理员身份重启」。",
            "三、关闭与退出",
            "1. 点窗口关闭按钮会收纳到托盘，继续在后台等待。",
            "2. 点右下角「退出」或右键托盘图标选「退出」才会真正退出；"
            "左键单击或双击托盘图标可恢复窗口。",
            "3. 默认开启「开机自启」：登录 Windows 后客户端自动在托盘后台启动并等待连接；"
            "双击窗口右上角「管理员 / 标准用户」徽标可打开客户端设置菜单，管理「信任管理」与「开机自启」开关。",
            "四、安全提示",
            "配对码只发给信任的人，用完后请及时退出。",
        ]
        return "\n".join(lines)
    lines += [
        "一、本机自助",
        "1. 双击「Windows AI助手-管理端.exe」打开管理端（窗口标题栏与托盘提示名称为「Windows AI助手-管理端」）。",
        "2. 在中间输入框描述问题（Enter 发送、Shift+Enter 换行），或点击左侧「一键体检」的 10 个模块做只读检查"
        "（其中「收集主机信息」会把系统/CPU/内存/磁盘/网卡报告保存到管理端 data\\hostinfo\\，目标电脑不保存文件）。"
        "输入框与设备搜索框为圆角风格；刚打开管理端时欢迎页内容不会被鼠标滚轮误滚动（发送消息后消息流恢复可滚动）。",
        "3. 图片和文档可在输入框按 Ctrl+V 直接粘贴，或点「添加文件」选择（最多 4 个）：图片支持 PNG/JPG/JPEG/BMP/GIF/WEBP（每个 ≤8MB）；"
        "文档支持 PDF（扫描版自动用 Windows 内置 OCR 识别）、Word(.docx)、Excel(.xlsx)、PPT(.pptx)、RTF 及 txt/md/csv/json/xml/日志/代码/配置等文本格式（每个 ≤20MB）；"
        "在资源管理器里复制的文件可直接 Ctrl+V 粘贴上传（旧版 .doc/.xls/.ppt 请另存为新格式或 PDF）。",
        "4. 截屏与读图：直接说「帮我截个图」（本机或对方电脑的屏幕都行），AI 会调用截屏工具把图片显示在对话中，"
        "并保存到 data\\screenshots\\；也可以让它「看一下这张图片/截图」（给路径，或让它找最近的截图），AI 会读取图片内容后回答。",
        "",
        "二、远程协助（连接其他电脑）",
        "1. 管理端左栏点击「＋ 连接其他电脑」→「另存客户端程序…」，把「Windows AI助手-客户端.exe」发给对方。",
        "2. 对方双击客户端（窗口标题与托盘提示名称为「Windows AI助手-客户端」，弹出「用户账户控制」建议点「是」），"
        "把窗口里的连接地址和配对码发给你。",
        "3. 配对码默认是对方当前 IP 对应网卡的 MAC 地址（客户端窗口与管理端设备卡片会提示「此配对码是对应的MAC地址」）；"
        "点客户端窗口「更换配对码」会随机生成新码（提示「此配对码是随机生成」），点「改用 MAC 配对码」可切回；配对码保存在对方本机，重开不变。",
        "4. 管理端把连接信息粘贴到「连接地址」框（或点「从剪贴板填入」），点「连接」即可开始远程排查。",
        "5. 设备搜索与分组：在左栏「诊断设备」的搜索框输入名称 / IP / 主机名 / 备注 / MAC 等关键字即可过滤（多个关键字用空格分隔）；"
        "点设备卡片上的「分组」把设备加入分组，点分组下拉框可按组筛选，点「管理分组」可新建 / 重命名 / 删除分组（删除分组不会删除设备记录）。"
        "分组徽标固定显示在设备卡片状态徽标（如「在线」）前面，不会被备注等长文字截断。"
        "顶栏会自动适配窗口宽度（设备名/系统名过长时省略或隐藏，页签、模型、新会话与修改确认按钮始终完整显示）；"
        "分组弹出菜单、分组管理窗口为单层无系统标题栏的圆角卡片窗口（拖动标题栏可移动，右上角只有一个关闭按钮，Esc 或 Alt+F4 也可关闭，"
        "圆角输入框与列表卡片四边描边完整）；打开二级窗口时主窗口右上角的最小化/最大化/关闭按钮与双击标题栏仍可正常使用。",
        "6. 需要断开 / 重连时用设备卡片或顶栏的「断开」「重连」。",
        "7. 收集主机信息（v1.09 起并入一键体检）：在左栏「一键体检」中点击「收集主机信息」，会以只读方式采集当前选中的目标"
        "（本机或远程电脑）的操作系统、CPU、内存、磁盘与分区、网卡/IP/MAC 等信息；收集到的报告文件统一保存在管理端电脑的 "
        "data\\hostinfo\\主机信息_<设备>_<时间>.txt，体检结果卡片和导出的排障报告都会显示保存路径，目标电脑上不会保存任何文件。",
        "",
        "三、安全原则",
        "1. 默认只读：所有修改都会先出现在右栏「待确认」，必须点击「批准并执行」才会执行。",
        "2. 执行前自动备份，可在「操作记录」中点击「一键还原」；需要手动执行命令时使用「命令行」页签。",
        "   操作记录会自动保留最近 200 条且不超过 90 天，也可在「操作记录」中点击「清空记录」手动清理（待确认方案与备份文件保留）。",
        "",
        "四、关闭与托盘",
        "1. 点击窗口关闭按钮（×）或 Alt+F4 不会退出程序，而是收纳到任务栏通知区域（Windows 11 默认在「^」隐藏图标区）。",
        "   主窗口右上角的最小化、最大化、关闭按钮以及双击标题栏放大/还原始终可用，即使同时打开了分组管理、模型设置等二级窗口。",
        "2. 左键单击 / 双击托盘图标，或右键选「打开主界面」恢复窗口；右键托盘图标还可选「帮助」「关于」。",
        "3. 右键托盘图标选「退出」，或点窗口内「退出程序」才会真正退出。",
        "4. 客户端收纳到托盘后仍在后台等待连接，不影响对方连接。",
        "",
        "五、模型设置",
        "左下角「模型设置」可填写接口地址、API Key、模型名称、温度、最大上下文、推理强度等，并可点击「新增」添加多个模型配置（点击「新增」会清空接口地址、API Key、模型名称、User-Agent 并重置生成参数为默认值）；保存后可点击顶栏模型名称自由切换当前使用的模型，也可在该弹窗内点「测试连接」。",
        "每次模型请求会自动携带会话标识（prompt_cache_key / user / metadata 与 X-Session-Id），便于网关把同一对话固定到同一渠道并复用提示词缓存；开启新会话后自动换新。",
        "输入框下方可勾选「隐藏思考」：勾选后不再显示模型思考过程（仍正常推理），取消勾选可重新查看；选择会自动记住。",
        "",
        "六、导出排障报告",
        "1. 顶部「AI诊断」右侧的「导出报告」（或右键托盘图标选「导出报告」）会先让你选择范围：「导出当前设备」只包含当前选中的本机或远程电脑；"
        "「导出全部设备」包含本机与所有远程设备的累计记录（最近有记录的设备排在最前）。",
        "2. 报告是 Markdown 文件，包含：报告头（生成时间、范围、本机与远程设备、模型）、报告概览"
        "（各设备提问/回答/体检/修改方案数量）、排查过程（对话、一键体检结论与实测证据）、修改方案与执行记录"
        "（指令、执行输出、备份路径、还原状态）。",
        "3. 「新会话」只会清空当前对话并换新会话标识，累计导出报告记录、修改方案与操作记录都会保留；"
        "累计报告记录可在导出报告入口点「清理累计报告记录」单独清理。",
        "",
        "更多说明见程序目录下的《使用说明.txt》。",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- 对话框管理
def _existing(root, kind: str):
    dlg = _DIALOGS.get((root, kind))
    if dlg is None:
        return None
    try:
        if dlg.winfo_exists():
            try:
                dlg.deiconify()
                dlg.lift()
                dlg.focus_force()
            except Exception:  # noqa: BLE001
                pass
            return dlg
    except Exception:  # noqa: BLE001
        pass
    _DIALOGS.pop((root, kind), None)
    return None


def get_open_dialog(root, kind: str):
    """返回当前打开的关于/帮助对话框（供测试使用；不存在时返回 None）。"""
    return _existing(root, kind)


def _bring_to_front(win: tk.Toplevel):
    try:
        win.lift()
        win.focus_force()
    except Exception:  # noqa: BLE001
        pass
    try:
        win.attributes("-topmost", True)

        def drop():
            try:
                if win.winfo_exists():
                    win.attributes("-topmost", False)
            except Exception:  # noqa: BLE001
                pass

        win.after(300, drop)
    except Exception:  # noqa: BLE001
        pass


def _finalize(root, dlg: tk.Toplevel, kind: str, width: int, height: int):
    try:
        dlg.update_idletasks()
    except Exception:  # noqa: BLE001
        pass
    parent = None
    try:
        if str(root.state()) not in ("withdrawn", "iconic") and root.winfo_viewable():
            parent = root
    except Exception:  # noqa: BLE001
        parent = None
    center_window(dlg, int(width), int(height), parent)
    show_window(dlg)
    _bring_to_front(dlg)
    key = (root, kind)
    _DIALOGS[key] = dlg

    def on_destroy(event=None):
        try:
            if event is not None and getattr(event, "widget", None) is not dlg:
                return
        except Exception:  # noqa: BLE001
            pass
        if _DIALOGS.get(key) is dlg:
            _DIALOGS.pop(key, None)

    dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)
    dlg.bind("<Destroy>", on_destroy, add="+")
    return dlg


def _new_dialog(root, title: str) -> tk.Toplevel:
    dlg = tk.Toplevel(root)
    dlg.withdraw()
    dlg.title(title)
    # 与管理端 SurfaceDialog 一致：浅灰绿背景，内容放在圆角白卡片中
    dlg.configure(bg=C["bg"])
    dlg.resizable(False, False)
    apply_window_icon(dlg)
    return dlg


def _dialog_outer(dlg: tk.Toplevel) -> tk.Frame:
    outer = tk.Frame(dlg, bg=C["bg"])
    outer.pack(fill="both", expand=True, padx=20, pady=(14, 16))
    return outer


# ---------------------------------------------------------------- 关于
def show_about_dialog(root, version: str | None = None, app_name: str | None = None):
    """显示「关于」窗口：版本信息、开发者、联系方式（分行）。再次调用会置前已有窗口。"""
    existing = _existing(root, "about")
    if existing is not None:
        return existing
    app = str(app_name or DEFAULT_APP_NAME).strip() or DEFAULT_APP_NAME
    lines = about_lines(version, app)
    is_client = "客户端" in app
    width = 500
    dlg = _new_dialog(root, f"关于 {app}")
    outer = _dialog_outer(dlg)

    subtitle = ("远程协助客户端 · Python / Tkinter · 独立运行" if is_client
                else "Windows 电脑排障、信息查询与远程协助工具")
    hero = DialogHero(outer, "AI", lines[0], subtitle)
    hero.pack(fill="x", pady=(0, 6))

    card = dialog_card(outer)
    card.pack(fill="x")
    body = tk.Frame(card.body, bg=C["panel"])
    body.pack(fill="x", padx=10, pady=6)
    tk.Label(body, text=lines[1], bg=C["panel"], fg=C["text"], font=F(9.5, "bold"),
             anchor="w", justify="left").pack(fill="x", pady=(2, 4))
    tk.Frame(body, bg=C["border"], height=1).pack(fill="x", pady=(0, 6))
    tk.Label(body, text=lines[2], bg=C["panel"], fg=C["text2"], font=F(9),
             anchor="w", justify="left").pack(fill="x", pady=(0, 4))
    tk.Label(body, text=lines[3], bg=C["panel"], fg=C["green_text"], font=F(9),
             anchor="w", justify="left").pack(fill="x")
    note = ("关闭窗口后继续在托盘运行并等待连接，可在托盘菜单退出。"
            if is_client else "关闭窗口后继续在托盘运行，可在托盘菜单退出。")
    tk.Label(body, text=note, bg=C["panel"], fg=C["muted"], font=F(8.5), anchor="w",
             justify="left", wraplength=width - 96).pack(fill="x", pady=(8, 0))

    foot = tk.Frame(outer, bg=C["bg"])
    foot.pack(fill="x", pady=(10, 0))
    close = primary_button(foot, "关闭", dlg.destroy)
    close.pack(side="right")
    dlg.bind("<Escape>", lambda _e: dlg.destroy())
    dlg.bind("<Return>", lambda _e: dlg.destroy())

    try:
        card.sync_height()
        dlg.update_idletasks()
        dlg.update()
        card.sync_height()
        dlg.update_idletasks()
    except Exception:  # noqa: BLE001
        pass
    h = max(250, dlg.winfo_reqheight() + 4)
    return _finalize(root, dlg, "about", width, h)


# ---------------------------------------------------------------- 开发者信息（双击绿底 AI 图标）
def show_developer_info(root):
    """显示「开发者信息」小窗口：版本信息 / 开发者 / 联系方式（v3.0.57 新增版本号）。再次调用会置前已有窗口。"""
    existing = _existing(root, "developer")
    if existing is not None:
        return existing
    width = 360
    dlg = _new_dialog(root, "开发者信息")
    outer = _dialog_outer(dlg)
    card = dialog_card(outer)
    card.pack(fill="x")
    body = tk.Frame(card.body, bg=C["panel"])
    body.pack(fill="x", padx=12, pady=10)
    tk.Label(body, text=f"版本信息：{display_version()}", bg=C["panel"], fg=C["green_text"], font=F(9.5, "bold"),
             anchor="w", justify="left").pack(fill="x", pady=(2, 5))
    tk.Label(body, text=f"开发者：{DEVELOPER_NAME}", bg=C["panel"], fg=C["text"], font=F(9.8, "bold"),
             anchor="w", justify="left").pack(fill="x", pady=(0, 5))
    tk.Label(body, text=f"联系方式：{CONTACT_EMAIL}", bg=C["panel"], fg=C["green_text"], font=F(9.5),
             anchor="w", justify="left").pack(fill="x")
    foot = tk.Frame(outer, bg=C["bg"])
    foot.pack(fill="x", pady=(10, 0))
    close = primary_button(foot, "关闭", dlg.destroy)
    close.pack(side="right")
    dlg.bind("<Escape>", lambda _e: dlg.destroy())
    dlg.bind("<Return>", lambda _e: dlg.destroy())
    try:
        card.sync_height()
        dlg.update_idletasks()
        dlg.update()
        card.sync_height()
        dlg.update_idletasks()
    except Exception:  # noqa: BLE001
        pass
    h = max(198, dlg.winfo_reqheight() + 4)
    return _finalize(root, dlg, "developer", width, h)


# ---------------------------------------------------------------- 帮助
def show_help_dialog(root, role: str = "controller", version: str | None = None, app_name: str | None = None):
    """显示「帮助」窗口：常规使用指引（本机自助 / 远程协助 / 安全 / 关闭与托盘 / 模型设置 / 导出报告）。"""
    existing = _existing(root, "help")
    if existing is not None:
        return existing
    app = str(app_name or ROLE_APP_NAMES.get(role) or DEFAULT_APP_NAME).strip() or DEFAULT_APP_NAME
    width = 600
    dlg = _new_dialog(root, f"使用帮助 - {app}")
    outer = _dialog_outer(dlg)

    subtitle = ("了解连接信息、配对码、托盘与退出方式" if role == "agent"
                else "了解常用操作、远程协助与安全退出方式")
    hero = DialogHero(outer, "帮", "使用帮助", subtitle)
    hero.pack(fill="x", pady=(0, 6))

    foot = tk.Frame(outer, bg=C["bg"])
    foot.pack(side="bottom", fill="x", pady=(10, 0))
    foot_text = (display_version(version) if role == "agent"
                 else f"{display_version(version)} · 更多说明见《使用说明.txt》")
    tk.Label(foot, text=foot_text, bg=C["bg"],
             fg=C["faint"], font=F(8.3)).pack(side="left")
    close = primary_button(foot, "关闭", dlg.destroy)
    close.pack(side="right")

    card = dialog_card(outer, autoheight=False)
    card.pack(fill="both", expand=True)
    box = tk.Frame(card.body, bg=C["panel"])
    box.pack(fill="both", expand=True, padx=4, pady=4)
    txt = tk.Text(box, wrap="char", bg=C["panel"], fg=C["text2"], font=F(9), relief="flat", bd=0,
                  highlightthickness=0, padx=10, pady=8, spacing1=0, spacing3=1,
                  height=14 if role == "agent" else 20, width=58,
                  cursor="arrow", selectbackground=C["select_bg"], selectforeground=C["text"])
    sb = tk.Scrollbar(box, orient="vertical", command=txt.yview, bg=C["hover"], troughcolor=C["hover_soft"],
                      activebackground=C["border_strong"], relief="flat", bd=0, highlightthickness=0,
                      width=10, elementborderwidth=0)
    txt.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y", padx=(4, 0))
    txt.pack(side="left", fill="both", expand=True)

    content = help_text(role, version, app)
    txt.insert("1.0", content)
    txt.tag_configure("title", font=F(11, "bold"), foreground=C["green_text"], spacing3=4)
    txt.tag_configure("head", font=F(9.5, "bold"), foreground=C["green_text"], spacing1=6, spacing3=2)
    for i, line in enumerate(content.splitlines(), start=1):
        if i == 1:
            txt.tag_add("title", f"{i}.0", f"{i}.end")
        elif len(line) > 1 and line[0] in "一二三四五六" and line[1] == "、":
            txt.tag_add("head", f"{i}.0", f"{i}.end")
    txt.configure(state="disabled")
    dlg.bind("<Escape>", lambda _e: dlg.destroy())

    try:
        sh = dlg.winfo_screenheight()
        if role == "agent":
            hh = min(580, max(500, sh - 180))
        else:
            hh = min(640, max(460, sh - 140))
    except Exception:  # noqa: BLE001
        hh = 500 if role == "agent" else 600
    return _finalize(root, dlg, "help", width, hh)
