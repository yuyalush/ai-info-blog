# AI Info Blog

GitHub Copilot・Claude・ChatGPT などの AI 開発ツールや LLM の最新情報を毎日自動で収集・生成・公開するブログです。

**公開サイト:** https://yuyalush.github.io/ai-info-blog/

## 概要

毎朝 09:00 JST に GitHub Actions が起動し、過去3日分の AI 関連ニュースを RSS フィードから収集します。Claude Haiku が重要ニュースを分類・抽出・要約し、重要な記事があれば Claude Sonnet が日本語記事を生成して GitHub Pages に自動デプロイします。

```
毎日 09:00 JST
  │
  ▼
GitHub Actions 起動
  │
  ▼
RSS フィード収集（過去3日分）
  │
  ▼
Claude Haiku が分類・抽出・要約（最大15件）
  │
  ▼
重要ニュースがあれば Claude Sonnet が記事を生成
  │
  ▼
Hugo でビルド
  │
  ▼
GitHub Pages へデプロイ
```

## 扱うトピック

- **AI 開発ツール** — GitHub Copilot・Cursor・Cline などのアップデート
- **主要 LLM** — Claude・GPT・Gemini・Llama などの新機能・モデル更新
- **AI 業界ニュース** — 資金調達・企業提携・規制動向
- **技術トレンド** — エージェント・RAG・マルチモーダル・ファインチューニングなど

基本は前日のニュースですが、まだ取り上げていない内容であれば数日遡ることもあります。

## 技術スタック

| 役割 | 技術 |
|------|------|
| ニュース選定 | [Claude Haiku 5.5](https://www.anthropic.com) (Anthropic API) |
| 記事生成 | [Claude Sonnet 5.5](https://www.anthropic.com) (Anthropic API) |
| ニュース収集 | RSS フィード + [feedparser](https://feedparser.readthedocs.io/) |
| 静的サイト | [Hugo](https://gohugo.io/) |
| 自動化 | [GitHub Actions](https://github.com/features/actions) |
| ホスティング | [GitHub Pages](https://pages.github.com/) |

## ディレクトリ構成

```
ai-info-blog/
├── .github/
│   └── workflows/
│       └── daily-post.yml    # 毎日実行される自動化ワークフロー
├── scripts/
│   ├── generate_post.py      # ニュース収集 & 記事生成スクリプト
│   └── requirements.txt      # Python 依存パッケージ
└── site/
    ├── config.toml           # Hugo 設定
    ├── content/
    │   └── posts/            # 生成された記事（Markdown）
    ├── layouts/              # Hugo テンプレート（カスタムテーマ）
    │   └── _default/
    │       ├── baseof.html
    │       ├── list.html
    │       └── single.html
    └── static/
        └── css/
            └── style.css     # サイトスタイル
```

## セットアップ

### 必要なもの

- GitHub アカウント
- Anthropic の組織・ワークスペースと、Workload Identity Federation（WIF）を設定できる組織管理者権限
- ローカルで記事を生成する場合は Anthropic API キー（[取得はこちら](https://console.anthropic.com/)）

### 手順

**1. リポジトリをフォーク / クローン**

```bash
git clone https://github.com/yuyalush/ai-info-blog.git
cd ai-info-blog
```

**2. Claude の WIF を設定**

[Claude Console](https://platform.claude.com/keys/workload-identity) で GitHub Actions 用の発行者、サービスアカウント、フェデレーションルールを設定する。発行者は `https://token.actions.githubusercontent.com`、オーディエンスは `https://api.anthropic.com`。対象ワークスペースへのアクセスを付与し、このリポジトリの `github-pages` 環境からの実行に一致するようルールを制限する。詳細は [Anthropic の設定手順](https://platform.claude.com/docs/en/manage-claude/wif-providers/github-actions)を参照。

`.github/workflows/daily-post.yml` の組織・ワークスペース・サービスアカウント・ルール ID はこのリポジトリ用の設定です。フォークでは自分の設定に変更してください。GitHub Actions は短期トークンを取得・更新するため、`ANTHROPIC_API_KEY` シークレットは使用しません。WIF でも Claude API の利用料金と制限は適用されます。

**3. GitHub Pages を有効化**

リポジトリの Settings → Pages → Source を **GitHub Actions** に設定する。

（初回のみ）手動でワークフローを実行してデプロイを確認：

```bash
gh workflow run daily-post.yml
```

### ローカルでの動作確認

```bash
# Python 依存パッケージをインストール
pip install -r scripts/requirements.txt

# 記事を手動生成（ANTHROPIC_API_KEY が必要）
ANTHROPIC_API_KEY=sk-ant-... python scripts/generate_post.py

# Hugo でローカルプレビュー
hugo server --source site
# → http://localhost:1313 で確認
```

## ワークフローの詳細

### `daily-post.yml`

| ステップ | 内容 |
|----------|------|
| RSS 収集 | 10のフィードから過去3日分の記事を取得 |
| フィルタリング | AI 関連キーワードで絞り込み（重複除去含む） |
| ニュース選定 | Claude Haiku 5.5 が全記事を分類・抽出・要約し、重要ニュースを最大15件選定 |
| 記事生成 | 重要ニュースがある場合、Claude Sonnet 5.5 が最大15件を日本語の記事にまとめる |
| コミット | `site/content/posts/YYYY-MM-DD.md` を main へプッシュ |
| ビルド | Hugo でミニファイ付きビルド |
| デプロイ | GitHub Pages へ公開 |

スケジュール: 毎日 `0 0 * * *`（UTC）= 09:00 JST  
手動実行: Actions タブから `workflow_dispatch` で即時実行可能。

当日の記事を最新のスクリプトで再生成するには、Actions → **Daily AI News Post** → **Run workflow** で最新の `main` を選び、`force` に `true` を指定して実行します。過去の実行の再実行はその実行時の古いコミットを使うため、代わりに新しい手動実行を開始してください。CLI では次のように実行できます。

```bash
gh workflow run daily-post.yml --ref main -f force=true
```

`force` の既定値は `false` で、定期実行と同様に当日の既存記事をスキップします。`true` の場合は生成に成功した記事を上書きし、変更を main にコミットして Pages に公開します。重要なニュースがない場合や生成に失敗した場合、既存記事はそのまま残ります。ローカルでは `python scripts/generate_post.py --force` で同様に上書きできます。

### RSS フィードソース

| ソース | URL |
|--------|-----|
| Anthropic | anthropic.com/news |
| OpenAI | openai.com/news |
| GitHub Blog | github.blog |
| Microsoft AI | blogs.microsoft.com/ai |
| Google AI | ai.googleblog.com |
| TechCrunch AI | techcrunch.com/category/artificial-intelligence |
| VentureBeat AI | venturebeat.com/category/ai |
| The Verge | theverge.com |
| Wired AI | wired.com/tag/ai |

## ライセンス

MIT
