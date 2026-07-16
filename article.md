# DifyとLINEをAPI連携して、LINE上で使えるAIチャットボットを作ってみた

## はじめに

今回の課題では、ノーコードAI開発ツール「Dify」で作成したチャットボットを、LINE Messaging APIと連携させて「LINEで友だち追加するだけで誰でも使えるAIチャットボット」を実装し、サーバーへのデプロイまで行いました。DifyとLINEの2つのAPIをつなぐ必要があり、これまでの課題より一段難易度が上がりましたが、完成までの流れと詰まったポイントをまとめます。

## 作ったもの

LINEでメッセージを送ると、Difyで構築したAIアプリが回答を返してくれるチャットボットです。会話の文脈も保持されるので、続けて質問しても自然なやりとりができます。

主な機能は次のとおりです。

- LINEのトーク画面でAIと自然な会話ができる
- ユーザーごとに会話履歴(文脈)を維持
- 「リセット」と送ると会話をやり直せる
- 回答生成中は「入力中…」のアニメーションを表示
- 友だち追加時にあいさつメッセージを送信

## 全体アーキテクチャ

構成はシンプルで、LINEとDifyの間に自作のWebhookサーバー(Python / Flask)を挟む形です。

```
LINEユーザー → LINE Messaging API → 自作サーバー(Render) → Dify API
                                        ↑ 回答を返信 ↓
```

処理の流れは以下のとおりです。

1. ユーザーがLINEでメッセージを送信すると、LINEプラットフォームが自作サーバーのWebhookにイベントをPOSTする
2. サーバーはリクエストの署名(X-Line-Signature)を検証し、なりすましを防止
3. メッセージ本文をDifyの `chat-messages` APIに送信
4. Difyからの回答を、LINEの返信API(replyToken)でユーザーに送り返す

## 実装のポイント

### 1. LINEの署名検証

Webhookは外部に公開されるため、本当にLINEからのリクエストかをHMAC-SHA256で検証します。ここを省略すると誰でもボットを操作できてしまうので必須です。

```python
def verify_signature(body: bytes, signature: str) -> bool:
    digest = hmac.new(
        LINE_CHANNEL_SECRET.encode("utf-8"), body, hashlib.sha256
    ).digest()
    expected = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(expected, signature)
```

### 2. Dify APIの呼び出しと会話の文脈維持

DifyのチャットAPIは `conversation_id` を渡すことで会話を継続できます。LINEのユーザーIDをキーにして会話IDを保存し、次回のリクエストに含めることで「前の発言を覚えているボット」になります。

```python
payload = {
    "inputs": {},
    "query": user_message,
    "response_mode": "blocking",
    "conversation_id": conversation_ids.get(user_id, ""),
    "user": user_id,
}
res = requests.post(f"{DIFY_API_URL}/chat-messages", headers=headers, json=payload)
```

### 3. UXの工夫

AIの回答生成には数秒かかるため、LINEの「ローディングアニメーションAPI」を叩いて「入力中…」を表示するようにしました。これがあるだけで体感がかなり良くなります。また、LINEのテキストメッセージは1通5000文字までという制限があるため、長い回答は自動で分割して送信しています。

## 構築手順の概要

1. **Dify側**: チャットボットアプリを作成して公開し、「APIアクセス」画面から `app-` で始まるAPIキーを発行
2. **LINE側**: LINE DevelopersでMessaging APIチャネルを作成し、チャネルシークレットとチャネルアクセストークン(長期)を取得。応答メッセージ(自動応答)はオフにする
3. **デプロイ**: コードをGitHubにpushし、Render(無料プラン)でWeb Serviceとしてデプロイ。環境変数に上記3つのキーを設定
4. **Webhook設定**: LINE DevelopersのWebhook URLに `https://xxxx.onrender.com/callback` を設定して検証 → Webhookをオンに
5. QRコードから友だち追加して動作確認

## 詰まったポイント

**① 返信が来ない問題**
最初、メッセージを送っても既定の自動応答しか返ってきませんでした。原因はLINE公式アカウント側の「応答メッセージ」設定がオンのままだったこと。これをオフにし、Webhookをオンにすることで解決しました。

**② Webhook検証エラー**
Webhook URLの検証で失敗し続けたのですが、原因はURL末尾の `/callback` の付け忘れでした。単純ですがハマりやすいポイントです。

**③ チャネルシークレットとアクセストークンの取り違え**
環境変数に設定する値を逆にしてしまい、署名検証が常に失敗していました。「チャネル基本設定」タブにあるのがシークレット、「Messaging API設定」タブで発行するのがアクセストークン、と覚えると混乱しません。

**④ Render無料プランのスリープ**
15分アクセスがないとサーバーがスリープし、初回の応答が20〜30秒ほど遅れます。UptimeRobotでヘルスチェックURLに定期pingを送ることで回避しました。

## 学んだこと・まとめ

- Webhook型のAPI連携の基本パターン(受信 → 検証 → 外部API呼び出し → 返信)を実装を通して理解できた
- 署名検証などセキュリティの考慮が実運用では不可欠だと実感した
- Difyを使うことで、AIの中身(プロンプト・ナレッジ・モデル)はノーコードで改善でき、連携部分だけコードを書けばよいという分業のしやすさを体感した

Dify側のアプリを差し替えるだけで、社内FAQボットやカスタマーサポートなど様々な用途に転用できる構成になっています。今後は画像入力対応やRAG(ナレッジ検索)の強化にも挑戦してみたいです。

最後まで読んでいただきありがとうございました!
