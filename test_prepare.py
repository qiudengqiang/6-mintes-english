import json
import re
import shutil
import unittest
from contextlib import ExitStack, redirect_stdout
from html import unescape
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import prepare


DAY = "2026-12-10"
LINES = ["Alex: A light.", "Alex: Look!", "Jo: <lamp> & me."]
TRANSCRIPT = ("\n\n".join(LINES) + "\n").encode()
AUDIO = b"ID3\x00\xfa\xffsample"
SOURCE = {
    "date": DAY, "title": "The light",
    "introduction": "Is it light & bright?\n\nListen to the discussion.",
    "url": "https://www.bbc.co.uk/learningenglish/english/features/6-minute-english_2026/ep-261210",
    "audio_url": "https://downloads.bbc.co.uk/learningenglish/features/6min/test.mp3",
    "transcript_url": "", "worksheet_url": "", "vocabulary": ["light"],
}


class IntroductionTests(unittest.TestCase):
    def test_extract_only_introduction(self):
        for heading in ("<strong>Introduction</strong>", "Introduction"):
            page = f"""
                <title>BBC Learning English - 6 Minute English / The light</title>
                <h2>Episode 261210</h2><p>Page navigation</p>
                <h3>{heading}</h3>
                <p>Is it <strong>light</strong> &amp; <a href="#">bright</a>?</p>
                <p>Listen to<br>the discussion.</p>
                <h3>This week's question</h3><p>Do you know?</p>
                <h3>Vocabulary</h3><p><strong>light</strong></p>
            """
            with self.subTest(heading=heading), patch.object(prepare.bbc, "_read", return_value=page.encode()):
                result = prepare.bbc.get_episode(SOURCE["url"])
                self.assertEqual(result["introduction"], SOURCE["introduction"])
                self.assertEqual(result["vocabulary"], SOURCE["vocabulary"])


class PortableWorkflowTests(unittest.TestCase):
    def test_latest_episode_from_empty_directory(self):
        # 只替换网络响应。解析、底稿、排版和打包均走正式流程。
        responses = {
            prepare.bbc.RSS: f"""<rss><channel><item>
                <title>The light</title><pubDate>Thu, 10 Dec 2026 10:00:00 GMT</pubDate>
                <description>RSS only. {SOURCE["url"]}</description>
                </item></channel></rss>""".encode(),
            SOURCE["url"]: f"""<title>BBC Learning English - 6 Minute English / The light</title>
                <h2>Episode 261210</h2><a href="{SOURCE["audio_url"]}">Audio</a>
                <h3>Introduction</h3><p>Look at the light.</p>
                <h3>Vocabulary</h3><p><strong>light</strong><br>brightness</p>
                <h3>Transcript</h3><p><strong>Alex</strong><br>Look at the light.</p>
                <p><strong>Jo</strong><br>It's bright!</p>""".encode(),
            SOURCE["audio_url"]: AUDIO,
        }
        with TemporaryDirectory(prefix="双语 测试 ") as tmp, redirect_stdout(StringIO()):
            root = Path(tmp)
            shutil.copyfile(Path(__file__).with_name("preview.html"), root / "preview.html")
            with patch.object(prepare, "ROOT", root), patch.object(prepare.bbc, "_read", responses.__getitem__):
                prepare.fetch("latest")
                path = root / "editions" / DAY / "bbc" / "lesson.json"
                draft = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(draft["summary"], "Look at the light.")
                draft["paragraphs"][0][1] = "Alex：看看那束光。"
                draft["paragraphs"][1][1] = "Jo：真亮！"
                draft["vocabulary"][0][1:] = ["光", "Look at the light.", "看看那束光。"]
                prepare.save_json(path, draft)
                out = prepare.build(DAY)

            with ZipFile(out.with_suffix(".zip")) as archive:
                self.assertCountEqual(archive.namelist(), ["index.html", "audio.mp3", "article.txt", "transcript.txt"])
                self.assertEqual(archive.read("audio.mp3"), AUDIO)
                self.assertEqual(archive.read("transcript.txt"), b"Alex: Look at the light.\n\nJo: It's bright!\n")
                html = archive.read("index.html").decode("utf-8")
                self.assertNotIn(str(root), html)
                self.assertIn('src="audio.mp3"', html)
                self.assertIn('<h1 id="title">The light</h1>', html)
                self.assertIn('<p id="summary">Look at the light.</p>', html)
                body = html.split('<section id="body">')[1].split('</article>')[0]
                self.assertNotRegex(body, r"font-(?:family|size)|<(?:button|script|audio|details|svg)\b")
                self.assertRegex(body, r'color:#000000;[^"]*">Look at the <strong>light</strong>\.</p>\s*'
                                       r'<p style="color:#000000;[^"]*">看看那束光。</p>')
                self.assertIn("例句：Look at the light.", body)
                self.assertNotIn("RSS only", html)


class PrepareTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory(prefix="六分钟英语 测试 ")))
        self.edition = self.root / "editions" / DAY
        stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(patch.object(prepare, "ROOT", self.root))
        stack.enter_context(patch.object(prepare.bbc, "get_episode", return_value=SOURCE))
        self.transcript = stack.enter_context(patch.object(
            prepare.bbc, "get_transcript", return_value=LINES))
        self.download = stack.enter_context(patch.object(
            prepare.bbc, "download_audio", side_effect=lambda url, path: path.write_bytes(AUDIO)))

    def test_default_fetch_preserves_translation_and_source_files(self):
        prepare.fetch("latest")
        folder = self.edition / "bbc"
        path = folder / "lesson.json"
        draft = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(draft["mode"], "bbc")
        self.assertEqual(draft["english_title"], SOURCE["title"])
        self.assertEqual(draft["title"], SOURCE["title"])
        self.assertEqual(draft["summary"], SOURCE["introduction"])
        self.assertEqual(draft["paragraphs"], [[line, ""] for line in LINES])
        draft["paragraphs"][0][1] = "译文已校对。"
        prepare.save_json(path, draft)
        prepare.fetch(DAY)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), draft)
        self.assertEqual((folder / "audio.mp3").read_bytes(), AUDIO)
        self.assertEqual((folder / "transcript.txt").read_bytes(), TRANSCRIPT)
        self.transcript.assert_called_once_with(SOURCE["url"])
        self.download.assert_called_once()
        self.assertEqual(self.download.call_args.args[0], SOURCE["audio_url"])

    def test_refresh_only_updates_bbc_metadata(self):
        path, draft = self.complete_draft()
        saved = self.edition / "source.json"
        prepare.save_json(saved, {k: v for k, v in SOURCE.items() if k != "introduction"})
        prepare.fetch(DAY)
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8")), SOURCE)
        draft.update(title=SOURCE["title"], summary=SOURCE["introduction"])
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), draft)
        self.transcript.assert_called_once()
        self.download.assert_called_once()

        for bad in (dict(SOURCE, introduction=""), dict(SOURCE, title="Another episode")):
            with self.subTest(bad=bad), patch.object(prepare.bbc, "get_episode", return_value=bad):
                with self.assertRaises(ValueError):
                    prepare.fetch(DAY)
                self.assertEqual(json.loads(saved.read_text(encoding="utf-8")), SOURCE)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), draft)

    def test_original_fetch_preserves_work_without_importing_media(self):
        prepare.fetch("latest", mode="original")
        path = self.edition / "lesson.json"
        draft = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(draft["vocabulary"][0][0], "light")
        draft["title"] = "编辑好的标题"
        prepare.save_json(path, draft)
        prepare.fetch(DAY, mode="original")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), draft)
        self.transcript.assert_not_called()
        self.download.assert_not_called()

    def test_licensed_import_separate_and_protected(self):
        prepare.fetch(DAY, mode="original")
        original = (self.edition / "lesson.json").read_bytes()
        prepare.fetch(DAY, mode="licensed")
        path = self.edition / "licensed" / "lesson.json"
        draft = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(draft["paragraphs"], [[line, ""] for line in LINES])
        draft["paragraphs"][0][1] = "灯亮了。"
        prepare.save_json(path, draft)
        with self.assertRaises(ValueError):
            prepare.fetch(DAY, mode="licensed")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), draft)
        self.assertEqual((self.edition / "lesson.json").read_bytes(), original)
        self.transcript.assert_called_once_with(SOURCE["url"])
        self.download.assert_called_once()

    def test_failed_import_can_be_retried(self):
        download = self.download.side_effect
        for mode in ("bbc", "licensed"):
            with self.subTest(mode=mode):
                self.download.side_effect = RuntimeError("下载失败")
                with self.assertRaises(RuntimeError):
                    prepare.fetch(DAY, mode=mode)
                self.assertFalse((self.edition / mode).exists())
                self.download.side_effect = download
                prepare.fetch(DAY, mode=mode)
                self.assertEqual((self.edition / mode / "audio.mp3").read_bytes(), AUDIO)

    def complete_draft(self, mode="bbc"):
        prepare.fetch(DAY, mode=mode)
        folder = self.edition if mode == "original" else self.edition / mode
        if mode == "original":
            (folder / "audio.mp3").write_bytes(b"original")
        (self.edition / "cover.png").write_bytes(b"cover")
        path = folder / "lesson.json"
        draft = json.loads(path.read_text(encoding="utf-8"))
        draft.update(
            title="灯与影", summary="灯 <test> & 影", english_title=SOURCE["title"],
            paragraphs=[[LINES[0], "亚历克斯：灯亮了。"], [LINES[1], "Alex：快看！"], [LINES[2], "乔：我和灯。"]],
            vocabulary=[["light", "光", "Let in some light.", "让光照进来。"]],
        )
        prepare.save_json(path, draft)
        return path, draft

    def test_build_each_edition(self):
        shutil.copyfile(Path(__file__).with_name("preview.html"), self.root / "preview.html")
        for mode, suffix in (("bbc", "-bbc"), ("original", ""), ("licensed", "-licensed")):
            with self.subTest(mode=mode):
                path, draft = self.complete_draft(mode)
                if mode == "original":
                    draft["paragraphs"].append(["It fades.", "光渐渐暗了。"])
                    prepare.save_json(path, draft)
                out = prepare.build(DAY) if mode == "bbc" else prepare.build(DAY, mode=mode)
                name = DAY + suffix
                self.assertEqual(out, self.root / "output" / name)
                with ZipFile(out.with_suffix(".zip")) as archive:
                    files = ["index.html", "article.txt", "audio.mp3", "cover.png"]
                    if mode == "bbc":
                        files.append("transcript.txt")
                        self.assertEqual(archive.read("transcript.txt"), TRANSCRIPT)
                    self.assertCountEqual(archive.namelist(), files)
                    self.assertEqual(archive.read("audio.mp3"), b"original" if mode == "original" else AUDIO)
                    html = archive.read("index.html").decode()
                    text = archive.read("article.txt").decode()
                self.assertIn("&lt;lamp&gt; &amp; me.", html)
                if mode == "bbc":
                    self.assertIn('<h1 id="title">The light</h1>', html)
                    self.assertIn('<p id="summary">Is it light &amp; bright?\n\nListen to the discussion.</p>', html)
                    self.assertTrue(text.startswith(SOURCE["title"] + "\n\n" + SOURCE["introduction"] + "\n\n"))
                    self.assertNotIn("灯与影", html + text)
                else:
                    self.assertIn("灯 &lt;test&gt; &amp; 影", html)
                self.assertLess(html.index("<audio"), html.index("中英文对照"))
                self.assertIn("<lamp> & me.", text)
                self.assertNotRegex(html, r"<(?:details|summary|svg|animate)\b|查看翻译|收起翻译")
                self.assertEqual(html.count('style="break-inside:avoid;'), len(draft["paragraphs"]))
                self.assertIn("A <strong>light</strong>.", html)
                self.assertNotIn("点击查看中文翻译", text)
                visible = unescape(re.sub(r"<[^>]+>", "", html))
                for document in (visible, text):
                    self.assertRegex(document, r"(?s)中英文对照.*Alex.*A light\.\s*灯亮了。"
                                               r".*Look!\s*快看！.*Jo.*<lamp> & me\.\s*我和灯。"
                                               r".*重点词汇.*例句：Let in some light\.\s*让光照进来。")
                    self.assertEqual(document.count("例句："), 1)
                    for name in ("Alex", "Jo"):
                        self.assertEqual(document.count(name), 1)
                    self.assertNotRegex(document, r"亚历克斯|乔：")
                    if mode == "original":
                        self.assertRegex(document, r"(?s)我和灯。.*It fades\.\s*光渐渐暗了。.*重点词汇")
                        self.assertIn("AI", document)
                    else:
                        self.assertNotIn("AI", document)
                        self.assertNotIn("原创故事", document)

    def test_bold_terms_only_in_original_dialogue(self):
        lesson = {
            "mode": "bbc", "english_title": "Light",
            "paragraphs": [
                ["Light: LIGHT & light up, sunlight, light. Summer-centric or -centric?",
                 "Light：light 或 -centric。"],
                ["Jo: Tough  it out! <a+b> isn't aab.", "Jo：扛过去！"],
            ],
            "vocabulary": [[term, "词义", term, "翻译"] for term in
                           ("light", "light up", "-centric", "tough it out", "a+b", "amp")],
        }
        article = prepare.body_html(lesson, SOURCE)
        self.assertEqual(re.findall("<strong>(.*?)</strong>", article),
                         ["LIGHT", "light up", "light", "-centric", "-centric", "Tough  it out", "a+b"])
        self.assertIn("summer<strong>-centric</strong>", article.lower())
        self.assertIn("&lt;<strong>a+b</strong>&gt;", article)
        self.assertNotRegex(article, r"font-(?:size|family)|display:\s*none|<details")
        translations = re.findall(r'</p>\s*<p style="color:#000000;[^"]*">([^<]+)</p>\s*</section>', article)
        self.assertEqual(translations, ["light 或 -centric。", "扛过去！"])

    def test_preview_copies_one_static_bilingual_article(self):
        template = Path(__file__).with_name("preview.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'<button data-copy="([^"]+)"', template),
                         ["title", "summary", "body", "url"])
        self.assertIn("复制正文</button>", template)
        self.assertIn('<section id="body">$body</section>', template)
        self.assertNotRegex(template, r"点按版|展开版|查看翻译|收起翻译|滑动|左滑|右滑|scroll-snap|pasteCheck")

    def test_bbc_draft_must_match_imported_materials(self):
        path, _ = self.complete_draft()
        baseline = path.read_bytes()
        for field, error in (("english_title", "原文"), ("paragraphs", "原文"), ("vocabulary", "词表")):
            with self.subTest(field=field):
                draft = json.loads(baseline)
                if field == "english_title":
                    draft[field] = "Another title"
                else:
                    draft[field][0][0] = "changed"
                prepare.save_json(path, draft)
                with self.assertRaisesRegex(ValueError, error):
                    prepare.build(DAY)
                self.assertFalse((self.root / "output").exists())

    def test_incomplete_translation_reports_row_before_packaging(self):
        for mode in ("bbc", "original", "licensed"):
            with self.subTest(mode=mode):
                path, draft = self.complete_draft(mode)
                draft["paragraphs"][1][1] = "  "
                prepare.save_json(path, draft)
                with self.assertRaisesRegex(ValueError, "2.*段落"):
                    prepare.build(DAY, mode=mode)
                self.assertFalse((self.root / "output").exists())

    def test_wrong_edition_year(self):
        self.complete_draft()
        source = dict(SOURCE, url=SOURCE["url"].replace("_2026/", "_2025/"))
        prepare.save_json(self.edition / "source.json", source)
        with self.assertRaisesRegex(ValueError, "来源"):
            prepare.load_edition(DAY)


if __name__ == "__main__":
    unittest.main()
