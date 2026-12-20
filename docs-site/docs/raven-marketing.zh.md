# 用 Raven-Marketing 做数字营销

无论是营销活动计划、SEO/AEO/GEO 审计、内容简报、竞品分析、预算，还是完整的
12 步 engagement 流程，它们都遵循同一套方法论，而且第一步永远是先读品牌自己的
资料。Raven-Marketing 替你跑通这套方法论，一切以品牌背景为依据，并且每次「对外
写入」都要先经过人的确认。

Raven-Marketing 是一个随 Raven 内置的 ACP 智能体。它在首次启动时拉取开源的
[Digital Marketing Pro](https://github.com/indranilbanerjee/digital-marketing-pro)
（DMP）语料库——164 个技能、24 份专家角色说明和一套纯标准库的 Python 工具链——再通过
Raven 自带的技能、文件和 shell 工具把它们暴露出来。语料库是下载而非内嵌：它有自己
的许可证和发布节奏，启动器在首次启动时锁定并校验某个具体 tag。

## 能做什么

- **品牌建档**——每个技能都会读的品牌资料：语调、受众、商业模式、渠道、合规。
- **策略**——营销活动计划、预算分配、进入市场、定位、漏斗与渠道组合，按
  30/60/90 天分阶段展开。
- **SEO / AEO / GEO**——网站审计并整理成计划，以及覆盖 Google AI Mode、AI
  Overviews、ChatGPT、Perplexity 等平台的 AI 可见度检查。
- **内容**——简报、日历、改写复用，以及经事实核查的文案。
- **付费媒体、邮件与 CRM**——渠道计划、预算、连接器（按需开启）。
- **分析**——仪表盘、归因与持续改进闭环。

12 步 engagement 流程是整个语料库的主干：每个品牌按同样的顺序走完同样的步骤，
产出同样的四份核心文档，跨品牌的产出因此保持一致。

## 工作原理

启动器（`agents/raven-marketing/run.py`）继承宿主 Raven 的模型和提供方，然后在首次
启动时拉取 DMP：

1. 从 codeload 下载锁定的 `v3.47.0` tag。
2. 校验 sha256，安全解压（拒绝路径穿越），并确认 `plugin.json` 和至少 100 个技能存在。
3. 通过 `skillForge.localDirs` 挂载这 164 个技能，`find_skill` / `read_skill` 像发现
   其他本地技能一样发现它们。
4. 用同名工具替换 `exec`，给子进程环境加入 `CLAUDE_PLUGIN_ROOT`、
   `CLAUDE_MARKETING_HOME` 和 `DIGITAL_MARKETING_PRO_PUBLISH_DIR`，并把
   `python`/`python3` 指向正在运行的解释器。
5. 在「对外写入」前加装一个工具门控。

离线机器把 `MARKETING_DMP_DIR` 指向同 tag 的已有 checkout，即可跳过下载。

## 配置

在 `agents/raven-marketing/.env` 中设置以下任意变量（或导出为环境变量，环境变量优先）：

| 变量 | 默认值 | 含义 |
| --- | --- | --- |
| `MARKETING_DMP_DIR` | *(无)* | 已有的 DMP checkout；跳过下载和锁定校验 |
| `MARKETING_STATE_ROOT` | `<raven home>/workspace/subagent_sessions/raven-marketing` | 产品持久化的一切 |
| `MARKETING_ACP_HOME` | `<raven home>/subagent_sessions/raven-marketing/acp` | 引擎的 Agent home |
| `MARKETING_HOME` | `<state root>/marketing_home` | `CLAUDE_MARKETING_HOME`：品牌、计划、报告 |
| `MARKETING_PUBLISH_DIR` | `<state root>/deliverables` | 对外交付物 |

无需配置密钥：智能体继承宿主的提供方和凭据。在宿主设置里切换模型，或每次派发时用
`RAVEN_PARENT_MODEL` 指定。

## 模型与模式

智能体运行在宿主的模型上（在 PlusVibe 宿主上即 `custom` 提供方）。三种模式在思考
强度与迭代次数上取舍：

| 模式 | 思考强度 | 适用场景 |
| --- | --- | --- |
| `medium` | 宿主默认 | 普通任务——简报、审计、计划 |
| `high` | high | 一遍搞不定的多步 engagement |
| `max` | xhigh | 从接单到增长计划的完整 12 步 engagement |

## 对外写入需要明确同意

对外写入指发布、邮件、广告、CRM 变更，或任何在工作区之外产生实际作用的动作。DMP
用一次性审批记录做门控：智能体先准备预览，请求用户明确同意，记录审批，然后才真正
触发。

Raven-Marketing 在其上再加一层机械校验：工具门控会拒绝任何执行
`connector_executor.py`（带实写标志）或 `approval-manager.py`（`approve` /
`create-standing`）的 `exec`，除非有人通过宿主的提问确认了这条具体命令。这个检查是
对命令文本的字符串匹配，与 DMP 自带的 Claude Code hook 有同样的局限——不点名这些
脚本的命令它看不见，所以请把宿主的权限档位保持在 `ask` 或 `smart`。

## 品牌状态与交付物

每个技能都从 `CLAUDE_MARKETING_HOME/brands/<slug>/` 读取品牌资料。默认情况下这棵树
位于产品状态根目录，不会写进宿主 home。成品发布到
`DIGITAL_MARKETING_PRO_PUBLISH_DIR/<brand>/`，并在回复中以绝对路径给出；相对路径相对
会话工作目录解析，而不是智能体 home。

## 启用与验证

该目录像其他内置智能体一样被自动发现——无需注册步骤。加入后重启网关，再确认就绪：

```bash
raven subagents list
# 或者，针对本地 checkout：
python agents/raven-marketing/install.py
```

启动器宁可大声失败也不静默降级：缺少模型提供方、checkout 损坏或版本不对、下载失败
且没有缓存，都会在日志中写明原因和解决办法。

## 使用

让宿主把营销任务派发出去，或直接与该实例对话：

- “为 Northwind Roasters 建档——精品咖啡、DTC、Instagram、温暖/专业的语调。”
- “对当前品牌做一次完整 SEO 审计，把结论整理成 PLAN.md。”
- “做 Q3 营销活动计划：目标、渠道组合、预算、时间线、KPI。”

把请求按用户的原文转交给智能体，并说明涉及哪个品牌。它只会在品牌资料和自己的默认值
都无法决定时提问，并且绝不会在没有上述明确同意的情况下对外写入。

## 测试

`tests/test_agents_marketing_launcher.py` 固定了启动器：语料库拉取（下载、锁定、
路径穿越拒绝）、技能挂载、渲染出的插件片段、身份文件与模式目录。
`tests/test_agents_marketing_flow_exec.py` 固定了 exec 环境和对外写入门控。用
`uv run pytest tests/test_agents_marketing_*.py` 运行。
