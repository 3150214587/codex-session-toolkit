"""生成 README 用的软件运行截图 —— 全程使用虚构演示数据。

⚠ 安全设计：本脚本 **不读取任何真实会话**。
   它把 core.threads() / core.target_bucket() / cmd_doctor 全部替换成假数据，
   所以截出来的图里不会出现你的任何真实标题、路径、供应商配置。

用法: python make_screenshots.py
产出: screenshots/*.png
"""

import argparse
import os
import sys
import time

from PIL import ImageGrab

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import codex_session_tool as core   # noqa: E402

DAY = 86400
NOW = time.time()

# ------------------------------------------------------------------ 演示数据
# 全部虚构，与任何真实会话无关
DEMO = [
    ("重构订单服务的支付回调逻辑",        1_284_000,  4.2, 0.2, 0, "user"),
    ("给博客加一个全文搜索功能",          842_500,   2.1, 0.6, 0, "user"),
    ("排查登录接口偶发 502",              2_105_800,  6.7, 1.2, 0, "user"),
    ("电商后台管理系统重构",             48_320_000, 22.4, 2.0, 0, "user"),
    ("把爬虫从 requests 迁到 httpx",      31_775_000, 11.8, 3.5, 0, "user"),
    ("Docker 部署踩坑记录",              5_640_000,  3.9, 41.0, 0, "user"),
    ("整理 CI 流水线的缓存策略",          3_120_400,  2.7, 45.6, 0, "user"),
    ("学习 Rust 所有权机制",             8_849_400,  1.4, 96.3, 0, "user"),
    ("对比几种 WebSocket 心跳方案",       1_902_000,  1.1, 103.7, 0, "user"),
    ("测试一下",                                 0,  0.02, 38.2, 0, "user"),
    ("hello",                                    0,  0.01, 52.9, 0, "user"),
    ("guardian 子任务 · 代码审查",           12_044,  0.05, 0.9, 0, "subagent"),
    ("guardian 子任务 · 依赖扫描",            9_870,  0.04, 1.1, 0, "subagent"),
    ("guardian 子任务 · 测试补全",           15_302,  0.06, 2.3, 0, "subagent"),
    ("旧版 API 迁移记录",                 6_410_000,  5.1, 12.4, 1, "user"),
    ("小程序埋点方案讨论",                2_260_000,  1.9, 18.8, 1, "user"),
]


def fake_threads(include_archived=True):
    out = []
    for i, (label, tokens, mb, days, arc, src) in enumerate(DEMO):
        out.append({
            "id": f"019f{i:04x}-demo-7000-0000-{i:012x}",
            "title": label, "name": "", "provider": "custom", "model": "gpt-5.6-sol",
            "rollout": f"C:\\demo\\rollout-{i}.jsonl",
            "tokens": tokens, "updated": NOW - days * DAY, "created": NOW - (days + 3) * DAY,
            "archived": arc, "source": src,
            "size": int(mb * 1048576), "days": days, "label": label,
        })
    out.sort(key=lambda t: t["updated"], reverse=True)
    return out


def fake_bucket():
    return "custom", {"custom": len(DEMO)}


def fake_doctor(_args):
    print("历史桶(threads 多数)      : 'custom'   {'custom': 16}")
    print("config.toml model_provider: 'custom'")
    print("期望路由                  : {\"name\": \"OpenAI\", \"wire_api\": \"responses\"}")
    print("实际路由                  : {\"name\": \"OpenAI\", \"wire_api\": \"responses\"}")
    print("\n✓ 三处配置一致，侧边栏历史应能正常显示")
    return 0


core.threads = fake_threads
core.target_bucket = fake_bucket
core.cmd_doctor = fake_doctor

import codex_manager_gui as g   # noqa: E402  必须在打补丁之后导入

OUT = os.path.join(HERE, "screenshots")
os.makedirs(OUT, exist_ok=True)


def shot(app, name, settle=0.9):
    app.lift()
    app.attributes("-topmost", True)
    app.update()
    time.sleep(settle)
    app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    w, h = app.winfo_width(), app.winfo_height()
    img = ImageGrab.grab(bbox=(x - 1, y - 1, x + w + 1, y + h + 1))
    p = os.path.join(OUT, name)
    img.save(p, optimize=True)
    print(f"  ✓ {name}  {img.width}x{img.height}  {os.path.getsize(p):,} 字节")


def main():
    app = g.App()
    app.geometry("1240x800+100+50")
    app.update()
    app.refresh()
    app.update()
    time.sleep(1.2)
    app.update()

    # 1) 主界面
    app.log.delete("1.0", "end")
    app.say("欢迎使用。第一次用建议先点左上角「一键体检」。")
    app.say("删除 = 聊天文件进系统回收站 + 列表里隐藏，随时能还原。\n")
    app.say("=" * 56 + "\n正在体检…")
    code, out = g.run_capture(core.cmd_doctor, argparse.Namespace())
    app.say(out.strip())
    app.say("\n✅ 一切正常。")
    shot(app, "01-main.png")

    # 2) 点列标题排序
    app.sort_by("tokens")
    app.update()
    app.log.delete("1.0", "end")
    app.say("点一下「tokens」列标题就按大小排序，标题出现 ▼；再点一次变 ▲ 正序。")
    app.say("「最后活动」「多久没动」「大小」同理。\n")
    app.say("「智能判断」列比较特别 —— 不按字母排，按严重程度排：")
    app.say("    可清理 → 建议交接 → 留意 → 正常 → 已归档")
    app.say("点一下就能把该收拾的会话全顶到最上面。")
    shot(app, "02-sort.png")

    # 3) 智能选中可清理
    app.sort_by("advice")
    app.update()
    app.log.delete("1.0", "end")
    app.select_cleanable()
    app.update()
    shot(app, "03-smart-select.png")

    # 4) 标签筛选
    app.set_filter("超大")
    app.update()
    app.log.delete("1.0", "end")
    app.say("顶部九个标签一键过滤，搜索框实时匹配标题和判断结果。")
    app.say("底部状态栏随时显示：共多少条 / 显示多少条 / 已选多少条 / 当前排序。\n")
    app.say("快捷键：Ctrl+A 全选 · Ctrl+F 搜索 · Delete 删除 · F5 刷新 · Esc 清空筛选")
    app.say("右键任意一行还有快捷菜单，双击直接检查。")
    shot(app, "04-filter.png")

    app.attributes("-topmost", False)
    app.destroy()
    print(f"\n全部截图（演示数据）已保存到 {OUT}")


if __name__ == "__main__":
    main()
