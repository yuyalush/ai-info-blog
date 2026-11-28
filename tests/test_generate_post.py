import json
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


class GeneratePostTests(unittest.TestCase):
    def test_classifies_all_news_and_caps_selection_at_15(self):
        call = {}

        def create(**kwargs):
            call.update(kwargs)
            return SimpleNamespace(
                content=[SimpleNamespace(text=json.dumps({
                    "important": True,
                    "articles": [
                        {"id": index, "category": "モデル発表", "summary": f"要約{index}"}
                        for index in range(1, 19)
                    ],
                }, ensure_ascii=False))]
            )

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

    def test_generate_article_uses_sonnet_5_and_only_includes_15_articles(self):
        call = {}

        def create(**kwargs):
            call.update(kwargs)
            return SimpleNamespace(content=[SimpleNamespace(text="# Generated")])

        selected = make_articles(16)
        with patch.object(
            generate_post.anthropic,
            "Anthropic",
            return_value=SimpleNamespace(messages=SimpleNamespace(create=create)),
        ):
            content = generate_post.generate_article(selected)

        self.assertEqual(content, "# Generated")
        self.assertEqual(call["model"], "claude-sonnet-5")
        self.assertIn("AI story 15", call["messages"][0]["content"])
        self.assertNotIn("AI story 16", call["messages"][0]["content"])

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
