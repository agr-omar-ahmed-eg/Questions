import json
import os
import requests
from flask import Flask, request, jsonify

app = Flask(__name__)

VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "quiz_verify_123")
ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN", "YOUR_ACCESS_TOKEN")
PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID", "YOUR_PHONE_NUMBER_ID")

with open("questions.json", "r", encoding="utf-8") as f:
    QUIZ_DATA = json.load(f)

QUESTIONS = QUIZ_DATA["questions"]
QUIZ_TITLE = QUIZ_DATA.get("quiz_title", "اختبار")

# تخزين حالة الطلاب في الذاكرة (يمكن نقلها لـ SQLite أو JSON لعدم فقدانها عند إعادة التشغيل)
user_sessions = {}


def wa_post(payload: dict):
    url = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=15)
    return resp


def send_text(to: str, body: str):
    wa_post({
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": body},
    })


def send_question(to: str, index: int):
    q = QUESTIONS[index]
    header_text = f"سؤال {index + 1} من {len(QUESTIONS)}"
    options = q["options"]

    if len(options) <= 3:
        buttons = [
            {
                "type": "reply",
                "reply": {
                    "id": f"{q['id']}|{opt['id']}",
                    "title": opt["title"][:20],  # حد أقصى 20 حرفًا لعنوان الزر في واتساب
                },
            }
            for opt in options
        ]
        wa_post({
            "messaging_product": "whatsapp",
            "to": to,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "header": {"type": "text", "text": header_text},
                "body": {"text": q["text"]},
                "action": {"buttons": buttons},
            },
        })
    else:
        rows = [
            {
                "id": f"{q['id']}|{opt['id']}",
                "title": opt["title"][:24],
            }
            for opt in options[:10]
        ]
        wa_post({
            "messaging_product": "whatsapp",
            "to": to,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "header": {"type": "text", "text": header_text},
                "body": {"text": q["text"]},
                "action": {
                    "button": "اختر الإجابة",
                    "sections": [{"title": "الاختيارات", "rows": rows}],
                },
            },
        })


def start_quiz(to: str):
    user_sessions[to] = {"index": 0, "score": 0}
    send_text(
        to,
        f"أهلًا بك في *{QUIZ_TITLE}*\n"
        f"عدد الأسئلة: {len(QUESTIONS)}\n"
        f"سنبدأ الآن، اختر إجابتك بعناية!",
    )
    send_question(to, 0)


def handle_answer(to: str, payload_id: str):
    session = user_sessions.get(to)
    if not session or "|" not in payload_id:
        start_quiz(to)
        return

    q_id, chosen_opt_id = payload_id.split("|", 1)
    idx = session["index"]
    if idx >= len(QUESTIONS):
        start_quiz(to)
        return

    q = QUESTIONS[idx]
    if q["id"] != q_id:
        # في حال ضغط الطالب على زر من سؤال قديم، نعيد إرسال السؤال الحالي
        send_question(to, idx)
        return

    is_correct = chosen_opt_id == q["answer"]
    if is_correct:
        session["score"] += 1
        feedback = f"✅ إجابة صحيحة!"
    else:
        correct_title = next(
            (o["title"] for o in q["options"] if o["id"] == q["answer"]),
            q["answer"],
        )
        feedback = f"❌ إجابة غير صحيحة.\nالإجابة الصحيحة: *{correct_title}*"

    explanation = q.get("explanation")
    if explanation:
        feedback += f"\n💡 *توضيح:* {explanation}"

    send_text(to, feedback)

    session["index"] += 1
    if session["index"] < len(QUESTIONS):
        send_question(to, session["index"])
    else:
        total = len(QUESTIONS)
        score = session["score"]
        pct = round((score / total) * 100, 1)
        send_text(
            to,
            f"🎉 انتهى الاختبار!\n"
            f"نتيجتك: *{score} / {total}* ({pct}%)\n"
            f"أرسل كلمة *ابدأ* لإعادة المحاولة.",
        )
        del user_sessions[to]


@app.route("/webhook", methods=["GET", "POST"])
def webhook():
    if request.method == "GET":
        mode = request.args.get("hub.mode")
        token = request.args.get("hub.verify_token")
        challenge = request.args.get("hub.challenge")
        if mode == "subscribe" and token == VERIFY_TOKEN:
            return challenge, 200
        return "Forbidden", 403

    data = request.get_json(silent=True) or {}
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                sender = msg.get("from")
                msg_type = msg.get("type")

                if msg_type == "text":
                    text_body = (msg.get("text", {}).get("body") or "").strip()
                    if text_body in ["ابدأ", "اختبار", "start", "quiz"] or sender not in user_sessions:
                        start_quiz(sender)
                    else:
                        send_text(sender, "من فضلك اختر إجابتك من الأزرار أو القائمة المعروضة.")

                elif msg_type == "interactive":
                    inter = msg.get("interactive", {})
                    inter_type = inter.get("type")
                    selected_id = None
                    if inter_type == "button_reply":
                        selected_id = inter.get("button_reply", {}).get("id")
                    elif inter_type == "list_reply":
                        selected_id = inter.get("list_reply", {}).get("id")

                    if selected_id:
                        handle_answer(sender, selected_id)

    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
