"""Tests for Saurav Poddar's Public Portfolio API & Saurav AI Chat Engine."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from api.index import app as vercel_app
from backend.main import create_app


def test_public_portfolio_and_chat_endpoints() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        app = create_app(
            db_path=tmp / "portfolio_test.duckdb",
            uploads_dir=tmp / "uploads",
            llm_provider="mock",
            enable_oracle_auto_sync=False,
            logs_dir=tmp / "logs",
        )
        client = TestClient(app)

        # 1. Health check
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["mode"] == "portfolio"

        # 2. Public portfolio data
        port_res = client.get("/api/portfolio")
        assert port_res.status_code == 200
        port = port_res.json()
        assert port["profile"]["name"] == "Saurav Poddar"
        assert port["profile"]["chatbot_name"] == "Saurav AI"
        assert port["profile"]["email"] == "sauravpoddarengg@gmail.com"
        assert len(port["projects"]) == 5
        assert any(p["id"] == "exam-portal" for p in port["projects"])

        # 3. Public chat: Bot identity (English & Hinglish)
        r_name = client.post("/api/chat", json={"question": "What is your name?"})
        assert r_name.status_code == 200
        body = r_name.json()
        assert body["bot_name"] == "Saurav AI"
        assert "Saurav AI" in body["answer"]
        assert "Saurav Poddar" in body["answer"]

        r_hinglish = client.post("/api/chat", json={"question": "Tumhara naam kya hai?"})
        assert r_hinglish.status_code == 200
        assert r_hinglish.json()["detected_language"] == "hinglish"
        assert "Saurav AI" in r_hinglish.json()["answer"]

        # 4. Projects & specific project deep dives
        r_proj = client.post("/api/chat", json={"question": "Show all projects"})
        assert r_proj.status_code == 200
        assert len(r_proj.json()["data"]) == 5

        r_exam = client.post("/api/chat", json={"question": "Tell me about the Online Examination Portal"})
        assert r_exam.status_code == 200
        assert "exam-portal-hazel-sigma.vercel.app" in r_exam.json()["answer"]
        assert "MongoDB" in r_exam.json()["answer"]

        r_cnn = client.post("/api/chat", json={"question": "Tell me about the Brain Tumor CNN project"})
        assert r_cnn.status_code == 200
        assert "93.6%" in r_cnn.json()["answer"]
        assert len(r_cnn.json()["data"]) == 5

        r_yolo = client.post("/api/chat", json={"question": "Tell me about YOLO defect detection"})
        assert r_yolo.status_code == 200
        assert "95%" in r_yolo.json()["answer"]

        r_beu = client.post("/api/chat", json={"question": "Tell me about BEU Results Portal"})
        assert r_beu.status_code == 200
        assert "spcreative.in" in r_beu.json()["answer"]

        # 5. Skills, Experience, Education, Certifications, Contact
        r_skills = client.post("/api/chat", json={"question": "What are his technical skills?"})
        assert r_skills.status_code == 200
        assert "LangChain" in r_skills.json()["answer"]

        r_exp = client.post("/api/chat", json={"question": "Tell me about his work experience"})
        assert r_exp.status_code == 200
        assert "NIELIT Patna" in r_exp.json()["answer"]

        r_edu = client.post("/api/chat", json={"question": "What is his B.Tech CGPA?"})
        assert r_edu.status_code == 200
        assert "7.43" in r_edu.json()["answer"]

        r_cert = client.post("/api/chat", json={"question": "LeetCode and CCNA certifications?"})
        assert r_cert.status_code == 200
        assert "200+" in r_cert.json()["answer"]
        assert "CCNA" in r_cert.json()["answer"]

        r_contact = client.post("/api/chat", json={"question": "How can I contact Saurav?"})
        assert r_contact.status_code == 200
        assert "sauravpoddarengg@gmail.com" in r_contact.json()["answer"]

        # 6. Public contact form submission
        contact_res = client.post(
            "/api/contact",
            json={
                "name": "Recruiter Test",
                "email": "recruiter@example.com",
                "subject": "AI Engineer Role",
                "message": "Hi Saurav, we loved your RAG and Computer Vision projects!",
            },
        )
        assert contact_res.status_code == 200
        assert contact_res.json()["status"] == "received"


def test_vercel_api_entrypoint() -> None:
    client = TestClient(vercel_app)

    assert client.get("/health").json()["status"] == "ok"
    port = client.get("/api/portfolio").json()
    assert len(port["projects"]) == 5

    chat_res = client.post("/api/chat", json={"question": "Tell me about Online Examination Portal"})
    assert chat_res.status_code == 200
    assert "exam-portal-hazel-sigma.vercel.app" in chat_res.json()["answer"]

    contact_res = client.post(
        "/api/contact",
        json={
            "name": "Vercel Test",
            "email": "vercel@example.com",
            "message": "Testing serverless contact endpoint.",
        },
    )
    assert contact_res.status_code == 200
    assert contact_res.json()["status"] == "received"
