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

    def test_excludes_urls_referenced_by_recent_posts(self):
        articles = make_articles(3)
        with tempfile.TemporaryDirectory() as temp_dir:
            posts_dir = Path(temp_dir)
            recent_date = datetime.date.today() - datetime.timedelta(days=1)
            (posts_dir / f"{recent_date}.md").write_text(
                f"> 参照: {articles[0]['link']} / {articles[1]['link']}\n",
                encoding="utf-8",
            )
            with patch.object(generate_post, "POSTS_DIR", posts_dir):
                fresh = generate_post.exclude_recently_referenced_news(articles)

        self.assertEqual([article["title"] for article in fresh], ["AI story 3"])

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
