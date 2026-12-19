# 六分钟英语

为微信公众号「六分钟英语」整理 BBC Learning English 的 **6 Minute English**。标题用 BBC 英文原题，摘要用完整英文 Introduction。成稿依次包含 BBC 原版音频、逐段中英对照、重点词汇和例句。

[AGENTS.md](AGENTS.md) 是本仓库的内容生成要求，记录了取材、翻译、排版和交付规则。

## 换一台电脑使用

1. 克隆包含上述文件的仓库版本，或解压工具包。在包含 `AGENTS.md` 和 `prepare.py` 的目录打开项目。
2. 使用 Python 3.9 或更高版本。脚本仅用标准库，无需复制虚拟环境、安装依赖或配置 API 密钥。取材需要访问 BBC，测试可以离线运行。
3. 在 Codex 中说「整理最新一期六分钟英语」。也可以附上日期或 BBC 单集链接。使用其他助手时，可直接说「请先阅读仓库根目录的 AGENTS.md，按其中要求整理最新一期六分钟英语」。

代码、模板和指令可以跨电脑复用。若要接着编辑已翻译的一期，请另行复制该期的整个 `editions/<日期>/` 目录。仅阅读或上传成稿时，带走该期 ZIP 即可。重新取材无法恢复另一台电脑上没有同步的译文。

## 手动运行

在仓库根目录操作。下列命令以 macOS 和 Linux 为例。Windows 可把 `python3` 换成 `py -3 -X utf8`。

### 1. 检查环境

```sh
python3 -m unittest discover
```

### 2. 取材

选择一条命令。第一条按 BBC 订阅选择最新一期，后两条按指定日期或网址取材。

```sh
python3 prepare.py fetch
python3 prepare.py fetch 2026-12-17
python3 prepare.py fetch https://www.bbc.co.uk/learningenglish/english/features/6-minute-english_2026/ep-261217
```

核对 `editions/<日期>/source.json` 的单集链接、原题、Introduction 和词表。重复取材时工具核对标题、更新简介，并保留已导入的讲稿、译文、词汇和音频。

### 3. 补齐双语底稿

取材命令只创建底稿。用助手或自行在 `editions/<日期>/bbc/lesson.json` 填写逐段译文、词汇释义、原文例句和例句译文，字段格式见 [生成与交付](AGENTS.md#生成与交付)。标题和摘要从来源文件读取。可选封面放在 `editions/<日期>/cover.png`。

### 4. 生成并核对

将示例日期换成取材命令返回的日期。

```sh
python3 prepare.py build 2026-12-17
```

打开 `output/<日期>-bbc/index.html` 试听并核对，或解压 `output/<日期>-bbc.zip` 后打开其中的 `index.html`。重新打包会更新输出，请把修改保存在底稿中。

| 文件 | 用途 |
| --- | --- |
| `index.html` | 预览，分别复制标题、摘要、静态双语正文 |
| `audio.mp3` | 本期 BBC 原版音频，单独上传 |
| `article.txt` | 含标题、摘要、逐段译文和词汇的纯文本稿 |
| `transcript.txt` | 英文原文备份 |
| `cover.png` | 本期封面，取材目录中有封面时附带 |

用户自行在公众号编辑器粘贴标题、摘要和正文，另行上传音频，保存草稿后用手机预览。工具不会登录或发布。公开使用 BBC 材料前请核实授权范围，可参阅 [BBC Learning English FAQ](https://www.bbc.co.uk/learningenglish/english/hygiene/frequently-asked-questions) 和 [BBC 使用条款](https://www.bbc.co.uk/usingthebbc/terms-of-use/)。
