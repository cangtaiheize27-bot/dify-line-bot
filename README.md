# LINE × Dify AIチャットボット

DifyのチャットアプリとLINEをAPI連携させ、LINE上でAIチャットボットと会話できるツールです。サーバーにデプロイしてLINEのWebhookを設定するだけで動きます。

## アーキテクチャ

```
[LINEユーザー] ⇄ [LINE Messaging API] ⇄ [本サーバー(Flask/Render)] ⇄ [Dify API]
```

1. ユーザーがLINEでメッセージを送信
2. LINEプラットフォームが本サーバーのWebhook(`/callback`)にイベントを送信
3. サーバーが署名を検証し、Difyの `chat-messages` APIに問い合わせ
4. Difyの回答をLINEの返信APIでユーザーに送信

## 機能

- Difyアプリの回答をそのままLINEで返信
- ユーザーごとに会話の文脈を維持(conversation_id管理)
- 「リセット」と送ると会話履歴をクリア
- 回答生成中は「入力中…」アニメーションを表示
- 5000文字超の回答は自動分割
- 友だち追加時のあいさつメッセージ
- LINE署名検証によるセキュリティ対策

---

## セットアップ手順

### STEP 1. Difyでチャットアプリを作成しAPIキーを取得

1. [Dify](https://dify.ai) にログイン(クラウド版でOK)
2. 「アプリを作成」→「チャットボット」を選択して作成
3. プロンプトやナレッジを好みに設定し、**公開**する
4. 左メニューの「APIアクセス」を開き、「APIキー」から `app-` で始まるキーを発行してコピー

### STEP 2. LINE公式アカウント(Messaging APIチャネル)を作成

1. [LINE Developersコンソール](https://developers.line.biz/console/) にログイン
2. プロバイダーを作成(なければ)→「Messaging API」チャネルを新規作成
   - ※2024年秋以降は、先に [LINE公式アカウントマネージャー](https://manager.line.biz/) でアカウントを作成し、設定からMessaging APIを有効化する流れになっている場合があります
3. 「チャネル基本設定」タブ → **チャネルシークレット** をコピー
4. 「Messaging API設定」タブ → **チャネルアクセストークン(長期)** を発行してコピー
5. 同タブで以下を設定:
   - **応答メッセージ:オフ**(自動応答を止める。LINE公式アカウントマネージャー側で設定)
   - **あいさつメッセージ:オフ**(本サーバーで送るため。オンのままでも可)
   - **Webhook:オン**(URLはSTEP 3のデプロイ後に設定)

### STEP 3. Renderにデプロイ(無料)

1. このプロジェクト一式をGitHubリポジトリにpush
   ```bash
   git init
   git add .
   git commit -m "LINE x Dify bot"
   git remote add origin https://github.com/<あなたのユーザー名>/dify-line-bot.git
   git push -u origin main
   ```
2. [Render](https://render.com) にGitHubアカウントでログイン
3. 「New +」→「Web Service」→ リポジトリを選択
4. 設定:
   - Runtime: **Python 3**
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app --bind 0.0.0.0:$PORT --timeout 120`
   - Plan: **Free**
5. 「Environment」で環境変数を3つ登録:
   | Key | Value |
   |---|---|
   | `LINE_CHANNEL_SECRET` | STEP 2-3 でコピーした値 |
   | `LINE_CHANNEL_ACCESS_TOKEN` | STEP 2-4 でコピーした値 |
   | `DIFY_API_KEY` | STEP 1-4 でコピーした値 |
6. デプロイ完了後、`https://xxxx.onrender.com` のURLが発行される
7. ブラウザでそのURLを開き `LINE x Dify Bot is running!` と表示されればOK

> Railwayや Fly.io、Cloud Run でも同様にデプロイ可能です(Procfile同梱済み)。

### STEP 4. LINEにWebhook URLを設定

1. LINE Developersコンソール →「Messaging API設定」タブ
2. Webhook URLに `https://xxxx.onrender.com/callback` を入力(**末尾の /callback を忘れずに**)
3. 「検証」ボタンを押して「成功」と出ることを確認
4. 「Webhookの利用」をオンにする

### STEP 5. 動作確認

1. 「Messaging API設定」タブのQRコードをLINEアプリで読み取り、友だち追加
2. メッセージを送ると、Difyで作ったAIが返信してくれます 🎉

---

## トラブルシューティング

| 症状 | 原因と対処 |
|---|---|
| Webhook検証が失敗する | URL末尾の `/callback` 漏れ、デプロイ未完了、環境変数の設定ミスを確認 |
| 返信が来ない | LINE公式アカウントマネージャーで「応答メッセージ」がオンのままだと競合する場合あり。Renderのログでエラー確認 |
| 400 Invalid signature | `LINE_CHANNEL_SECRET` が間違っている(アクセストークンと取り違えに注意) |
| Difyのエラーが返る | `DIFY_API_KEY` の確認、Difyアプリが「公開」状態か確認 |
| 初回の返信が遅い | Render無料プランは15分アクセスがないとスリープする。UptimeRobot等で `/` に定期pingすると回避可能 |

## 本番運用に向けた改善ポイント

- 会話IDをメモリではなく **Redis / DB** に保存(再起動で消えるため)
- Difyの応答が長い場合は `response_mode: streaming` + push message化
- 画像・音声メッセージ対応(Difyのファイルアップロード API)
- グループトーク対応(`source.type` が `group` の場合の処理)
