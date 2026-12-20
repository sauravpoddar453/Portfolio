"""Multilingual AI Portfolio Assistant engine for Saurav Poddar (Saurav AI)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable

from dotenv import load_dotenv
import httpx

try:
    from .portfolio_data import PORTFOLIO_DATA
except ImportError:
    from portfolio_data import PORTFOLIO_DATA

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH, override=True)

HINGLISH_MARKERS = frozenset(
    {
        "aap", "aapka", "aapke", "aapki", "aapko", "aaj", "abhi", "achha", "aur",
        "baare", "baat", "badhiya", "bata", "bataiye", "batao", "bhai", "bilkul",
        "chahte", "chahiye", "chal", "chalo", "degree", "dikhao", "do", "hai",
        "hain", "haan", "haal", "ho", "hoon", "hua", "hui", "isme", "jaanna",
        "ji", "ka", "kahan", "kaise", "kaisa", "kaisi", "kaam", "kar", "karein",
        "karna", "karoge", "karta", "karte", "kaun", "ke", "ki", "kitna", "kitne",
        "kitni", "ko", "kuch", "kya", "liye", "madad", "main", "mein", "mera",
        "mere", "meri", "mujhe", "naam", "nahi", "namaskar", "namaste", "padhai",
        "pooch", "raha", "rahi", "rahe", "rakha", "sab", "sabse", "sakte",
        "samajh", "shukriya", "sir", "sun", "theek", "tum", "tumhara", "unka",
        "unke", "unki", "woh", "yahan", "zyada",
    }
)


@dataclass
class PortfolioChatResult:
    answer: str
    speech_text: str = ""
    rows: list[dict[str, Any]] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    detected_language: str = "english"
    latency_ms: int = 0
    error: str | None = None


def detect_language(text: str) -> str:
    """Detect english, hinglish, or hindi_devanagari from user input."""
    if re.search(r"[\u0900-\u097F]", text or ""):
        return "hindi_devanagari"
    tokens = set(re.findall(r"[a-z]+", (text or "").lower()))
    if len(tokens & HINGLISH_MARKERS) >= 1:
        return "hinglish"
    return "english"


class PortfolioChatEngine:
    """Answers visitor & recruiter questions about Saurav Poddar in English, Hinglish, or Hindi."""

    def __init__(
        self,
        llm_provider: str | None = None,
        custom_llm_fn: Callable[[str, str], str] | None = None,
        portfolio: dict[str, Any] | None = None,
    ) -> None:
        if _ENV_PATH.exists():
            load_dotenv(_ENV_PATH, override=True)
        self.portfolio = portfolio or PORTFOLIO_DATA
        self.llm_provider = (llm_provider or os.getenv("LLM_PROVIDER", "mock")).strip().lower()
        self.ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        self.ollama_model = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")
        self.openai_api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.allow_offline_fallback = os.getenv("ALLOW_OFFLINE_FALLBACK", "true").strip().lower() in {
            "1", "true", "yes", "on"
        }
        self.custom_llm_fn = custom_llm_fn

    def _call_llm(self, system_prompt: str, user_prompt: str) -> str:
        if self.custom_llm_fn is not None:
            return self.custom_llm_fn(system_prompt, user_prompt)
        if self.llm_provider == "mock":
            raise RuntimeError("MOCK_PROVIDER_TRIGGER")

        if self.llm_provider == "openai":
            if not self.openai_api_key:
                raise RuntimeError("OPENAI_API_KEY is not configured.")
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.openai_api_key}"},
                json={
                    "model": self.openai_model,
                    "temperature": 0.2,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=25.0,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()

        if self.llm_provider == "gemini":
            if not self.gemini_api_key:
                raise RuntimeError("GEMINI_API_KEY is not configured.")
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{self.gemini_model}:generateContent?key={self.gemini_api_key}"
            )
            resp = httpx.post(
                url,
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"parts": [{"text": user_prompt}]}],
                    "generationConfig": {"temperature": 0.2},
                },
                timeout=25.0,
            )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()

        resp = httpx.post(
            f"{self.ollama_base_url}/api/chat",
            json={
                "model": self.ollama_model,
                "stream": False,
                "options": {"temperature": 0.2},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
            timeout=httpx.Timeout(25.0, connect=1.5),
        )
        resp.raise_for_status()
        return resp.json()["message"]["content"].strip()

    def _build_llm_prompts(self, question: str, history: list[dict[str, Any]], lang: str) -> tuple[str, str]:
        bot_name = self.portfolio["profile"]["chatbot_name"]
        owner_name = self.portfolio["profile"]["name"]
        lang_instruction = (
            "Respond in natural Hindi (Devanagari script)."
            if lang == "hindi_devanagari"
            else (
                "Respond in friendly, natural Hinglish (Roman Hindi + English)."
                if lang == "hinglish"
                else "Respond in clear, concise, professional English."
            )
        )
        system_prompt = (
            f"You are {bot_name}, the friendly, intelligent AI Portfolio Assistant for {owner_name} "
            f"({self.portfolio['profile']['headline']}).\n"
            f"Rules:\n"
            f"1. Respond naturally to greetings, small talk, and follow-up questions in a warm, conversational tone.\n"
            f"2. Whenever answering anything about {owner_name}'s background, projects, skills, education, experience, or contact details, use ONLY verified facts from PORTFOLIO_JSON below — never invent projects, companies, dates, or metrics.\n"
            f"3. {lang_instruction}\n"
            f"4. Keep responses concise, clear, and helpful for recruiters and visitors.\n\n"
            f"PORTFOLIO_JSON:\n{json.dumps(self.portfolio, ensure_ascii=False)}"
        )
        history_lines = []
        for msg in (history or [])[-6:]:
            role = "Visitor" if msg.get("sender") == "user" else bot_name
            txt = str(msg.get("text") or "").strip()
            if txt:
                history_lines.append(f"{role}: {txt}")
        history_block = "\n".join(history_lines)
        user_prompt = f"{history_block}\nVisitor: {question}" if history_block else question
        return system_prompt, user_prompt

    def _match_rule_based(self, question: str, lang: str) -> tuple[str, list[dict[str, Any]], list[str]]:
        p = self.portfolio
        prof = p["profile"]
        bot_name = prof["chatbot_name"]
        q = (question or "").strip()
        ql = q.lower()
        cleaned = re.sub(r"[?!.,;:\"'()\[\]{}]+", " ", ql)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()

        # 1. Voice mic check
        if any(
            k in cleaned
            for k in (
                "sun rahe", "sun pa rahe", "aawaz aa rahi", "awaz aa rahi",
                "can you hear", "are you listening", "mic check", "mic test", "voice test",
            )
        ):
            if lang == "hindi_devanagari":
                return f"हाँ बिल्कुल! मैं {bot_name} हूँ और आपकी आवाज़ साफ सुन रहा हूँ। सौरव पोद्दार के बारे में क्या जानना चाहेंगे?", [], []
            if lang == "hinglish":
                return f"Haan bilkul! Main {bot_name} hoon aur aapki aawaz saaf sun raha hoon. Saurav Poddar ke projects, skills ya experience ke baare mein poochiye!", [], []
            return f"Yes, I can hear you loud and clear! I'm {bot_name}. Ask me anything about Saurav Poddar's projects, skills, or experience.", [], []

        # 2. Bot identity / name
        if any(
            k in cleaned
            for k in (
                "your name", "what is your name", "whats your name", "who are you",
                "tumhara naam", "aapka naam", "tum kaun", "aap kaun", "kaun ho",
                "chatbot name", "bot name",
            )
        ) or any(h in q for h in ("तुम्हारा नाम", "आपका नाम", "तुम कौन", "आप कौन")):
            if lang == "hindi_devanagari":
                return (
                    f"मेरा नाम **{bot_name}** है! मैं **{prof['name']}** ({prof['headline']}) का AI पोर्टफोलियो असिस्टेंट हूँ। "
                    f"आप मुझसे उनके प्रोजेक्ट्स, स्किल्स, अनुभव, शिक्षा या कॉन्टैक्ट डिटेल्स के बारे में पूछ सकते हैं।"
                ), [], []
            if lang == "hinglish":
                return (
                    f"Mera naam **{bot_name}** hai! Main **{prof['name']}** ({prof['headline']}) ka AI Portfolio Assistant hoon. "
                    f"Aap mujhse unke AI/ML aur Full-Stack projects, skills, experience, education ya contact details pooch sakte hain."
                ), [], []
            return (
                f"I'm **{bot_name}**, the personal AI Portfolio Assistant for **{prof['name']}** ({prof['headline']}). "
                f"Ask me about his AI/ML and Full-Stack projects, technical skills, experience, education, or contact links!"
            ), [], []

        # 3. Thanks / Goodbye
        if any(k in cleaned for k in ("thank", "thx", "dhanyawad", "shukriya", "धन्यवाद", "शुक्रिया")):
            if lang == "hindi_devanagari":
                return f"आपका स्वागत है! {prof['name']} से संपर्क करने के लिए {prof['email']} पर ईमेल कर सकते हैं।", [], []
            if lang == "hinglish":
                return f"Aapka swagat hai! Agar {prof['name']} se connect karna ho to {prof['email']} par email ya LinkedIn par message kar sakte hain.", [], []
            return f"You're welcome! Feel free to reach out to {prof['name']} at {prof['email']} or connect on LinkedIn.", [], []

        if cleaned in {"bye", "goodbye", "see you", "alvida", "ok bye"}:
            if lang == "hinglish":
                return f"Alvida! {prof['name']} ka portfolio dekhne ke liye shukriya. Kabhi bhi wapas aakar pooch sakte hain!", [], []
            return f"Goodbye! Thanks for exploring {prof['name']}'s portfolio.", [], []

        # 4. Specific Projects
        if any(k in cleaned for k in ("brain", "tumor", "tumer", "mri", "cnn", "glioma", "meningioma")):
            proj = p["projects"][2]
            rows = [
                {"metric": "Architecture", "value": "5-layer CNN (688K params)"},
                {"metric": "Dataset", "value": "5,600+ Kaggle MRI scans (4 classes)"},
                {"metric": "Test Accuracy", "value": "93.6% on 1,311 held-out images"},
                {"metric": "Macro Scores", "value": "Precision 93.7% | Recall 93.2% | F1 93.2%"},
                {"metric": "Deployment", "value": "Streamlit interactive MRI app"},
            ]
            if lang == "hinglish":
                return (
                    f"**{proj['title']}** ({proj['role']}) Saurav ka major Deep Learning project hai:\n"
                    f"• 5-layer CNN (688K parameters) ko 5,600+ Kaggle MRI scans par train kiya (Glioma, Meningioma, Pituitary, No Tumor).\n"
                    f"• OpenCV preprocessing + data augmentation aur Dropout (0.5) use karke **93.6% test accuracy** (1,311 images par) achieve ki.\n"
                    f"• Interactive **Streamlit** demo deploy kiya aur code GitHub par hai: {proj['github_url']}"
                ), rows, ["metric", "value"]
            return (
                f"**{proj['title']}** ({proj['role']}):\n"
                f"• Built a 5-layer CNN (688K parameters) in TensorFlow/Keras trained on 5,600+ Kaggle MRI scans across 4 classes.\n"
                f"• Achieved **93.6% test accuracy** on 1,311 held-out images (macro precision 93.7%, recall 93.2%, F1 93.2%) using OpenCV augmentation and Dropout (0.5).\n"
                f"• Deployed an educational Streamlit demo and published code at {proj['github_url']}."
            ), rows, ["metric", "value"]

        if any(k in cleaned for k in ("defect", "yolo")):
            proj = p["projects"][1]
            if lang == "hinglish":
                return (
                    f"**{proj['title']}** ek Computer Vision project hai jisme Saurav ne **YOLO aur OpenCV** (Python) use karke "
                    f"data preparation se lekar model training aur evaluation tak poora pipeline banaya — aur **95% accuracy** achieve ki."
                ), [], []
            return (
                f"**{proj['title']}**: Developed a **YOLO + OpenCV** defect-detection pipeline in Python covering "
                f"dataset preparation, model training, and evaluation, achieving **95% accuracy**."
            ), [], []

        if any(k in cleaned for k in ("erp", "ollama", "langchain", "rag", "vector")):
            proj = p["projects"][0]
            if lang == "hinglish":
                return (
                    f"**{proj['title']}** mein Saurav ne locally hosted LLMs (**Ollama**), **LangChain**, **RAG**, aur "
                    f"**Vector Database** (Python) use karke ek AI chatbot banaya jisse users natural language mein ERP data query kar sakte hain."
                ), [], []
            return (
                f"**{proj['title']}**: Built using locally hosted LLMs (**Ollama**), **LangChain**, **RAG**, and a "
                f"**Vector Database** in Python, enabling users to query ERP data in natural language."
            ), [], []

        if any(
            k in cleaned
            for k in ("exam", "examination", "proctor", "proctoring", "assessment", "quiz", "grading", "teacher", "vercel", "mongodb", "mongoose")
        ):
            proj = next((pr for pr in p["projects"] if pr["id"] == "exam-portal"), p["projects"][-1])
            rows = [
                {"feature": "Architecture", "detail": "React 18 + Vite, Express REST API, MongoDB (Mongoose)"},
                {"feature": "Security & RBAC", "detail": "JWT Auth for Admin, Teacher & Student portals"},
                {"feature": "Proctoring", "detail": "Real-time focus tracking, tab-switch detection & timer auto-submit"},
                {"feature": "Evaluation", "detail": "Instant MCQ auto-grading + teacher review queue & analytics"},
                {"feature": "Live URL", "detail": proj["live_url"]},
            ]
            if lang == "hindi_devanagari":
                return (
                    f"**{proj['title']}** ({proj['live_url']}) सौरव का लाइव फुल-स्टैक ऑनलाइन असेसमेंट प्लेटफॉर्म है "
                    f"(**React 18, Node.js, Express, MongoDB, JWT**):\n"
                    f"• टीचर, स्टूडेंट और एडमिन के लिए रोल-बेस्ड पोर्टल और JWT ऑथेंटिकेशन।\n"
                    f"• लाइव टैब-स्विच प्रॉक्टरिंग, टाइमर ऑटो-सबमिट, इंस्टेंट MCQ ऑटो-ग्रेडिंग और परफॉर्मेंस एनालिटिक्स डैशबोर्ड।"
                ), rows, ["feature", "detail"]
            if lang == "hinglish":
                return (
                    f"**{proj['title']}** (`{proj['live_url']}`) Saurav ka **solo live full-stack project** hai "
                    f"(**React 18 + Vite, Node.js, Express, MongoDB, JWT**):\n"
                    f"• Teacher, Student aur Admin ke liye role-based portals aur JWT security.\n"
                    f"• Live tab-switch proctoring, auto-submission on timer expiry, instant MCQ auto-grading, question bank aur analytics dashboard."
                ), rows, ["feature", "detail"]
            return (
                f"**{proj['title']}** (`{proj['live_url']}`): A solo live full-stack assessment platform built with "
                f"**React 18 + Vite, Node.js, Express, MongoDB (Mongoose), and JWT**.\n"
                f"• Role-based portals for Teachers, Students, and Admins with automated focus/tab-switch proctoring.\n"
                f"• Categorized question bank, instant objective auto-grading, subjective review queue, and performance analytics."
            ), rows, ["feature", "detail"]

        if any(k in cleaned for k in ("beu", "result", "portal", "spcreative", "php", "seo")):
            proj = p["projects"][3]
            if lang == "hinglish":
                return (
                    f"**{proj['title']}** (`spcreative.in`) Saurav ka **solo live full-stack project** hai (**React, PHP, MySQL**). "
                    f"Unhone schema design, backend, frontend aur hosting sab khud kiya aur SEO optimisation se **2 weeks ke andar organic search indexing** achieve ki."
                ), [], []
            return (
                f"**{proj['title']}** (`{proj['live_url']}`): A solo end-to-end public student result portal built with "
                f"**React, PHP, and MySQL**. Saurav handled schema design, backend, frontend, hosting, and SEO — achieving "
                f"organic search indexing within 2 weeks of launch."
            ), [], []

        # 5. All Projects overview
        if any(k in cleaned for k in ("project", "projects", "kaam kiya", "banaya", "portfolio")):
            rows = [
                {
                    "project": pr["title"],
                    "category": pr["category"],
                    "tech_stack": ", ".join(pr["stack"]),
                    "highlight": pr["metric"],
                }
                for pr in p["projects"]
            ]
            cols = ["project", "category", "tech_stack", "highlight"]
            if lang == "hindi_devanagari":
                return (
                    f"{prof['name']} ने **5 प्रमुख प्रोजेक्ट्स** बनाए हैं — जिनमें Local LLM RAG Chatbot, YOLO Defect Detection (95% सटीकता), "
                    f"Brain Tumor CNN Classifier (93.6% सटीकता), लाइव BEU Results Portal (`spcreative.in`), और Online Examination Portal (`exam-portal-hazel-sigma.vercel.app`) शामिल हैं।"
                ), rows, cols
            if lang == "hinglish":
                return (
                    f"{prof['name']} ne **5 featured projects** banaye hain:\n"
                    f"1. **ERP Chatbot using Local LLMs** (Ollama, LangChain, RAG, Vector DB)\n"
                    f"2. **Defect Detection System** (YOLO, OpenCV — **95% accuracy**)\n"
                    f"3. **Brain Tumor 4-Class CNN** (TensorFlow/Keras, Streamlit — **93.6% test accuracy**)\n"
                    f"4. **BEU Results Portal** (`spcreative.in`, React, PHP, MySQL — Solo live project)\n"
                    f"5. **Online Examination Portal** (`exam-portal-hazel-sigma.vercel.app`, React, Express, MongoDB, JWT — Live proctored assessment app)"
                ), rows, cols
            return (
                f"{prof['name']} has built **5 featured projects** across Generative AI, Computer Vision, Deep Learning, and Full-Stack Web:\n"
                f"• **ERP Chatbot using Local LLMs** (Ollama, LangChain, RAG, Vector DB)\n"
                f"• **Defect Detection System** (YOLO, OpenCV — **95% accuracy**)\n"
                f"• **Brain Tumor 4-Class Classification Using CNN** (TensorFlow/Keras, Streamlit — **93.6% test accuracy**)\n"
                f"• **BEU Results Portal** (`spcreative.in`, React, PHP, MySQL — Solo live launch)\n"
                f"• **Online Examination Portal** (`exam-portal-hazel-sigma.vercel.app`, React, Express, MongoDB, JWT — Live proctored app)"
            ), rows, cols

        # 6. Experience / Internship
        if any(k in cleaned for k in ("experience", "intern", "internship", "trainee", "nielit", "coordinator", "placement", "work", "job")):
            rows = [
                {
                    "role": ex["role"],
                    "organization": ex["organization"],
                    "period": ex["period"],
                    "impact": ex["highlights"][0],
                }
                for ex in p["experience"]
            ]
            cols = ["role", "organization", "period", "impact"]
            if lang == "hinglish":
                return (
                    f"{prof['name']} ka experience:\n"
                    f"• **Full Stack Web Development Trainee — NIELIT Patna** (May – Jun 2025): Node.js, REST APIs aur MySQL se 2 full-stack projects deploy kiye aur async request handling se API response time improve kiya.\n"
                    f"• **Student Coordinator — Training & Placement Cell, Purnea College of Engineering** (Jul 2025 – Jun 2026): 5+ placement drives (200+ students) coordinate kiye aur career-workshop participation 30% badhaya."
                ), rows, cols
            return (
                f"{prof['name']}'s experience includes:\n"
                f"• **Full Stack Web Development Trainee — NIELIT Patna** (May – Jun 2025): Built and deployed 2 full-stack apps with Node.js, REST APIs, and MySQL, improving API response time via async request handling.\n"
                f"• **Student Coordinator — Training & Placement Cell, Purnea College of Engineering** (Jul 2025 – Jun 2026): Coordinated 5+ placement drives for 200+ students and grew career-workshop participation by 30%."
            ), rows, cols

        # 7. Education & CGPA
        if any(k in cleaned for k in ("education", "college", "degree", "btech", "b.tech", "cgpa", "school", "padhai", "qualification", "purnea", "begusarai")):
            rows = [
                {
                    "degree": ed["degree"],
                    "institution": ed["institution"],
                    "period": ed["period"],
                    "score": ed["score"],
                }
                for ed in p["education"]
            ]
            cols = ["degree", "institution", "period", "score"]
            if lang == "hinglish":
                return (
                    f"{prof['name']} ne **B.Tech in CSE (AI)** Purnea College of Engineering se **7.43 CGPA** (Nov 2022 – Jun 2026) ke saath kiya hai. "
                    f"Unki Intermediate (PCM) mein 65.6% aur Matriculation mein 60.6% rahi hai."
                ), rows, cols
            return (
                f"{prof['name']} completed **B.Tech in Computer Science & Engineering (AI)** from Purnea College of Engineering "
                f"(Nov 2022 – Jun 2026) with a **7.43 CGPA**, along with Intermediate (PCM, 65.6%) and Matriculation (60.6%)."
            ), rows, cols

        # 8. Certifications & Achievements
        if any(k in cleaned for k in ("leetcode", "dsa", "ccna", "cisco", "certif", "achievement", "award", "problem")):
            rows = [
                {"achievement": c["title"], "issuer": c["issuer"], "detail": c["detail"]}
                for c in p["certifications"]
            ]
            if lang == "hinglish":
                return (
                    f"{prof['name']} ne **LeetCode par 200+ DSA problems** solve kiye hain aur **Cisco CCNA: Introduction to Networks** certified hain."
                ), rows, ["achievement", "issuer", "detail"]
            return (
                f"{prof['name']} has solved **200+ DSA problems on LeetCode** (`leetcode.com/u/sauravpoddar453`) and holds the "
                f"**Cisco CCNA: Introduction to Networks** certification."
            ), rows, ["achievement", "issuer", "detail"]

        # 9. Skills & Tech Stack
        if any(
            k in cleaned
            for k in (
                "skill", "skills", "tech", "stack", "language", "framework", "tool",
                "python", "react", "node", "fastapi", "mysql", "tensorflow", "pytorch",
                "opencv", "docker", "git", "aata", "jaante", "know",
            )
        ):
            rows = [
                {"category": s["category"], "technologies": ", ".join(s["items"])}
                for s in p["skills"]
            ]
            if lang == "hindi_devanagari":
                return (
                    f"{prof['name']} की मुख्य तकनीकी स्किल्स में **Generative AI** (LLMs, Ollama, RAG, LangChain, Vector DBs), "
                    f"**ML/DL** (TensorFlow/Keras, PyTorch, CNNs, YOLO, OpenCV), **Backend/Frontend** (Python, JavaScript, React, Node.js, Express.js, FastAPI, PHP, MongoDB, MySQL), "
                    f"और **Docker, Git, Linux, Streamlit** शामिल हैं।"
                ), rows, ["category", "technologies"]
            if lang == "hinglish":
                return (
                    f"{prof['name']} ka core tech stack:\n"
                    f"• **Generative AI:** LLMs, Ollama, RAG, LangChain, Vector Databases\n"
                    f"• **ML / Computer Vision:** TensorFlow/Keras, PyTorch, CNNs, YOLO, scikit-learn, OpenCV\n"
                    f"• **Full Stack:** Python, JavaScript (ES6+), React, Node.js, Express.js, FastAPI, PHP, MongoDB, MySQL\n"
                    f"• **Tools & Core CS:** Docker, Git, Linux, Streamlit, SEO, DSA, OOP, DBMS, OS"
                ), rows, ["category", "technologies"]
            return (
                f"{prof['name']}'s technical stack spans **Generative AI** (LLMs, Ollama, RAG, LangChain, Vector DBs), "
                f"**ML/Deep Learning** (TensorFlow/Keras, PyTorch, CNNs, YOLO, OpenCV), **Full-Stack Web** "
                f"(Python, JavaScript, React, Node.js, Express.js, FastAPI, PHP, MongoDB, MySQL), and **DevOps/Core CS** (Docker, Git, Linux, Streamlit, DSA, OOP, DBMS)."
            ), rows, ["category", "technologies"]

        # 10. Contact / Links / Location / Hire
        if any(
            k in cleaned
            for k in (
                "contact", "email", "mail", "phone", "mobile", "number", "call",
                "linkedin", "github", "link", "location", "where", "city", "gurugram",
                "hire", "connect", "reach", "sampark", "milna", "resume",
            )
        ):
            links = prof["links"]
            rows = [
                {"channel": "Email", "details": prof["email"]},
                {"channel": "Phone", "details": prof["phone"]},
                {"channel": "Location", "details": prof["location"]},
                {"channel": "LinkedIn", "details": links["linkedin"]},
                {"channel": "GitHub", "details": links["github"]},
                {"channel": "LeetCode", "details": links["leetcode"]},
                {"channel": "Live Portal", "details": links["live_portal"]},
            ]
            if lang == "hinglish":
                return (
                    f"{prof['name']} ({prof['location']}) se aap seedhe connect kar sakte hain:\n"
                    f"• **Email:** {prof['email']}\n"
                    f"• **Phone:** {prof['phone']}\n"
                    f"• **GitHub:** {links['github']}\n"
                    f"• **LinkedIn:** {links['linkedin']}\n"
                    f"• **LeetCode:** {links['leetcode']}"
                ), rows, ["channel", "details"]
            return (
                f"You can reach **{prof['name']}** ({prof['location']}) via:\n"
                f"• **Email:** {prof['email']}\n"
                f"• **Phone:** {prof['phone']}\n"
                f"• **LinkedIn:** {links['linkedin']}\n"
                f"• **GitHub:** {links['github']}\n"
                f"• **LeetCode:** {links['leetcode']}"
            ), rows, ["channel", "details"]

        # 11. About Saurav / Summary / Why hire
        if any(
            k in cleaned
            for k in (
                "saurav", "about", "summary", "intro", "introduce", "profile",
                "strength", "why hire", "who is he", "kaun hai", "baare", "overview",
            )
        ):
            if lang == "hindi_devanagari":
                return (
                    f"**{prof['name']}** ({prof['location']}) एक **{prof['headline']}** हैं। "
                    f"उन्हें RAG-आधारित LLM ऐप्स (LangChain, Ollama, Vector Databases), कंप्यूटर विज़न (YOLO, CNNs), "
                    f"और फुल-स्टैक वेब डेवलपमेंट (React, Node.js, Express, FastAPI, PHP, MongoDB, MySQL) का व्यावहारिक अनुभव है।"
                ), [], []
            if lang == "hinglish":
                return (
                    f"**{prof['name']}** ({prof['location']}) ek **{prof['headline']}** hain. "
                    f"Unhone local LLM RAG ERP chatbot, 95% accuracy wala YOLO defect-detection system, "
                    f"93.6% accuracy wala Brain Tumor 4-class CNN classifier, BEU Results Portal (`spcreative.in`), "
                    f"aur live Online Examination Portal (`exam-portal-hazel-sigma.vercel.app`) khud build & ship kiya hai."
                ), [], []
            return (
                f"**{prof['name']}** ({prof['location']}) is an **{prof['headline']}**. {prof['summary']}"
            ), [], []

        # 12. Wellbeing / How are you
        if any(k in cleaned for k in ("how are you", "how r u", "kaise ho", "kya haal", "haal chaal")):
            if lang == "hindi_devanagari":
                return (
                    f"मैं बिल्कुल बढ़िया हूँ, पूछने के लिए धन्यवाद! बताइए, आप {prof['name']} के प्रोजेक्ट्स, स्किल्स या अनुभव में से क्या जानना चाहेंगे?"
                ), [], []
            if lang == "hinglish":
                return (
                    f"Main bilkul badhiya hoon, poochhne ke liye shukriya! Batayein, aap {prof['name']} ke AI/ML projects, skills, ya experience ke baare mein kya jaanna chahenge?"
                ), [], []
            return (
                f"I'm doing great, thanks for asking! How can I help you explore {prof['name']}'s projects, skills, or experience today?"
            ), [], []

        # 13. Greetings
        if any(
            k in cleaned
            for k in ("hi", "hello", "hey", "namaste", "namaskar", "good morning", "good evening", "good afternoon")
        ) or any(h in q for h in ("नमस्ते", "नमस्कार", "हेलो", "हाय")):
            if lang == "hindi_devanagari":
                return (
                    f"नमस्ते! मैं **{bot_name}** हूँ — {prof['name']} का AI पोर्टफोलियो असिस्टेंट। "
                    f"आप मुझसे उनके प्रोजेक्ट्स, स्किल्स, अनुभव, शिक्षा या कॉन्टैक्ट डिटेल्स के बारे में पूछ सकते हैं!"
                ), [], []
            if lang == "hinglish":
                return (
                    f"Namaste! Main **{bot_name}** hoon — {prof['name']} ka AI Portfolio Assistant. "
                    f"Aaj aap Saurav ke AI/ML projects, skills, NIELIT experience, B.Tech CGPA ya contact details ke baare mein kya jaanna chahenge?"
                ), [], []
            return (
                f"Hello! I'm **{bot_name}**, {prof['name']}'s AI Portfolio Assistant. "
                f"Ask me about his AI/ML projects, full-stack skills, experience, education, or contact info!"
            ), [], []

        # 13. Default helpful fallback
        if lang == "hindi_devanagari":
            return (
                f"मैं **{bot_name}** हूँ और {prof['name']} के पोर्टफोलियो से जुड़े सवालों के जवाब दे सकता हूँ — "
                f"जैसे उनके प्रोजेक्ट्स, स्किल्स, अनुभव, B.Tech शिक्षा या कॉन्टैक्ट लिंक। कृपया इनमें से कुछ पूछें!"
            ), [], []
        if lang == "hinglish":
            return (
                f"Main **{bot_name}** hoon! Aap mujhse {prof['name']} ke **Projects** (ERP Chatbot, YOLO Defect Detection, Brain Tumor CNN, BEU Portal, Online Examination Portal), "
                f"**Skills**, **Experience**, **Education**, ya **Contact details** ke baare mein pooch sakte hain."
            ), [], []
        return (
            f"I'm **{bot_name}**, here to help you explore {prof['name']}'s portfolio! "
            f"Try asking about his **projects** (ERP Chatbot, YOLO Defect Detection, Brain Tumor CNN, BEU Results Portal, Online Examination Portal), "
            f"**skills**, **experience**, **education**, or **contact details**."
        ), [], []

    def ask(
        self,
        question: str,
        history: list[dict[str, Any]] | None = None,
    ) -> PortfolioChatResult:
        t0 = time.perf_counter()
        lang = detect_language(question)
        rows: list[dict[str, Any]] = []
        columns: list[str] = []

        # Always compute structured fallback so tables/cards can enrich LLM replies or serve offline
        rule_answer, rule_rows, rule_cols = self._match_rule_based(question, lang)
        rows, columns = rule_rows, rule_cols

        if self.llm_provider != "mock" or self.custom_llm_fn is not None:
            try:
                sys_p, usr_p = self._build_llm_prompts(question, history or [], lang)
                llm_text = self._call_llm(sys_p, usr_p)
                if llm_text:
                    latency = int((time.perf_counter() - t0) * 1000)
                    return PortfolioChatResult(
                        answer=llm_text,
                        speech_text=re.sub(r"\*\*|`", "", llm_text),
                        rows=rows,
                        columns=columns,
                        detected_language=lang,
                        latency_ms=latency,
                    )
            except Exception as exc:
                if not self.allow_offline_fallback:
                    latency = int((time.perf_counter() - t0) * 1000)
                    return PortfolioChatResult(
                        answer=f"Portfolio AI service unavailable: {exc}",
                        detected_language=lang,
                        latency_ms=latency,
                        error=str(exc),
                    )

        latency = int((time.perf_counter() - t0) * 1000)
        return PortfolioChatResult(
            answer=rule_answer,
            speech_text=re.sub(r"\*\*|`", "", rule_answer),
            rows=rows,
            columns=columns,
            detected_language=lang,
            latency_ms=latency,
        )
