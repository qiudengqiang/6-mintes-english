"""读取 BBC 6 Minute English 编辑索引，按需将官方材料整理到本地。"""

import re
import xml.etree.ElementTree as ET
from datetime import date
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, build_opener


RSS = "https://podcasts.files.bbci.co.uk/p02pc9tn.rss"
BASE = "https://www.bbc.co.uk/learningenglish/english/features/6-minute-english"
EPISODE = re.compile(
    r"https://www\.bbc\.(?:co\.uk|com)/learningenglish/english/features/"
    r"6-minute-english(?:_(20[0-9]{2}))?/ep-([0-9]{6})/?"
)
AUDIO = re.compile(
    r"https://downloads\.bbc\.co\.uk/learningenglish/features/6min/"
    r"[a-zA-Z0-9][a-zA-Z0-9_-]*\.mp3"
)
MAX_AUDIO = 32 * 1024 * 1024


class _BBCOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not (EPISODE.fullmatch(newurl) and EPISODE.fullmatch(req.full_url)):
            raise RuntimeError("BBC 请求跳转到未知地址，已停止读取。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _audio_bytes(response):
    mime = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
    if mime not in ("audio/mpeg", "audio/mp3"):
        raise RuntimeError("BBC 返回的文件类型不是 MP3。")
    size = response.headers.get("Content-Length")
    if size is not None and (not size.isdecimal() or not 0 < int(size) <= MAX_AUDIO):
        raise RuntimeError("BBC 音频大小无效或超过 32 MiB。")
    data = response.read(MAX_AUDIO + 1)
    if not data or len(data) > MAX_AUDIO or (size is not None and len(data) != int(size)):
        raise RuntimeError("BBC 音频下载不完整或超过 32 MiB。")
    if not (data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 255 and data[1] & 224 == 224)):
        raise RuntimeError("音频缺少 MP3 文件头。")
    return data


def _read(url):
    try:
        with build_opener(_BBCOnly()).open(url, timeout=20) as response:
            if response.status != 200:
                raise RuntimeError(f"BBC 返回异常状态（HTTP {response.status}）。")
            if AUDIO.fullmatch(url):
                return _audio_bytes(response)
            return response.read()
    except HTTPError as exc:
        if exc.code == 404 and url != RSS:
            raise ValueError("BBC 未找到这期节目，请检查日期或链接。") from exc
        raise RuntimeError(f"BBC 读取失败（HTTP {exc.code}），请稍后重试。") from exc
    except (URLError, OSError, HTTPException) as exc:
        raise RuntimeError(f"无法访问 BBC，请检查网络后重试（{exc}）。") from exc


def download_audio(url: str, path: Path) -> None:
    """校验并在本地保存官方 MP3。公开上传音频前须另行确认授权。"""
    if not AUDIO.fullmatch(url):
        raise ValueError("请提供 BBC 6 Minute English 官方 MP3 下载链接。")
    path.write_bytes(_read(url))


def _episode_date(match):
    year, code = match.groups()
    try:
        day = date(2000 + int(code[:2]), int(code[2:4]), int(code[4:]))
    except ValueError as exc:
        raise ValueError("BBC 单集链接中的日期无效。") from exc
    if year and year != str(day.year):
        raise ValueError("BBC 单集链接中的年份与期号不一致。")
    return day


def _select(selector):
    explicit = EPISODE.fullmatch(selector)
    if explicit:
        return _episode_date(explicit), selector, ""
    if selector != "latest":
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", selector):
                raise ValueError
            date.fromisoformat(selector)
        except ValueError as exc:
            raise ValueError("请使用 latest、有效日期 YYYY-MM-DD 或 BBC 官方英文单集链接。") from exc

    try:
        items = ET.fromstring(_read(RSS)).findall("./channel/item")
    except ET.ParseError as exc:
        raise RuntimeError("BBC 订阅格式异常，无法解析节目列表。") from exc
    for item in items:
        title = item.findtext("title", "").strip()
        try:
            day = parsedate_to_datetime(item.findtext("pubDate", "")).date()
        except (TypeError, ValueError, OverflowError):
            continue
        if selector not in ("latest", day.isoformat()) or not title:
            continue
        match = EPISODE.search(item.findtext("description", ""))
        if match and _episode_date(match) == day:
            return day, match.group(), title
        # 少数期次的简介只有摘要，按日期尝试官网路径，稍后核对标题。
        return day, f"{BASE}_{day.year}/ep-{day:%y%m%d}", title
    if selector == "latest" or not items:
        raise RuntimeError("BBC 订阅中没有可读取的节目。")
    raise ValueError(f"BBC 订阅中找不到 {selector} 的节目，请核对日期或直接提供单集链接。")


class _Page(HTMLParser):
    def __init__(self, collect_transcript=False):
        super().__init__()
        self.title = ""
        self.code = ""
        self.introduction = ""
        self._in_intro = False
        self._intro_paragraph = None
        self.vocabulary = []
        self.links = {"audio_url": "", "transcript_url": "", "worksheet_url": ""}
        self._tag = ""
        self._text = []
        self._in_vocab = False
        self._collect = collect_transcript
        self._in_script = False
        self._line = []
        self._speaker = ""
        self.transcript = []

    def _end_line(self):
        # 官网将整行加粗的说话人名和普通台词用 <br> 分隔，台词内部也可能有粗体词。
        text = " ".join("".join(s for s, _ in self._line).split())
        if text:
            if all(bold for s, bold in self._line if s.strip()):
                self._speaker = text.rstrip(":")
            elif self._speaker:
                self.transcript.append(f"{self._speaker}: {text}")
        self._line = []

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "hr"):
            self._in_intro = False
        if self._in_intro:
            if tag == "p":
                self._intro_paragraph = []
            elif tag == "br" and self._intro_paragraph is not None:
                self._intro_paragraph.append(" ")
        if self._in_script and tag in ("br", "p", "hr", "h2", "h3", "h4"):
            self._end_line()
            if tag not in ("br", "p"):
                self._in_script = False
        if tag == "a":
            url = dict(attrs).get("href") or ""
            if not url.startswith("https://downloads.bbc.co.uk/learningenglish/"):
                return
            path = url.partition("?")[0].lower()
            if AUDIO.fullmatch(url):
                self.links["audio_url"] = url
            elif path.endswith(".pdf"):
                if "worksheet" in path:
                    self.links["worksheet_url"] = url
                elif "transcript" in path:
                    self.links["transcript_url"] = url
        elif tag in ("title", "h2", "h3", "h4", "strong"):
            self._tag = tag
            self._text = []

    def handle_data(self, data):
        if self._intro_paragraph is not None:
            self._intro_paragraph.append(data)
        if self._tag:
            self._text.append(data)
        if self._in_script:
            self._line.append((data, self._tag == "strong"))

    def handle_endtag(self, tag):
        if tag == "p" and self._intro_paragraph is not None:
            paragraph = " ".join("".join(self._intro_paragraph).split())
            if paragraph:
                self.introduction += ("\n\n" if self.introduction else "") + paragraph
            self._intro_paragraph = None
        if tag == "div":
            self._in_intro = False
        if self._in_script and tag in ("p", "div"):
            self._end_line()
            if tag == "div":
                self._in_script = False
        if tag != self._tag:
            return
        text = " ".join("".join(self._text).split())
        self._tag = ""
        if tag == "title":
            self.title = text.partition("6 Minute English / ")[2]
        elif text.casefold().rstrip(":") == "introduction" and not self.introduction:
            # 官网小节标题有时在 h3 内又套了一层 strong。
            self._in_intro = True
            self._in_vocab = False
        elif text.lower().startswith("transcript"):
            self._in_vocab = False
            self._in_script = self._collect and not self.transcript
        elif tag.startswith("h"):
            episode = re.match(r"Episode\s+(\d{6})\b", text)
            # 正文后还有整年的节目目录，不能用目录中的期号覆盖正文。
            if episode and not self.code:
                self.code = episode[1]
            self._in_vocab = text.lower() == "vocabulary"
        elif self._in_vocab and text and text not in self.vocabulary:
            self.vocabulary.append(text)


def _normalized(title):
    return re.sub(r"[\W_]", "", title.casefold())


def _page(day, url, collect_transcript=False):
    page = _Page(collect_transcript)
    page.feed(_read(url).decode("utf-8", errors="replace"))
    page.close()
    if not page.title or page.code != day.strftime("%y%m%d"):
        raise ValueError("无法核对 BBC 网页的标题和期号，请检查单集链接或页面格式。")
    return page


def get_transcript(url: str) -> list[str]:
    """分段提取官方英文讲稿供本地整理。公开发布讲稿或译文前须另行确认授权。"""
    match = EPISODE.fullmatch(url)
    if not match:
        raise ValueError("请提供 BBC 官方英文单集链接。")
    page = _page(_episode_date(match), url, collect_transcript=True)
    # 网页将反馈邀请放在讲稿末尾，沿用了最后一位说话人的排版。
    if page.transcript and re.fullmatch(
        r"What do you think of the new version of 6 Minute English\? Email us at \S+\.",
        page.transcript[-1].partition(": ")[2],
    ):
        page.transcript.pop()
    if not page.transcript:
        raise ValueError("未提取到 BBC 英文讲稿，请核对官网页面或手动导入。")
    return page.transcript


def get_episode(selector: str = "latest") -> dict:
    """读取单集页的原题、Introduction、资源链接和英文词目。"""
    day, url, expected = _select(selector.strip())
    page = _page(day, url)
    if expected and _normalized(page.title) != _normalized(expected):
        raise ValueError(f"BBC 网页标题与订阅不一致，请人工核对 {day} 的节目。")
    episode = {
        "date": day.isoformat(),
        "title": page.title,
        "url": url,
        **page.links,
        "vocabulary": page.vocabulary,
    }
    if page.introduction:
        episode["introduction"] = page.introduction
    return episode
