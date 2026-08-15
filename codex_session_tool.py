"""Codex 会话管理工具 —— 列表 / 诊断 / 修复 / 扫描 / 导出 / 交接 / 归档 / 删除。

安全约定
--------
* 唯一会写盘的操作: `fix`(只改配置)、`export`/`handoff`(只写新文件)、
  `archive`/`delete`/`restore`(改 threads.archived 标记 + 移动 rollout 文件)。
* **删除 = rollout 文件移入系统回收站 + 数据库该行标记为已归档。**
  聊天内容随时能从回收站还原, 数据库结构不被破坏。
* 永不执行 DELETE FROM threads, 永不永久删除文件, 永不碰 session_index.jsonl。

子命令
------
  list [--tag T]          列出会话(可按标签过滤)
  doctor                  环境体检
  fix                     修复配置
  scan <id|--all>         扫描历史脏数据
  export <id> [-o F]      导出为 Markdown
  handoff <id> [-o F]     生成交接提示词
  archive <id...>         仅标记归档(不动文件)
  delete <id...>          rollout 进回收站 + 标记归档
  restore <id...>         取消归档(文件需自行从回收站还原)
"""

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

CODEX_HOME = os.environ.get("CODEX_HOME") or os.path.expanduser(r"~\.codex")
CONFIG_TOML = os.path.join(CODEX_HOME, "config.toml")
STATE_DB = os.path.join(CODEX_HOME, "state_5.sqlite")
CCSW_DB = os.path.expanduser(r"~\.cc-switch\cc-switch.db")

EPHEMERAL_PREFIX = "cc-switch-"
TAKEOVER_ID = "cc-switch-official"
ROUTE_KEYS = ("name", "base_url", "wire_api", "requires_openai_auth", "supports_websockets")
FALLBACK_ROUTE = {"name": "OpenAI", "requires_openai_auth": True, "wire_api": "responses",
                  "base_url": "https://chatgpt.com/backend-api/codex"}

# 标签定义(顺序即展示优先级)
ALL_TAGS = ["已归档", "记录缺失", "分桶不符", "有脏数据", "超大", "空会话",
            "子线程", "久未使用", "陈旧", "活跃"]


# ---------------------------------------------------------------- 基础读取

def q(db, sql, args=()):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def threads(include_archived=True):
    rows = q(STATE_DB, """select id,title,coalesce(name,''),model_provider,model,rollout_path,
                                 tokens_used,updated_at,created_at,archived,
                                 coalesce(thread_source,'')
                          from threads order by updated_at desc""")
    out = []
    for r in rows:
        d = dict(zip(("id", "title", "name", "provider", "model", "rollout",
                      "tokens", "updated", "created", "archived", "source"), r))
        if not include_archived and d["archived"]:
            continue
        d["size"] = os.path.getsize(d["rollout"]) if d["rollout"] and os.path.exists(d["rollout"]) else -1
        d["days"] = (time.time() - d["updated"]) / 86400
        d["label"] = (d["name"] or d["title"] or "(无标题)").replace("\n", " ")
        out.append(d)
    return out


def target_bucket():
    rows = q(STATE_DB, "select model_provider,count(*) n from threads group by 1 order by n desc")
    for mp, _ in rows:
        if not mp.startswith(EPHEMERAL_PREFIX):
            return mp, dict(rows)
    return "custom", dict(rows)


def read_rollout(path):
    items, users, asst = [], [], []
    if not path or not os.path.exists(path):
        return items, users, asst
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                o = json.loads(line)
            except Exception:
                continue
            pay, kind = o.get("payload"), o.get("type")
            if not isinstance(pay, dict):
                continue
            if kind == "response_item":
                items.append(pay)
                if pay.get("type") == "message" and pay.get("role") == "assistant":
                    asst.append((o.get("timestamp", ""), _text(pay)))
            elif kind == "event_msg" and pay.get("type") == "user_message":
                users.append((o.get("timestamp", ""), (pay.get("message") or "").strip()))
    return items, users, asst


def _text(pay):
    c = pay.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(x["text"] for x in c if isinstance(x, dict) and x.get("text"))
    return ""


def scan_items(items):
    bad_reasoning, bad_ids = [], []
    for i, it in enumerate(items):
        if it.get("type") == "reasoning" and isinstance(it.get("content"), list) and it["content"]:
            bad_reasoning.append((i, str(it.get("id"))[:40]))
        if it.get("type") == "message":
            i_ = it.get("id")
            if isinstance(i_, str) and not i_.startswith("msg"):
                bad_ids.append((i, i_[:48]))
    return bad_reasoning, bad_ids


# ---------------------------------------------------------------- 智能分类

def classify(t, bucket):
    """给一条会话打标签。返回 (tags, 建议)。"""
    tags = []
    if t["archived"]:
        tags.append("已归档")
    if t["size"] < 0:
        tags.append("记录缺失")
    if t["provider"] != bucket:
        tags.append("分桶不符")
    if t["tokens"] > 20_000_000:
        tags.append("超大")
    if t["tokens"] == 0 or (0 <= t["size"] < 30_000):
        tags.append("空会话")
    if t["source"] == "subagent":
        tags.append("子线程")
    if t["days"] > 90:
        tags.append("久未使用")
    elif t["days"] > 30:
        tags.append("陈旧")
    elif t["days"] <= 7:
        tags.append("活跃")

    if "已归档" in tags:
        advice = "已归档"
    elif "子线程" in tags:
        advice = "可清理 · 后台子线程，不是你主动建的"
    elif "记录缺失" in tags:
        advice = "可清理 · 聊天内容文件已经不在了"
    elif "空会话" in tags and t["days"] > 30:
        advice = "可清理 · 几乎没内容且很久没动"
    elif "久未使用" in tags:
        advice = "可清理 · 超过 90 天没打开过"
    elif "超大" in tags:
        advice = "建议交接 · 太大了容易聊不动"
    elif "陈旧" in tags:
        advice = "留意 · 一个多月没动"
    else:
        advice = "正常"
    return tags, advice


def cleanable(tags, t):
    return ("子线程" in tags or "记录缺失" in tags or "久未使用" in tags
            or ("空会话" in tags and t["days"] > 30)) and "已归档" not in tags


# ---------------------------------------------------------------- 归档 / 删除

def to_recycle_bin(paths):
    """把文件移入 Windows 回收站(可还原)。返回 (成功数, 错误信息)。"""
    paths = [p for p in paths if p and os.path.exists(p)]
    if not paths:
        return 0, ""
    fd, lst = tempfile.mkstemp(suffix=".txt", text=True)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(paths))
    ps = (
        "Add-Type -AssemblyName Microsoft.VisualBasic; "
        f"Get-Content -LiteralPath '{lst}' -Encoding UTF8 | ForEach-Object {{ "
        "  if (Test-Path -LiteralPath $_) { "
        "    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile("
        "      $_, 'OnlyErrorDialogs', 'SendToRecycleBin') } }"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, text=True)
    os.unlink(lst)
    left = sum(1 for p in paths if os.path.exists(p))
    return len(paths) - left, (r.stderr or "").strip()


def set_archived(ids, value):
    con = sqlite3.connect(STATE_DB)
    try:
        con.executemany("update threads set archived=?, archived_at=? where id=?",
                        [(value, int(time.time()) if value else None, i) for i in ids])
        con.commit()
        return con.total_changes
    finally:
        con.close()


def delete_sessions(ids):
    """rollout 进回收站 + 数据库标记归档。返回统计字典。"""
    idx = {t["id"]: t for t in threads()}
    picked = [idx[i] for i in ids if i in idx]
    moved, err = to_recycle_bin([t["rollout"] for t in picked])
    set_archived([t["id"] for t in picked], 1)
    return {"选中": len(picked), "已进回收站": moved, "已标记归档": len(picked), "错误": err}


# ---------------------------------------------------------------- 配置体检

def _ccsw_targets():
    return [("providers", "settings_config", "app_type='codex' and id='codex-official'"),
            ("proxy_live_backup", "original_config", "app_type='codex'")]


def _inspect_config():
    bucket, dist = target_bucket()
    with open(CONFIG_TOML, encoding="utf-8") as f:
        text = f.read()
    parsed = tomllib.loads(text)
    providers = parsed.get("model_providers", {})
    active = parsed.get("model_provider")
    want = dict(FALLBACK_ROUTE)
    for src in (TAKEOVER_ID, bucket):
        blk = providers.get(src)
        if blk and blk.get("base_url"):
            want = {k: blk[k] for k in ROUTE_KEYS if k in blk}
            break
    problems = []
    if active != bucket:
        problems.append(f"config.toml 的 model_provider 是 {active!r}，应为 {bucket!r}")
    have = providers.get(bucket)
    if have is None:
        problems.append(f"config.toml 缺少 [model_providers.{bucket}] 定义块")
    elif any(have.get(k) != want.get(k) for k in ROUTE_KEYS if k in want):
        problems.append(f"[model_providers.{bucket}] 路由参数与接管块不一致")
    for table, col, where in _ccsw_targets():
        rows = q(CCSW_DB, f"select {col} from {table} where {where}")
        if rows and f"[model_providers.{bucket}]" not in json.loads(rows[0][0]).get("config", ""):
            problems.append(f"CC Switch {table} 缺少 [model_providers.{bucket}]")
    return bucket, dist, active, want, have, problems, text, parsed


def _render_block(bucket, route):
    out = [f"[model_providers.{bucket}]"]
    for k in ROUTE_KEYS:
        if k in route:
            v = route[k]
            v = "true" if v is True else "false" if v is False else f'"{v}"'
            out.append(f"{k} = {v}")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- 子命令

def cmd_list(args):
    bucket, dist = target_bucket()
    data = threads()
    print(f"历史桶: {bucket!r}   分桶: {dist}\n")
    print(f"{'状态':<26} {'tokens':>13} {'大小':>9}  标题")
    print("-" * 110)
    n = 0
    for t in data:
        tags, advice = classify(t, bucket)
        if args.tag and args.tag not in tags:
            continue
        n += 1
        sz = f"{t['size']/1048576:.1f}MB" if t["size"] >= 0 else "缺失"
        print(f"{advice:<26} {t['tokens']:>13,} {sz:>9}  {t['label'][:40]}")
    print(f"\n显示 {n} / {len(data)} 条" + (f"（标签过滤: {args.tag}）" if args.tag else ""))
    return 0


def cmd_doctor(args):
    bucket, dist, active, want, have, problems, _, _ = _inspect_config()
    print(f"历史桶(threads 多数)      : {bucket!r}   {dist}")
    print(f"config.toml model_provider: {active!r}")
    print(f"期望路由                  : {json.dumps(want, ensure_ascii=False)}")
    print(f"实际路由                  : {json.dumps(have, ensure_ascii=False) if have else '(缺失)'}")
    if problems:
        print("\n发现问题:")
        for p in problems:
            print("  ✗", p)
        return 1
    print("\n✓ 三处配置一致，侧边栏历史应能正常显示")
    return 0


def cmd_fix(args):
    bucket, _, _, want, _, problems, text, parsed = _inspect_config()
    if not problems:
        print("已经是健康状态，无需改动。")
        return 0
    changed, new = [], text
    if parsed.get("model_provider") != bucket:
        new, k = re.subn(r'(?m)^model_provider\s*=\s*".*?"\s*$',
                         f'model_provider = "{bucket}"', new, count=1)
        if k == 0:
            new = f'model_provider = "{bucket}"\n' + new
        changed.append(f'config.toml model_provider -> "{bucket}"')
    header, block = f"[model_providers.{bucket}]", _render_block(bucket, want)
    idx = new.find(header)
    if idx == -1:
        new = (new if new.endswith("\n") else new + "\n") + "\n" + block
    else:
        rest = new[idx + len(header):]
        m = re.search(r"^\[", rest, re.MULTILINE)
        new = new[:idx] + block + new[idx + len(header) + (m.start() if m else len(rest)):]
    changed.append(f"config.toml 写入/对齐 {header}")
    if new != text:
        tomllib.loads(new)
        with open(CONFIG_TOML, "w", encoding="utf-8") as f:
            f.write(new)
    con = sqlite3.connect(CCSW_DB)
    try:
        for table, col, where in _ccsw_targets():
            row = con.execute(f"select {col} from {table} where {where}").fetchone()
            if not row:
                continue
            payload = json.loads(row[0])
            cfg = payload.get("config", "")
            newcfg = re.sub(r'(?m)^model_provider\s*=\s*".*?"\s*$',
                            f'model_provider = "{bucket}"', cfg, count=1)
            if not re.search(r'(?m)^model_provider\s*=', newcfg):
                newcfg = f'model_provider = "{bucket}"\n' + newcfg
            if header not in newcfg:
                newcfg = (newcfg if newcfg.endswith("\n") else newcfg + "\n") + "\n" + \
                         _render_block(bucket, FALLBACK_ROUTE)
            if newcfg != cfg:
                payload["config"] = newcfg
                con.execute(f"update {table} set {col}=? where {where}",
                            (json.dumps(payload, ensure_ascii=False),))
                changed.append(f"CC Switch {table} 补齐")
        con.commit()
    finally:
        con.close()
    for c in changed:
        print(" -", c)
    print()
    return cmd_doctor(args)


def _resolve(tid):
    hit = [t for t in threads() if t["id"] == tid or t["id"].startswith(tid)]
    if not hit:
        print(f"找不到会话 {tid}")
        sys.exit(2)
    return hit[0]


def cmd_scan(args):
    bucket, _ = target_bucket()
    targets = threads() if args.all else [_resolve(args.thread_id)]
    bad = 0
    for t in targets:
        items, _, _ = read_rollout(t["rollout"])
        if not items:
            continue
        br, bi = scan_items(items)
        if not (br or bi) and args.all:
            continue
        print(f"\n{t['id']}  «{t['label'][:40]}»")
        print(f"   response_item {len(items)} 条  tokens {t['tokens']:,}")
        print(f"   ✗ reasoning 带非空 content : {len(br)} 条")
        print(f"   ✗ message id 非 msg 开头   : {len(bi)} 条")
        if br or bi:
            bad += 1
            print("   → 官方 OpenAI / 原生 Responses 上游会 400 拒收；")
            print("     走 CC Switch 的 openai_chat 转换路径通常仍可续聊。")
    if args.all:
        print(f"\n扫描完成：{bad}/{len(targets)} 条含中转站方言数据")
    return 1 if bad else 0


def cmd_export(args):
    t = _resolve(args.thread_id)
    items, users, asst = read_rollout(t["rollout"])
    out = args.output or f"codex-export-{t['id'][:8]}.md"
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"# Codex 会话导出 — {t['label']}\n\n")
        f.write(f"- thread: `{t['id']}`\n- provider: `{t['provider']}`  model: `{t['model']}`\n")
        f.write(f"- tokens: {t['tokens']:,}\n- rollout: `{t['rollout']}`\n\n---\n\n")
        f.write(f"## 用户消息（{len(users)} 条）\n\n")
        for ts, m in users:
            f.write(f"### {ts}\n\n{m}\n\n")
        f.write(f"---\n\n## 助手回复要点（{len(asst)} 条）\n\n")
        for ts, x in asst:
            x = re.sub(r"<thinking>.*?</thinking>", "", x, flags=re.S).strip()
            if x:
                f.write(f"### {ts}\n\n{x[:1500]}\n\n")
    print(f"已导出 -> {out}  ({os.path.getsize(out):,} 字节)")
    return 0


def cmd_handoff(args):
    t = _resolve(args.thread_id)
    items, users, asst = read_rollout(t["rollout"])
    br, bi = scan_items(items)
    out = args.output or f"codex-handoff-{t['id'][:8]}.md"
    uniq, seen = [], set()
    for _, m in users:
        k = m.strip()
        if len(k) < 8 or k in seen or k.startswith("/"):
            continue
        seen.add(k)
        uniq.append(k)
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"# 会话交接 — {t['label']}\n\n上一条会话 `{t['id'][:8]}` 已积累 "
                f"{t['tokens']:,} tokens")
        if br or bi:
            f.write(f"，且历史含 {len(br)+len(bi)} 条上游会拒收的脏数据，无法继续对话")
        f.write("。以下是需要接手的内容。\n\n## 用户提出过的实质需求\n\n")
        for m in uniq:
            f.write(f"- {re.sub(chr(10), ' ', m)[:400]}\n")
        f.write("\n## 上一会话最后的进展\n\n")
        for ts, x in asst[-3:]:
            x = re.sub(r"<thinking>.*?</thinking>", "", x, flags=re.S).strip()
            if x:
                f.write(f"- {re.sub(chr(10), ' ', x)[:400]}\n")
        f.write(f"\n## 原始记录\n\n`python codex_session_tool.py export {t['id'][:8]}`\n")
    print(f"已生成交接提示词 -> {out}")
    print(f"提取到 {len(uniq)} 条实质需求；脏数据 {len(br)+len(bi)} 条")
    return 0


def cmd_archive(args):
    ids = [_resolve(x)["id"] for x in args.thread_id]
    set_archived(ids, 1)
    print(f"已归档 {len(ids)} 条（聊天文件保留原处，随时可 restore）")
    return 0


def cmd_restore(args):
    ids = [_resolve(x)["id"] for x in args.thread_id]
    set_archived(ids, 0)
    print(f"已取消归档 {len(ids)} 条。若文件已进回收站，请到回收站还原后再打开。")
    return 0


def cmd_delete(args):
    ids = [_resolve(x)["id"] for x in args.thread_id]
    r = delete_sessions(ids)
    for k, v in r.items():
        if v:
            print(f"  {k}: {v}")
    print("聊天文件已在回收站，可随时还原。")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Codex 会话管理工具")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list", help="列出会话")
    p.add_argument("--tag", choices=ALL_TAGS)
    sub.add_parser("doctor", help="环境体检")
    sub.add_parser("fix", help="修复配置")
    p = sub.add_parser("scan", help="扫描脏数据")
    p.add_argument("thread_id", nargs="?")
    p.add_argument("--all", action="store_true")
    for nm, hp in (("export", "导出 Markdown"), ("handoff", "生成交接提示词")):
        p = sub.add_parser(nm, help=hp)
        p.add_argument("thread_id")
        p.add_argument("-o", "--output")
    for nm, hp in (("archive", "标记归档"), ("delete", "文件进回收站+归档"), ("restore", "取消归档")):
        p = sub.add_parser(nm, help=hp)
        p.add_argument("thread_id", nargs="+")
    a = ap.parse_args()
    if a.cmd == "scan" and not a.all and not a.thread_id:
        ap.error("scan 需要 thread_id 或 --all")
    return {"list": cmd_list, "doctor": cmd_doctor, "fix": cmd_fix, "scan": cmd_scan,
            "export": cmd_export, "handoff": cmd_handoff, "archive": cmd_archive,
            "delete": cmd_delete, "restore": cmd_restore}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
