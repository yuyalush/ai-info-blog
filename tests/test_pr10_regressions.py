import datetime
import json
import re
import tempfile
import unittest
from itertools import permutations
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.sax.saxutils import escape

from scripts import generate_post
from test_generate_post import make_response


NOW = datetime.datetime(2026, 12, 27, 12, tzinfo=datetime.timezone.utc)
RELEASE_LINK = "https://github.com/anthropics/claude-code/releases/tag/v2.1.358"
REPORT_LINK = "https://techcrunch.com/claude-code-test"
PHONE_LINK = "https://www.wired.com/story/phone-test"
GEMS_LINK = "https://www.wired.com/story/gems-test"
UNKNOWN_URL = "https://example.org/invented"


def rss(*items):
    entries = [
        f"<item><title>{escape(title)}</title><link>{link}</link>"
        f"<pubDate>Sat, 26 Dec 2026 10:00:00 GMT</pubDate>"
        f"<description>{escape(summary)}</description></item>"
        for title, link, summary in items
    ]
    return ("<rss version='2.0'><channel><title>Test feed</title>"
            + "".join(entries) + "</channel></rss>").encode()


class PR10RegressionTests(unittest.TestCase):
    def test_iso_datetime_retains_time_and_normalizes_to_utc(self):
        for value in ("2026-12-24T12:00:00Z", "2026-12-24T21:00:00+09:00",
                      "2026-12-24T04:00:00-08:00"):
            with self.subTest(value=value):
                parsed = generate_post.parse_published_date(value)
                self.assertEqual(parsed, NOW - datetime.timedelta(hours=72))
                self.assertIs(parsed.tzinfo, datetime.timezone.utc)
        self.assertEqual(generate_post.parse_published_date("December 24, 2026"),
                         NOW.replace(day=24, hour=0))

    def test_official_html_includes_exact_72_hour_boundary(self):
        source = {"url": "https://claude.com/changelog", "source": "Claude",
                  "product": "claude", "format": "html"}
        page = b"""
        <h2 id="outside">Outside window</h2><time datetime="2026-12-24T11:59:59.999999Z">December 24, 2026</time>
        <h2 id="boundary">At boundary</h2><time datetime="2026-12-24T21:00:00+09:00">December 24, 2026</time>
        <h2 id="inside">Inside window</h2><time datetime="2026-12-24T12:00:00.000001Z">December 24, 2026</time>
        <h2 id="future">Future update</h2><time datetime="2026-12-27T12:00:01Z">December 27, 2026</time>
        """
        with (patch.object(generate_post, "OFFICIAL_UPDATE_SOURCES", [source]),
              patch.object(generate_post, "fetch_public_url", return_value=page)):
            updates = generate_post.collect_official_updates(now=NOW)
        self.assertEqual([item["link"] for item in updates],
                         [source["url"] + "#boundary", source["url"] + "#inside"])

    def test_same_industry_headline_groups_different_links(self):
        articles = [
            {"title": "Gemini adds workspace folders", "link": "https://www.wired.com/story/gemini"},
            {"title": "gemini adds  workspace folders", "link": "https://techcrunch.com/gemini"},
            {"title": "Gemini adds workspace folder export", "link": "https://techcrunch.com/export"},
        ]
        self.assertIsNone(generate_post.announcement_product(articles[0]))
        unique = generate_post.deduplicate_announcements(articles)
        self.assertEqual([item["link"] for item in unique],
                         [articles[0]["link"], articles[2]["link"]])
        self.assertEqual(unique[0]["supplemental_links"][0]["link"], articles[1]["link"])

    def test_repeated_supplemental_article_url_is_not_added_again(self):
        wired = {"title": "Gemini adds workspace folders",
                 "link": "https://www.wired.com/story/gemini", "source": "Wired"}
        techcrunch = {"title": "Gemini adds workspace folders",
                      "link": "https://techcrunch.com/gemini", "source": "TechCrunch"}

        unique = generate_post.deduplicate_announcements([wired, techcrunch, techcrunch])

        self.assertEqual(len(unique), 1)
        self.assertEqual(
            [item["link"] for item in unique[0]["supplemental_links"]],
            [techcrunch["link"]],
        )
        first_fragment = {
            **wired,
            "link": "https://ai.googleblog.com/updates#first",
            "supplemental_links": [techcrunch],
        }
        second_fragment = {
            **wired,
            "link": "https://ai.googleblog.com/updates#second",
            "supplemental_links": [techcrunch],
        }
        self.assertEqual(
            len(generate_post.deduplicate_announcements([first_fragment, second_fragment])),
            2,
        )

    def test_same_publisher_roundups_with_the_same_title_stay_separate(self):
        first = {"title": "AI news roundup", "link": "https://www.wired.com/story/roundup-1",
                 "source": "Wired"}
        second = {**first, "link": "https://wired.com/story/roundup-2"}
        unique = generate_post.deduplicate_announcements([first, second])
        self.assertEqual({item["link"] for item in unique}, {first["link"], second["link"]})
        syndicated = {**first, "link": "https://techcrunch.com/roundup", "source": "TechCrunch"}
        unique = generate_post.deduplicate_announcements([syndicated, first, second])
        self.assertEqual({item["link"] for item in unique}, {syndicated["link"], second["link"]})

    def test_version_only_release_merges_with_report_citing_item(self):
        official = {"title": "v2.1.358", "link": RELEASE_LINK, "is_official": True,
                    "product": "claude_code", "source": "Claude Code Releases"}
        report = {"title": "Claude Code 2.1.358 adds background sessions", "link": REPORT_LINK,
                  "related_links": [RELEASE_LINK + "?utm_source=feed"]}
        other_version = {**report, "title": "Claude Code 2.1.359 adds background sessions",
                         "link": "https://techcrunch.com/other-version"}
        unrelated = {**report, "title": "Claude Code 2.1.358 expands session export",
                     "link": "https://techcrunch.com/other-update", "related_links": []}
        second_report = {**report, "title": "Claude Code 2.1.358 offers unattended runs",
                         "link": "https://www.wired.com/story/second-release-report"}
        unique = generate_post.deduplicate_announcements(
            [report, other_version, unrelated, second_report, official]
        )
        self.assertEqual([item["link"] for item in unique],
                         [RELEASE_LINK, other_version["link"], unrelated["link"]])
        self.assertEqual([item["link"] for item in unique[0]["supplemental_links"]],
                         [REPORT_LINK, second_report["link"]])
        self.assertEqual(unique[0]["product"], "claude_code")

    def test_merged_reports_keep_the_later_reports_explicit_release_link(self):
        official = {"title": "v2.1.358", "link": RELEASE_LINK, "is_official": True,
                    "product": "claude_code"}
        first = {"title": "Claude Code 2.1.358 adds background sessions", "link": REPORT_LINK}
        second = {**first, "link": "https://www.wired.com/story/second-release",
                  "related_links": [RELEASE_LINK]}
        for articles in permutations([first, second, official]):
            with self.subTest(links=[item["link"] for item in articles]):
                unique = generate_post.deduplicate_announcements(list(articles))
                self.assertEqual([item["link"] for item in unique], [RELEASE_LINK])
                self.assertEqual({item["link"] for item in unique[0]["supplemental_links"]},
                                 {first["link"], second["link"]})

    def test_unknown_product_fallback_keeps_distinct_item_fragments(self):
        first = {"title": "Gemini adds folders", "link": "https://ai.googleblog.com/updates#first"}
        second = {**first, "link": "https://ai.googleblog.com/updates#second"}
        self.assertEqual(len(generate_post.deduplicate_announcements([first, second])), 2)

    def test_same_headline_cannot_merge_distinct_official_items_via_report(self):
        first = {"title": "Gemini adds folders", "link": "https://ai.googleblog.com/updates#first",
                 "is_official": True}
        second = {**first, "link": "https://ai.googleblog.com/updates#second"}
        report = {**first, "link": "https://www.wired.com/story/folders", "is_official": False}
        for articles in ([first, second, report], [report, first, second]):
            with self.subTest(links=[item["link"] for item in articles]):
                unique = generate_post.deduplicate_announcements(articles)
                self.assertEqual({item["link"] for item in unique}, {first["link"], second["link"]})

        mirror = {**first, "link": "https://google.com/folders-announcement"}
        unique = generate_post.deduplicate_announcements([mirror, first, second, report])
        self.assertEqual({item["link"] for item in unique}, {mirror["link"], second["link"]})

    def test_reference_and_prose_preserve_full_approved_urls(self):
        fragment = "https://developers.openai.com/api/docs/changelog#:~:text=Added%20feature%20one."
        trailing_parenthesis = "https://github.blog/changelog/feature_(preview)"
        result = generate_post.finalize_article_references(
            f"See {fragment}、and [preview]({trailing_parenthesis}).\n> 参照: [NEWS 1]\n",
            [{"link": fragment, "supplemental_links": [{"link": trailing_parenthesis}]}],
        )
        self.assertIn(f"> 参照: {fragment} / {trailing_parenthesis}", result)
        self.assertIn(f"{fragment}、", result)
        self.assertIn(f"[preview]({trailing_parenthesis}).", result)

    def test_apostrophe_is_part_of_a_markdown_url_but_can_delimit_an_html_attribute(self):
        allowed = "https://github.blog/changelog/feature"
        apostrophe = "https://github.blog/changelog/it's-ready"
        fabricated = allowed + "'other"
        content = (
            f"[release]({apostrophe})\n"
            f"[fabricated]({fabricated})\n"
            f"<a href='{allowed}'>release</a>\n"
            f"> 参照: [NEWS 2]\n"
        )
        result = generate_post.finalize_article_references(content, [{"link": allowed}, {"link": apostrophe}])
        self.assertNotIn(fabricated, result)
        self.assertIn(f"[release]({apostrophe})", result)
        self.assertIn(f"<a href='{allowed}'>release</a>", result)
        self.assertIn(f"> 参照: {apostrophe}", result)

    def test_link_destination_punctuation_must_be_allowlisted(self):
        approved = "https://github.blog/changelog/feature"
        fabricated = approved + ";"
        content = (
            f"[release]({approved}).\n"
            f"[fabricated]({fabricated})\n"
            f"[formatted](<{fabricated}>)\n"
            f"[reference]: {fabricated}\n"
            f"<a href=\"{fabricated}\">fabricated</a>\n"
            f"<{fabricated}>\n"
        )
        result = generate_post.finalize_article_references(content, [{"link": approved}])
        self.assertIn(f"[release]({approved}).", result)
        self.assertNotIn(fabricated, result)
        self.assertEqual(result.count(approved), 1)

    def test_link_destination_includes_quotes_backticks_and_quoted_spaces(self):
        approved = "https://github.blog/changelog/feature"
        for content in (
            f"<a href='{approved}\"other'>another</a>",
            f"<a href=\"{approved} other\">another</a>",
            f"[another]({approved}`other)",
            f"[another](<{approved} other>)",
        ):
            with self.subTest(content=content):
                result = generate_post.finalize_article_references(content, [{"link": approved}])
                self.assertNotIn(approved, result)

    def test_bare_approved_url_keeps_japanese_prose_without_a_space(self):
        approved = "https://github.blog/changelog/feature"
        result = generate_post.finalize_article_references(
            f"詳細は{approved}をご覧ください。", [{"link": approved}],
        )
        self.assertIn(f"<{approved}>をご覧ください。", result)

    def test_final_output_filters_urls_after_inserting_verified_title(self):
        model = make_response(
            f"# Generated {UNKNOWN_URL}/title\nIntro {UNKNOWN_URL}/intro\n"
            f"## 更新\n<a href=\"{UNKNOWN_URL}/body\">more</a>\n"
            "### HTTPS://example.org/heading\n"
            f"> 参照: [NEWS 1] {UNKNOWN_URL}/reference\n"
        )
        item = {"title": "公式の更新", "source": "Claude", "summary": "更新の概要。",
                "published": "2026-12-26", "link": RELEASE_LINK, "verification_status": "verified",
                "verified_title": f"バックグラウンド実行を追加 {UNKNOWN_URL}/verified-title"}
        with patch.object(generate_post, "create_claude_client",
                          return_value=SimpleNamespace(messages=SimpleNamespace(create=Mock(return_value=model)))):
            result = generate_post.generate_article([item])
        with self.subTest(section="title"):
            self.assertEqual(result.splitlines()[0].rstrip(), "# バックグラウンド実行を追加")
        with self.subTest(section="all"):
            self.assertEqual(re.findall(r"https?://[^\s\"<>]+", result, re.IGNORECASE), [RELEASE_LINK])
            self.assertIn("> 参照: " + RELEASE_LINK, result)

    def test_unavailable_and_unchecked_claims_are_absent_from_writer_input(self):
        article = {"title": "Gemini Skills are free for everyone", "source": "Wired",
                   "published": "2026-12-26", "link": GEMS_LINK + "/become-free-skills",
                   "supplemental_links": [{"link": "https://techcrunch.com/free-skills-for-everyone"}],
                   "summary": "全員が無料で利用可能", "rss_summary": "Free for everyone"}
        for status in ("unavailable", "not_checked"):
            with self.subTest(status=status):
                def write(**kwargs):
                    prompt = kwargs["messages"][0]["content"]
                    leaked = article["summary"] if article["summary"] in prompt else ""
                    return make_response(f"# 記事\n## 更新\n{leaked}\n> 参照: [NEWS 1]")

                create = Mock(side_effect=write)
                with patch.object(generate_post, "create_claude_client",
                                  return_value=SimpleNamespace(messages=SimpleNamespace(create=create))):
                    result = generate_post.generate_article([{**article, "verification_status": status}])
                prompt = create.call_args.kwargs["messages"][0]["content"]
                self.assertIn(status, prompt)
                with self.subTest(field="url"):
                    self.assertNotIn(article["link"], prompt)
                    self.assertNotIn(article["supplemental_links"][0]["link"], prompt)
                    self.assertIn(article["link"], result)
                with self.subTest(field="format"):
                    self.assertIn("確認済みの項目につき1つのセクション", prompt)
                for key in ("title", "summary", "rss_summary"):
                    with self.subTest(field=key):
                        self.assertNotIn(article[key], prompt)
                self.assertNotIn(article["summary"], result)

    def test_headline_only_page_is_insufficient_evidence(self):
        article = {"title": "Gemini Skills are free for everyone", "source": "Wired",
                   "link": GEMS_LINK, "summary": "全員が無料で利用可能"}
        for page in (
            b"<h1>Gemini Skills are free for everyone</h1>",
            b"<title>Gemini Skills are free for everyone</title><h1>Gemini Skills are free for everyone</h1>",
            b"<h1>Gemini Skills and a free plan for every workspace user are allegedly coming next month</h1>",
        ):
            with (
                self.subTest(page=page),
                patch.object(generate_post, "fetch_public_url", return_value=page),
                patch.object(generate_post, "create_claude_client") as client,
            ):
                result = generate_post.verify_important_news([article])
                client.assert_not_called()
                self.assertEqual(result[0]["verification_status"], "unavailable")

    def test_long_anchor_heading_without_body_is_insufficient(self):
        article = {"title": "Gemini trial", "source": "Google", "is_official": True,
                   "link": "https://ai.googleblog.com/notes#trial", "summary": "プレビュー開始"}
        page = b'<h2 id="trial">The limited trial is available by invitation for several months</h2>'
        with (
            patch.object(generate_post, "fetch_public_url", return_value=page),
            patch.object(generate_post, "create_claude_client") as client,
        ):
            result = generate_post.verify_important_news([article])
        client.assert_not_called()
        self.assertEqual(result[0]["verification_status"], "unavailable")

    def test_official_feed_repeated_headline_does_not_count_as_item_body(self):
        source = next(s for s in generate_post.OFFICIAL_UPDATE_SOURCES if s["product"] == "chatgpt")
        headline = "ChatGPT introduces a conversation management tool for teams"
        link = "https://openai.com/products/release-notes#projects"
        fetch = Mock(side_effect=[rss((headline, link, f"<h1>{headline}</h1><p>{headline}</p>")),
                                  TimeoutError("public item cannot be fetched")])
        with (
            patch.object(generate_post, "OFFICIAL_UPDATE_SOURCES", [source]),
            patch.object(generate_post, "fetch_public_url", fetch),
            patch.object(generate_post, "create_claude_client") as client,
        ):
            selected = generate_post.collect_official_updates(now=NOW)
            verified = generate_post.verify_important_news(selected)
        self.assertEqual(verified[0]["verification_status"], "unavailable")
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [source["url"], link])
        client.assert_not_called()

    def test_writer_receives_only_neutral_categories(self):
        article = {"title": "公式の更新", "source": "Claude", "summary": "更新の概要。",
                   "published": "2026-12-26", "link": RELEASE_LINK, "verification_status": "verified",
                   "category": "全員に無料提供"}
        create = Mock(return_value=make_response("# 更新\n## 概要"))
        with patch.object(generate_post, "create_claude_client",
                          return_value=SimpleNamespace(messages=SimpleNamespace(create=create))):
            generate_post.generate_article([article])
        prompt = create.call_args.kwargs["messages"][0]["content"]
        self.assertIn("分類: AIニュース", prompt)
        self.assertNotIn(article["category"], prompt)

    def test_collection_to_saved_article_uses_body_and_official_item(self):
        release_source = next(s for s in generate_post.OFFICIAL_UPDATE_SOURCES
                              if s["format"] == "github_releases")
        news_feed = "https://www.wired.com/feed/test"
        report_feed = "https://techcrunch.com/feed/test"
        phone_rumor = "スマホ更新が毎週になる"
        release_rumor = "全契約で無料"
        gems_rumor = "GemsがSkillsに改名して全員無料"
        release_facts = "チーム契約者に段階提供し、プレビュー期間中は追加料金なし"
        phone_facts = "スマホの更新容量が小さくなった"
        body_by_url = {
            news_feed: rss(
                ("AI phone update files shrink", PHONE_LINK, phone_rumor),
                ("Gemini Gems become free Skills", GEMS_LINK, gems_rumor),
            ),
            report_feed: rss(("Claude Code 2.1.358 adds background sessions", REPORT_LINK,
                              f'Background run. <a href="{RELEASE_LINK}">Release notes</a>')),
            release_source["url"]: json.dumps([{
                "name": "v2.1.358", "html_url": RELEASE_LINK, "published_at": "2026-12-26T10:00:00Z",
                "body": release_rumor,
            }]).encode(),
            RELEASE_LINK: (b"<p>Background sessions are rolling out to Team subscribers only. "
                           b"There is no additional charge during the preview.</p>"),
            PHONE_LINK: (b"<p>The AI-enabled phone receives a smaller download package. "
                         b"The existing update schedule remains the same.</p>"),
            GEMS_LINK: b"<p>The new Gemini guide shows how to manage Gems in the workspace.</p>",
        }
        fetched = Mock(side_effect=lambda url, max_bytes: body_by_url[url])
        assessments = make_response(json.dumps({"articles": [
            {"id": 1, "supported": True, "safe_summary": release_facts,
             "safe_title": "Claude Codeのバックグラウンド実行を段階提供"},
            {"id": 2, "supported": True, "safe_summary": phone_facts,
             "safe_title": "スマホの更新容量を削減"},
            {"id": 3, "supported": False},
        ]}))

        def compose(**kwargs):
            prompt = kwargs["messages"][0]["content"]
            # Model stub deliberately echoes unsupported claims if the prompt leaks them.
            lines = [text for text in (release_facts, phone_facts, release_rumor, phone_rumor, gems_rumor)
                     if text in prompt]
            return make_response(
                "# 仮の見出し\n## 更新\n" + "\n".join(lines)
                + "\n> 参照: [NEWS 1]\n## モバイル\n> 参照: [NEWS 2]\n"
            )

        def respond(**kwargs):
            if kwargs["model"] == generate_post.SONNET_MODEL:
                return compose(**kwargs)
            prompt = kwargs["messages"][0]["content"]
            if "## RSS記事一覧" in prompt:
                release_id = int(re.search(r"(?m)^(\d+)\. .* v2\.1\.358$", prompt).group(1))
                return make_response(json.dumps({"important": True, "articles": [
                    {"id": release_id, "category": "開発ツール", "summary": "バックグラウンド実行を提供"},
                    {"id": 1, "category": "モバイル", "summary": phone_facts},
                    {"id": 2, "category": "AI機能", "summary": gems_rumor},
                ]}))
            return assessments

        create = Mock(side_effect=respond)
        with tempfile.TemporaryDirectory() as temp:
            posts = Path(temp)
            with (
                patch.object(generate_post, "FEEDS", [{"url": news_feed, "source": "Wired"},
                                                     {"url": report_feed, "source": "TechCrunch"}]),
                patch.object(generate_post, "OFFICIAL_UPDATE_SOURCES", [release_source]),
                patch.object(generate_post, "fetch_public_url", fetched),
                patch.object(generate_post, "create_claude_client",
                             return_value=SimpleNamespace(messages=SimpleNamespace(create=create))),
                patch.object(generate_post.datetime, "datetime", wraps=datetime.datetime) as clock,
                patch.object(generate_post.datetime, "date", wraps=datetime.date) as calendar,
                patch.object(generate_post, "POSTS_DIR", posts),
            ):
                clock.now.return_value = NOW
                calendar.today.return_value = NOW.date()
                generate_post.main()
            result = (posts / "2026-12-27.md").read_text(encoding="utf-8")

        self.assertEqual([c.kwargs["model"] for c in create.call_args_list],
                         [generate_post.HAIKU_MODEL, generate_post.HAIKU_MODEL, generate_post.SONNET_MODEL])
        selection, fact_check, writer = [c.kwargs["messages"][0]["content"] for c in create.call_args_list]
        with self.subTest(stage="deduplication"):
            self.assertNotIn("Claude Code 2.1.358 adds background sessions", selection)
        with self.subTest(stage="verification"):
            self.assertIn("Team subscribers only", fact_check)
            self.assertIn("smaller download package", fact_check)
            self.assertIn("existing update schedule remains the same", fact_check)
            self.assertNotIn("全契約で無料", fact_check)
            self.assertNotIn(REPORT_LINK, [c.args[0] for c in fetched.call_args_list])
        with self.subTest(stage="writer"):
            self.assertIn("分類: 開発ツール", writer)
            self.assertIn("分類: モバイル", writer)
            self.assertIn(f"主リンク: {RELEASE_LINK}", writer)
            self.assertIn(f"補足リンク: {REPORT_LINK}", writer)
        with self.subTest(stage="saved"):
            self.assertIn('title: "Claude Codeのバックグラウンド実行を段階提供"', result)
            self.assertIn(f"> 参照: {RELEASE_LINK} / {REPORT_LINK}", result)
            self.assertIn(f"> 参照: {PHONE_LINK}", result)
        for stage, text in (("writer", writer), ("saved", result)):
            self.assertIn(release_facts, text)
            self.assertIn(phone_facts, text)
            for claim in (release_rumor, phone_rumor, gems_rumor):
                with self.subTest(stage=stage, claim=claim):
                    self.assertNotIn(claim, text)
