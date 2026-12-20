"""Lightweight FastAPI entrypoint for Vercel serverless deployment."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import re
from typing import Any

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

try:
    import edge_tts
except ImportError:  # pragma: no cover - optional fallback if edge-tts is absent
    edge_tts = None

try:
    from .portfolio_chat import PortfolioChatEngine
    from .portfolio_data import PORTFOLIO_DATA
except ImportError:
    from portfolio_chat import PortfolioChatEngine
    from portfolio_data import PORTFOLIO_DATA


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    history: list[dict[str, Any]] = Field(default_factory=list)
    branch: str | None = Field(default=None, max_length=40)


class ContactInquiryRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=150)
    subject: str = Field(default="Portfolio Inquiry", max_length=150)
    message: str = Field(..., min_length=5, max_length=3000)


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1200)
    lang: str = Field(default="en-IN")
    gender: str = Field(default="male")
    rate: str = Field(default="+12%")


app = FastAPI(
    title="Saurav Poddar — AI Portfolio & Chatbot API",
    version="2.0.0",
    description="Public Personal Portfolio API & Multilingual Voice/Text AI Assistant (Saurav AI).",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

portfolio_chat = PortfolioChatEngine()
_tts_cache: OrderedDict[tuple[str, str, str], bytes] = OrderedDict()


@app.get("/health")
def health_check() -> dict[str, str]:
    """Serverless health check endpoint."""
    return {"status": "ok", "mode": "portfolio"}


@app.get("/api/portfolio")
def get_portfolio() -> dict[str, Any]:
    """Return Saurav Poddar's structured portfolio data."""
    return PORTFOLIO_DATA


@app.post("/api/chat")
def chat_with_portfolio(payload: ChatRequest) -> dict[str, Any]:
    """Public AI Portfolio Chatbot endpoint (English, Hinglish, Hindi)."""
    res = portfolio_chat.ask(question=payload.question, history=payload.history)
    return {
        "bot_name": PORTFOLIO_DATA["profile"]["chatbot_name"],
        "answer": res.answer,
        "speech_text": res.speech_text or res.answer,
        "data": res.rows,
        "columns": res.columns,
        "detected_language": res.detected_language,
        "latency_ms": res.latency_ms,
        "error": res.error,
        "llm_provider": portfolio_chat.llm_provider,
    }


@app.post("/api/contact")
def submit_contact_inquiry(payload: ContactInquiryRequest) -> dict[str, Any]:
    """Accept public contact messages and log to writable temporary storage."""
    entry = {
        "received_at": datetime.now(timezone.utc).isoformat(),
        "name": payload.name.strip(),
        "email": payload.email.strip(),
        "subject": payload.subject.strip() or "Portfolio Inquiry",
        "message": payload.message.strip(),
    }
    try:
        log_path = Path("/tmp/portfolio_inquiries.jsonl")
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return {
        "status": "received",
        "message": f"Thanks {entry['name']}! Your message for {PORTFOLIO_DATA['profile']['name']} has been saved.",
    }


@app.post("/api/tts")
async def synthesize_speech(payload: TTSRequest) -> StreamingResponse:
    """Synthesize natural Indian neural audio via edge-tts."""
    if edge_tts is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neural TTS dependency is not installed.",
        )

    voice_map = {
        ("hi-in", "male"): "hi-IN-MadhurNeural",
        ("hi-in", "female"): "hi-IN-SwaraNeural",
        ("en-in", "male"): "en-IN-PrabhatNeural",
        ("en-in", "female"): "en-IN-NeerjaNeural",
    }
    lang_key = "hi-in" if payload.lang.lower().startswith("hi") else "en-in"
    gender_key = "female" if payload.gender.lower() == "female" else "male"
    voice_name = voice_map[(lang_key, gender_key)]
    raw_rate = (payload.rate or "").strip()
    tts_rate = raw_rate if re.fullmatch(r"[+-](?:[0-4]?\d|50)%", raw_rate) else "+12%"
    clean_text = payload.text.strip()
    cache_key = (voice_name, tts_rate, clean_text)

    cached_audio = _tts_cache.get(cache_key)
    if cached_audio is not None:
        _tts_cache.move_to_end(cache_key)
        return StreamingResponse(io.BytesIO(cached_audio), media_type="audio/mpeg")

    audio_buf = io.BytesIO()
    try:
        communicate = edge_tts.Communicate(clean_text, voice=voice_name, rate=tts_rate)
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                audio_buf.write(chunk["data"])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Neural TTS unavailable: {exc}",
        ) from exc

    if audio_buf.tell() == 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neural TTS returned empty audio.",
        )

    audio_bytes = audio_buf.getvalue()
    _tts_cache[cache_key] = audio_bytes
    if len(_tts_cache) > 64:
        _tts_cache.popitem(last=False)

    return StreamingResponse(io.BytesIO(audio_bytes), media_type="audio/mpeg")
