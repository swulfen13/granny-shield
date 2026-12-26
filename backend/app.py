"""Oma-Schild API + static frontend.

Run:  uvicorn app:app --reload   (from the backend folder)
Open: http://localhost:8000
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import detector
import llm
import stt

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
NTFY_SERVER = os.getenv("OMA_SCHILD_NTFY_SERVER", "https://ntfy.sh")
DEFAULT_TOPIC = os.getenv("OMA_SCHILD_NTFY_TOPIC", "")
ALERT_COOLDOWN_S = 300

app = FastAPI(title="Oma-Schild")
_last_alert: dict[str, float] = {}


class AnalyzeIn(BaseModel):
    text: str
    lang: str = "de"
    use_llm: bool = True


def full_analysis(text: str, lang: str, use_llm: bool = True) -> dict:
    result = detector.analyze(text, lang)
    if use_llm and len(text.split()) >= 6:
        second = llm.second_opinion(text, lang)
        if second:
            result["llm"] = second
            # take the more cautious of both, keep rule signals for explainability
            if second["score"] > result["score"]:
                result["score"] = second["score"]
                result["level"] = detector.level_for(result["score"])
                result["advice"] = detector.ADVICE[detector.pick_lang(lang)][result["level"]]
            result["source"] = "rules+llm"
    return result


@app.post("/api/analyze")
def analyze(body: AnalyzeIn) -> dict:
    return full_analysis(body.text, body.lang, body.use_llm)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "llm": llm.available(), "local_stt": stt.available(),
            "ntfy_default": bool(DEFAULT_TOPIC)}


# ---------- family alert (only if the user switched it on) ----------
class AlertIn(BaseModel):
    topic: str = ""
    reasons: list[str] = []
    lang: str = "de"


@app.post("/api/alert")
def alert(body: AlertIn) -> dict:
    topic = body.topic or DEFAULT_TOPIC
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", topic or ""):
        raise HTTPException(400, "invalid or missing ntfy topic")
    now = time.time()
    if now - _last_alert.get(topic, 0) < ALERT_COOLDOWN_S:
        return {"sent": False, "reason": "cooldown"}
    texts = detector.ui_texts(body.lang)
    title, msg = texts["alertTitle"], texts["alertText"]
    # privacy: no transcript, only up to two short reasons
    if body.reasons:
        msg += "\n• " + "\n• ".join(r[:140] for r in body.reasons[:2])
    payload = {"topic": topic, "title": title, "message": msg, "priority": 5, "tags": ["warning"]}
    req = urllib.request.Request(NTFY_SERVER, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=8).read()
    except Exception as exc:
        raise HTTPException(502, f"ntfy not reachable: {exc}")
    _last_alert[topic] = now
    return {"sent": True}


# ---------- live call: local speech recognition over WebSocket ----------
@app.websocket("/ws/listen")
async def listen(ws: WebSocket):
    """Client sends one JSON text frame {"lang": "de"} then binary PCM16 16 kHz mono frames."""
    await ws.accept()
    if not stt.available():
        await ws.send_json({"error": "local_stt_unavailable"})
        await ws.close()
        return
    lang = "de"
    loop = asyncio.get_running_loop()
    transcriber = None
    last_text = ""
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("text"):
                cfg = json.loads(msg["text"])
                lang = detector.pick_lang(cfg.get("lang"))   # "ru", "ar" ... is also the code Whisper uses
                if transcriber:                # language changed during the call: keep what we already heard
                    transcriber.lang = lang
                    continue
                transcriber = stt.LiveTranscriber(lang)
                await loop.run_in_executor(None, stt.get_model)  # load model before audio piles up
                await ws.send_json({"ready": True})
                continue
            if msg.get("bytes") and transcriber:
                text = await loop.run_in_executor(None, transcriber.feed, msg["bytes"])
                if text and text != last_text:
                    last_text = text
                    # live: rules only (fast, offline); LLM only if a key is set and the text grew a lot
                    result = await loop.run_in_executor(None, full_analysis, text, lang, llm.available())
                    await ws.send_json({"transcript": text, "result": result})
    except WebSocketDisconnect:
        pass


# the frontend is plain static files (also deployable on its own, e.g. GitHub Pages)
app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
