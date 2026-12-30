# Mnema

[![Tests](https://github.com/MinaseSuzune/Mnema/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/MinaseSuzune/Mnema/actions/workflows/test.yml) · [MIT License](LICENSE)

**[交互演示](https://minasesuzune.github.io/Mnema/)** · [本地运行](#本地运行) · [接入 MCP](#连接编程助手) · [检索对照](#检索对照)

**给开发者和编程助手共用的本地项目决策簿。**

上次发版漏了两张地图瓦片。助手提议在 CI 里加一道 `pnpm check:tiles`。下个会话来写发布脚本时，这条检查到底算不算数？

在 Mnema 里，提议和生效是两件事。助手通过 MCP 查现行方案、提修改；你在网页上对照新旧版本，审核通过后，新会话才查得到这条要求。旧方案和修改理由留在版本历史里。

在线演示使用浏览器内的 Atlas 示例数据；下图是连接本地数据库的实际工作台。

![工作台对照待审提议与现行决策](preview.webp)

## 本地运行

需要 Python 3.11+ 和支持 FTS5 的 SQLite，推荐使用独立虚拟环境。在仓库根目录运行：

```sh
python -m pip install -e .
python -m uvicorn mnema.web:app --host 127.0.0.1 --port 8765
```

打开[工作台](http://127.0.0.1:8765/)，点「试用 Atlas 示例」。已经有项目时点「载入示例项目」。每次都会创建独立副本，无需模型或密钥。

1. 点「发布流程是什么？」。左侧已有一条待审提议，右侧查到的仍然是人工验收后部署。
2. 点「对比新旧版本」，核对修改理由，点「审核通过」。
3. 点「原题重查」。这次会看到 `pnpm check:tiles`。打开这条结果的「版本历史」，可以对照前后两份发布流程。

笔记保存后即可检索。需要审核、替代和留痕的内容，请用决策。

## 两个会话同时改一件事

- **两份提议都想替代同一版。** [SQLite 写事务](mnema/store.py)先检查修订号，再把旧版转入历史、批准新版并更新全文索引。同一主题只能有一个现行版本，后到的审核会得到 `409`。
- **模型还在回答，引用的记录变了。** [问答接口](mnema/web.py)先取资料，关闭读事务后再请求模型。返回前重新核对这批记录的修订号；如果有人修改、删除或替代了记录，工作台保留原问题，提示重新查询。修改无关笔记不会打断回答。

## 连接编程助手

在工作台右上角查看项目编号。把下面的 stdio 配置填入支持 MCP 的客户端，换成安装了本包的 Python 绝对路径和实际编号：

```json
{
  "mcpServers": {
    "mnema": {
      "command": "/path/to/venv/bin/python",
      "args": ["-m", "mnema.mcp", "--project", "1"]
    }
  }
}
```

Windows 下用 `venv/Scripts/python.exe` 的绝对路径。默认数据库是 `~/.mnema/workspace.sqlite3`；可用 `MNEMA_DB` 指定独立文件，网页和客户端需指向同一绝对路径。数据库放在仓库外。建议每个客户端配置只绑定所需项目。

- `search_knowledge(query)`：查询现行决策和笔记。未找到就应向用户核实。
- `get_decision_history(entry_id)`：按时间从旧到新查看已生效的决策及理由。
- `propose_decision(title, body, reason, replaces)`：提交待审提议。替代时传现行编号并沿用标题，新增时省略 `replaces`。回到网页点「刷新」再审核。

例如，在 Atlas 里让助手先查「包管理器」，再提议让 CI 用 `pnpm install --frozen-lockfile`。网页审核前后各开一个空白会话，要求它先调用 `search_knowledge` 再写安装命令。项目中始终适用的短规则仍可放在 `AGENTS.md`，频繁变化的决定按需查询。

## 语义检索与模型问答

默认用 SQLite FTS5 做 BM25 排序。中文按双字切分，英文保留 `C++`、`run_task` 等代码词。索引与笔记编辑、删除、决策生效在同一事务中更新。可分别开启以下能力，改完环境变量后重启对应进程：

| 配置 | 用途 |
| --- | --- |
| `MNEMA_BGE_DIR` | 先安装 `python -m pip install -e ".[dense]"`，再指向含 `model.onnx` 和 `tokenizer.json` 的本地 BGE-small-zh-v1.5 目录。以归一化 CLS 向量做余弦检索，与关键词排名用 RRF 融合。需要混排的 MCP 进程也要设此项。 |
| `MNEMA_LLM_URL` | OpenAI 兼容地址，含 `/v1`，例如 `http://127.0.0.1:8080/v1`。 |
| `MNEMA_LLM_MODEL` | 与上一个变量一起设置，填模型服务器接受的模型名。提取和问答都要求支持 JSON 对象输出。 |
| `MNEMA_LLM_KEY` | 可选的访问密钥，仅通过环境变量传入。 |

「AI 提取」把讨论转为草案，预览不会写库。从现行决策进入「从讨论提取新版本」可保留版本关系。

问答采用原文摘录。模型最多选三段，后端逐一核对编号和本次实际发出的正文或理由，缺乏依据时仍可浏览候选资料。例如「结果页每 3 秒查一次」和「支付回调多久重试」是不同的问题，引用真实也可能答非所问。问答上下文限 2,200 字符，BGE 编码前 512 个 token，长文建议拆成短笔记。

这是单人本机工具，没有账号权限体系，不要开放到公网。项目编号是工具的查询范围，不是系统权限隔离。提取会向配置的模型发送讨论，问答会发送问题和选中的资料片段；MCP 返回标题、正文、理由等信息，不含来源原文。请先确认接收方适合接触这些内容。

## 检索对照

[拾光剧场](benchmarks/cases.json)是一个虚构的票务项目，包含 30 条记录、60 道单目标问题和 12 道缺少答案的问题。每类按文件顺序每三题留一题。下表只统计留出的 **20 道有答案题**，Hit@K 表示目标记录出现在前 K 条的问题数，MRR@6 是前六名内的平均倒数排名，未命中计零。

| 方式 | Hit@1 | Hit@3 | MRR@6 |
| --- | ---: | ---: | ---: |
| SQLite FTS5 / BM25 | 16/20 | 18/20 | 0.850 |
| BGE-small-zh-v1.5 | 17/20 | 19/20 | 0.900 |
| RRF 混合检索 | 18/20 | 20/20 | 0.942 |

比如「把钱退回去的接口半天没回应，能直接再提交一次吗？」混排第一条是退款到账提醒，真正说明超时后要先查单的记录排在第三。这也是工作台保留多条来源的原因。

[检索实现](mnema/search.py)每路最多取 60 条，BGE 余弦门槛为 0.55，RRF 按 `1 / (60 + 名次)` 求和，同分时语义排名优先。开发集用于比较同分策略；留出题和开发题共用同一批记录。语义检索仍是全扫，进程内只保留上一次扫描的文档向量，下一问复用内容未变的条目。

```sh
python -m benchmarks.evaluate --split holdout --misses
```

默认只跑 BM25，配置 `MNEMA_BGE_DIR` 后同一命令比较三路。去掉 `--split holdout` 可看完整分组。评测使用临时数据库，不读取个人项目。参考环境：Python 3.11.9、SQLite 3.45.1、ONNX Runtime 1.32.0（CPU），`model.onnx` SHA-256 为 `69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a`。

无答案题单列：三路都为 12 道题找到了候选资料。配置语言模型后运行 `python -m benchmarks.evaluate --check-absent`，可逐题查看系统最终返回的内容。本机用 Qwen2.5-3B-Instruct Q4_K_M 和混合检索实测，12 道均显示资料不足，其中 8 道用于开发、4 道留出。这里统计的是整套问答的输出，不是模型本身的准确率。

## 验证

```sh
python -m unittest discover -s tests -v
```

离线用例使用临时数据库。`tests/test_web.py` 覆盖并发审核、过期编辑、索引同步和项目隔离；`tests/test_mcp.py` 在两个独立的 stdio 进程之间验证审核前后的检索与历史回查。无需在线模型。