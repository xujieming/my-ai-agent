# 本地编程 Agent

一个使用 DeepSeek 的终端编程 Agent，能读取和修改工作区文件，也能通过 PowerShell 运行项目命令。需要 Python 3.10 或更新版本和 PowerShell，使用 Python 标准库。

## 启动

程序默认使用 `deepseek-flash`，读取 `agent.py` 同目录下 `.env` 的 `DEEPSEEK_API_KEY`。同名环境变量优先，二者都为空时会在终端提示输入。

```powershell
Set-Location E:\work\my-ai-agent
python -X utf8 .\agent.py --trace
```

启动后直接输入任务，可以在同一会话里追问。输入 `/exit` 结束。会话历史保存在本次进程的内存里。`--trace` 显示工具调用和模型重试。DeepSeek 输出被截断时，会提高输出上限并重试当前模型请求。

用 `--workspace` 指定另一个项目。省略时操作当前目录。把任务作为最后一个参数传入，可以执行一次后退出。

```powershell
python -X utf8 E:\work\my-ai-agent\agent.py --workspace 'E:\work\你的项目' --trace '检查当前分支及未提交的改动，给出摘要。'
```

`--claude` 可切换到 Claude，使用 `ANTHROPIC_API_KEY` 和 `ANTHROPIC_MODEL` 配置。

## 本机 Web 工作台

在 PowerShell 中启动。程序会打开浏览器，本地服务仅监听 `127.0.0.1`。使用 `--no-open` 可以只打印访问地址，使用 `--port` 可以指定端口。

```powershell
python -X utf8 .\agent.py --web --workspace 'E:\work\my-ai-agent-project01'
```

左侧可添加或选择工作区、创建会话、打开历史继续对话。Web 会话默认存放在 `%LOCALAPPDATA%\MyAIAgent\sessions.sqlite3`，可用 `--data-dir` 指定其他目录。重启后再次打开同一工作区即可看到历史。

回复和工具状态随执行更新。点「停止」可以中止模型请求或当前 PowerShell 命令，已完成的文件操作和工具结果会保留。每个工作区同一时间运行一个任务。

上下文超过约 64,000 个估算 tokens 时，程序会将较早内容总结为摘要并保留最近约 16,000 个 tokens。也可用「压缩上下文」手动整理。原始消息继续显示在会话历史里。

## Windows 单文件版

分享 `dist/my-ai-agent.exe` 即可。它面向 Windows x64，包含 Python 运行时。接收者可以直接双击，或者在 PowerShell 里指定工作区。

```powershell
.\my-ai-agent.exe --workspace 'C:\你的项目' --trace
```

加上 `--web` 可从 exe 打开浏览器工作台。

启动时使用接收者自己的 DeepSeek API 密钥。也可以在 exe 同目录创建一个 `.env`，填入 `DEEPSEEK_API_KEY=自己的密钥`，或设置同名环境变量。单文件不包含本机配置文件。

使用已安装 PyInstaller 的 Windows x64 Python 环境，可以在项目目录重建。

```powershell
python -m PyInstaller --onefile --console --noupx --name my-ai-agent --python-option 'X utf8' --add-data "$PWD\web_ui.html:." --add-data "$PWD\web_ui.css:." --add-data "$PWD\web_ui.js:." --distpath dist --workpath .build\work --specpath .build .\agent.py
```

## 工具

| 工具 | 用途 |
|---|---|
| `read` | 按行读取 UTF-8 文本，参数可指定起始行和行数 |
| `write` | 新建文件或写入完整内容，自动创建父目录 |
| `edit` | 替换一处唯一匹配的旧文本，保留文件的换行风格和 UTF-8 BOM |
| `powershell` | 运行命令并返回退出码和输出，默认超时 60 秒 |

文件工具将路径限定在工作区，Agent 自身的 `.env` 不对这三个文件工具开放。PowerShell 从工作区启动，使用当前账户的权限。四个工具的结果会作为对话上下文发送给所选模型。

`agent.py` 负责会话和工具循环，`workspace_tools.py` 定义并执行工具，`model.py` 调用模型 API。
