import datetime
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import generate_post


def make_articles(count):
    return [
        {
            "title": f"AI story {index}",
            "summary": f"Summary {index}",
            "link": f"https://example.com/{index}",
            "published": "2026-11-28",
            "source": "Example",
        }
        for index in range(1, count + 1)
    ]


def make_response(text, *, thinking=None, stop_reason="end_turn"):
    content = []
    if thinking is not None:
        content.append(SimpleNamespace(type="thinking", thinking=thinking))
    content.append(SimpleNamespace(type="text", text=text))
    return SimpleNamespace(content=content, stop_reason=stop_reason)


class GeneratePostTests(unittest.TestCase):
    def test_github_oidc_requests_a_fresh_token_with_the_required_audience(self):
        requests = []

        def open_token(request, timeout):
            requests.append((request, timeout))
            return io.BytesIO(json.dumps({"value": f"token-{len(requests)}"}).encode())

        with (
            patch.dict(os.environ, {
                "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.com/token?existing=1",
                "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-token",
            }),
            patch.object(generate_post, "urlopen", side_effect=open_token),
        ):
            self.assertEqual(generate_post.github_identity_token(), "token-1")
            self.assertEqual(generate_post.github_identity_token(), "token-2")

        request, timeout = requests[0]
        self.assertEqual(
            request.full_url,
            "https://example.com/token?existing=1&audience=https%3A%2F%2Fapi.anthropic.com",
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer request-token")
        self.assertEqual(timeout, 30)

    def test_github_oidc_rejects_an_empty_token(self):
        with (
            patch.dict(os.environ, {
                "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.com/token",
                "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-token",
            }),
            patch.object(generate_post, "urlopen", return_value=io.BytesIO(b'{"value": ""}')),
            self.assertRaisesRegex(ValueError, "did not contain an identity token"),
        ):
            generate_post.github_identity_token()

    def test_github_oidc_client_uses_explicit_federation_credentials(self):
        config = {
            "ANTHROPIC_AUTH_MODE": "github_oidc",
            "ANTHROPIC_API_KEY": "old-api-key",
            "ANTHROPIC_FEDERATION_RULE_ID": "rule",
            "ANTHROPIC_ORGANIZATION_ID": "org",
            "ANTHROPIC_SERVICE_ACCOUNT_ID": "service",
            "ANTHROPIC_WORKSPACE_ID": "workspace",
        }
        with (
            patch.dict(os.environ, config, clear=True),
            patch.object(generate_post.anthropic, "WorkloadIdentityCredentials") as credentials,
            patch.object(generate_post.anthropic, "Anthropic") as client,
        ):
            generate_post.create_claude_client()

        credentials.assert_called_once_with(
            identity_token_provider=generate_post.github_identity_token,
            federation_rule_id="rule",
            organization_id="org",
            service_account_id="service",
            workspace_id="workspace",
        )
        client.assert_called_once_with(credentials=credentials.return_value)

    def test_github_oidc_missing_config_does_not_fall_back_to_api_key(self):
        with (
            patch.dict(os.environ, {"ANTHROPIC_AUTH_MODE": "github_oidc"}, clear=True),
            patch.object(generate_post.anthropic, "Anthropic") as client,
            self.assertRaises(KeyError),
        ):
            generate_post.create_claude_client()
        client.assert_not_called()

    def test_existing_post_is_skipped_without_force(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            posts_dir = Path(temp_dir)
            post = posts_dir / f"{datetime.date.today()}.md"
            post.write_text("original", encoding="utf-8")
            with (
                patch.object(generate_post, "POSTS_DIR", posts_dir),
                patch.object(generate_post, "fetch_recent_news") as fetch,
            ):
                generate_post.main()

            fetch.assert_not_called()
            self.assertEqual(post.read_text(encoding="utf-8"), "original")

    def test_force_regenerates_existing_post(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            posts_dir = Path(temp_dir)
            post = posts_dir / f"{datetime.date.today()}.md"
            post.write_text("original", encoding="utf-8")
            articles = make_articles(1)
            with (
                patch.object(generate_post, "POSTS_DIR", posts_dir),
                patch.object(generate_post, "fetch_recent_news", return_value=articles),
                patch.object(generate_post, "classify_important_news", return_value=articles),
                patch.object(generate_post, "verify_important_news", return_value=articles),
                patch.object(generate_post, "generate_article", return_value="# New title\nNew body"),
            ):
                generate_post.main(force=True)

            content = post.read_text(encoding="utf-8")
            self.assertIn('title: "New title"', content)
            self.assertIn("New body", content)
            self.assertNotIn("original", content)

    def test_force_preserves_existing_post_when_generation_fails(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            posts_dir = Path(temp_dir)
            post = posts_dir / f"{datetime.date.today()}.md"
            post.write_text("original", encoding="utf-8")
            articles = make_articles(1)
            with (
                patch.object(generate_post, "POSTS_DIR", posts_dir),
                patch.object(generate_post, "fetch_recent_news", return_value=articles),
                patch.object(generate_post, "classify_important_news", return_value=articles),
                patch.object(generate_post, "generate_article", side_effect=ValueError("failed")),
                self.assertRaisesRegex(ValueError, "failed"),
            ):
                generate_post.main(force=True)

            self.assertEqual(post.read_text(encoding="utf-8"), "original")

    def test_force_preserves_existing_post_when_no_important_news_is_selected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            posts_dir = Path(temp_dir)
            post = posts_dir / f"{datetime.date.today()}.md"
            post.write_text("original", encoding="utf-8")
            with (
                patch.object(generate_post, "POSTS_DIR", posts_dir),
                patch.object(generate_post, "fetch_recent_news", return_value=make_articles(1)),
                patch.object(generate_post, "classify_important_news", return_value=[]),
            ):
                generate_post.main(force=True)

            self.assertEqual(post.read_text(encoding="utf-8"), "original")

    def test_save_failure_preserves_existing_post_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            posts_dir = Path(temp_dir)
            post = posts_dir / f"{datetime.date.today()}.md"
            post.write_text("original", encoding="utf-8")
            with (
                patch.object(generate_post, "POSTS_DIR", posts_dir),
                patch.object(Path, "replace", side_effect=OSError("failed")),
                self.assertRaisesRegex(OSError, "failed"),
            ):
                generate_post.save_post("# New title\nNew body", datetime.date.today())

            self.assertEqual(post.read_text(encoding="utf-8"), "original")
            self.assertEqual(list(posts_dir.iterdir()), [post])

    def test_classifies_all_news_and_caps_selection_at_15(self):
        call = {}

        def create(**kwargs):
            call.update(kwargs)
            return make_response(json.dumps({
                    "important": True,
                    "articles": [
                        {"id": index, "category": "モデル発表", "summary": f"要約{index}"}
                        for index in range(1, 19)
                    ],
                }, ensure_ascii=False), thinking="internal reasoning")

        messages = SimpleNamespace(
            create=create
        )
        articles = make_articles(20)

        with patch.object(generate_post.anthropic, "Anthropic", return_value=SimpleNamespace(messages=messages)):
            selected = generate_post.classify_important_news(articles)

        self.assertEqual(call["model"], "claude-haiku-5-5")
        self.assertIn("AI story 20", call["messages"][0]["content"])
        self.assertEqual(len(selected), 15)
        self.assertEqual(selected[0]["title"], "AI story 1")
        self.assertEqual(selected[-1]["title"], "AI story 15")

    def test_generate_article_uses_sonnet_5_5_and_only_includes_15_articles(self):
        call = {}

        def create(**kwargs):
            call.update(kwargs)
            return make_response("# Generated", thinking="internal reasoning")

        selected = make_articles(16)
        with patch.object(
            generate_post.anthropic,
            "Anthropic",
            return_value=SimpleNamespace(messages=SimpleNamespace(create=create)),
        ):
            content = generate_post.generate_article(selected)

        self.assertEqual(content, "# Generated")
        self.assertEqual(call["model"], "claude-sonnet-5-5")
        self.assertEqual(call["max_tokens"], 16000)
        self.assertIn("AI story 15", call["messages"][0]["content"])
        self.assertNotIn("AI story 16", call["messages"][0]["content"])

    def test_truncated_sonnet_response_is_rejected(self):
        with patch.object(
            generate_post.anthropic,
            "Anthropic",
            return_value=SimpleNamespace(
                messages=SimpleNamespace(
                    create=lambda **kwargs: make_response("# Incomplete", stop_reason="max_tokens")
                )
            ),
        ):
            with self.assertRaisesRegex(ValueError, "truncated"):
                generate_post.generate_article(make_articles(1))

    def test_refusal_response_is_rejected(self):
        response = SimpleNamespace(content=[], stop_reason="refusal")
        with self.assertRaisesRegex(ValueError, "refused"):
            generate_post.extract_response_text(response, "Claude")

    def test_invalid_haiku_json_is_retried_and_string_ids_are_accepted(self):
        responses = iter([
            make_response("not json"),
            make_response(json.dumps({
                "important": True,
                "articles": [{
                    "id": "1",
                    "category": ["invalid"],
                    "summary": "Haiku summary",
                }],
            })),
        ])
        create = patch.object(
            generate_post.anthropic,
            "Anthropic",
            return_value=SimpleNamespace(
                messages=SimpleNamespace(create=lambda **kwargs: next(responses))
            ),
        )

        with create:
            selected = generate_post.classify_important_news(make_articles(1))

        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["category"], "AIニュース")
        self.assertEqual(selected[0]["rss_summary"], "Summary 1")
        self.assertEqual(selected[0]["summary"], "Haiku summary")

    def test_sonnet_receives_original_rss_summary(self):
        call = {}

        def create(**kwargs):
            call.update(kwargs)
            return make_response("# Generated")

        article = make_articles(1)[0]
        article.update(rss_summary="Original feed description", summary="Haiku summary")
        with patch.object(
            generate_post.anthropic,
            "Anthropic",
            return_value=SimpleNamespace(messages=SimpleNamespace(create=create)),
        ):
            generate_post.generate_article([article])

        self.assertIn("Original feed description", call["messages"][0]["content"])
        self.assertIn("Haiku summary", call["messages"][0]["content"])

    def test_official_html_extracts_dated_item_and_enforces_72_hour_window(self):
        source = {
            "url": "https://github.blog/changelog/",
            "source": "GitHub Copilot 公式更新履歴",
            "product": "github_copilot",
        }
        now = datetime.datetime(2026, 12, 12, 12, tzinfo=datetime.timezone.utc)
        body = b"""
            <article><h2><a href="/changelog/copilot-feature/">Copilot coding feature</a></h2>
            <time datetime="2026-12-11T09:00:00Z">Dec. 11, 2026</time>
            <p>A new Copilot coding feature is available.</p></article>
            <article><h2><a href="/changelog/old-feature/">Old Copilot feature</a></h2>
            <time datetime="2026-12-08T11:59:00Z">Dec. 8, 2026</time>
            <p>Outside the 72-hour collection window.</p></article>
        """

        updates = generate_post.parse_official_html(
            body,
            source,
            now - datetime.timedelta(hours=72),
            now,
        )

        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["published"], "2026-12-11")
        self.assertEqual(updates[0]["title"], "Copilot coding feature")
        self.assertEqual(
            updates[0]["link"],
            "https://github.blog/changelog/copilot-feature/",
        )
        self.assertTrue(updates[0]["is_official"])

    def test_official_source_failure_does_not_stop_other_sources(self):
        now = datetime.datetime(2026, 12, 12, 12, tzinfo=datetime.timezone.utc)
        sources = [
            {"url": "https://github.blog/changelog/feed/", "source": "Broken", "product": "github_copilot", "format": "rss"},
            {"url": "https://code.claude.com/docs/en/changelog", "source": "Claude Code", "product": "claude_code", "format": "html"},
        ]
        page = b"""
            <h2><a href="/updates/feature">Claude Code feature</a></h2>
            <time datetime="2026-12-11">December 11, 2026</time>
            <p>Claude Code adds a new feature.</p>
        """
        with (
            patch.object(generate_post, "OFFICIAL_UPDATE_SOURCES", sources),
            patch.object(generate_post, "fetch_public_url", side_effect=[TimeoutError(), page]),
        ):
            updates = generate_post.collect_official_updates(now=now)

        self.assertEqual([item["title"] for item in updates], ["Claude Code feature"])

    def test_existing_rss_industry_news_is_kept_with_official_updates(self):
        now = datetime.datetime(2026, 12, 12, 12, tzinfo=datetime.timezone.utc)
        feed_entry = {
            "title": "AI model industry report",
            "summary": "A report about GPT model adoption.",
            "link": "https://techcrunch.com/2026/12/11/ai-model-report/",
            "published_parsed": (2026, 12, 11, 9, 0, 0),
        }
        official = {
            "title": "Copilot feature update",
            "summary": "A new Copilot feature is available.",
            "link": "https://github.blog/changelog/copilot-feature/",
            "published": "2026-12-11",
            "source": "GitHub Copilot 公式更新履歴",
            "product": "github_copilot",
            "is_official": True,
        }
        with (
            patch.object(generate_post, "FEEDS", [{
                "url": "https://techcrunch.com/category/ai/feed/",
                "source": "TechCrunch",
            }]),
            patch.object(generate_post, "fetch_public_url", return_value=b"feed"),
            patch.object(
                generate_post.feedparser,
                "parse",
                return_value=SimpleNamespace(entries=[feed_entry]),
            ),
            patch.object(generate_post, "collect_official_updates", return_value=[official]),
        ):
            articles = generate_post.fetch_recent_news(now=now)

        self.assertEqual({article["source"] for article in articles}, {
            "TechCrunch",
            "GitHub Copilot 公式更新履歴",
        })

    def test_official_markdown_extracts_recent_release_items(self):
        source = {
            "url": "https://developers.openai.com/api/docs/changelog.md",
            "source": "OpenAI API 公式更新履歴",
            "product": "openai_api",
        }
        now = datetime.datetime(2026, 12, 12, 12, tzinfo=datetime.timezone.utc)
        body = b"""# Changelog

## December 11, 2026

- Added a new OpenAI API capability.
- Improved API model responses.

## December 8, 2026

- This release is outside the window.
"""

        updates = generate_post.parse_official_markdown(
            body,
            source,
            now - datetime.timedelta(hours=72),
            now,
        )

        self.assertEqual(len(updates), 2)
        self.assertEqual(updates[0]["published"], "2026-12-11")
        self.assertIn("OpenAI API capability", updates[0]["title"])

    def test_official_announcement_is_primary_and_report_is_supplemental(self):
        report = {
            "title": "Claude Code 2.4 adds background sessions",
            "summary": "Claude Code 2.4 adds background tasks to coding sessions.",
            "link": "https://techcrunch.com/2026/12/11/claude-code/?utm_source=rss",
            "published": "2026-12-11",
            "source": "TechCrunch",
        }
        official = {
            "title": "Claude Code v2.4 adds background sessions",
            "summary": "Claude Code 2.4 adds background tasks to sessions.",
            "link": "https://github.com/anthropics/claude-code/releases/tag/v2.4",
            "published": "2026-12-11",
            "source": "Claude Code 公式リリース",
            "product": "claude_code",
            "is_official": True,
        }

        merged = generate_post.deduplicate_announcements([report, official])

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["link"], official["link"])
        self.assertTrue(merged[0]["is_official"])
        self.assertEqual(merged[0]["supplemental_links"][0]["source"], "TechCrunch")
        self.assertNotIn("utm_source", merged[0]["supplemental_links"][0]["link"])

    def test_similar_announcements_for_different_products_or_versions_stay_separate(self):
        announcements = [
            {
                "title": "Copilot 1.2 adds agent mode",
                "summary": "Copilot 1.2 adds agent mode for developers.",
                "link": "https://github.blog/changelog/copilot-12/",
                "product": "github_copilot",
            },
            {
                "title": "Claude Code 1.2 adds agent mode",
                "summary": "Claude Code 1.2 adds agent mode for developers.",
                "link": "https://github.com/anthropics/claude-code/releases/tag/1.2",
                "product": "claude_code",
            },
            {
                "title": "Copilot 1.3 adds agent mode",
                "summary": "Copilot 1.3 adds agent mode for developers.",
                "link": "https://github.blog/changelog/copilot-13/",
                "product": "github_copilot",
            },
        ]

        self.assertEqual(len(generate_post.deduplicate_announcements(announcements)), 3)

    def test_verifies_selected_story_against_linked_page(self):
        article = make_articles(1)[0]
        article.update(
            link="https://github.blog/changelog/copilot-feature/",
            source="GitHub Copilot 公式更新履歴",
        )
        response = make_response(json.dumps({
            "articles": [{
                "id": 1,
                "supported": True,
                "safe_summary": "公式ページによると、新機能が追加された。",
            }],
        }, ensure_ascii=False))
        with (
            patch.object(generate_post, "fetch_public_url", return_value=b"<p>Official release text.</p>"),
            patch.object(
                generate_post.anthropic,
                "Anthropic",
                return_value=SimpleNamespace(
                    messages=SimpleNamespace(create=lambda **kwargs: response)
                ),
            ),
        ):
            verified = generate_post.verify_important_news([article])

        self.assertEqual(verified[0]["verification_status"], "verified")
        self.assertEqual(verified[0]["summary"], "公式ページによると、新機能が追加された。")

    def test_unavailable_page_is_attributed_and_not_claimed_as_verified(self):
        article = make_articles(1)[0]
        article.update(link="https://github.blog/changelog/unavailable/")
        with (
            patch.object(generate_post, "fetch_public_url", side_effect=TimeoutError()),
            patch.object(generate_post.anthropic, "Anthropic") as client,
        ):
            verified = generate_post.verify_important_news([article])

        self.assertEqual(verified[0]["verification_status"], "unavailable")
        self.assertIn("Example", verified[0]["title"])
        self.assertIn("Example", verified[0]["summary"])
        client.assert_not_called()

    def test_generated_references_are_resolved_only_to_candidate_urls(self):
        articles = [{
            "link": "https://github.blog/changelog/copilot-feature/",
            "supplemental_links": [{
                "link": "https://techcrunch.com/2026/12/11/copilot/",
            }],
        }]

        result = generate_post.finalize_article_references(
            "## Copilot feature\n> 参照: [NEWS 1]\n"
            "Invented source https://example.org/fake\n",
            articles,
        )

        self.assertIn("https://github.blog/changelog/copilot-feature/", result)
        self.assertIn("https://techcrunch.com/2026/12/11/copilot/", result)
        self.assertNotIn("https://example.org/fake", result)

    def test_article_lead_uses_only_a_verified_candidate_title(self):
        article = make_articles(1)[0]
        article.update(
            original_title="Official Copilot feature is available",
            verification_status="verified",
        )

        result = generate_post.finalize_article_lead(
            "# Unsupported generated headline\n"
            "An unsupported generated introduction.\n"
            "## Verified story\nBody\n",
            [article],
        )

        self.assertIn("# Official Copilot feature is available", result)
        self.assertNotIn("Unsupported generated headline", result)
        self.assertNotIn("unsupported generated introduction", result)
        self.assertIn("## Verified story", result)

    def test_article_lead_is_neutral_when_no_page_is_verified(self):
        article = make_articles(1)[0]
        article["verification_status"] = "unavailable"

        result = generate_post.finalize_article_lead(
            "# Unsupported headline\nUnsupported introduction.\n## Story\nBody",
            [article],
        )

        self.assertIn("# AIニュースまとめ", result)
        self.assertNotIn("Unsupported headline", result)
        self.assertNotIn("Unsupported introduction", result)

    def test_excludes_urls_referenced_by_recent_posts(self):
        articles = make_articles(3)
        with tempfile.TemporaryDirectory() as temp_dir:
            posts_dir = Path(temp_dir)
            recent_date = datetime.date.today() - datetime.timedelta(days=1)
            (posts_dir / f"{recent_date}.md").write_text(
                f"> 参照: {articles[0]['link']}?utm_source=feed / "
                f"{articles[1]['link']}?ref=homepage\n",
                encoding="utf-8",
            )
            with patch.object(generate_post, "POSTS_DIR", posts_dir):
                fresh = generate_post.exclude_recently_referenced_news(articles)

        self.assertEqual([article["title"] for article in fresh], ["AI story 3"])

    def test_public_page_fetch_rejects_untrusted_hosts_and_non_https_urls(self):
        self.assertFalse(generate_post.is_trusted_public_url("https://example.org/article"))
        self.assertFalse(generate_post.is_trusted_public_url("http://github.blog/changelog/"))
        self.assertFalse(generate_post.is_trusted_public_url("https://github.blog.example.org/"))
        self.assertTrue(generate_post.is_trusted_public_url("https://api.github.com/repos/example"))

    def test_haiku_uses_increased_token_limit(self):
        call = {}

        def create(**kwargs):
            call.update(kwargs)
            return make_response(json.dumps({"important": False, "articles": []}))

        with patch.object(
            generate_post.anthropic,
            "Anthropic",
            return_value=SimpleNamespace(messages=SimpleNamespace(create=create)),
        ):
            generate_post.classify_important_news(make_articles(1))

        self.assertEqual(call["max_tokens"], 12000)

    def test_skips_sonnet_when_no_important_news_is_selected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.object(generate_post, "POSTS_DIR", Path(temp_dir)),
                patch.object(generate_post, "fetch_recent_news", return_value=make_articles(1)),
                patch.object(generate_post, "classify_important_news", return_value=[]),
                patch.object(generate_post, "generate_article") as generate,
            ):
                generate_post.main()

        generate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
