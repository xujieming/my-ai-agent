# JARVIS

一个面向 Windows 的本地编程 Agent，支持浏览器工作台和 PowerShell 终端。它使用 DeepSeek 或 Claude 理解任务，可以读文件、写文件、局部修改代码并运行 PowerShell 命令。

## 快速开始

需要 Python 3.10 或更新版本、PowerShell 和 DeepSeek API Key。运行源码只用 Python 标准库。

1. 在 PowerShell 中获取源码。已经下载源码的话，进入包含 `agent.py` 的目录即可。

   ```powershell
   git clone https://github.com/xujieming/my-ai-agent.git
   Set-Location .\my-ai-agent
   ```

2. 在 `agent.py` 同目录创建 UTF-8 文本文件 `.env`，填入自己的 Key。

   ```dotenv
   DEEPSEEK_API_KEY=你的DeepSeek密钥
   ```

   程序默认使用 `deepseek-flash`。密钥优先从同名环境变量读取，其次读取 `.env`，也可以在启动时按终端提示输入。

3. 启动 Web 工作台。

   ```powershell
   python -X utf8 .\agent.py --web
   ```

   浏览器会自动打开。在输入框试试「查看当前项目结构，告诉我从哪个文件开始读」。默认工作区是启动时所在目录。要操作另一个项目，可以在侧栏点 `＋` 添加目录，或启动时传入 `--workspace` 和目标目录。

## Web 工作台

- **工作区**　点击铅笔可以改显示名称，留空恢复文件夹名。同名工作区会显示各自的路径。历史和工具操作仍关联原目录。
- **会话**　点击「新建会话」打开空白页，发送第一条消息后才保存到历史。首轮任务成功结束后，模型会后台拟一个短标题。手动改过的标题优先，拟名失败时保留原标题。点击历史记录可继续对话，点铅笔可改名，点 `×` 可删除。删除有消息的会话需要确认，正在运行的会话要先停止。
- **运行**　回复和工具状态实时更新。点击「停止」可中止模型请求或正在运行的 PowerShell 命令。停止前已完成的文件修改会保留。同一个工作区一次运行一个任务。
- **上下文**　对话变长时会自动总结较早的消息，也可以手动点「压缩上下文」。原始聊天记录仍可查看。

Web 服务只监听 `127.0.0.1`，默认自动选端口。用 `--port` 指定端口，或用 `--no-open` 只在终端显示完整访问地址。在启动服务的终端按 `Ctrl+C` 关闭工作台。

### 在网页上审批 PowerShell

输入框下方可以选择当前工作区的 PowerShell 审批模式。重启工作台后恢复为「请求批准」。

| 模式 | 执行方式 |
| --- | --- |
| 请求批准 | 默认模式。逐条显示完整命令、工作目录和超时，等你批准或拒绝。 |
| 帮我批准 | 自动放行少量固定的只读命令，如 `Get-Location`、`Get-ChildItem -Name`。带路径参数、管道、多个语句或其他命令都需要确认。 |
| 完全访问权限 | 确认开启后，PowerShell 按当前 Windows 账户的权限直接执行。 |

刷新网页后，可以回到原会话继续处理待审批的命令。拒绝会跳过该命令，点击「停止」会取消整个任务。已等待审批的命令仍需要单独决定。上述模式控制 Web 版的 PowerShell 调用，文件工具继续使用工作区路径检查，PowerShell 进程继承当前账户的系统权限。

如果页面提示服务还未加载 PowerShell 审批，在原终端按 `Ctrl+C` 停止服务，再重新启动并打开终端显示的完整地址。需要固定地址时，可以启动时加 `--port 55599`。

## 终端用法

用 `--trace` 在终端查看工具调用。输入 `/exit` 结束交互，或者在命令末尾传入任务，执行一次后退出。

```powershell
python -X utf8 .\agent.py --trace
python -X utf8 .\agent.py --trace '检查当前 Git 分支和未提交的改动。'
```

Web 和终端都可用 `--claude` 切换模型服务。请在 `.env` 或环境变量中设置 `ANTHROPIC_API_KEY` 和 `ANTHROPIC_MODEL`。

## 本地 Skill

Web 和终端都能发现工作区的 `.agents/skills/<名称>/SKILL.md`、`skills/<名称>/SKILL.md`，以及 Agent 自带或放在程序旁的 `skills`。同名时优先用工作区的版本。每次发送任务都会重新发现技能。

给 `SKILL.md` 写上 `name`、`description` 和 Markdown 正文即可。模型先看到目录里的名称和简介，需要时会调用 `load_skill`，正文这时才进入对话上下文。当前支持常用的文本元数据格式，正文上限 64 KiB。

自带的 [修改项目后验证](skills/verify-changes/SKILL.md) 会根据改动选择项目已有的检查。可以试着发送「用修改项目后验证技能检查当前工作区的改动」。终端的 `--trace` 和 Web 的工具记录都能看到 `load_skill`。Web 里的 PowerShell 操作沿用当前工作区的审批模式。

自带的 [创建本地 Skill](skills/create-skill/SKILL.md) 可以把可重复的流程保存为当前工作区的技能。可以试着发送「把刚才检查 README 链接和命令的步骤保存成一个项目 Skill」。在下一条消息里就可以请 Agent 使用新技能。

## 数据与权限

- **Web 历史**保存在本机 SQLite 文件 `%LOCALAPPDATA%\MyAIAgent\sessions.sqlite3`。不同工作区默认共用这个数据库，重启后可以继续。用 `--data-dir` 指定其他存放目录。
- **终端历史**留在进程内存里，退出进程后清空。
- **模型通信**通过 HTTPS 把当前任务需要的对话和工具结果发送给所选服务。存放密钥的 `.env` 请保存在本机。
- **工具权限**　`read`、`write` 和 `edit` 限定在工作区内，并保护 Agent 自身的 `.env`。`powershell` 从工作区启动，按当前 Windows 账户的权限执行命令。

## 构建 Windows 单文件版

在仓库目录用 Windows x64 Python 安装 PyInstaller 并构建。生成的 `dist\jarvis.exe` 内置 Python 运行时和网页资源。

```powershell
python -m pip install PyInstaller
python -m PyInstaller --onefile --console --noupx --name jarvis `
  --python-option 'X utf8' `
  --add-data "${PWD}\web_ui.html:." `
  --add-data "${PWD}\web_ui.css:." `
  --add-data "${PWD}\web_ui.js:." `
  --add-data "${PWD}\skills\verify-changes\SKILL.md:skills/verify-changes" `
  --add-data "${PWD}\skills\create-skill\SKILL.md:skills/create-skill" `
  --distpath dist --workpath .build\work --specpath .build .\agent.py
```

```powershell
.\dist\jarvis.exe --web
```

分发时只需分享 exe，接收者可以把自己的 `.env` 放在 exe 同目录，或在启动时输入密钥。省略 `--web` 会进入终端模式。 [PyInstaller 构建选项](https://pyinstaller.org/en/stable/usage.html)

## 代码导览

| 文件 | 作用 |
| --- | --- |
| [`agent.py`](agent.py) | 命令行参数、密钥配置和启动入口 |
| [`runtime.py`](runtime.py) | 模型请求、工具执行、结果回传组成的 Agent 循环 |
| [`model.py`](model.py) | DeepSeek / Claude 请求、流式响应和截断重试 |
| [`workspace_tools.py`](workspace_tools.py) | 实现 `read`、`write`、`edit` 和 `powershell` |
| [`skill_catalog.py`](skill_catalog.py) | 发现本地技能并按需读取正文 |
| [`web_app.py`](web_app.py)、[`web_ui.js`](web_ui.js) | 本机 Web 服务、任务控制和页面交互 |
| [`session_store.py`](session_store.py) | SQLite 会话存储、工作区别名和上下文压缩 |
