"""Codex 会话管家 —— 图形界面版。

交互向 Excel 看齐:
  · 点列标题排序，再点一次反序，标题带 ▲▼ 指示
  · 搜索框实时过滤
  · 斑马纹行、右键菜单、双击打开
  · 键盘: Ctrl+A 全选 / Delete 删除 / F5 刷新 / Ctrl+F 搜索 / Esc 清空筛选

删除 = 聊天文件进系统回收站 + 数据库标记归档，随时可还原。
"""

import argparse
import contextlib
import datetime
import io
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import codex_session_tool as core   # noqa: E402

BG, FG, SUB, CARD = "#1e1f23", "#e8e8ea", "#9aa0a6", "#2a2c31"
ROW_A, ROW_B, SELBG = "#2a2c31", "#26282d", "#3b5b8c"
OK, WARN, BAD, ACCENT, DANGER = "#4ade80", "#fbbf24", "#f87171", "#60a5fa", "#ef7a7a"

FILTERS = [("全部", None), ("🟢 活跃", "活跃"), ("🟡 陈旧", "陈旧"), ("🔴 久未使用", "久未使用"),
           ("📦 超大", "超大"), ("🫧 空会话", "空会话"), ("🤖 子线程", "子线程"),
           ("⚠ 分桶不符", "分桶不符"), ("🗄 已归档", "已归档")]

# 列定义: (键, 标题, 宽度, 对齐, 排序取值函数)
SEVERITY = {"可清理": 0, "建议交接": 1, "留意": 2, "正常": 3, "已归档": 4}
COLUMNS = [
    ("advice", "智能判断", 205, "w", lambda t: (SEVERITY.get(t["_advice"].split(" ·")[0], 9),
                                                t["_advice"])),
    ("title", "会话标题", 400, "w", lambda t: t["label"].lower()),
    ("last", "最后活动", 130, "center", lambda t: t["updated"]),
    ("days", "多久没动", 88, "e", lambda t: t["days"]),
    ("tokens", "tokens", 122, "e", lambda t: t["tokens"]),
    ("size", "大小", 84, "e", lambda t: t["size"]),
]


def run_capture(fn, args):
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            code = fn(args)
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
    except Exception as e:
        return 1, f"{buf.getvalue()}\n[出错] {type(e).__name__}: {e}"
    return code, buf.getvalue()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Codex 会话管家")
        self.geometry("1240x830")
        self.minsize(1020, 680)
        self.configure(bg=BG)
        self.rows, self.shown = [], []
        self.filter = None
        self.sort_key, self.sort_desc = "last", True     # 默认按最后活动倒序
        self.bucket = "custom"
        self._build()
        self._bind_keys()
        self.after(200, self.refresh)

    # ------------------------------------------------------------ 界面
    def _build(self):
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(head, text="Codex 会话管家", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 17, "bold")).pack(side="left")
        self.badge = tk.Label(head, text="● 检查中…", bg=BG, fg=SUB,
                              font=("Microsoft YaHei UI", 11))
        self.badge.pack(side="left", padx=14)

        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=18, pady=(0, 8))
        self._btn(bar, "🩺  一键体检", self.do_doctor, ACCENT).pack(side="left")
        self._btn(bar, "🔧  一键修复", self.do_fix, OK).pack(side="left", padx=8)
        self._btn(bar, "🔄  刷新 (F5)", self.refresh, CARD).pack(side="left")
        self._btn(bar, "📂  文件夹", self.open_out, CARD).pack(side="right")
        self._btn(bar, "🗑  回收站", self.open_bin, CARD).pack(side="right", padx=8)

        # 搜索 + 标签筛选
        fr = tk.Frame(self, bg=BG)
        fr.pack(fill="x", padx=18, pady=(0, 6))
        tk.Label(fr, text="🔎", bg=BG, fg=SUB, font=("Microsoft YaHei UI", 11)).pack(side="left")
        self.q = tk.StringVar()
        self.q.trace_add("write", lambda *a: self._render())
        e = tk.Entry(fr, textvariable=self.q, bg=CARD, fg=FG, insertbackground=FG,
                     relief="flat", width=26, font=("Microsoft YaHei UI", 10))
        e.pack(side="left", padx=(4, 12), ipady=5)
        self.search_entry = e
        self.chips = {}
        for text, tag in FILTERS:
            b = tk.Button(fr, text=text, relief="flat", cursor="hand2", borderwidth=0,
                          font=("Microsoft YaHei UI", 9), padx=9, pady=4,
                          command=lambda t=tag: self.set_filter(t))
            b.pack(side="left", padx=2)
            self.chips[tag] = b

        sel = tk.Frame(self, bg=BG)
        sel.pack(fill="x", padx=18, pady=(0, 6))
        self._btn(sel, "✅  选中当前全部 (Ctrl+A)", self.select_all, CARD).pack(side="left")
        self._btn(sel, "🧹  智能选中可清理的", self.select_cleanable, WARN).pack(side="left", padx=8)
        tk.Label(sel, text="提示：点列标题可排序，再点一次反序；右键有菜单",
                 bg=BG, fg=SUB, font=("Microsoft YaHei UI", 9)).pack(side="right")

        wrap = tk.Frame(self, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=18)
        st = ttk.Style()
        st.theme_use("clam")
        st.configure("T.Treeview", background=CARD, fieldbackground=CARD, foreground=FG,
                     rowheight=28, borderwidth=0, font=("Microsoft YaHei UI", 10))
        st.configure("T.Treeview.Heading", background="#34363c", foreground=FG, relief="flat",
                     font=("Microsoft YaHei UI", 10, "bold"))
        st.map("T.Treeview.Heading", background=[("active", "#3f424a")])
        st.map("T.Treeview", background=[("selected", SELBG)], foreground=[("selected", "#ffffff")])

        self.tree = ttk.Treeview(wrap, columns=[c[0] for c in COLUMNS], show="headings",
                                 style="T.Treeview", selectmode="extended")
        for key, title, w, anchor, _ in COLUMNS:
            self.tree.heading(key, text=title, anchor="center",
                              command=lambda k=key: self.sort_by(k))
            self.tree.column(key, width=w, anchor=anchor, stretch=(key == "title"))
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        # 斑马纹 × 严重度，组合成 8 个 tag
        for sev, color in (("ok", OK), ("warn", WARN), ("bad", BAD), ("gray", SUB)):
            for i, rowbg in (("a", ROW_A), ("b", ROW_B)):
                self.tree.tag_configure(f"{sev}_{i}", foreground=color, background=rowbg)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._status())
        self.tree.bind("<Double-1>", lambda e: self.do_scan_one())
        self.tree.bind("<Button-3>", self._popup)

        self.menu = tk.Menu(self, tearoff=0, bg=CARD, fg=FG, activebackground=SELBG,
                            font=("Microsoft YaHei UI", 10))
        self.menu.add_command(label="🔍  检查这条", command=self.do_scan_one)
        self.menu.add_command(label="📤  导出完整对话", command=self.do_export)
        self.menu.add_command(label="🚚  生成交接稿", command=self.do_handoff)
        self.menu.add_separator()
        self.menu.add_command(label="🗑  删除（进回收站）", command=self.do_delete)
        self.menu.add_command(label="↩  取消归档", command=self.do_restore)

        act = tk.Frame(self, bg=BG)
        act.pack(fill="x", padx=18, pady=9)
        tk.Label(act, text="对选中的会话：", bg=BG, fg=SUB,
                 font=("Microsoft YaHei UI", 10)).pack(side="left")
        self._btn(act, "🔍 检查", self.do_scan_one, CARD).pack(side="left", padx=5)
        self._btn(act, "📤 导出对话", self.do_export, CARD).pack(side="left", padx=5)
        self._btn(act, "🚚 生成交接稿", self.do_handoff, ACCENT).pack(side="left", padx=5)
        self._btn(act, "↩ 取消归档", self.do_restore, CARD).pack(side="right", padx=5)
        self._btn(act, "🗑 删除（Delete）", self.do_delete, DANGER).pack(side="right", padx=5)

        box = tk.Frame(self, bg=CARD)
        box.pack(fill="both", padx=18)
        self.log = tk.Text(box, height=8, bg=CARD, fg=FG, insertbackground=FG, relief="flat",
                           wrap="word", font=("Consolas", 10), padx=10, pady=8)
        lsb = ttk.Scrollbar(box, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=lsb.set)
        self.log.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")

        self.status = tk.Label(self, text="", bg="#17181b", fg=SUB, anchor="w",
                               font=("Microsoft YaHei UI", 9), padx=18, pady=5)
        self.status.pack(fill="x", side="bottom")
        self.say("欢迎使用。第一次用建议先点左上角「一键体检」。\n"
                 "删除 = 聊天文件进系统回收站 + 列表里隐藏，随时能还原。\n")

    def _btn(self, parent, text, cmd, color):
        return tk.Button(parent, text=text, command=cmd, bg=color,
                         fg="#10121a" if color != CARD else FG, activebackground=color,
                         relief="flat", cursor="hand2", borderwidth=0,
                         font=("Microsoft YaHei UI", 10, "bold"), padx=13, pady=7)

    def _bind_keys(self):
        self.bind("<F5>", lambda e: self.refresh())
        self.bind("<Control-a>", lambda e: (self.select_all(), "break")[1])
        self.bind("<Control-f>", lambda e: (self.search_entry.focus_set(), "break")[1])
        self.bind("<Delete>", lambda e: self.do_delete())
        self.bind("<Escape>", lambda e: (self.q.set(""), self.set_filter(None)))

    # ------------------------------------------------------------ 辅助
    def say(self, text):
        # tkinter 不是线程安全的，后台线程必须把 UI 操作调度回主线程
        def _do():
            self.log.insert("end", text if text.endswith("\n") else text + "\n")
            self.log.see("end")
        self.after(0, _do)

    def set_badge(self, healthy):
        self.after(0, lambda: self.badge.config(
            text="● 配置正常" if healthy else "● 配置有问题，请点一键修复",
            fg=OK if healthy else BAD))

    def bg(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def _status(self):
        col = next((c[1] for c in COLUMNS if c[0] == self.sort_key), "")
        self.status.config(
            text=f"共 {len(self.rows)} 条    显示 {len(self.shown)} 条    "
                 f"已选 {len(self.tree.selection())} 条    "
                 f"排序：{col} {'▼ 倒序' if self.sort_desc else '▲ 正序'}")

    def picked(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("先选一下", "请先在列表里点选要操作的会话。\n"
                                            "按住 Ctrl 可多选，Shift 可连选。")
            return None
        return [self.shown[int(i)] for i in sel]

    def _popup(self, ev):
        iid = self.tree.identify_row(ev.y)
        if iid and iid not in self.tree.selection():
            self.tree.selection_set(iid)
        if self.tree.selection():
            self.menu.tk_popup(ev.x_root, ev.y_root)

    # ------------------------------------------------------------ 排序 / 筛选
    def sort_by(self, key):
        if self.sort_key == key:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_key = key
            self.sort_desc = key in ("last", "tokens", "size")   # 数值类默认从大到小
        self._render()

    def set_filter(self, tag):
        self.filter = tag
        for t, b in self.chips.items():
            on = (t == tag)
            b.config(bg=ACCENT if on else CARD, fg="#10121a" if on else FG)
        self._render()

    def _render(self):
        for key, title, *_ in COLUMNS:
            mark = (" ▼" if self.sort_desc else " ▲") if key == self.sort_key else ""
            self.tree.heading(key, text=title + mark)

        kw = self.q.get().strip().lower()
        data = []
        for t in self.rows:
            tags, advice = core.classify(t, self.bucket)
            t["_tags"], t["_advice"] = tags, advice
            if self.filter and self.filter not in tags:
                continue
            if kw and kw not in t["label"].lower() and kw not in advice.lower():
                continue
            data.append(t)
        keyfn = next(c[4] for c in COLUMNS if c[0] == self.sort_key)
        data.sort(key=keyfn, reverse=self.sort_desc)

        self.tree.delete(*self.tree.get_children())
        self.shown = []
        for i, t in enumerate(data):
            tags = t["_tags"]
            sev = ("gray" if "已归档" in tags else
                   "bad" if any(x in tags for x in ("记录缺失", "久未使用")) else
                   "warn" if any(x in tags for x in ("陈旧", "超大", "分桶不符", "空会话", "子线程"))
                   else "ok")
            last = datetime.datetime.fromtimestamp(t["updated"]).strftime("%m-%d %H:%M")
            self.tree.insert("", "end", iid=str(i), tags=(f"{sev}_{'a' if i % 2 else 'b'}",),
                             values=(t["_advice"], t["label"][:58], last, f"{t['days']:.0f} 天",
                                     f"{t['tokens']:,}",
                                     f"{t['size']/1048576:.1f}MB" if t["size"] >= 0 else "—"))
            self.shown.append(t)
        self._status()

    # ------------------------------------------------------------ 列表
    def refresh(self):
        try:
            self.bucket, _ = core.target_bucket()
            self.rows = core.threads()
        except Exception as e:
            self.say(f"[读取失败] {e}")
            return
        self.set_filter(self.filter)
        self.say(f"已载入 {len(self.rows)} 条会话。")
        self.bg(self._badge_check)

    def _badge_check(self):
        code, _ = run_capture(core.cmd_doctor, argparse.Namespace())
        self.set_badge(code == 0)

    def select_all(self):
        self.tree.selection_set([str(i) for i in range(len(self.shown))])
        self._status()

    def select_cleanable(self):
        ids = [str(i) for i, t in enumerate(self.shown) if core.cleanable(t["_tags"], t)]
        if not ids:
            messagebox.showinfo("没有可清理的", "当前筛选下没有找到建议清理的会话。")
            return
        self.after(0, lambda: (self.tree.selection_set(ids), self._status()))
        self.say(f"\n已智能选中 {len(ids)} 条可清理会话（后台子线程 / 记录缺失 / "
                 f"超过 90 天没动 / 几乎空白且很久没动）。\n"
                 f"确认无误后点右下角「🗑 删除」或直接按 Delete 键。")

    # ------------------------------------------------------------ 动作
    def do_doctor(self):
        def job():
            self.say("\n" + "=" * 56 + "\n正在体检…")
            code, out = run_capture(core.cmd_doctor, argparse.Namespace())
            self.say(out.strip())
            self.say("\n✅ 一切正常。" if code == 0 else "\n⚠️ 发现问题，点「一键修复」即可。")
            self.set_badge(code == 0)
        self.bg(job)

    def do_fix(self):
        if not messagebox.askyesno("确认修复",
                                   "将修复 Codex 配置和 CC Switch 的两处设置。\n\n"
                                   "• 不会删除任何聊天记录\n• 修复后需重启 Codex 才生效\n\n现在开始吗？"):
            return

        def job():
            self.say("\n" + "=" * 56 + "\n正在修复…")
            code, out = run_capture(core.cmd_fix, argparse.Namespace())
            self.say(out.strip())
            self.say("\n✅ 修复完成，请重启 Codex。" if code == 0 else "\n⚠️ 仍有问题。")
            self.set_badge(code == 0)
        self.bg(job)

    def do_scan_one(self):
        p = self.picked()
        if not p:
            return

        def job():
            for t in p[:5]:
                self.say("\n" + "=" * 56 + f"\n检查：{t['label'][:44]}")
                code, out = run_capture(core.cmd_scan,
                                        argparse.Namespace(thread_id=t["id"], all=False))
                self.say(out.strip() or "没有发现问题。")
                if code:
                    self.say("💡 这条含第三方中转站的数据格式，官方 OpenAI 会拒收。\n"
                             "   建议点「生成交接稿」后换新会话继续。")
        self.bg(job)

    def _save_as(self, title, default):
        return filedialog.asksaveasfilename(title=title, defaultextension=".md",
                                            initialfile=default,
                                            filetypes=[("Markdown 文档", "*.md")])

    def do_export(self):
        p = self.picked()
        if not p:
            return
        t = p[0]
        path = self._save_as("导出到哪里？", f"会话导出-{t['id'][:8]}.md")
        if not path:
            return

        def job():
            _, out = run_capture(core.cmd_export,
                                 argparse.Namespace(thread_id=t["id"], output=path))
            self.say("\n" + out.strip() + "\n✅ 导出完成，可用记事本打开。")
        self.bg(job)

    def do_handoff(self):
        p = self.picked()
        if not p:
            return
        t = p[0]
        path = self._save_as("交接稿保存到哪里？", f"交接稿-{t['id'][:8]}.md")
        if not path:
            return

        def job():
            _, out = run_capture(core.cmd_handoff,
                                 argparse.Namespace(thread_id=t["id"], output=path))
            self.say("\n" + out.strip())
            self.say(f"\n✅ 完成。在 Codex 新建会话，发这句给它：\n   读 {path} 然后接手继续做")
        self.bg(job)

    def do_delete(self):
        p = self.picked()
        if not p:
            return
        names = "\n".join(f"  · {t['label'][:44]}" for t in p[:12])
        more = f"\n  …… 以及另外 {len(p)-12} 条" if len(p) > 12 else ""
        if not messagebox.askyesno(
                "确认删除",
                f"将删除以下 {len(p)} 条会话：\n\n{names}{more}\n\n"
                "会发生什么：\n"
                "  • 聊天内容文件 → 移入系统回收站（能还原）\n"
                "  • 数据库里标记为已归档 → Codex 列表里不再显示\n\n"
                "不会永久删除任何东西。确定吗？"):
            return

        def job():
            self.say("\n" + "=" * 56 + f"\n正在删除 {len(p)} 条…")
            try:
                r = core.delete_sessions([t["id"] for t in p])
            except Exception as e:
                self.say(f"[出错] {e}")
                return
            for k, v in r.items():
                if v:
                    self.say(f"  {k}: {v}")
            self.say("\n✅ 完成。聊天文件已在回收站，随时可还原。\n"
                     "   Codex 重启后列表里就看不到它们了。")
            self.after(0, self.refresh)
        self.bg(job)

    def do_restore(self):
        p = self.picked()
        if not p:
            return

        def job():
            core.set_archived([t["id"] for t in p], 0)
            self.say(f"\n✅ 已取消归档 {len(p)} 条。\n"
                     "   如果聊天文件之前进了回收站，还要去回收站右键「还原」才能真正打开。")
            self.after(0, self.refresh)
        self.bg(job)

    def open_out(self):
        subprocess.Popen(["explorer", os.path.dirname(os.path.abspath(__file__))])

    def open_bin(self):
        subprocess.Popen(["explorer", "shell:RecycleBinFolder"])


if __name__ == "__main__":
    App().mainloop()
