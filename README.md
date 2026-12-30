# Mnema

[![CI](https://github.com/MinaseSuzune/Mnema/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/MinaseSuzune/Mnema/actions/workflows/test.yml) · [MIT License](LICENSE)

**[在线演示](https://minasesuzune.github.io/Mnema/)** · [本地运行](#本地运行) · [接入 MCP](#接入-mcp) · [检索源码](mnema/search.py) · [检索评测](#检索评测)

Mnema 把项目笔记和技术决策保存在本地，供编程助手在不同会话中查询。助手可以通过 MCP 提交修改建议，由开发者在网页上审核。

比如，项目从 npm 迁移到 pnpm 后，助手再查「包管理器」，得到的安装命令就是 `pnpm install`。要了解当初为什么换掉 npm，可以查这条决策的版本历史。

## 演示

在[在线演示](https://minasesuzune.github.io/Mnema/)中，编程助手给地图网站 Atlas 提了一条建议：每次发布前，先自动检查地图文件是否齐全。

这条建议还没通过审核，所以助手查到的仍是原来的发布流程。点「批准 #20」，再点「开新会话查询」，对比两次查询结果，只有第一行是新增的：

```diff
+ CI 先运行 pnpm check:tiles，检查失败则停止发布
  构建预览站
  人工验收后部署
```

打开「版本历史」可以查看修改前的流程和这次改动的原因。如果重置示例后改选「拒绝」，助手查到的就还是原来的两步。

演示在浏览器内运行。下面是本地工作台中的同一份提议。

![Atlas 发布流程：对照现行决策和待审提议](preview.webp)

## 本地运行

需要 Python 3.11 及以上版本和支持 FTS5 的 SQLite。在仓库根目录运行：

```sh
python -m pip install -e .
python -m uvicorn mnema.web:app --host 127.0.0.1 --port 8765
```

打开[工作台](http://127.0.0.1:8765/)，新建项目或点「试用 Atlas 示例」。已有项目时可点「载入示例项目」，每次都会创建独立副本。默认使用全文检索，无需配置模型或密钥。

- **笔记**适合记录本地预览地址、调试命令等信息，保存后即可检索。
- **决策**适合记录发布流程、依赖版本等约定。修改时先提交提议，审核通过后才替代原版本。查询默认只返回现行决策和笔记。

SQLite 数据库默认保存在 `~/.mnema/workspace.sqlite3`。可通过 `MNEMA_DB` 指定其他路径，建议将数据库放在仓库外。工作台没有账号认证，请只监听本机地址。

## 接入 MCP

在工作台点「MCP 接入」查看项目编号。以下是项目 `1` 的客户端配置，`command` 指向安装了 Mnema 的 Python 解释器：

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

将路径和项目编号换成实际值。Windows 下使用虚拟环境中 `Scripts/python.exe` 的绝对路径。如果设置了 `MNEMA_DB`，工作台和客户端启动的进程需要指向同一个数据库文件。

[MCP 服务](mnema/mcp.py)通过 stdio 通信，每个进程绑定一个项目。以 Atlas 中的「包管理器」为例：

| 工具 | 用法 |
| --- | --- |
| `search_knowledge` | 传入 `query="包管理器"`，查询当前使用的安装命令和决策编号。 |
| `get_decision_history` | 将上一步的编号作为 `entry_id` 传入，按时间顺序查看从 npm 迁移到 pnpm 的记录。 |
| `propose_decision` | 提议让 CI 改用 `pnpm install --frozen-lockfile`。沿用原标题，将 `replaces` 设为现行决策的编号；新增主题时省略此项。 |

助手提交提议后，在工作台点「刷新」即可审核。MCP 返回记录的标题、正文和理由等信息，不包含粘贴到「来源」中的讨论原文。

<details>
<summary>并发审核与版本检查</summary>

两份提议可能基于同一个旧版本。第一份通过后，第二份再尝试通过时，接口会返回 `409`，以免覆盖刚刚生效的修改。[审核操作](mnema/store.py)在同一个 SQLite 事务中检查版本、替换现行决策并更新全文索引。

[问答接口](mnema/web.py)读完资料就结束事务，再请求模型。模型返回后，接口会核对这批记录的修订号。如果等待期间有记录被修改、删除或替代，工作台会保留原问题，提示重新查询。

</details>

## 检索评测

Mnema 默认使用 SQLite FTS5，按 BM25 排序。启用 BGE 后，[检索模块](mnema/search.py)会同时进行向量检索，再用 RRF 合并两份排名。

下面是[票务系统示例](benchmarks/cases.json)中的两条查询。第一条直接用到了代码里的字段名，第二条描述的是改签失败的情形，问题里却没出现「改签」这个词。

| 查询 | BM25 首条结果 | BGE 首条结果 |
| --- | --- | --- |
| `layout_rev` 参与哪部分缓存？ | 座位图静态底图缓存 | 无匹配 |
| 想换到前排却被人抢先了，原来的票还在不在？ | 演出取消的批量退款 | 改签时新旧座位的交换 |

混合检索在这两次查询中都把正确的记录排在了第一位。下表统计了测试集中有答案的 20 个问题。采用混合检索时，目标记录有 **18 次排在第一**，另外两次分别排在第二和第三。

| 检索方式 | Hit@1 | Hit@3 | MRR@6 |
| --- | ---: | ---: | ---: |
| SQLite FTS5 / BM25 | 16/20 | 18/20 | 0.850 |
| BGE-small-zh-v1.5 | 17/20 | 19/20 | 0.900 |
| RRF 混合检索 | 18/20 | 20/20 | 0.942 |

<details>
<summary>复现评测，查看未命中的查询</summary>

```sh
python -m benchmarks.evaluate --split holdout --misses
```

[评测脚本](benchmarks/evaluate.py)将 30 条票务记录写入临时数据库。默认只测 BM25，按下节配置 `MNEMA_BGE_DIR` 后，同一条命令会比较三种检索方式。去掉 `--split holdout` 可查看所有分组。

72 个问题中，60 个各有一条对应的记录，12 个没有答案。每类问题按文件顺序每三条取一条作为测试集，共 20 个有答案的问题和 4 个无答案的问题。其余问题用于比较同分时的排序策略。两组查询共用同一批记录。

上表只统计有答案的问题。Hit@K 表示目标记录排进前 K 名的次数。MRR@6 取目标记录排名倒数的平均值，未进前六记零。

例如，查询「把钱退回去的接口半天没回应，能直接再提交一次吗？」时，混合检索的第一条结果是退款到账提醒。第三条「退款请求超时后的补偿」才说明了处理办法：先向支付渠道查单，确认查无此单后再用原退款单号重发。

</details>

<details>
<summary>索引、排序参数与测试环境</summary>

全文索引将相邻的两个汉字组成一个词，同时保留单字。`C++`、`run_task` 等代码词按原词索引。

向量检索使用归一化的 CLS 向量，逐条计算余弦相似度，保留相似度不低于 0.55 的记录。进程会缓存上次扫描的文档向量，再次查询同一批记录时，内容未变的部分可以直接复用。

两路各取前 60 条。每条记录在一路中的得分为 `1 / (60 + 名次)`，未入榜计零。两路得分相加，同分时优先采用语义排名。

测试环境：Python 3.11.9、SQLite 3.45.1、ONNX Runtime 1.32.0（CPU）。`model.onnx` 的 SHA-256 为 `69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a`。

</details>

## 模型配置

语义检索和模型问答可分别启用。设置环境变量后重启对应进程。

### 语义检索

运行 `python -m pip install -e ".[dense]"`，将 `MNEMA_BGE_DIR` 指向包含 `model.onnx` 和 `tokenizer.json` 的 BGE-small-zh-v1.5 目录。模型只编码前 512 个 token。若希望助手也使用混合检索，需给 MCP 进程设置同一变量。

### 决策提取与问答

使用支持 JSON 对象输出的 OpenAI 兼容接口：

| 环境变量 | 取值 |
| --- | --- |
| `MNEMA_LLM_URL` | 包含 `/v1` 的接口地址，例如 `http://127.0.0.1:8080/v1` |
| `MNEMA_LLM_MODEL` | 服务端接受的模型名 |
| `MNEMA_LLM_KEY` | 访问密钥，按需设置 |

「AI 提取」将讨论原文发给模型，生成一份可以编辑的草案，提交后才会写入数据库。要修改已有决策，可在现行版本中点「从讨论提取新版本」。

问答会把问题和最多 2,200 字符的检索结果发给模型。模型从中摘录最多三段原文，[后端](mnema/llm.py)逐段核对记录编号和原文。没有直接答案时，工作台仍会列出相关记录。

<details>
<summary>测试资料中没有答案的情况</summary>

例如，用户问支付渠道隔多久会重发一次回调通知。检索结果里虽然有「每 3 秒查询一次订单」，但那是支付结果页的查单间隔，和渠道重发通知无关。

评测集中的 12 个无答案问题（8 个开发、4 个留出）在三种检索方式下都能搜到记录。本机使用 Qwen2.5-3B-Instruct Q4_K_M 配合混合检索，12 次问答均返回「资料不足」。配置模型后可逐条查看结果：

```sh
python -m benchmarks.evaluate --check-absent
```

</details>

## 测试

```sh
python -m unittest discover -s tests -v
```

[工作台测试](tests/test_web.py)覆盖并发审核、过期编辑、索引同步和项目隔离。[MCP 测试](tests/test_mcp.py)分别在审核前后启动独立进程，核对查询结果和版本历史。测试使用临时数据库，无需模型。
