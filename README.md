# Codex 会话管家 · codex-session-toolkit

> 一键体检、修复、清理 Codex 会话历史的图形化工具。
> 专治 **「切换供应商后左侧历史全空」** 和 **「旧会话打不开 / 发不出消息」**。

![platform](https://img.shields.io/badge/platform-Windows-0078D6)
![python](https://img.shields.io/badge/python-3.11%2B-3776AB)
![deps](https://img.shields.io/badge/dependencies-none-success)
![license](https://img.shields.io/badge/license-MIT-green)

---

## 这个工具解决什么问题

如果你用 **Codex + [CC Switch](https://github.com/farion1231/cc-switch)** 在官方账号和第三方中转站之间切换，多半撞过这几堵墙：

| 症状 | 真实原因 |
|---|---|
| 切换供应商后，左侧会话列表**整个变空** | Codex 按 `model_provider` 给历史分桶。CC Switch 代理接管官方账号时会把它改写成 `cc-switch-official`，而你所有历史都在 `custom` 桶里 → 查出 0 条 |
| 打开旧会话报 `Model provider custom not found` | 配置里声明了一个不存在的 provider，Codex 直接拒绝加载整份 `config.toml` |
| 旧会话能看见、但一发消息就 `HTTP 400` | 历史里混入了中转站合成的数据格式（`resp_<chatcmpl-xxx>_msg`、带 `content` 的 reasoning item），官方 OpenAI 严格校验后拒收 |
| 会话越来越多，不知道哪些能删 | 没有任何工具告诉你哪条是后台子线程、哪条 90 天没动过 |

**这些都不是你的操作问题，也不是网络问题。** 详细的根因分析见文末[技术附录](#技术附录根因分析)。

---

## 界面

```
┌──────────────────────────────────────────────────────────────────┐
│  Codex 会话管家                    ● 配置正常                      │
│  [🩺 一键体检] [🔧 一键修复] [🔄 刷新]      [🗑 回收站] [📂 文件夹] │
├──────────────────────────────────────────────────────────────────┤
│  筛选： [全部][🟢活跃][🟡陈旧][🔴久未使用][📦超大]                  │
│         [🫧空会话][🤖子线程][⚠分桶不符][🗄已归档]                  │
│  [✅ 选中当前全部] [🧹 智能选中可清理的]      已选 21 条 / 共 90 条  │
├──────────────────────────────────────────────────────────────────┤
│  智能判断                      会话标题          多久没动  tokens   │
│  正常                          多视频平台发布工具    0 天    897,348 │
│  建议交接 · 太大了容易聊不动     游戏外挂开发       1 天 143,366,618 │
│  可清理 · 后台子线程            guardian 子任务    5 天     12,044  │
│  可清理 · 超过 90 天没打开过     小黑盒 API 调研   91 天  8,849,440 │
├──────────────────────────────────────────────────────────────────┤
│  对选中的会话：[🔍 检查][📤 导出][🚚 交接稿]   [🗑 删除][↩ 取消归档] │
├──────────────────────────────────────────────────────────────────┤
│  运行结果（大白话解释）                                             │
└──────────────────────────────────────────────────────────────────┘
```

---

## 功能

### 🩺 一键体检 / 🔧 一键修复

检查三个位置的配置是否一致，不一致就自动修好：

1. `~/.codex/config.toml` —— 当前生效的配置
2. CC Switch 的 `providers.settings_config` —— 切回官方时写出的存储配置
3. CC Switch 的 `proxy_live_backup` —— 关代理时写回的还原点

**只补第 3 处很关键。** 只改 `config.toml` 的话，CC Switch 每次启动/退出都会覆盖回去（它一个生命周期覆盖两次），修了等于没修。

修复时补出来的 provider 定义块会**自动镜像 CC Switch 当前写入的路由参数**，所以只换本地标签、不改任何出站请求 —— provider ID 根本不出现在 HTTP 报文里。

### 🧠 智能识别陈旧会话

不是简单按天数排序，而是综合 token 量、文件大小、最后活动时间、线程来源，给一句人话建议：

| 判断 | 触发条件 |
|---|---|
| `可清理 · 后台子线程，不是你主动建的` | `thread_source = subagent` |
| `可清理 · 聊天内容文件已经不在了` | rollout 文件丢失 |
| `可清理 · 超过 90 天没打开过` | 90 天以上未活动 |
| `可清理 · 几乎没内容且很久没动` | 空会话 + 30 天以上 |
| `建议交接 · 太大了容易聊不动` | 超过 2000 万 tokens |
| `留意 · 一个多月没动` | 30–90 天 |

### 🏷 标签筛选 + 批量选中

九个可点标签一键过滤，配合 **🧹 智能选中可清理的** 批量处理。

### ⌨ Excel 式交互

用惯表格软件的人不用学：

| 操作 | 效果 |
|---|---|
| **点列标题** | 按该列排序，标题出现 `▲`/`▼` |
| **再点一次** | 正序 ⇄ 倒序 |
| **搜索框** | 实时过滤标题和判断结果 |
| **右键** | 弹出菜单（检查 / 导出 / 交接稿 / 删除 / 取消归档） |
| **双击某行** | 直接检查这条 |
| `Ctrl` / `Shift` + 点击 | 多选 / 连选 |
| `Ctrl+A` | 选中当前全部 |
| `Ctrl+F` | 跳到搜索框 |
| `Delete` | 删除选中 |
| `F5` | 刷新 |
| `Esc` | 清空搜索和筛选 |

排序对「智能判断」列做了特殊处理 —— 不是按字母，而是按**严重程度**排：可清理 → 建议交接 → 留意 → 正常 → 已归档。点一下就能把该收拾的全顶到最上面。

底部状态栏实时显示：`共 90 条 · 显示 20 条 · 已选 13 条 · 排序：tokens ▼ 倒序`

### 🗑 删除（走系统回收站）

```
聊天内容文件  →  系统回收站（右键即可还原）
数据库那一行  →  标记为已归档（Codex 列表里隐藏）
```

**永不永久删除，永不执行 `DELETE FROM threads`。** 后悔了点 **↩ 取消归档**，再去回收站还原文件即可。

### 🔍 脏数据检查 / 🚚 会话交接

检查某条会话里有多少条上游会拒收的数据格式。对于聊不动的超大会话，一键生成交接稿：自动提取你提过的实质需求（过滤掉「继续」这类无信息量的催促）+ 上一轮的最后进展，在新会话里发一句话就能接手。

---

## 安装

**要求**：Windows + Python 3.11 或更高（自带 tkinter 即可，**零第三方依赖**）

```powershell
git clone https://github.com/3150214587/codex-session-toolkit.git
cd codex-session-toolkit
powershell -ExecutionPolicy Bypass -File install.ps1
```

`install.ps1` 会自动找到你的 Python 并在桌面创建 **「Codex 会话管家」** 快捷方式。之后双击即可。

不想装快捷方式就直接跑：

```powershell
python codex_manager_gui.py
```

---

## 命令行用法

图形界面背后是一个完整的 CLI，适合写脚本或挂计划任务：

```bash
python codex_session_tool.py list                 # 列出会话 + 智能判断
python codex_session_tool.py list --tag 久未使用   # 按标签过滤
python codex_session_tool.py doctor               # 体检（健康返回 0，有问题返回 1）
python codex_session_tool.py fix                  # 修复配置
python codex_session_tool.py scan --all           # 扫描全部会话的脏数据
python codex_session_tool.py export <id>          # 导出为 Markdown
python codex_session_tool.py handoff <id>         # 生成交接提示词
python codex_session_tool.py archive <id...>      # 仅标记归档
python codex_session_tool.py delete <id...>       # 文件进回收站 + 归档
python codex_session_tool.py restore <id...>      # 取消归档
```

`doctor` 的退出码可以直接用于计划任务：

```powershell
schtasks /create /tn "Codex体检" /tr "python C:\path\codex_session_tool.py fix" /sc hourly
```

---

## 安全保证

这个工具处理的是你全部的聊天记录，所以边界划得很死：

- ✅ **永不永久删除任何文件** —— 一律走系统回收站
- ✅ **永不执行 `DELETE FROM threads`** —— 只改 `archived` 标记
- ✅ **永不修改** `session_index.jsonl`
- ✅ **永不改写历史 rollout 文件的内容**
- ✅ 写 `config.toml` 前先做 TOML 解析校验，解析失败直接中止不落盘
- ✅ 所有破坏性操作都有确认弹窗，并列出具体会影响哪些会话

> 关于为什么不"自动修复"历史里的脏 ID：那些 item ID 之间存在引用关系（`previous_response_id`、tool call ↔ tool output 配对等），字符串替换看着修好了，实际会把内部引用改坏。**风险远大于收益，所以本工具不做这件事。**

---

## 技术附录：根因分析

以下结论均来自本机实测，非推测。

### 一、`thread/list` 的隐式 provider 过滤

Codex app-server 在处理 `thread/list` 时，**如果请求没带 `modelProviders`，会把 `config.toml` 里当前的 `model_provider` 代入当过滤条件**。

对照实验（同一份 `state_5.sqlite` 副本、同一个二进制，只改 config 一个字段）：

| config 的 `model_provider` | 请求里的 `modelProviders` | 返回条数 |
|---|---|---|
| `custom` | `null` | **60** |
| `custom` | `["cc-switch-official"]` | 0 |
| `cc-switch-official` | `null` | **0** |
| `cc-switch-official` | `["custom"]` | 60 |

⚠️ **容易踩的坑**：从 `app.asar` 里能看到所有 `thread/list` 调用点都传 `modelProviders: null`，很容易据此判断"列表不按 provider 过滤"。**这是错的** —— 服务端会补默认值，光读前端调用点看不出来。必须实测。

### 二、CC Switch 的覆盖时机

CC Switch 自己的日志写得很清楚，**每个生命周期覆盖 `config.toml` 两次**：

```
[退出] 检测到接管残留，开始恢复 Live 配置（保留代理状态）...
[退出] codex Live 配置已从备份恢复
[启动] codex 标记为已接管，但 backup=false，正在重新接管并补齐 Live
[启动] Codex Live 配置已接管，代理地址: http://127.0.0.1:15721/v1
```

所以只改 `config.toml` 的修复撑不过一次重启，必须同时补 CC Switch 存储侧的两处。

相关上游 issue：[#5974](https://github.com/farion1231/cc-switch/issues/5974)（根因描述一致）、[PR #5735](https://github.com/farion1231/cc-switch/pull/5735)（官方修复，截至撰写时仍未合并）。

### 三、历史数据污染

CC Switch 的 `apiFormat = openai_chat` 转换层在把 Chat 响应转回 Responses 时，会合成不符合官方 schema 的 item：

```jsonc
{
  "type": "reasoning",
  "id": "803e9997-14ab-464a-bb9b-307f39973588",   // 裸 UUID，官方应为 rs_ 开头
  "summary": [],
  "content": [{ "type": "reasoning_text", ... }]  // 官方要求此处 maxItems = 0
}
```

以及 message item 的 `resp_<chatcmpl-xxxx>_msg` 形式 ID —— `chatcmpl-` 前缀是 Chat Completions 响应 id 的特征，坐实了来源。

replay 到官方 Responses 上游就会收到：

```
Invalid 'input[629].content': array too long. Expected an array with maximum length 0.
Invalid 'input[10].id': 'resp_..._msg'. Expected an ID that begins with 'msg'.
```

**规避方式**：把供应商设成原生 Responses 透传（`apiFormat = openai_responses`）可以阻止继续产生，但**已有的历史不会自动修复**。用 `scan --all` 可以查出哪些会话受影响。

相关上游 issue：[#5847](https://github.com/farion1231/cc-switch/issues/5847)、[#6260](https://github.com/farion1231/cc-switch/issues/6260)。

---

## 兼容性

在以下环境验证通过：

- Windows 11
- Codex Desktop `26.803.x` / codex-cli `0.147.0-alpha`
- CC Switch `3.19.2`
- Python 3.14

理论上兼容任何用 `~/.codex/state_5.sqlite` 的 Codex 版本。CC Switch 相关功能在没装 CC Switch 时会自动跳过。

## License

MIT
