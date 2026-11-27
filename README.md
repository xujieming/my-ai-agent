# JARVIS

JARVIS 是一个面向 Windows 的本地编程助手，可以在浏览器或 PowerShell 终端里使用。选定工作区后，你可以让它解释代码、修改文件、执行命令和验证改动。默认使用 DeepSeek，也支持 Claude。

## 快速开始

运行源码需要 Python 3.10 或更新版本、PowerShell 和模型 API 密钥。Python 部分只使用标准库。

1. 获取源码。已有源码时，直接进入 `agent.py` 所在目录。

   ```powershell
   git clone https://github.com/xujieming/my-ai-agent.git
   Set-Location .\my-ai-agent
   ```

2. 在 `agent.py` 同目录创建 UTF-8 文本文件 `.env`，填入自己的 DeepSeek 密钥。

   ```dotenv
   DEEPSEEK_API_KEY=你的DeepSeek密钥
   ```

3. 启动 Web 工作台。浏览器会自动打开，可以先问「看看当前项目结构，告诉我应该从哪个文件读起。」

   ```powershell
   python -X utf8 .\agent.py --web
   ```

## 日常使用

### Web 工作台

默认工作区是启动命令所在的目录。可以在侧栏点 `＋` 添加工作区，也可以启动时指定目录。点工作区旁的铅笔可以设置显示别名，留空会恢复文件夹名。

```powershell
python -X utf8 .\agent.py --web --workspace 'E:\work\my-ai-agent-project01' --port 55599
```

- **继续会话**　「新建会话」打开空白页，首次发送后才入库。从侧栏点历史会话即可继续。首轮任务成功后会自动拟名，手动改过的标题优先。可以在侧栏改名或删除，删除运行中的会话前需要先停止任务。
- **查看和停止任务**　回复和工具结果实时显示。同一工作区一次运行一个任务。点「停止」可取消当前任务，已完成的文件修改会保留。
- **压缩上下文**　长会话会自动总结较早的内容，也可以手动点「压缩上下文」。原始聊天记录仍可查看。
- **达到轮数上限**　每次任务最多进行 20 轮模型调用。触及上限后，可以在原会话接着发消息，请 JARVIS 根据已有工具结果继续。

Web 服务监听 `127.0.0.1`，默认自动选择端口。`--port` 固定端口，`--no-open` 只在终端打印完整地址。重启后请打开新打印的完整地址。在启动服务的终端按 `Ctrl+C` 停止服务。

### 终端

省略 `--web` 进入终端模式。`--trace` 显示工具调用。交互时输入 `/exit` 退出，也可以在命令末尾传入任务，执行一次后退出。

```powershell
python -X utf8 .\agent.py --trace
python -X utf8 .\agent.py --trace '检查当前 Git 分支和未提交的改动。'
```

## 工具与审批

`read`、`write` 和 `edit` 用于读取、写入和局部修改工作区内的文件，并会保护 JARVIS 自身的 `.env`。`powershell` 从工作区启动，按当前 Windows 账户的权限执行。下面的审批模式仅适用于 Web 版的 PowerShell 命令。

| 网页上的模式 | 执行方式 |
| --- | --- |
| 请求批准 | 默认模式。逐条显示完整命令、工作目录和超时，等待批准或拒绝。 |
| 帮我批准 | 自动放行少量固定的只读命令，如 `Get-Location` 和 `Get-ChildItem -Name`。其他命令仍需确认。 |
| 完全访问权限 | 确认开启后，直接执行 PowerShell 命令。 |

模式按工作区设置，重启服务后恢复为「请求批准」。刷新网页后可回到原会话处理待审批命令。拒绝会跳过这条命令，「停止」会取消整个任务。切换模式后，已经等待审批的命令仍需单独决定。

如果页面提示服务还未加载 PowerShell 审批，请停止旧服务，再启动并打开终端打印的新地址。

## 本地 Skill

可以直接用自然语言调用下面两个内置 Skill。调用时，网页工具记录和终端的 `--trace` 都会显示 `load_skill`。

| 内置 Skill | 可以这样说 |
| --- | --- |
| [修改项目后验证](skills/verify-changes/SKILL.md) | 用「修改项目后验证」检查当前改动，告诉我跑了哪些检查。 |
| [创建本地 Skill](skills/create-skill/SKILL.md) | 把刚才检查 README 链接和命令的步骤保存成一个项目 Skill。 |

自定义 Skill 放在工作区的 `.agents/skills/<名称>/SKILL.md` 或 `skills/<名称>/SKILL.md`。也可以放在程序旁的 `skills/` 目录供各工作区使用，同名时优先采用工作区内的版本。

在 `SKILL.md` 顶部的 YAML 元数据中填写 `name` 和 `description`，下面写 Markdown 正文。`name` 应与目录名相同，例如 `check-docs`。JARVIS 每次收到任务都会重新发现技能。模型先看到名称和简介，需要时再加载正文，正文上限为 64 KiB。

## 模型配置与会话存储

- **DeepSeek**　默认使用 `deepseek-flash`。密钥优先读取环境变量 `DEEPSEEK_API_KEY`，其次读取 `.env`，也可以在启动时按终端提示输入。
- **Claude**　设置 `ANTHROPIC_API_KEY` 和 `ANTHROPIC_MODEL`，然后给启动命令加 `--claude`。
- **模型通信**　当前任务需要的对话和工具结果会通过 HTTPS 发给所选模型服务。配置密钥的 `.env` 应留在本机。
- **Web 会话**　默认保存到 `%LOCALAPPDATA%\MyAIAgent\sessions.sqlite3`。各工作区共用这个数据库。需要独立存储时，用 `--data-dir` 指定另一个目录。
- **终端会话**　历史保存在进程内存中，退出后清空。

## 构建与分享 Windows 单文件版

在仓库目录用 Windows x64 Python 安装 PyInstaller，再执行构建命令。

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

把生成的 `dist\jarvis.exe` 分享给别人即可。使用者可以在 exe 同目录创建自己的 `.env`，也可以在终端启动时输入密钥。加 `--web` 打开浏览器工作台，直接运行进入终端模式。

```powershell
.\dist\jarvis.exe --web
```

## 代码导览

想看 Agent 怎么运转，可以先读 `runtime.py`。每一轮由模型决定是否调用工具，Python 执行工具并把结果传回模型，直到模型给出最终答复或本次运行停止。

| 文件 | 作用 |
| --- | --- |
| [`agent.py`](agent.py) | 命令行入口、模型配置和系统提示词 |
| [`runtime.py`](runtime.py)、[`model.py`](model.py) | Agent 循环、模型请求、流式响应和截断重试 |
| [`workspace_tools.py`](workspace_tools.py)、[`skill_catalog.py`](skill_catalog.py) | 文件与 PowerShell 工具、本地 Skill 发现和加载 |
| [`web_app.py`](web_app.py)、[`web_ui.js`](web_ui.js) | 本机 Web 服务、任务控制和页面交互 |
| [`session_store.py`](session_store.py) | SQLite 会话存储、工作区别名和上下文压缩 |
