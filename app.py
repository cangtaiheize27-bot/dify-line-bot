"""
LINE x Dify チャットボット連携サーバー
=====================================
LINE Messaging API で受け取ったメッセージを Dify のチャットアプリに転送し、
回答を LINE に返信するWebhookサーバーです。

必要な環境変数:
  LINE_CHANNEL_SECRET       : LINE Developers > チャネル基本設定 > チャネルシークレット
  LINE_CHANNEL_ACCESS_TOKEN : LINE Developers > Messaging API設定 > チャネルアクセストークン(長期)
  DIFY_API_KEY              : Dify > アプリ > APIアクセス > APIキー (app-xxxx)
  DIFY_API_URL              : (任意) デフォルトは https://api.dify.ai/v1
                              セルフホスト版Difyの場合は https://<your-host>/v1 を指定
"""

import base64
import hashlib
import hmac
import json
import logging
import os

import requests
from flask import Flask, abort, request

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
LINE_CHANNEL_SECRET = os.environ.get("LINE_CHANNEL_SECRET", "")
LINE_CHANNEL_ACCESS_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "")
DIFY_API_KEY = os.environ.get("DIFY_API_KEY", "")
DIFY_API_URL = os.environ.get("DIFY_API_URL", "https://api.dify.ai/v1").rstrip("/")

LINE_REPLY_URL = "https://api.line.me/v2/bot/message/reply"
LINE_LOADING_URL = "https://api.line.me/v2/bot/chat/loading/start"

# LINEのテキストメッセージ上限は5000文字
LINE_TEXT_LIMIT = 5000

app = Flask(__name__)

# ユーザーごとのDify会話IDを保持(会話の文脈を維持するため)
# 注意: メモリ上に保持するため、サーバー再起動で会話履歴はリセットされます。
# 本格運用する場合は Redis や DB に置き換えてください。
conversation_ids: dict[str, str] = {}


# ---------------------------------------------------------------------------
# LINE署名検証
# ---------------------------------------------------------------------------
def verify_signature(body: bytes, signature: str) -> bool:
    """X-Line-Signature ヘッダーを検証し、正規のLINEからのリクエストか確認する"""
    if not signature:
        return False
    digest = hmac.new(
        LINE_CHANNEL_SECRET.encode("utf-8"), body, hashlib.sha256
    ).digest()
    expected = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(expected, signature)


# ---------------------------------------------------------------------------
# Dify API 呼び出し
# ---------------------------------------------------------------------------
def ask_dify(user_message: str, user_id: str) -> str:
    """DifyのチャットAPIにメッセージを送り、回答テキストを返す"""
    payload = {
        "inputs": {},
        "query": user_message,
        "response_mode": "blocking",
        "conversation_id": conversation_ids.get(user_id, ""),
        "user": user_id,
    }
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json",
    }
    try:
        res = requests.post(
            f"{DIFY_API_URL}/chat-messages",
            headers=headers,
            json=payload,
            timeout=55,
        )
        res.raise_for_status()
        data = res.json()
        # 会話IDを保存して次回以降も文脈を引き継ぐ
        if data.get("conversation_id"):
            conversation_ids[user_id] = data["conversation_id"]
        answer = data.get("answer", "")
        return answer or "すみません、回答を生成できませんでした。"
    except requests.exceptions.Timeout:
        logger.exception("Dify API timeout")
        return "回答の生成に時間がかかりすぎました。もう一度お試しください。"
    except requests.exceptions.RequestException as e:
        logger.exception("Dify API error: %s", e)
        # 会話IDが無効になっている場合はリセットして再試行を促す
        conversation_ids.pop(user_id, None)
        return "エラーが発生しました。もう一度メッセージを送ってみてください。"


# ---------------------------------------------------------------------------
# LINE API 呼び出し
# ---------------------------------------------------------------------------
def line_headers() -> dict:
    return {
        "Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }


def show_loading(user_id: str) -> None:
    """トーク画面に「入力中…」のローディングアニメーションを表示(1対1トークのみ)"""
    try:
        requests.post(
            LINE_LOADING_URL,
            headers=line_headers(),
            json={"chatId": user_id, "loadingSeconds": 30},
            timeout=5,
        )
    except requests.exceptions.RequestException:
        # ローディング表示は失敗しても本処理に影響させない
        pass


def reply_message(reply_token: str, text: str) -> None:
    """LINEに返信メッセージを送信する"""
    # 5000文字を超える場合は分割(最大5メッセージまで)
    chunks = [text[i : i + LINE_TEXT_LIMIT] for i in range(0, len(text), LINE_TEXT_LIMIT)][:5]
    payload = {
        "replyToken": reply_token,
        "messages": [{"type": "text", "text": c} for c in chunks],
    }
    try:
        res = requests.post(LINE_REPLY_URL, headers=line_headers(), json=payload, timeout=10)
        if res.status_code != 200:
            logger.error("LINE reply failed: %s %s", res.status_code, res.text)
    except requests.exceptions.RequestException as e:
        logger.exception("LINE reply error: %s", e)


# ---------------------------------------------------------------------------
# Webhookエンドポイント
# ---------------------------------------------------------------------------
@app.route("/callback", methods=["POST"])
def callback():
    signature = request.headers.get("X-Line-Signature", "")
    body = request.get_data()

    if not verify_signature(body, signature):
        logger.warning("Invalid signature")
        abort(400)

    events = json.loads(body.decode("utf-8")).get("events", [])

    for event in events:
        event_type = event.get("type")
        reply_token = event.get("replyToken")
        source = event.get("source", {})
        user_id = source.get("userId", "anonymous")

        # 友だち追加時のあいさつ
        if event_type == "follow" and reply_token:
            reply_message(
                reply_token,
                "友だち追加ありがとうございます!\n"
                "このアカウントはAIチャットボットです。気軽に話しかけてください。",
            )
            continue

        # テキストメッセージへの応答
        if event_type == "message" and event.get("message", {}).get("type") == "text":
            user_text = event["message"]["text"]

            # 会話リセットコマンド
            if user_text.strip() in ("リセット", "reset", "/reset"):
                conversation_ids.pop(user_id, None)
                reply_message(reply_token, "会話履歴をリセットしました。新しい会話を始めましょう!")
                continue

            show_loading(user_id)
            answer = ask_dify(user_text, user_id)
            reply_message(reply_token, answer)
            continue

        # テキスト以外(スタンプ・画像など)
        if event_type == "message" and reply_token:
            reply_message(reply_token, "すみません、現在はテキストメッセージのみ対応しています。")

    return "OK", 200


@app.route("/", methods=["GET"])
def health():
    """ヘルスチェック用(デプロイ確認・スリープ防止のping先にも使えます)"""
    return "LINE x Dify Bot is running!", 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)
