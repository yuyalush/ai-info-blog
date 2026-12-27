# AI Info Blog

GitHub Copilot・Claude・ChatGPT などの AI 開発ツールや LLM の最新情報を毎日自動で収集・生成・公開するブログです。

**公開サイト:** https://yuyalush.github.io/ai-info-blog/

## 概要

毎朝 09:00 JST に GitHub Actions が起動し、過去72時間の AI 関連ニュースを既存の RSS フィードと製品公式の更新履歴から収集します。同じ発表は公式情報を主リンクにして報道リンクを補足にまとめます。Claude Haiku が重要ニュースを分類・抽出・要約し、選ばれた上位最大3件は公開ページ本文と照合します。重要な記事があれば Claude Sonnet が日本語記事を生成して GitHub Pages に自動デプロイします。

```
毎日 09:00 JST
  │
  ▼
GitHub Actions 起動
  │
  ▼
RSS・公式更新履歴の収集（過去72時間）
  │
  ▼
URL・製品・版・内容を使って同じ発表を統合（公式リンクを優先）
  │
  ▼
Claude Haiku が分類・抽出・要約（最大15件）
  │
  ▼
上位最大3件のリンク先本文を確認（未確認の候補は確認状況と出典のみ）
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
| ニュース収集 | RSS・公式更新履歴 + [feedparser](https://feedparser.readthedocs.io/) |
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
| ニュース収集 | 既存10フィードと公式更新履歴から過去72時間の記事を取得。取得元ごとにタイムアウトとサイズ上限を適用 |
| フィルタリング | AI 関連キーワードで絞り込み、項目アンカーを保持しつつ追跡パラメーターを除いたURL・製品・バージョン・見出しで重複を保守的に統合（公式情報を主リンクに設定） |
| ニュース選定 | Claude Haiku 5.5 が全記事を分類・抽出・要約し、重要ニュースを最大15件選定 |
| 裏取り | 選定上位3件まで、収集済みの公式RSS・API履歴の項目本文、またはリンク先本文を使って主張を照合。取得不能なら出典に帰属し、根拠不足なら候補から除外 |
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

### 公式更新履歴ソース

| 対象 | 取得元 | 形式 |
|------|--------|------|
| GitHub Copilot | [GitHub Changelog RSS](https://github.blog/changelog/feed/)（Copilot 項目に限定） | RSS |
| Claude Code | [Claude Code changelog](https://code.claude.com/docs/en/changelog) | HTML |
| Claude Code | [Anthropic Claude Code releases](https://api.github.com/repos/anthropics/claude-code/releases) | GitHub Releases API |
| Claude | [Claude changelog](https://claude.com/changelog) | HTML |
| OpenAI API | [OpenAI API changelog](https://developers.openai.com/api/docs/changelog.md) | Markdown |
| ChatGPT | [OpenAI release notes RSS](https://openai.com/products/release-notes/rss.xml)（カテゴリがある場合は `chatgpt` 項目に限定。`codex` は除外） | RSS |

公式履歴・RSS・リンク先ページはいずれも信頼済みHTTPSホストのみ取得し、リダイレクト先も再検査します。個々の取得には10秒のタイムアウトと本文サイズ上限があり、取得元が失敗しても他の取得元の処理は続行します。本文検証では、収集済みの公式RSS項目またはAPI Markdown項目に十分な本文があれば再利用します。なければリンク先を取得し、アンカー付きリンクでは対応する項目だけを抽出します。

執筆モデルには、確認済みの見出しと本文に基づく要約を渡します。本文を取得できない候補や照合対象外の候補は、確認状況と出典名を渡し、参照URLは生成後にIDから解決します。本文と照合して根拠不足と判定した候補は記事生成から除外します。記事タイトルには確認済みの日本語見出しを使い、得られなければ中立的なタイトルにします。タイトルと導入を確定した後に参照IDを候補のURLへ置き換え、候補外のURLを取り除きます。

ネットワークや Anthropic API に依存しない回帰テストは次のコマンドで実行できます。

```bash
python -m unittest discover -s tests -v
```

## ライセンス

MIT
