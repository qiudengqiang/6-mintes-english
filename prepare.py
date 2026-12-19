"""编排一期双语听读材料。只访问 BBC 或本地文件，不接入微信。"""

import argparse
import json
import re
import shutil
from datetime import date
from html import escape
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

import bbc

ROOT = Path(__file__).resolve().parent


def write_utf8(path, text):
    """在各平台使用相同的 UTF-8 编码和 LF 换行。"""
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def save_json(path, data):
    write_utf8(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def edition_folder(edition, mode):
    if mode not in {"bbc", "original", "licensed"}:
        raise ValueError("未知的底稿类型。")
    return edition if mode == "original" else edition / mode


def bbc_metadata(source):
    if not nonempty(source.get("introduction")):
        raise ValueError("缺少 BBC 原文 Introduction，请核对单集页并重新取材。")
    return {"title": source["title"], "summary": source["introduction"]}


def refresh_bbc_metadata(folder, source, metadata):
    source_path = folder.parent / "source.json"
    lesson_path = folder / "lesson.json"
    saved = json.loads(source_path.read_text(encoding="utf-8"))
    lesson = json.loads(lesson_path.read_text(encoding="utf-8"))
    if (lesson.get("mode") != "bbc" or saved.get("date") != source["date"]
            or saved.get("title") != source["title"] or lesson.get("english_title") != source["title"]):
        raise ValueError("已导入稿件的期号或英文标题与 BBC 不符，未更新本地文件。")
    if saved.get("introduction") != source["introduction"]:
        saved["introduction"] = source["introduction"]
        save_json(source_path, saved)
    if any(lesson.get(key) != value for key, value in metadata.items()):
        lesson.update(metadata)
        save_json(lesson_path, lesson)


def fetch(selector, mode="bbc"):
    source = bbc.get_episode(selector)
    metadata = bbc_metadata(source) if mode == "bbc" else {"title": "", "summary": ""}
    edition = ROOT / "editions" / source["date"]
    edition.mkdir(parents=True, exist_ok=True)
    folder = edition_folder(edition, mode)
    print(source["date"], source["title"], source["url"], sep="\n")
    print("词目", " · ".join(source["vocabulary"]) or "未找到，请核对官网")
    if mode != "original":
        if folder.exists():
            if mode == "bbc" and all((folder / name).is_file() for name in ("lesson.json", "audio.mp3", "transcript.txt")):
                refresh_bbc_metadata(folder, source, metadata)
                print("已核对 BBC 原题和简介，保留本地讲稿、译文和音频。", folder)
                return
            raise ValueError("已有素材目录，未覆盖本地文件。")
        if not source["audio_url"]:
            raise ValueError("单集页没有可核实的 MP3 下载链接。")
        paragraphs = bbc.get_transcript(source["url"])
    else:
        paragraphs = [""]
    if not (folder / "lesson.json").exists():
        draft = {
            "mode": mode,
            **metadata,
            "english_title": source["title"] if mode != "original" else "",
            "paragraphs": [[line, ""] for line in paragraphs],
            "vocabulary": [[term, "", "", ""] for term in source["vocabulary"]],
        }
        if mode != "original":
            with TemporaryDirectory(dir=folder.parent) as tmp:
                bbc.download_audio(source["audio_url"], Path(tmp) / "audio.mp3")
                if mode == "bbc":
                    write_utf8(Path(tmp) / "transcript.txt", "\n\n".join(paragraphs) + "\n")
                save_json(Path(tmp) / "lesson.json", draft)
                Path(tmp).rename(folder)
        else:
            save_json(folder / "lesson.json", draft)
    save_json(edition / "source.json", source)
    print("编辑底稿", folder / "lesson.json")


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def load_edition(day, mode="bbc"):
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("期号请用 YYYY-MM-DD。")
    edition = ROOT / "editions" / day
    folder = edition_folder(edition, mode)
    source = json.loads((edition / "source.json").read_text(encoding="utf-8"))
    lesson = json.loads((folder / "lesson.json").read_text(encoding="utf-8"))
    if not isinstance(source, dict) or source.get("date") != day or not nonempty(source.get("title")):
        raise ValueError("来源日期或标题与期号不符。")
    match = bbc.EPISODE.fullmatch(source.get("url") or "")
    if not match or match[1] not in (None, day[:4]) or match[2] != day.replace("-", "")[2:]:
        raise ValueError("来源必须是本期的 BBC 英文单集页。")
    if not isinstance(lesson, dict) or lesson.get("mode") != mode:
        raise ValueError("正文类型和所选素材目录不一致。")
    if mode == "bbc":
        # 预览、复制和纯文本都以单集页存档为准，避免沿用旧稿中的编辑标题和摘要。
        lesson.update(bbc_metadata(source))
    for field in ("title", "summary", "english_title"):
        if not nonempty(lesson.get(field)):
            raise ValueError(f"请填写 {field}。")
    for name, label, width in (("paragraphs", "中英文段落", 2), ("vocabulary", "词汇及例句", 4)):
        rows = lesson.get(name)
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"缺少{label}。")
        for index, row in enumerate(rows, 1):
            if not isinstance(row, list) or len(row) != width or not all(map(nonempty, row)):
                raise ValueError(f"第 {index} 组{label}不完整。")
    if mode == "bbc":
        transcript = (folder / "transcript.txt").read_text(encoding="utf-8").strip().split("\n\n")
        if lesson["english_title"] != source["title"] or [en for en, _ in lesson["paragraphs"]] != transcript:
            raise ValueError("英文标题或对话与 BBC 导入稿不符，请核对原文。")
        if source["vocabulary"] and [row[0] for row in lesson["vocabulary"]] != source["vocabulary"]:
            raise ValueError("词目与本期 BBC 词表不符，请核对。")
    return source, lesson, folder


def credits(lesson, source):
    note = ("音频及英文讲稿来自 BBC Learning English。中文翻译与词汇整理来自六分钟英语。"
            if lesson["mode"] != "original" else
            "本文为六分钟英语原创故事，人物和情节均为虚构。音频由 AI 合成朗读。相关节目选自 BBC Learning English。")
    return note + "\n" + f'6 Minute English · {source["title"]} · {source["date"]}'


def bilingual_pairs(lesson):
    """网页和纯文本共用同一组段落，连续发言只标一次人名。"""
    previous = None
    for en, zh in lesson["paragraphs"]:
        speaker = ""
        name, sep, line = en.partition(": ")
        translated_name, zh_sep, translation = zh.partition("：")
        # BBC 对话以人名开头。兼容旧稿中的中文译名，不拆分普通段落里的冒号。
        paired = (zh_sep and re.fullmatch(r"[A-Z][\w.'’-]*(?: [A-Z][\w.'’-]*)*", name)
                  and (translated_name == name or re.fullmatch(r"[\u4e00-\u9fff·]{1,10}", translated_name)))
        if sep and (lesson["mode"] == "bbc" or paired):
            speaker, en = name, line
            if paired or translated_name == name:
                zh = translation
        yield speaker if speaker != previous else "", en, zh
        previous = speaker


def vocabulary_rows(lesson):
    for term, gloss, example, translation in lesson["vocabulary"]:
        yield term, gloss, f"例句：{example}", translation


def vocabulary_pattern(lesson):
    """长短语优先。后缀可以紧跟词干，普通词只匹配完整单词。"""
    terms = {row[0].strip() for row in lesson["vocabulary"]}
    patterns = []
    for term in sorted(terms, key=len, reverse=True):
        words = r"\s+".join(re.escape(word) for word in term.split())
        left = "" if term.startswith("-") else r"(?<!\w)"
        right = "" if term.endswith("-") else r"(?!\w)"
        patterns.append(left + words + right)
    return re.compile("(" + "|".join(patterns) + ")", re.IGNORECASE)


def dialogue_html(text, pattern):
    # 在原文上匹配，分别转义命中和未命中的片段，保留原有大小写、标点和空白。
    return "".join(f"<strong>{escape(part)}</strong>" if i % 2 else escape(part)
                   for i, part in enumerate(pattern.split(text))).replace("\n", "<br>")


def body_html(lesson, source):
    """正文沿用默认字体和字号，仅加粗英文原文中的当期词汇。"""
    green = "#145b4e"
    terms = vocabulary_pattern(lesson)
    lines = []

    def paragraph(text, margin="0 0 18px", color="#000000", extra=""):
        content = escape(text).replace("\n", "<br>")
        lines.append(f'<p style="color:{color};margin:{margin};{extra}">{content}</p>')

    def heading(text):
        paragraph(text, "30px 0 15px", green, "border-bottom:1px solid #d6e2dc;padding-bottom:8px;")

    heading("01　中英文对照")
    paragraph(lesson["english_title"], color=green)
    if lesson["mode"] == "bbc":
        paragraph("BBC 提供的是节目整理稿，部分措辞与录音略有出入。", color="#64736d")
    for speaker, en, zh in bilingual_pairs(lesson):
        option = re.match(r"^[a-d]\)", en)
        spacing = "padding-left:16px;margin-bottom:10px;" if option else "margin-bottom:22px;"
        lines.append(f'<section style="break-inside:avoid;{spacing}">')
        if speaker:
            paragraph(speaker, "0 0 3px", green)
        lines.append(f'<p style="color:#000000;margin:0 0 4px;">{dialogue_html(en, terms)}</p>')
        paragraph(zh, "0")
        lines.append("</section>")
    heading("02　重点词汇")
    for term, gloss, example, translation in vocabulary_rows(lesson):
        paragraph(f"{term}　{gloss}", "18px 0 4px")
        paragraph(example, "0 0 3px")
        paragraph(translation, extra="border-bottom:1px solid #e1e9e4;padding-bottom:15px;")
    paragraph(credits(lesson, source), color="#64736d")
    return "\n".join(lines)


def render(source, lesson, has_cover):
    template = Template((ROOT / "preview.html").read_text(encoding="utf-8"))
    resources = []
    for key, label in (("url", "单集"), ("audio_url", "原声"), ("transcript_url", "讲稿"), ("worksheet_url", "练习")):
        link = source.get(key, "")
        if key == "url" or link.startswith("https://downloads.bbc.co.uk/learningenglish/"):
            resources.append(f'<a target="_blank" rel="noreferrer" href="{escape(link)}">{label} ↗</a>')
    return template.substitute(
        title=escape(lesson["title"]), summary=escape(lesson["summary"]),
        day=source["date"], url=escape(source["url"]), resources="".join(resources),
        cover=('<img src="cover.png" alt="本期公众号封面">' if has_cover else ""),
        save_cover=('<a class="download" href="cover.png" download>保存封面</a>' if has_cover else ""),
        kind="BBC 原版音频与讲稿" if lesson["mode"] != "original" else "原创故事 · AI 朗读",
        use_note=("本地学习与校对用。公开转载音频、讲稿和译文前，请确认授权范围。"
                  if lesson["mode"] == "bbc" else ""),
        body=body_html(lesson, source),
    )


def build(day, mode="bbc"):
    source, lesson, folder = load_edition(day, mode)
    cover = ROOT / "editions" / day / "cover.png"
    audio = folder / "audio.mp3"
    if not audio.is_file() or not audio.stat().st_size:
        raise ValueError(f"缺少音频文件 {audio}。")
    has_cover = cover.is_file() and cover.stat().st_size > 0
    html = render(source, lesson, has_cover)
    out = ROOT / "output" / (day + ("-" + mode if mode != "original" else ""))
    out.mkdir(parents=True, exist_ok=True)
    write_utf8(out / "index.html", html)
    text = [lesson["title"], lesson["summary"], source["url"], "中英文对照", lesson["english_title"]]
    for speaker, en, zh in bilingual_pairs(lesson):
        label = f"{speaker}: " if speaker else ""
        text.append(f"{label}{en}\n{zh}")
    text.append("重点词汇")
    text.extend("\n".join(row) for row in vocabulary_rows(lesson))
    text.append(credits(lesson, source))
    write_utf8(out / "article.txt", "\n\n".join(text) + "\n")
    shutil.copyfile(audio, out / audio.name)
    files = ["index.html", "article.txt", "audio.mp3"]
    if has_cover:
        shutil.copyfile(cover, out / cover.name)
        files.append(cover.name)
    if mode == "bbc":
        shutil.copyfile(folder / "transcript.txt", out / "transcript.txt")
        files.append("transcript.txt")
    with ZipFile(out.with_suffix(".zip"), "w", ZIP_DEFLATED) as archive:
        for filename in files:
            archive.write(out / filename, filename)
    print("本地预览", out / "index.html")
    print("本地整理包", out.with_suffix(".zip"))
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    get = commands.add_parser("fetch", help="按需读取一期 BBC 素材索引并建稿")
    get.add_argument("selector", nargs="?", default="latest", help="latest、日期或官方单集 URL")
    pack = commands.add_parser("build", help="从校对好的本地稿件生成预览和 ZIP")
    pack.add_argument("day", help="节目日期 YYYY-MM-DD")
    for sub in (get, pack):
        options = sub.add_mutually_exclusive_group()
        options.add_argument("--sample", action="store_const", const="original", dest="mode",
                             help="仅用于旧版原创样稿，默认整理 BBC 原版")
        options.add_argument("--licensed", action="store_const", const="licensed", dest="mode",
                             help="兼容旧版 licensed 子目录")
        sub.set_defaults(mode="bbc")
    args = parser.parse_args()
    try:
        if args.command == "fetch":
            fetch(args.selector, args.mode)
        else:
            build(args.day, args.mode)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"处理失败，{exc}\n")
