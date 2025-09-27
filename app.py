import os
import threading
import time
import signal
import requests
import string
import random
from flask import Flask, render_template, jsonify, session

app = Flask(__name__)
app.secret_key = "dev-secret"

MAIL_TM_API_URL = "https://api.mail.tm"
mail_instances = {}
INACTIVITY_LIMIT = 72 * 60  # 72 minutes
last_seen_time = time.time()


def update_last_seen():
    global last_seen_time
    last_seen_time = time.time()


@app.before_request
def before_request():
    update_last_seen()


def generate_password(length=12):
    chars = string.ascii_letters + string.digits + "!@#$%^&*"
    return "".join(random.choice(chars) for _ in range(length))


def get_domains():
    resp = requests.get(f"{MAIL_TM_API_URL}/domains")
    resp.raise_for_status()
    return resp.json().get("hydra:member", [])


def create_account(email, password):
    data = {"address": email, "password": password}
    resp = requests.post(f"{MAIL_TM_API_URL}/accounts", json=data)
    resp.raise_for_status()
    account = resp.json()
    # Store password manually because API does not return it
    account["password"] = password
    return account


def login_account(email, password):
    resp = requests.post(f"{MAIL_TM_API_URL}/token", json={"address": email, "password": password})
    resp.raise_for_status()
    return resp.json().get("token")


def get_mail_instance():
    sid = session.get("sid")
    if not sid:
        sid = os.urandom(16).hex()
        session["sid"] = sid

    if sid not in mail_instances:
        domains = get_domains()
        if not domains:
            raise ValueError("No domains available from Mail.tm API")
        domain = domains[0]["domain"]

        email_prefix = f"hmltempmailuser{random.randint(1000,9999)}"
        email_address = f"{email_prefix}@{domain}"
        password = generate_password()

        account = create_account(email_address, password)

        mail_instances[sid] = {
            "email": account["address"],
            "password": password,
            "token": login_account(account["address"], password),
            "seen_ids": set(),
        }

    return mail_instances[sid]


def inactivity_watchdog():
    while True:
        time.sleep(30)
        if time.time() - last_seen_time > INACTIVITY_LIMIT:
            shutdown_server()


def shutdown_server():
    print("[INFO] Inactivity timeout reached. Shutting down...")
    os.kill(os.getpid(), signal.SIGINT)


@app.route("/")
def index():
    user_data = get_mail_instance()
    return render_template("index.html", email=user_data["email"])


@app.route("/generate_new_email", methods=["POST"])
def generate_new_email():
    user_data = get_mail_instance()
    return jsonify({"email": user_data["email"], "password": user_data["password"]})


@app.route("/inbox")
def inbox():
    user_data = get_mail_instance()
    token = user_data["token"]

    resp = requests.get(f"{MAIL_TM_API_URL}/messages", headers={"Authorization": f"Bearer {token}"})
    resp.raise_for_status()
    messages = resp.json().get("hydra:member", [])

    data = []
    for msg in messages:
        msg_id = msg.get("id", "-")
        if msg_id not in user_data["seen_ids"]:
            user_data["seen_ids"].add(msg_id)

        data.append({
            "id": msg_id,
            "from": msg.get("from", "-"),
            "subject": msg.get("subject", "-"),
            "intro": msg.get("intro", "-")
        })

    return jsonify({"messages": data})


if __name__ == "__main__":
    threading.Thread(target=inactivity_watchdog, daemon=True).start()
    app.run(host="0.0.0.0", port=5000, debug=True)
