"""Local Bot API double for browser tests. Never enabled in Compose or production.

/test/* endpoints play the employee's side (sending /start CODE) and expose what the bot sent.
"""

import asyncio

from fastapi import FastAPI, HTTPException, Request

TOKEN = "123456:fixture-token-only-for-local-tests"
app = FastAPI()
updates: list[dict] = []
sent: list[dict] = []


def check(token):
    if token != TOKEN:
        raise HTTPException(401)


@app.post("/bot{token}/getUpdates")
async def get_updates(token: str, request: Request):
    check(token)
    body = await request.json()
    loop = asyncio.get_running_loop()
    deadline = loop.time() + min(body.get("timeout", 0), 2)
    while True:
        result = [u for u in updates if u["update_id"] >= body.get("offset", 0)]
        if result or loop.time() >= deadline:
            return {"ok": True, "result": result}
        await asyncio.sleep(0.2)


@app.post("/bot{token}/sendMessage")
async def send_message(token: str, request: Request):
    check(token)
    sent.append(await request.json())
    return {"ok": True, "result": {"message_id": len(sent)}}


@app.post("/test/message")
async def message(request: Request):
    body = await request.json()
    chat = {"id": body["chat_id"], "type": "private"}
    updates.append({"update_id": 1000 + len(updates), "message": {"chat": chat, "text": body["text"]}})
    return {"ok": True}


@app.get("/test/sent")
def list_sent():
    return sent
