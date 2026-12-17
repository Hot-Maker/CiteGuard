# CiteGuard

**简体中文** · [English](README_EN.md) · [示例文献](examples/sample_refs.bib) · [MIT 许可证](LICENSE)

CiteGuard 是一款免费开源的参考文献核查与排版工具。粘贴参考文献或 DOI 列表，即可比对出版记录、找出可疑引用，并按 GB/T 7714-2015、IEEE 或 APA 7 排版，导出到 Word 或 LaTeX。

**无需注册、登录或配置 API 密钥。** 只想统一格式时可以离线使用。需要核对作者、年份、出处和 DOI 时，再启动联网核查。

## 快速开始

安装 [Python 3.9 或更高版本](https://www.python.org/downloads/)，下载并解压项目。在包含 `pyproject.toml` 的目录打开终端，运行以下命令。

```bash
python -m pip install -e .
citeguard web
```

浏览器会自动打开 [本地工作台](http://127.0.0.1:8765)。使用期间保持终端开启，结束时按 `Ctrl+C`。如果终端找不到 `citeguard`，可改用 `python -m citeguard.cli web`。

### 用两条 DOI 试一试

将下面两行粘贴到「文献输入」，选择 **Word → IEEE**，然后点击 **联网核查并排版**。

```text
10.1038/nature14539
10.1109/CVPR.2016.90
```

第一条是 *Nature* 的期刊论文，第二条是 CVPR 的会议论文。检索成功后，预览会自动补全作者、标题和出处。点击下方的「打开文献」可以对照原始记录，展开「自动更新」可以查看字段变化。

如果只想试排版，点击「载入示例」即可。项目中的 [示例文件](examples/sample_refs.bib) 包含故意写错的年份和虚构条目，适合测试核查结果。

![CiteGuard 本地工作台，左侧输入 BibTeX，右侧选择 IEEE 字段并预览 Word 参考文献](docs/citeguard.png)

## 从输入到导出

可拖入 `.bib` 或 `.txt` 文件，也可以从 Word 复制参考文献列表。纯文本建议每条一行，连续编号的条目可跨行。建议先检查识别条数，尤其注意换行、作者姓名和题名中的标点。

| 写作场景 | 选择 | 使用方法 |
| --- | --- | --- |
| Word 或 WPS | **Word** | 下载可编辑的 `.docx`，或点击「复制到 Word」，粘贴时选择「保留源格式」 |
| 已有 LaTeX 模板 | **BibTeX** | 下载 `.bib`，默认保留原引用键。启用「统一引用键」后需要同步更新正文中的 `\cite{...}` |
| 手写 LaTeX 文献表 | **LaTeX** | 将 `.tex` 中的 `thebibliography` 片段插入正文末尾，编号和字体由文档模板控制 |
| 投稿系统的文本框 | **纯文本** | 直接复制或下载 `.txt`，保留文字与标点 |

Word 输入采用粘贴方式。工具不会读取整篇 `.docx` 或修改正文引文字段。复杂 BibTeX 宏、字符串定义和注释可能无法完整保留，建议保留原文件。

## 自定义排版

选好样式后，可以统一设置整份文献表要显示的字段，也可以单独调整某一条。标题始终保留，缺失的字段会自动跳过。

假设只想让第 2 条文献显示 DOI，按以下步骤操作。

1. 在「自定义排版」中选择「全部文献」，取消勾选 DOI。
2. 点击 Word 预览中的第 2 条，或在「应用范围」中选中它，再勾选 DOI。
3. 检查预览后直接导出。要取消这条例外，点击「跟随全部」。

| 可调整的内容 | 选项 |
| --- | --- |
| 文献信息 | 作者、出版年份、期刊或会议名、卷号、期号、页码、文章编号 |
| 会议与出版信息 | 会议日期、会议地点、出版者、出版地 |
| 链接 | DOI、无 DOI 时的网址。DOI 可显示为链接或带前缀的标识符 |
| 编号与版式 | 编号形式、起始编号、刊名和论文集名的正斜体，以及 Word 的中西文字体、字号、行距、段后间距、悬挂缩进和对齐方式 |

CiteGuard 的 IEEE 样式默认保留已知的出版年份和期号，省略会议地点与具体会议日期。隐藏期号 `no.` 不会隐藏文章编号 `Art. no.`。字段选择只影响排版，核查详情和 BibTeX 仍保留可用的书目信息。

「记住全局设置」会在当前浏览器保存通用偏好。单条设置仅对当前输入有效，修改输入会清空单条设置和核查结果。所有样式保留输入顺序，投稿前请按目标模板复核排序、标题大小写和刊名缩写。

## 如何判断一条引用是否可靠

CiteGuard 优先使用 DOI 或 arXiv 编号，也会根据题名查找候选记录。数据来源包括 Crossref、OpenAlex、DBLP 和 arXiv。可靠匹配会自动更新预览和导出内容。证据不足或候选记录冲突时保留原文。

| 核查结果 | 建议操作 |
| --- | --- |
| 已匹配 | 打开来源，确认引用的是所需版本 |
| 信息偏差 | 展开自动更新记录，检查作者、年份、出处、卷期和页码 |
| 正式发表 | 找到了预印本对应的出版记录，确认正文引用的版本 |
| 未匹配 | 检查题名和 DOI，再到出版方网站检索。数据库可能未收录该文献 |
| 未能核实 | 查看数据源是否可用，补充标识符或稍后重试 |
| 中文跳过 | 中文标题缺少 DOI 时跳过海外库检索。可补充 DOI 后重试 |

「可能重复」会标记 DOI 或规范化标题相同的条目。工具保留原顺序，筛选结果不会缩小导出范围。可下载 HTML 核查报告留存对照。

**书目信息匹配不能证明原文支持某个观点。** 使用 AI 生成的参考文献时，请继续核对论文原文、引述内容和具体页码。

## 隐私与缓存

- 本地排版无需访问学术数据库。联网核查会向相关数据库发送题名、DOI 或 arXiv 编号。填写可选联系邮箱后，Crossref 和 OpenAlex 可收到该邮箱。
- 默认将查询结果缓存在本机 SQLite 数据库中，有效期为 7 天。可在「核查设置」中关闭缓存，或用环境变量 `CITEGUARD_CACHE_DIR` 指定目录。
- 全局排版偏好不包含文献内容或联系邮箱。核查报告包含原始条目和修改记录，分享前请检查。

## 命令行

在项目根目录运行以下示例。默认联网核查，添加 `--offline` 可仅做格式转换。

```bash
# 离线生成 Word 和 LaTeX 参考文献
citeguard check examples/sample_refs.bib --offline --format ieee --output-docx refs.docx --output-tex refs.tex

# 联网核查，导出 BibTeX 和两种报告
citeguard check examples/sample_refs.bib -o cleaned.bib --report-html report.html --report-json report.json

# 查看全部选项
citeguard check --help
```

| 参数或命令 | 用途 |
| --- | --- |
| `--format gbt7714`、`--format ieee`、`--format apa` | 选择排版样式，可配合 `--output-text refs.txt` |
| `--show-event-location`、`--show-event-date`、`--hide-issue` | 分别控制 IEEE 会议地点、会议日期和期号 |
| `--no-cache`、`citeguard clear-cache` | 本次跳过缓存，或清空本地查询缓存 |
| `--fail-on-hallucination` | 联网核查发现 `suspected_hallucination` 时返回退出码 2。可在 JSON 报告中另查 `unverified` |

离线模式不生成核查报告。输入文件与各个输出文件需使用不同路径。

## 参与开发

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

反馈解析或排版问题时，请附上脱敏后的最小输入、所选样式、实际输出和期望结果。项目采用 [MIT 许可证](LICENSE)。
