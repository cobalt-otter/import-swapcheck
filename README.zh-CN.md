# import-swapcheck

[English](README.md) · [收据字段与边界](docs/receipts.md) · [工具调研与原始资料](docs/research.md) · [MITNC-1.0 许可证](LICENSE)

同一份测验脚本，两边都装了 1.0 版，算出来的分数却不同。**只换项目目录，能否得到右侧那份入口源码？只换安装目录呢？**

这个小工具只读检查本机的两组目录，在内存里交叉组合它们。它不会移动文件、启动目标环境的 Python 或导入被查模块。项目文件遮住的安装副本也会与本地 `RECORD` 比对。

只想比较两组搜索路径或跟踪点分导入名时，可先看 [importroute](https://pypi.org/project/importroute/) 的 `--compare-path`。该项目将这项功能标为源码版功能，使用时请核对版本。

## 用自带的例子试一次

在同时包含 `import_swapcheck.py` 和 `examples/` 的目录里运行。需要可信的 POSIX 版 CPython 3.10 或更新版本，无需安装依赖或联网。按需将 `python` 换成可信解释器的路径，保留三个启动参数。

```sh
python -I -S -B import_swapcheck.py \
  --left examples/left/project examples/left/site \
  --right examples/right/project examples/right/site \
  lesson_math grading
```

**预期退出码为 1**，表示检测到了差异。[左侧测验](examples/left/project/quiz.py)和[右侧测验](examples/right/project/quiz.py)的脚本完全相同，两个导入名选中的入口却都变了。先看每个模块下的 `Matches RR`，它会告诉你哪种交换能复现右侧。整个过程不会运行测验脚本。

| 顶层名 | 只换项目目录 | 只换安装目录 | 下一步看哪里 |
| --- | --- | --- | --- |
| `lesson_math` | 能复现右侧 | 不能 | 左侧的[同名文件](examples/left/project/lesson_math.py)会把分数取整，遮住了安装包。两边安装包的入口字节一致。 |
| `grading` | 不能 | 能复现右侧 | [右侧安装文件](examples/right/site/grading.py)的及格线是 70，左侧是 60。虽然文件大小、版本标签相同，右侧文件却与本地记录的哈希不符。 |

## 检查自己的环境

每侧按顺序传入两个能在本机读取的目录。工具不会激活虚拟环境。

1. **PROJECT** 填脚本所在的目录。例如脚本在 `course-a/lessons/quiz.py`，就填 `course-a/lessons`。
2. **SITE** 填安装目录。在虚拟环境的 `lib/pythonX.Y/` 下找到 `site-packages`，用实际的 Python 版本替换 `X.Y`。

把下面四个路径和模块名换成自己的。路径含空格时要加引号。两侧共用的路径可以重复填写，相同角色下完全相同的路径只扫描一次。去掉 `--json` 即可阅读文本收据。

```sh
python -I -S -B import_swapcheck.py --json \
  --left ./course-a/lessons \
    ./course-a/.venv/lib/python3.12/site-packages \
  --right ./course-b/lessons \
    ./course-b/.venv/lib/python3.13/site-packages \
  widget
```

### 常见问题

| 看到的提示 | 怎样处理 |
| --- | --- |
| `--left SITE` 或 `--right SITE` | 检查对应侧的第二个目录，避免填入解释器路径或 `.venv` 根目录。 |
| `NAME` 后跟序号 | 按序号检查传入的模块名。遇到 `from widget.tools import score` 时只传 `widget`。导入名可能与安装时用的发行包名不同。 |
| `missing` 或 `namespace` | 检查两个目录下是否直接存在 `widget.py` 或 `widget/__init__.py`。仅有命名空间目录时没有单个入口可比。 |
| `RECORD-incomplete` | 安装记录缺失、损坏、无法读取或超出扫描上限。仍可单看入口字节差异，无法据此判断文件是否曾被改动。 |

运行 `python -I -S -B import_swapcheck.py --help` 可随时查看完整示例。

### 退出码

| 退出码 | 含义 |
| --- | --- |
| `0` | 两边选中的来源角色、入口形式和源码字节摘要都相同。绝对路径可以不同。 |
| `1` | 至少一项有差异。文件原样移动时可单看 `bytes`。 |
| `2` | 参数有误、运行工具的解释器不受支持，或输出失败。 |
| `3` | 至少有一个模块无法判断，包括两边都没找到。优先级高于 `1`。 |
| `130` | 比较或输出期间收到 Ctrl+C。 |

返回 `2` 或 `130` 时请丢弃残缺输出。要把收据重定向到文件时，先写到单独的临时文件，确认命令完成后再替换原有收据。

## 怎样看收据

- `LL` 和 `RR` 是原始左右两组。首字母代表项目，第二个代表安装目录。以左侧为起点，`RL` 只换项目，`LR` 只换安装目录。
- 两个 `swap` 字段只问入口形式和字节能否复现右侧。可能两种都行、都不行，也可能信息不足。它们无法证明唯一原因。
- `installed` 单独比较安装副本。版本标签来自声明该文件的 `.dist-info` 目录名。哈希一致只能说明本地记录和当前文件相符，不能证明来源可靠。安装记录本身不会决定退出码。
- 只看明示的两个目录，先项目、后安装。包只看 `__init__.py`。复杂加载器、可编辑安装钩子、压缩包、缓存以及运行时改路径都超出范围。标准库、原生扩展等会标明无法判断。即使入口相同，包里其他文件和运行结果也可能不同。

从启动时就要使用 `-I -S -B`，分别隔离解释器、跳过自动加载 `site`、关闭字节码写入。脚本无法撤销解释器启动时已运行的代码。收据会显示**你填写的模块名**和固定诊断标签，省略本机路径、源码、哈希值、环境变量及发行包名和版本值。分享前请确认模块名本身可以公开。

已在 macOS arm64 的 CPython 3.10.22、3.15.2 上使用合成目录验证。可运行 `python -I -S -B -m unittest discover -s tests -v` 复查，详见[实际验证范围](docs/verification.md)。

### 模块名清单与排他 JSON 输出

加 `--name-file names.txt` 可从不超过 64 KiB 的非符号链接 UTF-8 普通文件中按逗号或空白分隔读取模块名，与位置参数按出现顺序合并并按首次出现去重，合并前原始 token 总数不超过 256。加 `--out report.json` 可把 JSON 收据排他写入新文件，绝不覆盖已有文件或符号链接；退出码 `0`、`1`、`3` 都会写文件，`2` 类参数/输入错误或写文件失败不写 stdout 并返回 `2`。

### Markdown 表格与排除名字（`--markdown`、`--exclude`）

加 `--markdown` 时 stdout 输出 Markdown 对比表（使用真实单元格键 `LL`、`LR`、`RL`、`RR` 并转义特殊字符），与 `--json` 互斥，退出码与 `--out` 写出的 JSON 内容不变。加 `--exclude NAME`（可重复）可在合并去重后从比较列表移除指定名字；排除后为空则返回 `2`。


### CSV 标准输出与差异过滤

加 `--csv` 在 stdout 输出 CSV 对比表（与 `--json`、`--markdown` 互斥，可与 `--out` 组合）；`--name-file` 现支持 UTF-8 BOM；`--only-different` 仅在文本/Markdown/CSV 视图隐藏 `same` 行，JSON 收据与退出码始终按全部结果计算。
