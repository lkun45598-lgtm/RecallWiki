# RecallWiki

**Traceable project context with human-reviewed knowledge.**

RecallWiki 是一个自托管的共享项目上下文服务。它将导入材料的提取文本、项目决定、工作快照和待办候选组织在同一个 SQLite 数据库中，通过 Model Context Protocol（MCP）供不同 AI 工具读取，并提供独立的人工审核界面。

它面向需要在多个工具或会话中持续推进项目的个人用户：保留结论的来源、时间和适用范围，在切换工具时按需取得相关上下文。已采用的知识、AI 自报的进展与尚未确认的候选分别记录。

> **当前阶段：0.1.0，共享核心。** 本次发布包含文本导入、来源版本、项目上下文、stdio MCP、候选审核与数据库备份。飞书、腾讯会议和 ChatGPT 历史的专用采集器仍在规划中。

## 核心能力

| 能力 | 当前实现 |
|---|---|
| 项目组织 | 通过项目 ID、名称或别名解析项目；名称存在歧义时显式报错 |
| 材料导入 | 支持 UTF-8 Markdown、纯文本和可提取文字的 PDF |
| 来源追溯 | 保存提取文本的修订记录；通过来源 ID、版本和行/页定位回读证据 |
| 共享上下文 | 返回当前已确认知识、带时间的工作快照、相关材料索引及未展开内容提示 |
| 候选审核 | 分别记录知识与待办；支持修改、确认、拒绝和明确替代旧结论 |
| 跨工具读取 | 提供六个 stdio MCP 工具；接入同一数据库的客户端读取同一组项目记录 |
| 备份验证 | 使用 SQLite backup API 创建备份，并检查数据库完整性与内部引用 |

导入器保存的是**提取后的文本**。原始 PDF 文件、图片和其他二进制附件仍需由用户另行保留。

## 内容与状态

RecallWiki 将来源、工作记录和待确认结论分开建模，避免将讨论过程直接当作已采用的知识。

| 对象或状态 | 含义 |
|---|---|
| `SourceDoc` / `SourceRef` | 一份来源文本及其可定位的修订引用；旧版本仍可按引用读取 |
| `reported` | 工作快照，由提交者自报；包含时间和来源引用 |
| `pending` | 待本人审核的知识或待办候选 |
| `approved` | 用户确认采用的候选版本；替代关系决定当前有效条目 |
| `rejected` | 被拒绝的候选，保留审核记录 |
| `validation` | 提交者声明的依据状态：`unverified` 或 `source_supported`；与审核状态独立 |

**确认采用不等于科学验证通过。** `source_supported` 也是提交元信息；系统不会自动判断论文结论、实验结果或引用内容是否真实正确。

待办使用单独的 `todo` 类型。负责人和期限没有明确依据时留空，审核流程不承担消息通知或自动催办。待办目前在审核页面查看；现有 MCP 不提供已确认待办的列表读取工具。

## 工作流程

```mermaid
flowchart LR
    A[导入材料文本] --> B[(SQLite 来源与版本)]
    B --> C[MCP 项目上下文与原文读取]
    C --> D[AI 工具开展任务]
    D --> E[reported 工作快照]
    D --> F[pending 知识或待办]
    F --> G[用户在独立页面审核]
    G --> H[当前有效的 approved 知识]
    G --> I[approved 待办：审核页查看]
    E --> C
    H --> C
```

推荐的客户端调用顺序：

1. 用 `resolve_project` 确认项目。
2. 用 `get_context` 获取任务相关背景，检查状态、时间与未展开内容。
3. 用 `search` 查找材料，再通过 `read_source` 核对具体来源版本。
4. 任务结束后，通过 `submit_snapshot` 记录进展；仅将最终采用的决定、可复用经验或待办通过 `propose` 提交审核。

详细约定见 [客户端上下文工作流](integrations/context-workflow.md)。客户端需要实际执行这些调用；注册 MCP 本身不保证每次任务都会自动读取或提交上下文。

## 快速开始

### 环境要求

- Python 3.11 或更高版本。
- [uv](https://docs.astral.sh/uv/)，用于按照 `uv.lock` 创建环境和安装依赖。
- 使用 MCP 时，需要支持 stdio MCP 的客户端。

以下命令适用于 PowerShell 和常见 POSIX shell。当前 Python 分发名为 `personal-knowledge`，模块名为 `personal_knowledge`，命令名为 `knowledge`；保留这些名称以兼容现有客户端配置。

### 安装并导入示例材料

```sh
git clone https://github.com/lkun45598-lgtm/RecallWiki.git
cd RecallWiki
uv sync --frozen

uv run --frozen knowledge init --db data/knowledge.sqlite3
uv run --frozen knowledge project add --db data/knowledge.sqlite3 --id demo --name Demo --alias demo-project
uv run --frozen knowledge import --db data/knowledge.sqlite3 --project demo README.md
uv run --frozen knowledge context --db data/knowledge.sqlite3 --project demo --task MCP
```

这些步骤仅初始化数据库并导入来源，不会产生已审核的长期知识。项目通过 `knowledge project add` 注册；[项目元信息示例](config/projects.example.toml) 目前不由 CLI 自动加载。

### 启动人工审核页面

```sh
uv run --frozen knowledge review --db data/knowledge.sqlite3 --host 127.0.0.1 --port 8765
```

浏览器访问 `http://127.0.0.1:8765/review`。启动程序会在数据库所在目录生成 `review-access.txt`，并在终端提示文件位置。**由用户本人打开文件并输入访问码；不要将访问码交给 AI。**

审核页支持查看来源、修改候选、确认和拒绝。访问码属于当前审核服务进程；重启后需要重新登录。端口已占用时，可通过 `--port` 指定其他空闲端口。

### 接入 MCP 客户端

stdio 服务入口：

```sh
uv run --frozen knowledge mcp --db data/knowledge.sqlite3
```

客户端配置建议直接使用虚拟环境中的 Python 和数据库的**绝对路径**，避免依赖客户端的工作目录：

```json
{
  "mcpServers": {
    "personal_knowledge": {
      "command": "C:/path/to/RecallWiki/.venv/Scripts/python.exe",
      "args": [
        "-m", "personal_knowledge", "mcp",
        "--db", "C:/path/to/RecallWiki/data/knowledge.sqlite3"
      ]
    }
  }
}
```

将示例路径替换为实际安装位置。Linux/macOS 使用对应虚拟环境的 `.venv/bin/python`。配置参考：[Codex TOML](integrations/codex.example.toml)、[Claude Code JSON](integrations/claude.example.json)。`personal_knowledge` 是示例中的客户端注册名。

多个客户端应连接**同一个数据库**。跨机器使用时，可通过 SSH 在数据库所在主机启动 stdio 服务，例如：

```sh
ssh -T your-server-alias /absolute/path/to/RecallWiki/.venv/bin/python -m personal_knowledge mcp --db /absolute/path/to/RecallWiki/data/knowledge.sqlite3
```

该方式要求预先配置 SSH 访问，并在远端安装运行环境。审核页面保持 loopback 绑定，远程操作可使用 SSH 端口转发。stdio MCP 不需要对公网开放 HTTP 服务。

## MCP 接口

| 工具 | 作用 | 写入行为 |
|---|---|---|
| `resolve_project` | 根据项目 ID、名称或别名唯一解析项目 | 无 |
| `search` | 在指定项目当前来源中进行字面关键词匹配 | 无 |
| `read_source` | 读取指定来源版本及行/页位置的文本 | 无 |
| `get_context` | 组合已确认知识、工作快照和材料索引 | 无 |
| `submit_snapshot` | 保存带来源引用的工作快照 | 写入 `reported` 快照 |
| `propose` | 提交知识或待办候选 | 写入或复用候选；不执行审核 |

MCP 接口不提供确认或拒绝工具。人工审核在独立 Web 界面完成；候选修订和审核使用版本检查，避免静默覆盖已变化的内容。

## 实现范围与部署边界

- **检索**：当前实现是标准化后的字面匹配，尚未集成 BM25、向量检索或跨语言语义检索。`get_context` 未检索命中时会显式回退到项目材料索引，最多列出前20份来源。
- **上下文预算**：按正文字符数控制展开量，并返回省略项或原文展开提示；这不是模型 token 预算，也不保证整个响应对象的字节大小。
- **材料采集**：当前使用 CLI 手动导入。飞书消息、腾讯会议云录制/逐字稿、ChatGPT 导出包和服务器项目的自动采集尚未实现；Office 文档、扫描 PDF OCR 也不在当前导入范围内。
- **知识提炼**：候选由客户端 AI 或调用程序提交。服务自身不在后台运行模型、不训练模型，也不自动将完整聊天总结为长期知识。
- **部署模型**：面向单用户、受信主机环境。按项目组织数据不等于多租户访问控制；具有数据库写权限或同等主机权限的程序仍可直接修改数据。
- **审核边界**：应用层将 MCP 提交接口与人工审核页面分开。审核服务仅允许 loopback 绑定，使用访问码、会话与同源请求检查；它不是针对具备主机写权限的程序设计的强隔离系统。

## 备份与验证

```sh
uv run --frozen knowledge backup --db data/knowledge.sqlite3 --output data/backups/knowledge-backup.sqlite3
uv run --frozen knowledge verify-backup --db data/backups/knowledge-backup.sqlite3
```

备份要求源数据库已存在，并拒绝覆盖已有目标。验证包括 SQLite 完整性、外键与来源/候选引用；不验证材料的科学真实性，也不备份外部原始附件。当前不提供自动恢复命令，恢复前应保留现有数据库并在独立副本上验证。

## 开发

```sh
uv sync --frozen
uv run --frozen pytest -q
uv run --frozen knowledge --help
```

测试覆盖来源修订、上下文构造、候选生命周期、审核请求校验、备份与真实 stdio MCP 会话。测试结果只说明所覆盖的行为，不代表所有客户端、部署环境或未来采集器均已通过验收。

```text
src/personal_knowledge/  数据模型、存储、导入、上下文、审核、CLI 与 MCP
tests/                  核心行为与回归测试
integrations/           客户端配置示例与上下文调用约定
config/                 项目元信息示例
scripts/                通用运行与备份验证脚本
```

后续工作重点为可定位的段落检索、来源专用的增量采集，以及保留时间、角色与修订关系的候选提炼。数据库、访问码、凭据和个人项目材料不进入仓库。

## 许可证

[MIT License](LICENSE)。
