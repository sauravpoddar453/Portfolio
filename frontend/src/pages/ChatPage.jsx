import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";
import {
  ArrowDownRight,
  ArrowUpRight,
  BarChart3,
  ChevronLeft,
  ChevronRight,
  History,
  MessageSquarePlus,
  MessageSquareText,
  Mic,
  MicOff,
  Send,
  Sparkles,
  Square,
  Table2,
  Trash2,
  User,
  Volume2,
  VolumeX,
  X
} from "lucide-react";
import { api, isNativeApp } from "../api/client";
import { useTheme } from "../context/ThemeContext";
import { PORTFOLIO_FALLBACK } from "../data/portfolioFallback";
import Tilt3DCard from "../components/3d/Tilt3DCard";

const AiOrb3D = lazy(() => import("../components/3d/AiOrb3D"));
const Scene3DBackdrop = lazy(() => import("../components/3d/Scene3DBackdrop"));

const CHAT_SESSIONS_KEY = "saurav_ai_sessions_v1";
const ACTIVE_SESSION_KEY = "saurav_ai_active_session_v1";
const MAX_LOCAL_SESSIONS = 15;

function sanitizeMessagesForStorage(msgs = []) {
  return msgs.map((m) => ({
    ...m,
    animate: false,
    data: Array.isArray(m.data) ? m.data.slice(0, 20) : []
  }));
}

function loadStoredSessions() {
  // Clear legacy persisted browser chats on shared office PCs
  try {
    localStorage.removeItem(CHAT_SESSIONS_KEY);
    localStorage.removeItem(ACTIVE_SESSION_KEY);
  } catch {
    // ignore
  }
  return [];
}

function saveStoredSessions() {
  // Disabled intentionally so shared browser PCs never retain prior users' ERP chat history
}

function deriveSessionTitle(msgs = []) {
  const firstUser = msgs.find((m) => m.sender === "user" && m.text);
  if (!firstUser) return "New Chat";
  const txt = String(firstUser.text).trim();
  return txt.length > 44 ? `${txt.slice(0, 44)}...` : txt;
}

const MALE_VOICE_HINTS = [
  "ravi",
  "hemant",
  "madhur",
  "prabhat",
  "david",
  "mark",
  "george",
  "daniel",
  "rishi",
  "ryan",
  "guy",
  "andrew",
  "brian",
  "eric",
  "steffan",
  "christopher",
  "male"
];

const FEMALE_VOICE_HINTS = [
  "heera",
  "kalpana",
  "swara",
  "neerja",
  "zira",
  "hazel",
  "susan",
  "samantha",
  "veena",
  "lekha",
  "aria",
  "jenny",
  "michelle",
  "female"
];

function isMaleVoiceName(name = "") {
  const n = name.toLowerCase();
  return MALE_VOICE_HINTS.some((h) => n.includes(h));
}

function isFemaleVoiceName(name = "") {
  const n = name.toLowerCase();
  return FEMALE_VOICE_HINTS.some((h) => n.includes(h));
}

const HINGLISH_SPEECH_REGEX =
  /\b(ko|ka|ki|ke|mein|hai|hain|ho|hoon|rahi|raha|thi|tha|aur|jabki|aap|aapka|aapke|aapki|aapko|kya|kitni|kitna|kitne|kaunsi|kaunsa|bataiye|poochein|pooch|yahan|sabse|aage|neeche|poori|poora|poore|pura|dekh|sakte|badhotri|kami|sawaal|samajh|nahi|bilkul|badhiya|namaste|swagat|abhi|kripya|juda|galti|galat|kshama|maaf|chahta|shayad|theek|paaya|apna|baat|liye|phir|bol|dhyan|sun|dobara|shabdon|mujhe|isme|agle|mahine|mahina|zaroor|chahiye)\b/i;

const HINGLISH_PHONETIC_MAP = {
  ko: "को",
  ka: "का",
  ki: "की",
  ke: "के",
  me: "में",
  mein: "में",
  hai: "है",
  hain: "हैं",
  ho: "हो",
  hoon: "हूँ",
  rahi: "रही",
  raha: "रहा",
  thi: "थी",
  tha: "था",
  the: "थे",
  aur: "और",
  ya: "या",
  jabki: "जबकि",
  aap: "आप",
  aapka: "आपका",
  aapke: "आपके",
  aapki: "आपकी",
  aapko: "आपको",
  kya: "क्या",
  ky: "क्या",
  kitni: "कितनी",
  kitna: "कितना",
  kitne: "कितने",
  kaunsi: "कौन सी",
  kaunsa: "कौन सा",
  bataiye: "बताइए",
  poochein: "पूछें",
  pooch: "पूछ",
  yahan: "यहाँ",
  sabse: "सबसे",
  aage: "आगे",
  neeche: "नीचे",
  poori: "पूरी",
  dekh: "देख",
  sakte: "सकते",
  badhotri: "बढ़ोतरी",
  kami: "कमी",
  sawaal: "सवाल",
  samajh: "समझ",
  nahi: "नहीं",
  bilkul: "बिल्कुल",
  badhiya: "बढ़िया",
  namaste: "नमस्ते",
  swagat: "स्वागत",
  abhi: "अभी",
  kripya: "कृपया",
  juda: "जुड़ा",
  bahar: "बाहर",
  mile: "मिले",
  liya: "लिया",
  liye: "लिए",
  lijiye: "लीजिए",
  zaroorat: "ज़रूरत",
  lagbhag: "लगभग",
  chahiye: "चाहिए",
  baare: "बारे",
  koi: "कोई",
  karke: "करके",
  dekhein: "देखें",
  ye: "ये",
  mujhe: "मुझे",
  aaya: "आया",
  se: "से",
  par: "पर",
  bhi: "भी",
  main: "मैं",
  rupees: "रुपये",
  galti: "गलती",
  galat: "गलत",
  sorry: "सॉरी",
  kshama: "क्षमा",
  maaf: "माफ़",
  chahta: "चाहता",
  shayad: "शायद",
  theek: "ठीक",
  paaya: "पाया",
  apna: "अपना",
  baat: "बात",
  phir: "फिर",
  bol: "बोल",
  dhyan: "ध्यान",
  sun: "सुन",
  dobara: "दोबारा",
  poora: "पूरा",
  poore: "पूरे",
  pura: "पूरा",
  shabdon: "शब्दों",
  isme: "इसमें",
  jaise: "जैसे",
  dikhao: "दिखाओ",
  agle: "अगले",
  mahine: "महीने",
  mahina: "महीना",
  zaroor: "ज़रूर"
};

const SPOKEN_MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December"
];

const SPOKEN_MONTHS_HI = [
  "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
  "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"
];

function isHinglishSpeech(text = "") {
  return HINGLISH_SPEECH_REGEX.test(text);
}

function pickPreferredVoice(voices, isHindiOrHinglish, preferredLang, genderPref, manualVoiceUri) {
  if (!voices || voices.length === 0) return { voice: null, matchedGender: false };
  if (manualVoiceUri && manualVoiceUri !== "auto") {
    const exact = voices.find((v) => v.voiceURI === manualVoiceUri);
    if (exact) {
      const matched = genderPref === "male" ? isMaleVoiceName(exact.name) : isFemaleVoiceName(exact.name);
      return { voice: exact, matchedGender: matched };
    }
  }

  let best = null;
  let bestScore = -9999;
  for (const v of voices) {
    const vl = (v.lang || "").toLowerCase();
    const vn = (v.name || "").toLowerCase();
    let score = 0;

    // 1. Indian accent ALWAYS outranks US/UK accents so Hinglish sounds authentically Indian
    if (isHindiOrHinglish || preferredLang === "hi-IN") {
      if (vl.startsWith("hi-in") || vl === "hi") score += 380;
      else if (vl === "en-in") score += 310;
      else if (vl.startsWith("hi")) score += 260;
      else if (vl.startsWith("en")) score += 40;
    } else {
      if (vl === "en-in") score += 360;
      else if (vl.startsWith("hi-in")) score += 240;
      else if (vl.startsWith("en-gb")) score += 80;
      else if (vl.startsWith("en")) score += 50;
    }

    // 2. Prefer requested gender within the same accent tier
    if (genderPref === "male") {
      if (isMaleVoiceName(vn)) score += 120;
      else if (isFemaleVoiceName(vn)) score -= 60;
    } else {
      if (isFemaleVoiceName(vn)) score += 120;
      else if (isMaleVoiceName(vn)) score -= 60;
    }

    if (vn.includes("natural") || vn.includes("online") || vn.includes("google")) {
      score += 10;
    }

    if (score > bestScore) {
      bestScore = score;
      best = v;
    }
  }

  const matchedGender = best
    ? genderPref === "male"
      ? isMaleVoiceName(best.name)
      : isFemaleVoiceName(best.name)
    : false;
  return { voice: best, matchedGender };
}

function numberToIndianUnits(numStr, { useHindi = false, isRupees = false } = {}) {
  const clean = String(numStr || "").replace(/,/g, "");
  if (!clean || !/^\d+(?:\.\d+)?$/.test(clean)) return numStr;

  const [intPartRaw, decPartRaw] = clean.split(".");
  const intVal = Number(intPartRaw);
  if (!Number.isFinite(intVal)) return numStr;

  // Keep 4-digit calendar years (1900-2099) intact unless formatted with commas or currency
  if (!isRupees && !String(numStr).includes(",") && intPartRaw.length === 4 && intVal >= 1900 && intVal <= 2099 && !decPartRaw) {
    return numStr;
  }

  const units = useHindi
    ? { crore: "करोड़", lakh: "लाख", thousand: "हज़ार", rupee: "रुपये", paise: "पैसे" }
    : { crore: "crore", lakh: "lakh", thousand: "thousand", rupee: "rupees", paise: "paise" };

  let words = "";
  if (intVal >= 1000) {
    let rem = Math.floor(intVal);
    const parts = [];
    const crore = Math.floor(rem / 10000000);
    if (crore > 0) {
      parts.push(`${crore} ${units.crore}`);
      rem %= 10000000;
    }
    const lakh = Math.floor(rem / 100000);
    if (lakh > 0) {
      parts.push(`${lakh} ${units.lakh}`);
      rem %= 100000;
    }
    const thousand = Math.floor(rem / 1000);
    if (thousand > 0) {
      parts.push(`${thousand} ${units.thousand}`);
      rem %= 1000;
    }
    if (rem > 0) {
      parts.push(`${rem}`);
    }
    words = parts.join(" ");
  } else {
    words = String(intVal);
  }

  const hasNonZeroDec = Boolean(decPartRaw && Number(decPartRaw) > 0);
  if (isRupees) {
    if (hasNonZeroDec) {
      const paiseNum = parseInt(decPartRaw.padEnd(2, "0").slice(0, 2), 10);
      return `${words} ${units.rupee} ${paiseNum} ${units.paise}`;
    }
    return `${words} ${units.rupee}`;
  }
  return hasNonZeroDec ? `${words}.${decPartRaw}` : words;
}

function cleanTextForSpeech(text, { isHindi = false, useHindiPhonetics = false } = {}) {
  const useHindiUnits = isHindi || useHindiPhonetics;
  let out = String(text || "")
    .replace(/\*?\(Note:[\s\S]*?\)\*?/gi, " ")
    .replace(/\*?\(नोट:[\s\S]*?\)\*?/g, " ")
    .replace(
      /\b(?:Poori (?:details|list) neeche table mein dekh sakte hain\.?|Full breakdown is shown in the table below\.?|You can review the full details in the table below\.?)/gi,
      " "
    )
    .replace(/\*\*|`/g, "")
    .replace(/[•]/g, ", ")
    .replace(/\n+/g, ". ")
    .replace(/\b(20\d{2})-(\d{2})-(\d{2})\b/g, (_, y, m, d) => {
      const mIdx = parseInt(m, 10) - 1;
      const mName = useHindiUnits ? SPOKEN_MONTHS_HI[mIdx] : SPOKEN_MONTHS[mIdx];
      return mName ? `${parseInt(d, 10)} ${mName} ${y}` : `${d}/${m}/${y}`;
    })
    .replace(/(^|[\s(,])₹\s*(\d+(?:,\d+)*(?:\.\d+)?)(?=$|[\s),;!?%]|\.(?!\d))/g, (_, pre, num) => {
      return `${pre}${numberToIndianUnits(num, { useHindi: useHindiUnits, isRupees: true })}`;
    })
    .replace(/₹/g, useHindiUnits ? "रुपये " : "rupees ")
    .replace(
      /(^|[\s(])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d{4,}(?:\.\d+)?)(?=$|[\s),;!?%]|\.(?!\d))/g,
      (_, pre, num) => `${pre}${numberToIndianUnits(num, { useHindi: useHindiUnits, isRupees: false })}`
    )
    .replace(/[—–]/g, ", ")
    .replace(/\s+/g, " ")
    .trim();

  if (useHindiPhonetics) {
    out = out.replace(/\b([A-Za-z]+)\b/g, (word) => HINGLISH_PHONETIC_MAP[word.toLowerCase()] || word);
  }
  return out;
}

function playVoiceCue(kind = "listen") {
  if (typeof window === "undefined") return;
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  if (!AudioCtx) return;
  try {
    const ctx = new AudioCtx();
    const now = ctx.currentTime;
    const gain = ctx.createGain();
    gain.connect(ctx.destination);

    const osc = ctx.createOscillator();
    osc.type = "sine";
    if (kind === "send") {
      osc.frequency.setValueAtTime(660, now);
      gain.gain.setValueAtTime(0.045, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.1);
      osc.connect(gain);
      osc.start(now);
      osc.stop(now + 0.11);
    } else {
      osc.frequency.setValueAtTime(523.25, now);
      osc.frequency.setValueAtTime(783.99, now + 0.065);
      gain.gain.setValueAtTime(0.045, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.16);
      osc.connect(gain);
      osc.start(now);
      osc.stop(now + 0.17);
    }
    window.setTimeout(() => {
      ctx.close?.().catch(() => {});
    }, 320);
  } catch {
    // ignore Web Audio restrictions
  }
}

function splitSpeechChunks(text) {
  const clean = String(text || "").trim();
  if (clean.length <= 90) return [clean];
  const slice = clean.slice(0, 125);
  const match = slice.slice(18).match(/[.!?।]\s+/);
  if (!match || match.index == null) return [clean];
  const cut = 18 + match.index + match[0].length;
  const first = clean.slice(0, cut).trim();
  const rest = clean.slice(cut).trim();
  if (!first || !rest) return [clean];
  return [first, rest];
}

const PROMPT_CATEGORIES = [
  {
    id: "about",
    label: "About Saurav",
    prompts: [
      { text: "Who are you and what is your name?" },
      { text: "Introduce Saurav Poddar in brief" },
      { text: "Saurav ke baare mein Hinglish mein batao" },
      { text: "Where is Saurav based and is he open to roles?" }
    ]
  },
  {
    id: "ai_projects",
    label: "AI & ML Projects",
    prompts: [
      { text: "Show all of Saurav's featured projects" },
      { text: "Tell me about the ERP Chatbot using Local LLMs" },
      { text: "Explain the YOLO Defect Detection System (95% accuracy)" },
      { text: "Explain the Brain Tumor 4-Class CNN project (93.6% accuracy)" }
    ]
  },
  {
    id: "fullstack",
    label: "Full-Stack & Web",
    prompts: [
      { text: "Tell me about the BEU Results Portal (spcreative.in)" },
      { text: "What did Saurav build at NIELIT Patna?" },
      { text: "What backend and database technologies does he use?" }
    ]
  },
  {
    id: "skills",
    label: "Skills & Stack",
    prompts: [
      { text: "List all technical skills of Saurav Poddar" },
      { text: "What Generative AI & RAG tools does Saurav know?" },
      { text: "What ML & Computer Vision frameworks has he worked with?" }
    ]
  },
  {
    id: "edu_exp",
    label: "Experience & Edu",
    prompts: [
      { text: "Share Saurav's work experience and T&P leadership" },
      { text: "What is Saurav's B.Tech college and CGPA?" },
      { text: "Tell me about his LeetCode DSA & Cisco CCNA achievements" }
    ]
  },
  {
    id: "contact",
    label: "Contact & Links",
    prompts: [
      { text: "How can I contact Saurav Poddar?" },
      { text: "Share Saurav's GitHub, LinkedIn and LeetCode links" }
    ]
  }
];

const QUICK_PROMPTS = PROMPT_CATEGORIES.flatMap((c) => c.prompts.map((p) => p.text));

const STARTER_CARDS = [
  {
    title: "Featured AI & Web Projects",
    subtitle: "RAG Chatbot, YOLO (95%), Brain Tumor CNN (93.6%), BEU Portal",
    prompt: "Show all of Saurav's featured projects",
    accent: "from-blue-500/10 to-indigo-500/10 border-blue-200/80 text-blue-700"
  },
  {
    title: "Brain Tumor 4-Class CNN",
    subtitle: "5-layer CNN • 688K params • 93.6% test accuracy",
    prompt: "Explain the Brain Tumor 4-Class CNN project (93.6% accuracy)",
    accent: "from-teal-500/10 to-emerald-500/10 border-teal-200/80 text-teal-700"
  },
  {
    title: "Technical Skills & AI Stack",
    subtitle: "LangChain, Ollama, TensorFlow, PyTorch, React, FastAPI",
    prompt: "List all technical skills of Saurav Poddar",
    accent: "from-violet-500/10 to-purple-500/10 border-violet-200/80 text-violet-700"
  },
  {
    title: "Experience & Contact Info",
    subtitle: "NIELIT Patna, T&P Cell, Email, GitHub & LinkedIn",
    prompt: "How can I contact Saurav Poddar?",
    accent: "from-amber-500/10 to-orange-500/10 border-amber-200/80 text-amber-700"
  }
];

function renderInlineBold(text, keyPrefix = "b") {
  const parts = String(text || "").split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={`${keyPrefix}-${idx}`} className="font-semibold text-slate-900">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <React.Fragment key={`${keyPrefix}-${idx}`}>{part.replace(/\*\*/g, "")}</React.Fragment>;
  });
}

function renderFormattedText(text) {
  const safeText = String(text || "");
  const segments = safeText.split(/(\*(?!\*)(?:[^*\n]|\*\*[^*\n]+\*\*)+?\*(?!\*))/g);
  return segments.map((seg, idx) => {
    if (seg.startsWith("*") && seg.endsWith("*") && !seg.startsWith("**") && seg.length > 2) {
      return (
        <em key={`em-${idx}`} className="italic text-slate-500 text-[12.5px]">
          {renderInlineBold(seg.slice(1, -1), `emb-${idx}`)}
        </em>
      );
    }
    return <React.Fragment key={`seg-${idx}`}>{renderInlineBold(seg, `segb-${idx}`)}</React.Fragment>;
  });
}

function isMoneyColumn(colName = "") {
  const cl = colName.toLowerCase();
  const nonMoney = ["count", "cnt", "items", "invoices", "mrns", "docs", "days", "crdays", "qty", "quantity", "billqty", "qtyreceived", "records", "rows", "year", "yr", "week", "wk", "inv_no", "months", "weeks", "analyzed"];
  if (nonMoney.some((k) => cl.includes(k)) && !cl.includes("amount") && !cl.includes("sale") && !cl.includes("value") && !cl.includes("rate")) {
    return false;
  }
  return ["sale", "amount", "subtotal", "grand_total", "tax", "gst", "cgst", "sgst", "igst", "value", "avg", "revenue", "price", "cost", "rate", "total", "predict", "forecast", "slope"].some(
    (k) => cl.includes(k)
  );
}

function formatCellValue(val, colName = "", emptyPlaceholder = "-") {
  if (val === null || val === undefined || val === "") return emptyPlaceholder;
  if (typeof val === "number") {
    const cl = colName.toLowerCase();
    const isCountOrId =
      ["count", "cnt", "unique", "items", "invoices", "mrns", "docs", "days", "crdays", "records", "rows", "year", "yr", "week", "wk", "inv_no", "months", "weeks", "analyzed"].some(
        (k) => cl.includes(k)
      ) &&
      !cl.includes("amount") &&
      !cl.includes("sale") &&
      !cl.includes("value") &&
      !cl.includes("rate") &&
      !cl.includes("qty") &&
      !cl.includes("quantity");
    const formatted =
      isCountOrId && Number.isInteger(val)
        ? val.toLocaleString("en-IN")
        : val.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return isMoneyColumn(colName) ? `₹${formatted}` : formatted;
  }
  return String(val).replace(" 00:00:00", "");
}

function ComparisonCards({ rows }) {
  if (!rows || rows.length !== 2) return null;
  const r0 = rows[0];
  const hasPeriod = ["period", "month_name", "week_start", "year_period"].some((k) => k in r0);
  const metricCol = ["total_sale", "total_value", "total_amount", "total_quantity"].find(
    (k) => k in r0 && typeof r0[k] === "number"
  );
  if (!hasPeriod || !metricCol) return null;

  const [cur, prev] = rows;
  const getLabel = (r) =>
    String(r.period ?? r.month_name ?? r.week_start ?? r.year_period ?? r.month ?? "").replace(" 00:00:00", "");
  const isMoney = metricCol !== "total_quantity";
  const fmtVal = (n) =>
    `${isMoney ? "₹" : ""}${Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  const v0 = Number(cur[metricCol] || 0);
  const v1 = Number(prev[metricCol] || 0);
  const diff = v0 - v1;
  const pct = v1 > 0 ? ((diff / v1) * 100).toFixed(1) : null;
  const isUp = diff >= 0;
  const statusLabel = diff === 0 ? "No Change" : isUp ? (isMoney ? "Profit / Gain" : "Increase") : (isMoney ? "Loss / Drop" : "Drop");

  return (
    <div className="pt-2 space-y-2">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <div className="rounded-xl border erp-kpi-tile p-3">
          <div className="text-[11px] font-semibold text-slate-500 truncate">
            {getLabel(cur)}
          </div>
          <div className="text-lg font-bold text-slate-900 tabular-nums mt-0.5">
            {fmtVal(v0)}
          </div>
          {"line_items" in cur && (
            <div className="text-[11px] text-slate-500 mt-0.5">{cur.line_items} line items</div>
          )}
        </div>
        <div className="rounded-xl border erp-kpi-tile p-3">
          <div className="text-[11px] font-semibold text-slate-500 truncate">
            {getLabel(prev)}
          </div>
          <div className="text-lg font-bold text-slate-800 tabular-nums mt-0.5">
            {fmtVal(v1)}
          </div>
          {"line_items" in prev && (
            <div className="text-[11px] text-slate-500 mt-0.5">{prev.line_items} line items</div>
          )}
        </div>
      </div>

      <div
        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold ${
          isUp ? "bg-emerald-50 text-emerald-700 border border-emerald-200" : "bg-rose-50 text-rose-700 border border-rose-200"
        }`}
      >
        {isUp ? <ArrowUpRight className="w-3.5 h-3.5" /> : <ArrowDownRight className="w-3.5 h-3.5" />}
        <span>
          {statusLabel}: {isUp ? "+" : "-"}{fmtVal(Math.abs(diff))}
          {pct !== null ? ` (${isUp ? "+" : ""}${pct}%)` : ""}
        </span>
      </div>
    </div>
  );
}

const KPI_TOP_ACCENTS = [
  "border-t-2 border-t-rose-500",
  "border-t-2 border-t-indigo-500",
  "border-t-2 border-t-emerald-500",
  "border-t-2 border-t-amber-500",
  "border-t-2 border-t-cyan-500"
];

function SingleRowKpiGrid({ row, columns }) {
  const entries = (columns && columns.length ? columns : Object.keys(row)).map((col) => ({
    col,
    val: row[col]
  }));
  const hasAnyValue = entries.some(({ val }) => val !== null && val !== undefined && val !== "");
  if (!hasAnyValue) return null;

  return (
    <div className="pt-2 grid grid-cols-2 sm:grid-cols-3 gap-2">
      {entries.map(({ col, val }, idx) => (
        <div
          key={col}
          className={`rounded-xl border erp-kpi-tile ${KPI_TOP_ACCENTS[idx % KPI_TOP_ACCENTS.length]} px-3 py-2 shadow-[0_1px_2px_rgba(15,23,42,0.03)]`}
        >
          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 truncate">
            {col.replace(/_/g, " ")}
          </div>
          <div className="text-xs sm:text-sm font-bold text-slate-900 tabular-nums mt-0.5 truncate">
            {formatCellValue(val, col, "N/A")}
          </div>
        </div>
      ))}
    </div>
  );
}

const MINI_CHART_COLORS = ["#2563eb", "#0d9488", "#f59e0b", "#7c3aed", "#0284c7", "#10b981", "#ef4444", "#ec4899"];

function ChatMiniChart({ rows, columns }) {
  if (!rows || rows.length < 2) return null;
  const cols = columns && columns.length ? columns : Object.keys(rows[0]);
  const metricCol =
    ["total_sale", "total_value", "total_amount", "amount", "grand_total", "total_quantity", "line_items"].find(
      (c) => cols.includes(c) && typeof rows[0]?.[c] === "number"
    ) || cols.find((c) => typeof rows[0]?.[c] === "number");

  const labelCol =
    cols.find((c) => c !== metricCol && typeof rows[0]?.[c] !== "number") || cols.find((c) => c !== metricCol);

  if (!metricCol || !labelCol) return null;

  const isTimeSeries = /(date|week|month|year|period)/i.test(labelCol);
  const slice = rows.slice(0, isTimeSeries ? 20 : 8).map((r) => {
    const raw = String(r[labelCol] ?? "-").replace(" 00:00:00", "").trim();
    return {
      fullLabel: raw,
      label: raw.length > 11 ? `${raw.slice(0, 10).trimEnd()}…` : raw,
      value: Number(r[metricCol] || 0)
    };
  });
  const chartData = isTimeSeries ? [...slice].reverse() : slice;
  const isMoney = isMoneyColumn(metricCol);

  return (
    <div className="mt-2 border border-slate-200 rounded-xl bg-slate-50/70 p-2.5">
      <div className="flex items-center justify-between text-[11px] font-semibold text-slate-600 mb-1.5">
        <span className="inline-flex items-center gap-1.5">
          <BarChart3 className="w-3.5 h-3.5 text-blue-600" />
          Visual Chart ({metricCol.replace(/_/g, " ")})
        </span>
        <span className="text-[10px] text-slate-400">
          {isTimeSeries ? `${chartData.length} periods` : `Top ${chartData.length}`}
        </span>
      </div>
      <div className="h-44 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {isTimeSeries ? (
            <AreaChart data={chartData} margin={{ top: 6, right: 8, left: 0, bottom: 2 }}>
              <defs>
                <linearGradient id="chatMiniGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#2563eb" stopOpacity={0.3} />
                  <stop offset="95%" stopColor="#2563eb" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <XAxis dataKey="label" minTickGap={12} tick={{ fontSize: 10, fill: "#64748b" }} />
              <YAxis
                tick={{ fontSize: 10, fill: "#64748b" }}
                width={52}
                tickFormatter={(v) => (isMoney && v >= 1000 ? `₹${Math.round(v / 1000)}k` : v)}
              />
              <Tooltip
                contentStyle={{ borderRadius: "10px", fontSize: "11px" }}
                labelFormatter={(label, payload) => payload?.[0]?.payload?.fullLabel || String(label)}
                formatter={(val) => [formatCellValue(val, metricCol), metricCol.replace(/_/g, " ")]}
              />
              <Area type="monotone" dataKey="value" stroke="#2563eb" strokeWidth={2} fill="url(#chatMiniGrad)" />
            </AreaChart>
          ) : (
            <BarChart data={chartData} margin={{ top: 6, right: 8, left: 0, bottom: 2 }}>
              <XAxis dataKey="label" minTickGap={12} tick={{ fontSize: 10, fill: "#64748b" }} />
              <YAxis
                tick={{ fontSize: 10, fill: "#64748b" }}
                width={52}
                tickFormatter={(v) => (isMoney && v >= 1000 ? `₹${Math.round(v / 1000)}k` : v)}
              />
              <Tooltip
                contentStyle={{ borderRadius: "10px", fontSize: "11px" }}
                labelFormatter={(label, payload) => payload?.[0]?.payload?.fullLabel || String(label)}
                formatter={(val) => [formatCellValue(val, metricCol), metricCol.replace(/_/g, " ")]}
              />
              <Bar dataKey="value" radius={[5, 5, 0, 0]}>
                {chartData.map((_, idx) => (
                  <Cell key={idx} fill={MINI_CHART_COLORS[idx % MINI_CHART_COLORS.length]} />
                ))}
              </Bar>
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}

function BotBubbleContent({ msg, onProgress }) {
  const fullText = msg.text || "";
  const [visibleCount, setVisibleCount] = useState(msg.animate ? 0 : fullText.length);

  useEffect(() => {
    if (!msg.animate) {
      setVisibleCount(fullText.length);
      return;
    }
    setVisibleCount(0);
    const step = Math.max(2, Math.ceil(fullText.length / 18));
    const timer = window.setInterval(() => {
      setVisibleCount((prev) => {
        const next = Math.min(fullText.length, prev + step);
        if (next >= fullText.length) {
          window.clearInterval(timer);
        }
        return next;
      });
    }, 18);
    return () => window.clearInterval(timer);
  }, [msg.id, fullText, msg.animate]);

  useEffect(() => {
    if (msg.animate && onProgress) {
      onProgress();
    }
  }, [visibleCount, msg.animate, onProgress]);

  const doneTyping = visibleCount >= fullText.length;
  const shownText = doneTyping ? fullText : fullText.slice(0, visibleCount);
  const rows = msg.data || [];
  const isComparison = rows.length === 2 && "period" in rows[0] && "total_sale" in rows[0];
  const isSingleRow = rows.length === 1;

  return (
    <div className="space-y-1.5">
      <div className="whitespace-pre-wrap leading-relaxed text-[13.5px] text-slate-700">
        {renderFormattedText(shownText)}
        {!doneTyping && (
          <span className="inline-block w-1.5 h-3.5 ml-0.5 align-middle bg-teal-500 animate-pulse rounded-sm" />
        )}
      </div>

      {/* Rich Visual Result Body (View-Only) */}
      {rows.length > 0 && (
        <div
          className={`transition-all duration-300 ${
            doneTyping ? "opacity-100 translate-y-0" : "opacity-0 translate-y-1 pointer-events-none"
          }`}
        >
          {isComparison ? (
            <ComparisonCards rows={rows} />
          ) : isSingleRow ? (
            <SingleRowKpiGrid row={rows[0]} columns={msg.columns} />
          ) : (
            <div className="pt-1.5 space-y-2">
              <ChatMiniChart rows={rows} columns={msg.columns} />
              <div className="border border-slate-200 rounded-xl overflow-hidden bg-white shadow-xs">
                <div className="px-3 py-1.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between text-[11px] font-semibold text-slate-600">
                  <span className="inline-flex items-center gap-1.5">
                    <Table2 className="w-3.5 h-3.5 text-blue-600" />
                    Portfolio Details
                  </span>
                  <span className="text-slate-400">
                    {rows.length > 50 ? `Top 50 of ${rows.length} rows` : `${rows.length} rows`}
                  </span>
                </div>
                <div className="overflow-x-auto max-h-72">
                  <table className="min-w-full text-xs text-left">
                    <thead className="bg-slate-100/90 text-slate-700 font-semibold sticky top-0 z-10">
                      <tr>
                        <th className="px-2.5 py-2 border-b border-slate-200 text-slate-400 w-8">#</th>
                        {msg.columns.map((col) => (
                          <th
                            key={col}
                            className={`px-2.5 py-2 whitespace-nowrap border-b border-slate-200 capitalize ${
                              typeof rows[0]?.[col] === "number" ? "text-right" : "text-left"
                            }`}
                          >
                            {col.replace(/_/g, " ")}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {rows.slice(0, 50).map((row, idx) => (
                        <tr
                          key={idx}
                          className={`hover:bg-blue-50/40 transition-colors ${
                            idx % 2 === 1 ? "bg-slate-50/40" : "bg-white"
                          }`}
                        >
                          <td className="px-2.5 py-2 whitespace-nowrap">
                            <span
                              className={`inline-flex items-center justify-center w-5 h-5 rounded-full text-[10px] font-bold ${
                                idx === 0
                                  ? "bg-amber-100 text-amber-800"
                                  : idx === 1
                                  ? "bg-slate-200 text-slate-700"
                                  : idx === 2
                                  ? "bg-orange-100 text-orange-800"
                                  : "text-slate-400"
                              }`}
                            >
                              {idx + 1}
                            </span>
                          </td>
                          {msg.columns.map((col) => (
                            <td
                              key={col}
                              className={`px-2.5 py-2 whitespace-nowrap tabular-nums ${
                                typeof row[col] === "number"
                                  ? "text-right font-medium text-slate-900"
                                  : "text-left text-slate-700"
                              }`}
                            >
                              {formatCellValue(row[col], col)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function ChatPage() {
  const { theme, fx3d } = useTheme();
  const location = useLocation();
  const navigate = useNavigate();
  const profile = PORTFOLIO_FALLBACK.profile;
  const botName = profile.chatbot_name;
  const consumedPromptRef = useRef("");

  const makeWelcomeMessage = useCallback(
    () => ({
      id: `welcome-${Date.now()}`,
      sender: "bot",
      animate: false,
      isWelcome: true,
      text: `Hello! I'm **${botName}**, the AI Portfolio Assistant for **${profile.name}** (${profile.headline}). Ask anything about his AI/ML & Full-Stack projects, skills, experience, education, or contact details — English & Hinglish are supported in Chat and Voice.`
    }),
    [botName, profile.name, profile.headline]
  );

  const [sessions, setSessions] = useState(() => loadStoredSessions());
  const [activeSessionId, setActiveSessionId] = useState(() => `s-${Date.now()}`);
  const [showHistory, setShowHistory] = useState(false);

  const [messages, setMessages] = useState(() => [
    {
      id: "welcome",
      sender: "bot",
      animate: false,
      isWelcome: true,
      text: `Hello! I'm **${PORTFOLIO_FALLBACK.profile.chatbot_name}**, the AI Portfolio Assistant for **${PORTFOLIO_FALLBACK.profile.name}** (${PORTFOLIO_FALLBACK.profile.headline}). Ask anything about his AI/ML & Full-Stack projects, skills, experience, education, or contact details — English & Hinglish are supported in Chat and Voice.`
    }
  ]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [voiceLang, setVoiceLang] = useState("en-IN");
  const [voiceGender, setVoiceGender] = useState("male");
  const [useNeuralVoice, setUseNeuralVoice] = useState(true);
  const [selectedVoiceUri, setSelectedVoiceUri] = useState("auto");
  const [availableVoices, setAvailableVoices] = useState([]);
  const [voiceAssistantActive, setVoiceAssistantActive] = useState(false);
  const [listening, setListening] = useState(false);
  const [speechActive, setSpeechActive] = useState(false);
  const [liveTranscript, setLiveTranscript] = useState("");
  const [autoSpeak, setAutoSpeak] = useState(false);
  const [preparingVoice, setPreparingVoice] = useState(false);
  const [speakingMsgId, setSpeakingMsgId] = useState(null);
  const [voiceHint, setVoiceHint] = useState("");
  const aiOrbState = listening ? "listening" : sending || preparingVoice ? "thinking" : speakingMsgId ? "speaking" : "idle";
  const [promptCat, setPromptCat] = useState("all");
  const [promptOverflow, setPromptOverflow] = useState({ left: false, right: false });
  const bottomRef = useRef(null);
  const inputRef = useRef(null);
  const promptScrollRef = useRef(null);
  const recognitionRef = useRef(null);
  const voiceActiveRef = useRef(false);
  const continuousLoopRef = useRef(true);
  const voiceLangRef = useRef("en-IN");
  const sendingRef = useRef(false);
  const isProcessingRef = useRef(false);
  const silenceTimerRef = useRef(null);
  const restartTimerRef = useRef(null);
  const speechTimeoutRef = useRef(null);
  const speechKeepAliveRef = useRef(null);
  const speechDelayRef = useRef(null);
  const commitVoiceNowRef = useRef(null);
  const consecutiveVoiceErrsRef = useRef(0);
  const startListeningCycleRef = useRef(null);
  const audioRef = useRef(null);
  const audioUrlRef = useRef(null);
  const nativeSpeechListenersRef = useRef([]);
  const speechSeqRef = useRef(0);
  const messagesRef = useRef(messages);
  const getNativeSpeechPlugin = useCallback(() => {
    if (typeof window === "undefined") return null;
    return window.Capacitor?.Plugins?.NativeSpeech || null;
  }, []);
  const speechSupported =
    typeof window !== "undefined" &&
    Boolean(window.SpeechRecognition || window.webkitSpeechRecognition || (isNativeApp() && getNativeSpeechPlugin()));
  const ttsSupported = typeof window !== "undefined" && "speechSynthesis" in window;
  const audioTtsSupported = ttsSupported || typeof Audio !== "undefined";

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  useEffect(() => {
    voiceLangRef.current = voiceLang;
  }, [voiceLang]);

  const visiblePromptCategories = React.useMemo(
    () =>
      PROMPT_CATEGORIES.map((c) => ({
        ...c,
        prompts: c.prompts.map((p) => p.text)
      })),
    []
  );

  const visibleQuickPrompts = React.useMemo(
    () => visiblePromptCategories.flatMap((c) => c.prompts),
    [visiblePromptCategories]
  );

  const syncPromptOverflow = useCallback(() => {
    const el = promptScrollRef.current;
    if (!el) return;
    const maxScroll = Math.max(0, el.scrollWidth - el.clientWidth);
    setPromptOverflow({
      left: el.scrollLeft > 4,
      right: maxScroll - el.scrollLeft > 4
    });
  }, []);

  useEffect(() => {
    const el = promptScrollRef.current;
    if (el) {
      el.scrollLeft = 0;
    }
    const raf = window.requestAnimationFrame(syncPromptOverflow);
    const onWheel = (e) => {
      if (!el || el.scrollWidth <= el.clientWidth) return;
      if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
        el.scrollLeft += e.deltaY;
        e.preventDefault();
      }
    };
    el?.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("resize", syncPromptOverflow);
    return () => {
      window.cancelAnimationFrame(raf);
      el?.removeEventListener("wheel", onWheel);
      window.removeEventListener("resize", syncPromptOverflow);
    };
  }, [promptCat, visibleQuickPrompts, syncPromptOverflow]);

  const scrollPromptsBy = useCallback((delta) => {
    const el = promptScrollRef.current;
    if (!el) return;
    el.scrollBy({ left: delta, behavior: "smooth" });
  }, []);

  const visibleStarterCards = STARTER_CARDS;

  // Keep sessions purely in-memory for this browser tab (never written to localStorage)
  useEffect(() => {
    const hasUserMsg = messages.some((m) => m.sender === "user");
    if (!hasUserMsg) {
      return;
    }
    const cleanMsgs = sanitizeMessagesForStorage(messages);
    const updatedSession = {
      id: activeSessionId,
      title: deriveSessionTitle(cleanMsgs),
      updatedAt: Date.now(),
      messages: cleanMsgs
    };
    setSessions((prev) => {
      const rest = prev.filter((s) => s.id !== activeSessionId);
      return [updatedSession, ...rest].slice(0, MAX_LOCAL_SESSIONS);
    });
  }, [messages, activeSessionId]);

  useEffect(() => {
    if (!ttsSupported) return;
    const syncVoices = () => {
      const list = window.speechSynthesis.getVoices?.() || [];
      const filtered = list.filter((v) => /^(en|hi)/i.test(v.lang || ""));
      // Place Indian (hi-IN, en-IN) voices first in dropdown
      filtered.sort((a, b) => {
        const aIn = /(?:hi|en)-in/i.test(a.lang || "") ? 0 : 1;
        const bIn = /(?:hi|en)-in/i.test(b.lang || "") ? 0 : 1;
        return aIn - bIn;
      });
      setAvailableVoices(filtered);
    };
    syncVoices();
    window.speechSynthesis.addEventListener?.("voiceschanged", syncVoices);
    return () => window.speechSynthesis.removeEventListener?.("voiceschanged", syncVoices);
  }, [ttsSupported]);

  const clearVoiceTimers = useCallback(() => {
    if (silenceTimerRef.current) {
      window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
    if (restartTimerRef.current) {
      window.clearTimeout(restartTimerRef.current);
      restartTimerRef.current = null;
    }
  }, []);

  const clearSpeechWatchdogs = useCallback(() => {
    if (speechTimeoutRef.current) {
      window.clearTimeout(speechTimeoutRef.current);
      speechTimeoutRef.current = null;
    }
    if (speechKeepAliveRef.current) {
      window.clearInterval(speechKeepAliveRef.current);
      speechKeepAliveRef.current = null;
    }
    if (speechDelayRef.current) {
      window.clearTimeout(speechDelayRef.current);
      speechDelayRef.current = null;
    }
  }, []);

  const stopAudioPlayback = useCallback(() => {
    speechSeqRef.current += 1;
    clearSpeechWatchdogs();
    setPreparingVoice(false);
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.onended = null;
      audioRef.current.onerror = null;
      audioRef.current.onloadedmetadata = null;
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      window.URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    if (ttsSupported) {
      window.speechSynthesis.cancel();
    }
  }, [ttsSupported, clearSpeechWatchdogs]);

  const resumeContinuousListening = useCallback(() => {
    isProcessingRef.current = false;
    if (voiceActiveRef.current && continuousLoopRef.current) {
      restartTimerRef.current = window.setTimeout(() => {
        if (voiceActiveRef.current && continuousLoopRef.current && !isProcessingRef.current) {
          startListeningCycleRef.current?.();
        }
      }, 110);
    }
  }, []);

  const stopSpeaking = useCallback(
    ({ resumeVoice = false } = {}) => {
      stopAudioPlayback();
      setSpeakingMsgId(null);
      isProcessingRef.current = false;
      if (resumeVoice && voiceActiveRef.current) {
        if (restartTimerRef.current) {
          window.clearTimeout(restartTimerRef.current);
          restartTimerRef.current = null;
        }
        restartTimerRef.current = window.setTimeout(() => {
          if (voiceActiveRef.current && !isProcessingRef.current) {
            startListeningCycleRef.current?.();
          }
        }, 160);
      }
    },
    [stopAudioPlayback]
  );

  const clearNativeSpeechListeners = useCallback(async () => {
    const handles = nativeSpeechListenersRef.current;
    nativeSpeechListenersRef.current = [];
    for (const h of handles) {
      try {
        await h?.remove?.();
      } catch {
        // ignore listener cleanup errors
      }
    }
  }, []);

  const stopVoiceAssistant = useCallback(() => {
    voiceActiveRef.current = false;
    setVoiceAssistantActive(false);
    setListening(false);
    setSpeechActive(false);
    setLiveTranscript("");
    isProcessingRef.current = false;
    consecutiveVoiceErrsRef.current = 0;
    commitVoiceNowRef.current = null;
    clearVoiceTimers();
    try {
      recognitionRef.current?.abort?.();
    } catch {
      recognitionRef.current?.stop?.();
    }
    recognitionRef.current = null;
    const nativeSpeech = getNativeSpeechPlugin();
    if (nativeSpeech?.stopListening) {
      nativeSpeech.stopListening().catch(() => {});
    }
    clearNativeSpeechListeners();
    stopAudioPlayback();
    setSpeakingMsgId(null);
  }, [clearVoiceTimers, clearNativeSpeechListeners, getNativeSpeechPlugin, stopAudioPlayback]);

  const speakMessage = useCallback(
    async (text, msgId, { resumeAfter = false, langHint = null } = {}) => {
      const rawClean = cleanTextForSpeech(text);
      if (!rawClean) {
        isProcessingRef.current = false;
        if (resumeAfter) resumeContinuousListening();
        return;
      }
      stopAudioPlayback();
      const mySeq = speechSeqRef.current;

      const isDevanagari = /[\u0900-\u097F]/.test(rawClean);
      const isHinglish =
        !isDevanagari && (langHint === "hinglish" || (langHint !== "english" && isHinglishSpeech(rawClean)));
      const useHindiVoice = isDevanagari || isHinglish;
      const targetLang = useHindiVoice ? "hi-IN" : "en-IN";

      // 1. Prefer Studio Neural Indian Voice (edge-tts) with pipelined first-sentence playback for instant response
      if (useNeuralVoice && selectedVoiceUri === "auto") {
        const playAudioBlob = (blob) =>
          new Promise((resolve, reject) => {
            if (mySeq !== speechSeqRef.current) {
              resolve(false);
              return;
            }
            const url = window.URL.createObjectURL(blob);
            const audio = new Audio(url);
            audioRef.current = audio;
            audioUrlRef.current = url;

            let settled = false;
            const cleanup = (didComplete) => {
              if (settled) return;
              settled = true;
              clearSpeechWatchdogs();
              if (audioRef.current === audio) {
                audio.pause();
                audio.onended = null;
                audio.onerror = null;
                audio.onloadedmetadata = null;
                audioRef.current = null;
              }
              if (audioUrlRef.current === url) {
                audioUrlRef.current = null;
              }
              window.URL.revokeObjectURL(url);
              resolve(didComplete && mySeq === speechSeqRef.current);
            };

            audio.onloadedmetadata = () => {
              if (mySeq !== speechSeqRef.current || settled) return;
              if (Number.isFinite(audio.duration) && audio.duration > 0) {
                clearSpeechWatchdogs();
                speechTimeoutRef.current = window.setTimeout(
                  () => cleanup(true),
                  Math.min(90000, Math.ceil((audio.duration + 3) * 1000))
                );
              }
            };
            audio.onended = () => cleanup(true);
            audio.onerror = () => cleanup(false);

            speechTimeoutRef.current = window.setTimeout(() => cleanup(true), 45000);
            audio.play().catch((err) => {
              settled = true;
              clearSpeechWatchdogs();
              if (audioRef.current === audio) audioRef.current = null;
              if (audioUrlRef.current === url) audioUrlRef.current = null;
              window.URL.revokeObjectURL(url);
              reject(err);
            });
          });

        try {
          const neuralText = cleanTextForSpeech(text, {
            isHindi: isDevanagari,
            useHindiPhonetics: isHinglish
          });
          const chunks = splitSpeechChunks(neuralText);
          setPreparingVoice(true);
          const firstPromise = api.synthesizeSpeech(chunks[0], targetLang, voiceGender, "+12%");
          const restPromise = chunks[1]
            ? api.synthesizeSpeech(chunks[1], targetLang, voiceGender, "+12%").catch(() => null)
            : null;

          const firstBlob = await firstPromise;
          if (mySeq !== speechSeqRef.current) return;

          setPreparingVoice(false);
          setSpeakingMsgId(msgId);
          const playedFirst = await playAudioBlob(firstBlob);
          if (!playedFirst || mySeq !== speechSeqRef.current) return;

          if (restPromise) {
            const restBlob = await restPromise;
            if (restBlob && mySeq === speechSeqRef.current) {
              await playAudioBlob(restBlob);
            }
          }
          if (mySeq !== speechSeqRef.current) return;
          stopAudioPlayback();
          setSpeakingMsgId((cur) => (cur === msgId ? null : cur));
          isProcessingRef.current = false;
          if (resumeAfter && voiceActiveRef.current) {
            resumeContinuousListening();
          }
          return;
        } catch {
          clearSpeechWatchdogs();
          setPreparingVoice(false);
          if (audioRef.current) {
            audioRef.current.pause();
            audioRef.current.onended = null;
            audioRef.current.onerror = null;
            audioRef.current.onloadedmetadata = null;
            audioRef.current = null;
          }
          if (audioUrlRef.current) {
            window.URL.revokeObjectURL(audioUrlRef.current);
            audioUrlRef.current = null;
          }
          setSpeakingMsgId((cur) => (cur === msgId ? null : cur));
          if (mySeq !== speechSeqRef.current) return;
          // Fall through cleanly to browser Web Speech TTS if offline or blocked
        }
      }

      if (!ttsSupported) {
        setSpeakingMsgId(null);
        isProcessingRef.current = false;
        if (resumeAfter) resumeContinuousListening();
        return;
      }

      const voices = availableVoices.length ? availableVoices : window.speechSynthesis.getVoices?.() || [];
      const { voice: matchedVoice, matchedGender } = pickPreferredVoice(
        voices,
        useHindiVoice,
        targetLang,
        voiceGender,
        selectedVoiceUri
      );

      const useHindiPhonetics = Boolean(
        isHinglish && matchedVoice && (matchedVoice.lang || "").toLowerCase().startsWith("hi")
      );
      const spokenText = cleanTextForSpeech(text, { isHindi: isDevanagari, useHindiPhonetics });
      if (!spokenText) {
        setSpeakingMsgId(null);
        isProcessingRef.current = false;
        if (resumeAfter) resumeContinuousListening();
        return;
      }

      const utter = new SpeechSynthesisUtterance(spokenText);
      utter.lang = useHindiVoice ? "hi-IN" : matchedVoice?.lang || "en-IN";
      utter.rate = 1.08;

      if (matchedVoice) {
        utter.voice = matchedVoice;
        utter.lang = matchedVoice.lang || utter.lang;
      }

      if (voiceGender === "male") {
        utter.pitch = matchedGender ? 0.96 : 0.78;
      } else {
        utter.pitch = matchedGender ? 1.04 : 1.12;
      }

      let utterDone = false;
      const finishUtterance = () => {
        if (utterDone || mySeq !== speechSeqRef.current) return;
        utterDone = true;
        clearSpeechWatchdogs();
        setSpeakingMsgId((cur) => (cur === msgId ? null : cur));
        isProcessingRef.current = false;
        if (resumeAfter && voiceActiveRef.current) {
          resumeContinuousListening();
        }
      };

      utter.onstart = () => {
        if (mySeq !== speechSeqRef.current) return;
        setSpeakingMsgId(msgId);
      };
      utter.onend = finishUtterance;
      utter.onerror = finishUtterance;

      setSpeakingMsgId(msgId);

      // Keep Chrome speechSynthesis awake on longer answers & prevent deadlocked mic if onend is dropped
      speechKeepAliveRef.current = window.setInterval(() => {
        if (mySeq !== speechSeqRef.current || utterDone) {
          clearSpeechWatchdogs();
          return;
        }
        try {
          if (window.speechSynthesis.paused) {
            window.speechSynthesis.resume();
          }
        } catch {
          // ignore resume errors
        }
      }, 3200);

      const watchdogMs = Math.max(10000, Math.min(60000, spokenText.length * 140));
      speechTimeoutRef.current = window.setTimeout(() => {
        if (mySeq !== speechSeqRef.current || utterDone) return;
        try {
          window.speechSynthesis.cancel();
        } catch {
          // ignore
        }
        finishUtterance();
      }, watchdogMs);

      // Small delay after speechSynthesis.cancel() avoids Chrome dropping the next utterance
      speechDelayRef.current = window.setTimeout(() => {
        if (mySeq !== speechSeqRef.current || utterDone) return;
        try {
          window.speechSynthesis.speak(utter);
        } catch {
          finishUtterance();
        }
      }, 40);
    },
    [
      ttsSupported,
      useNeuralVoice,
      voiceGender,
      selectedVoiceUri,
      availableVoices,
      stopAudioPlayback,
      clearSpeechWatchdogs,
      resumeContinuousListening
    ]
  );

  useEffect(() => {
    return () => {
      voiceActiveRef.current = false;
      clearVoiceTimers();
      try {
        recognitionRef.current?.abort?.();
      } catch {
        // ignore cleanup error
      }
      const nativeSpeech = getNativeSpeechPlugin();
      if (nativeSpeech?.stopListening) {
        nativeSpeech.stopListening().catch(() => {});
      }
      clearNativeSpeechListeners();
      stopAudioPlayback();
    };
  }, [clearVoiceTimers, clearNativeSpeechListeners, getNativeSpeechPlugin, stopAudioPlayback]);

  const scrollToBottom = useCallback(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages, sending, scrollToBottom]);

  const handleVoiceCommand = useCallback(
    (q, { fromVoice = false } = {}) => {
      const ql = q.toLowerCase().trim();
      if (
        ["stop voice", "stop listening", "turn off voice", "voice band karo", "band karo", "mic off", "chup ho jao"].some(
          (cmd) => ql === cmd || ql.includes(cmd)
        )
      ) {
        stopVoiceAssistant();
        setMessages((prev) => [
          ...prev,
          { id: `u-${Date.now()}`, sender: "user", text: q, viaVoice: fromVoice },
          { id: `b-${Date.now() + 1}`, sender: "bot", animate: true, text: "Voice Assistant stopped. Tap Speak or Voice Mode whenever you want to talk again." }
        ]);
        return true;
      }

      if (["clear chat", "new chat", "chat clear karo", "naya chat"].some((cmd) => ql === cmd)) {
        stopSpeaking();
        setActiveSessionId(`s-${Date.now()}`);
        setMessages([makeWelcomeMessage()]);
        setShowHistory(false);
        if (fromVoice && voiceActiveRef.current) {
          resumeContinuousListening();
        }
        return true;
      }

      if (["open portfolio", "go to portfolio", "open dashboard", "go to dashboard", "portfolio kholo"].some((cmd) => ql.includes(cmd))) {
        stopVoiceAssistant();
        navigate("/");
        return true;
      }

      if (["speak in hindi", "hindi mein bolo", "hindi mein baat karo", "hindi mein answer do"].some((cmd) => ql.includes(cmd))) {
        setVoiceLang("hi-IN");
        voiceLangRef.current = "hi-IN";
        const id = `b-${Date.now()}`;
        const reply = "ठीक है, अब मैं हिंदी में सुन रहा हूँ और जवाब दूंगा। बोलिए क्या जानना चाहते हैं?";
        setMessages((prev) => [
          ...prev,
          { id: `u-${Date.now() - 1}`, sender: "user", text: q, viaVoice: fromVoice },
          { id, sender: "bot", animate: true, text: reply }
        ]);
        if (fromVoice || autoSpeak || voiceActiveRef.current) {
          speakMessage(reply, id, { resumeAfter: voiceActiveRef.current && continuousLoopRef.current });
        }
        return true;
      }

      if (["speak in hinglish", "hinglish mein bolo", "hinglish mein baat karo", "hinglish mein answer do"].some((cmd) => ql.includes(cmd))) {
        setVoiceLang("en-IN");
        voiceLangRef.current = "en-IN";
        const id = `b-${Date.now()}`;
        const reply = "Theek hai, ab main aapki baat Hinglish aur English mein samajh kar Hinglish mein jawab dunga.";
        setMessages((prev) => [
          ...prev,
          { id: `u-${Date.now() - 1}`, sender: "user", text: q, viaVoice: fromVoice },
          { id, sender: "bot", animate: true, text: reply }
        ]);
        if (fromVoice || autoSpeak || voiceActiveRef.current) {
          speakMessage(reply, id, { resumeAfter: voiceActiveRef.current && continuousLoopRef.current });
        }
        return true;
      }

      if (["speak in english", "english mein bolo", "english mein baat karo"].some((cmd) => ql.includes(cmd))) {
        setVoiceLang("en-IN");
        voiceLangRef.current = "en-IN";
        const id = `b-${Date.now()}`;
        const reply = "Sure! Switched to English voice mode. Go ahead with your question.";
        setMessages((prev) => [
          ...prev,
          { id: `u-${Date.now() - 1}`, sender: "user", text: q, viaVoice: fromVoice },
          { id, sender: "bot", animate: true, text: reply }
        ]);
        if (fromVoice || autoSpeak || voiceActiveRef.current) {
          speakMessage(reply, id, { resumeAfter: voiceActiveRef.current && continuousLoopRef.current });
        }
        return true;
      }

      return false;
    },
    [stopVoiceAssistant, stopSpeaking, makeWelcomeMessage, resumeContinuousListening, navigate, autoSpeak, speakMessage]
  );

  const sendQuestion = useCallback(
    async (text, { fromVoice = false } = {}) => {
      const q = (text ?? input).trim();
      if (!q || sendingRef.current) {
        if (fromVoice && voiceActiveRef.current && !sendingRef.current) {
          resumeContinuousListening();
        }
        return;
      }
      if (!text || fromVoice) setInput("");
      setLiveTranscript("");

      if (handleVoiceCommand(q, { fromVoice })) {
        return;
      }

      if (!fromVoice) {
        if (voiceActiveRef.current) {
          isProcessingRef.current = true;
          clearVoiceTimers();
          try {
            recognitionRef.current?.abort?.();
          } catch {
            // ignore
          }
          setListening(false);
        }
        stopAudioPlayback();
        setSpeakingMsgId(null);
      } else {
        isProcessingRef.current = true;
        playVoiceCue("send");
      }

      const recentHistory = messagesRef.current
        .filter((m) => !m.isWelcome)
        .slice(-12)
        .map((m) => ({
          sender: m.sender,
          text: m.text,
          ...(m.sender === "bot" && Array.isArray(m.data) && m.data.length > 0
            ? { rows: m.data.slice(0, 25), total_rows: m.data.length }
            : {})
        }));

      const userMsg = { id: `u-${Date.now()}`, sender: "user", text: q, viaVoice: fromVoice };
      setMessages((prev) => [...prev, userMsg]);
      sendingRef.current = true;
      setSending(true);

      try {
        const res = await api.chat(q, recentHistory);
        const botId = `b-${Date.now()}`;
        const speechOutput = res.speech_text || res.answer;
        setMessages((prev) => [
          ...prev,
          {
            id: botId,
            sender: "bot",
            animate: true,
            userQuestion: q,
            text: res.answer,
            speechText: speechOutput,
            detectedLang: res.detected_language || null,
            data: res.data || [],
            columns: res.columns || [],
            latencyMs: res.latency_ms
          }
        ]);
        if (fromVoice || autoSpeak || voiceActiveRef.current) {
          speakMessage(speechOutput, botId, {
            resumeAfter: voiceActiveRef.current && continuousLoopRef.current,
            langHint: res.detected_language || null
          });
        } else {
          isProcessingRef.current = false;
        }
      } catch (err) {
        const errMsg = err.message || "Error contacting portfolio AI.";
        const errId = `e-${Date.now()}`;
        setMessages((prev) => [
          ...prev,
          {
            id: errId,
            sender: "bot",
            animate: true,
            text: errMsg
          }
        ]);
        if (fromVoice || autoSpeak || voiceActiveRef.current) {
          speakMessage(errMsg, errId, { resumeAfter: voiceActiveRef.current && continuousLoopRef.current });
        } else {
          isProcessingRef.current = false;
        }
      } finally {
        sendingRef.current = false;
        setSending(false);
        if (!voiceActiveRef.current) {
          window.setTimeout(() => inputRef.current?.focus(), 20);
        }
      }
    },
    [input, handleVoiceCommand, autoSpeak, speakMessage, stopAudioPlayback, clearVoiceTimers, resumeContinuousListening]
  );

  const startListeningCycle = useCallback(async () => {
    if (!speechSupported || !voiceActiveRef.current || isProcessingRef.current) return;
    clearVoiceTimers();
    commitVoiceNowRef.current = null;
    try {
      recognitionRef.current?.abort?.();
    } catch {
      // ignore prior abort error
    }

    const activeLang = voiceLangRef.current;
    const nativeSpeech = isNativeApp() ? getNativeSpeechPlugin() : null;
    if (nativeSpeech?.startListening) {
      await clearNativeSpeechListeners();
      let latestNativeText = "";
      let committedNative = false;

      const commitNativeQuestion = (rawText) => {
        if (committedNative) return;
        const spoken = String(rawText || latestNativeText || "").trim();
        if (!spoken) return;
        committedNative = true;
        commitVoiceNowRef.current = null;
        clearVoiceTimers();
        isProcessingRef.current = true;
        setListening(false);
        clearNativeSpeechListeners();
        nativeSpeech.stopListening?.().catch(() => {});
        setLiveTranscript("");
        setInput("");
        sendQuestion(spoken, { fromVoice: true });
      };
      commitVoiceNowRef.current = () => commitNativeQuestion(latestNativeText);

      try {
        const handles = await Promise.all([
          nativeSpeech.addListener("speechReady", () => {
            if (voiceActiveRef.current && !committedNative) {
              consecutiveVoiceErrsRef.current = 0;
              setListening(true);
              playVoiceCue("listen");
            }
          }),
          nativeSpeech.addListener("speechPartial", (ev) => {
            if (!voiceActiveRef.current || committedNative) return;
            const txt = String(ev?.text || "").trim();
            if (txt) {
              consecutiveVoiceErrsRef.current = 0;
              latestNativeText = txt;
              setLiveTranscript(txt);
              setInput(txt);
            }
          }),
          nativeSpeech.addListener("speechResult", (ev) => {
            if (!voiceActiveRef.current || committedNative) return;
            const txt = String(ev?.text || latestNativeText || "").trim();
            if (txt) {
              commitNativeQuestion(txt);
            } else {
              setListening(false);
              clearNativeSpeechListeners();
              if (voiceActiveRef.current && !isProcessingRef.current && continuousLoopRef.current) {
                restartTimerRef.current = window.setTimeout(() => {
                  startListeningCycleRef.current?.();
                }, 300);
              }
            }
          }),
          nativeSpeech.addListener("speechError", (ev) => {
            setListening(false);
            clearNativeSpeechListeners();
            const errType = ev?.error || "";
            if (errType === "not-allowed") {
              stopVoiceAssistant();
              setVoiceHint(ev?.message || "Microphone permission denied. Allow mic access in Android Settings.");
              return;
            }
            if (errType === "service-unavailable") {
              stopVoiceAssistant();
              setVoiceHint(ev?.message || "Google Speech service is unavailable on this phone.");
              return;
            }
            if (errType !== "no-speech" && errType !== "aborted") {
              setVoiceHint(ev?.message || `Voice error: ${errType}`);
            }
            if (voiceActiveRef.current && !isProcessingRef.current && !committedNative && continuousLoopRef.current) {
              restartTimerRef.current = window.setTimeout(() => {
                startListeningCycleRef.current?.();
              }, 400);
            }
          }),
          nativeSpeech.addListener("speechEnd", () => {
            setListening(false);
          })
        ]);
        nativeSpeechListenersRef.current = handles.filter(Boolean);
        setListening(true);
        await nativeSpeech.startListening({ lang: activeLang });
      } catch (err) {
        setListening(false);
        await clearNativeSpeechListeners();
        stopVoiceAssistant();
        setVoiceHint(err?.message || "Unable to start Android voice recognition.");
      }
      return;
    }

    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      setListening(false);
      setVoiceHint("Voice input requires Chrome/Edge on localhost or HTTPS.");
      return;
    }
    const recognition = new SpeechRec();
    recognition.lang = activeLang;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    recognition.continuous = true;

    let finalTranscript = "";
    let latestCombined = "";
    let committed = false;
    let fatalError = false;
    let sawNetworkError = false;

    const commitSpokenQuestion = () => {
      if (committed) return;
      const spoken = latestCombined.trim();
      if (!spoken) return;
      committed = true;
      commitVoiceNowRef.current = null;
      clearVoiceTimers();
      isProcessingRef.current = true;
      setListening(false);
      setSpeechActive(false);
      try {
        recognition.stop();
      } catch {
        // ignore stop error
      }
      setLiveTranscript("");
      setInput("");
      sendQuestion(spoken, { fromVoice: true });
    };
    commitVoiceNowRef.current = commitSpokenQuestion;

    recognition.onstart = () => {
      if (voiceActiveRef.current) {
        consecutiveVoiceErrsRef.current = 0;
        setVoiceHint("");
        setListening(true);
        setSpeechActive(false);
        playVoiceCue("listen");
      }
    };

    recognition.onspeechstart = () => {
      if (voiceActiveRef.current && !committed) {
        setSpeechActive(true);
      }
    };

    recognition.onresult = (event) => {
      if (!voiceActiveRef.current || committed) return;
      consecutiveVoiceErrsRef.current = 0;
      setSpeechActive(true);
      let interim = "";
      finalTranscript = "";
      for (let i = 0; i < event.results.length; i += 1) {
        const t = event.results[i][0].transcript;
        if (event.results[i].isFinal) {
          finalTranscript += `${t} `;
        } else {
          interim += t;
        }
      }
      latestCombined = `${finalTranscript}${interim}`.trim();
      setLiveTranscript(latestCombined);
      setInput(latestCombined);

      if (silenceTimerRef.current) {
        window.clearTimeout(silenceTimerRef.current);
      }
      if (latestCombined) {
        const hasOnlyFinal = Boolean(finalTranscript.trim()) && !interim.trim();
        silenceTimerRef.current = window.setTimeout(commitSpokenQuestion, hasOnlyFinal ? 380 : 900);
      }
    };

    recognition.onspeechend = () => {
      setSpeechActive(false);
      if (!committed && latestCombined.trim() && voiceActiveRef.current) {
        if (silenceTimerRef.current) window.clearTimeout(silenceTimerRef.current);
        silenceTimerRef.current = window.setTimeout(commitSpokenQuestion, 280);
      }
    };

    recognition.onerror = (event) => {
      setListening(false);
      setSpeechActive(false);
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        fatalError = true;
        setVoiceHint(
          typeof window !== "undefined" && !window.isSecureContext
            ? "Browser mic requires http://localhost:5173 or HTTPS (port 5174). Allow mic permission and try again."
            : "Microphone permission denied. Please allow mic access in your browser."
        );
      } else if (event.error === "audio-capture") {
        fatalError = true;
        setVoiceHint("No microphone detected on this device. Connect a mic and try again.");
      } else if (event.error === "network") {
        sawNetworkError = true;
        consecutiveVoiceErrsRef.current += 1;
        if (consecutiveVoiceErrsRef.current >= 3) {
          fatalError = true;
          setVoiceHint("Speech recognition network unavailable. Check internet connection and try again.");
        } else {
          setVoiceHint("Reconnecting voice recognition...");
        }
      } else if (event.error !== "no-speech" && event.error !== "aborted") {
        setVoiceHint(`Voice error: ${event.error}`);
      }
    };

    recognition.onend = () => {
      setListening(false);
      setSpeechActive(false);
      commitVoiceNowRef.current = null;
      if (silenceTimerRef.current) {
        window.clearTimeout(silenceTimerRef.current);
        silenceTimerRef.current = null;
      }
      if (!committed && latestCombined.trim() && voiceActiveRef.current && !isProcessingRef.current) {
        commitSpokenQuestion();
        return;
      }
      if (fatalError) {
        stopVoiceAssistant();
        return;
      }
      // Stay continuously ON until user turns Voice Assistant off
      if (voiceActiveRef.current && !isProcessingRef.current && continuousLoopRef.current) {
        const delayMs = sawNetworkError ? Math.min(2400, consecutiveVoiceErrsRef.current * 800) : 120;
        restartTimerRef.current = window.setTimeout(() => {
          startListeningCycleRef.current?.();
        }, delayMs);
      }
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
    } catch {
      setListening(false);
      if (voiceActiveRef.current && !isProcessingRef.current && continuousLoopRef.current) {
        restartTimerRef.current = window.setTimeout(() => {
          startListeningCycleRef.current?.();
        }, 450);
      }
    }
  }, [speechSupported, clearVoiceTimers, clearNativeSpeechListeners, getNativeSpeechPlugin, sendQuestion, stopVoiceAssistant]);

  useEffect(() => {
    startListeningCycleRef.current = startListeningCycle;
  }, [startListeningCycle]);

  const toggleListening = useCallback(() => {
    if (!speechSupported) {
      setVoiceHint(
        typeof window !== "undefined" && !window.isSecureContext
          ? "Voice input requires http://localhost:5173 or HTTPS (port 5174)."
          : "Voice input requires Chrome/Edge on localhost or HTTPS."
      );
      return;
    }
    if (voiceActiveRef.current) {
      stopVoiceAssistant();
      return;
    }

    stopSpeaking();
    consecutiveVoiceErrsRef.current = 0;
    setLiveTranscript("");
    setVoiceHint("");
    voiceActiveRef.current = true;
    setVoiceAssistantActive(true);
    setAutoSpeak(true);
    isProcessingRef.current = false;
    startListeningCycle();
  }, [speechSupported, stopVoiceAssistant, stopSpeaking, startListeningCycle]);

  const switchVoiceLang = useCallback(
    (nextLang) => {
      setVoiceLang(nextLang);
      voiceLangRef.current = nextLang;
      if (voiceActiveRef.current && !isProcessingRef.current && !sendingRef.current) {
        clearVoiceTimers();
        try {
          recognitionRef.current?.abort?.();
        } catch {
          // ignore
        }
        restartTimerRef.current = window.setTimeout(() => {
          startListeningCycleRef.current?.();
        }, 140);
      }
    },
    [clearVoiceTimers]
  );

  const handleVoiceOrbClick = useCallback(() => {
    if (!voiceActiveRef.current) return;
    if (speakingMsgId || preparingVoice) {
      stopSpeaking({ resumeVoice: true });
      return;
    }
    if (sendingRef.current) return;
    if (listening && liveTranscript.trim()) {
      commitVoiceNowRef.current?.();
      return;
    }
    if (!listening && speechSupported) {
      consecutiveVoiceErrsRef.current = 0;
      setVoiceHint("");
      isProcessingRef.current = false;
      startListeningCycle();
    }
  }, [speakingMsgId, preparingVoice, stopSpeaking, listening, liveTranscript, speechSupported, startListeningCycle]);

  // Support launching a prompt from Dashboard shortcut cards
  useEffect(() => {
    const incoming = location.state?.initialPrompt;
    if (incoming && consumedPromptRef.current !== incoming) {
      consumedPromptRef.current = incoming;
      navigate(location.pathname, { replace: true, state: {} });
      sendQuestion(incoming);
    }
  }, [location, navigate, sendQuestion]);

  return (
    <div className="flex flex-col h-[calc(100dvh-7.25rem)] bg-white border border-slate-200 rounded-2xl shadow-sm overflow-hidden select-none">
      {/* Chat Header */}
      <div className={`relative overflow-hidden px-3.5 sm:px-4 py-2.5 sm:py-3 border-b border-slate-200 ${theme.heroClass} text-white flex flex-col lg:flex-row lg:items-center lg:justify-between gap-2`}>
        {fx3d && (
          <Suspense fallback={null}>
            <Scene3DBackdrop variant="hero" className="opacity-75" />
          </Suspense>
        )}
        <div className="relative z-10 flex items-center gap-2.5 sm:gap-3 min-w-0">
          <div className={`h-9 w-9 sm:h-10 sm:w-10 rounded-full p-[2px] ${theme.avatarClass} shadow-sm shrink-0 overflow-hidden`}>
            <img
              src="/saurav-photo.jpg"
              alt={profile.name}
              className="w-full h-full rounded-full object-cover object-top bg-white"
            />
          </div>
          <div className="hidden lg:block shrink-0">
            <Suspense fallback={<div className="w-10 h-10 rounded-full bg-cyan-400/20 animate-pulse" />}>
              <AiOrb3D state={aiOrbState} size={42} />
            </Suspense>
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className="font-bold text-sm truncate">{profile.name} • {botName}</span>
              <span
                className={`w-2 h-2 rounded-full shrink-0 ${
                  aiOrbState === "listening"
                    ? "bg-emerald-400 animate-ping"
                    : aiOrbState === "thinking"
                    ? "bg-purple-400 animate-pulse"
                    : aiOrbState === "speaking"
                    ? "bg-amber-400 animate-pulse"
                    : "bg-emerald-400 animate-pulse"
                }`}
              />
            </div>
            <div className="text-[11px] text-slate-300 truncate">
              {aiOrbState === "listening"
                ? "Voice Listening Live..."
                : aiOrbState === "thinking"
                ? "Searching Saurav's Portfolio..."
                : aiOrbState === "speaking"
                ? "Speaking Live Response..."
                : "AI Portfolio Assistant • English & Hinglish"}
            </div>
          </div>
        </div>
        <div className="relative z-10 flex items-center gap-1.5 sm:gap-2 flex-wrap justify-start lg:justify-end">
          {audioTtsSupported && (
            <>
              {/* Male / Female Voice Selector */}
              <div className="inline-flex items-center rounded-full bg-white/10 border border-white/15 p-0.5 text-[10px] font-semibold">
                <button
                  type="button"
                  onClick={() => {
                    setVoiceGender("male");
                    setSelectedVoiceUri("auto");
                  }}
                  className={`px-2 py-0.5 rounded-full transition ${
                    voiceGender === "male" ? "bg-blue-500 text-white shadow-xs" : "text-slate-300 hover:text-white"
                  }`}
                >
                  Male
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setVoiceGender("female");
                    setSelectedVoiceUri("auto");
                  }}
                  className={`px-2 py-0.5 rounded-full transition ${
                    voiceGender === "female" ? "bg-teal-500 text-slate-950 shadow-xs" : "text-slate-300 hover:text-white"
                  }`}
                >
                  Female
                </button>
              </div>

              <button
                type="button"
                onClick={() => setUseNeuralVoice((v) => !v)}
                title="Switch between Natural AI Voice and Basic Browser Voice"
                className={`hidden sm:inline-flex items-center gap-1 text-[10px] px-2 py-1 rounded-full font-semibold border transition ${
                  useNeuralVoice
                    ? "bg-blue-500/25 border-blue-400/50 text-blue-100"
                    : "bg-white/10 border-white/15 text-slate-300"
                }`}
              >
                {useNeuralVoice ? "AI Voice" : "Basic"}
              </button>

              {availableVoices.length > 0 && !useNeuralVoice && (
                <select
                  value={selectedVoiceUri}
                  onChange={(e) => setSelectedVoiceUri(e.target.value)}
                  aria-label="Select speaker voice"
                  title="Choose specific browser voice"
                  className="hidden md:block max-w-[140px] text-[10px] rounded-full bg-white/10 border border-white/15 text-slate-200 px-2.5 py-1 focus:outline-none truncate"
                >
                  <option value="auto" className="text-slate-900">
                    Auto ({voiceGender === "male" ? "Male" : "Female"})
                  </option>
                  {availableVoices.map((v) => (
                    <option key={v.voiceURI} value={v.voiceURI} className="text-slate-900">
                      {v.name.replace(/Microsoft |Google |Online \(Natural\) - /g, "")}
                    </option>
                  ))}
                </select>
              )}

              <button
                type="button"
                onClick={() => {
                  if (autoSpeak) stopSpeaking();
                  setAutoSpeak((v) => !v);
                }}
                title={autoSpeak ? "Mute auto voice replies" : "Speak all bot replies aloud"}
                className={`inline-flex items-center gap-1 text-[11px] px-2.5 py-1 rounded-full font-semibold transition border ${
                  autoSpeak
                    ? "bg-teal-500/20 border-teal-400/50 text-teal-200"
                    : "bg-white/10 border-white/15 text-slate-300 hover:bg-white/15"
                }`}
              >
                {autoSpeak ? <Volume2 className="w-3.5 h-3.5" /> : <VolumeX className="w-3.5 h-3.5" />}
                <span className="hidden sm:inline">{autoSpeak ? "Voice On" : "Voice Off"}</span>
              </button>
            </>
          )}
          <button
            type="button"
            onClick={() => setShowHistory((v) => !v)}
            title="View recent chats saved on this device"
            className={`inline-flex items-center gap-1 text-[11px] px-2.5 py-1 rounded-full border font-semibold transition ${
              showHistory
                ? "bg-teal-500/25 border-teal-400/50 text-teal-100"
                : "bg-white/10 hover:bg-white/20 border-white/15 text-slate-200"
            }`}
          >
            <History className="w-3 h-3" />
            <span className="hidden sm:inline">History</span>
            {sessions.length > 0 && (
              <span className="px-1.5 py-0 rounded-full bg-white/20 text-[10px]">{sessions.length}</span>
            )}
          </button>

          <button
            type="button"
            onClick={() => {
              stopSpeaking();
              const newId = `s-${Date.now()}`;
              setActiveSessionId(newId);
              setMessages([makeWelcomeMessage()]);
              setShowHistory(false);
            }}
            title="Start a new chat thread"
            className="inline-flex items-center gap-1 text-[11px] px-2.5 py-1 rounded-full bg-white/10 hover:bg-white/20 border border-white/15 text-slate-200 font-semibold transition"
          >
            <MessageSquarePlus className="w-3 h-3" />
            <span className="hidden sm:inline">New Chat</span>
          </button>

          <span className="hidden lg:inline-flex text-[11px] px-2.5 py-1 rounded-full bg-white/10 border border-white/15 text-teal-200 font-semibold">
            Portfolio AI
          </span>
        </div>
      </div>

      {/* Collapsible Active-Tab History Drawer (Private — Not Saved to localStorage) */}
      {showHistory && (
        <div className="border-b border-slate-200 bg-white px-4 py-3 space-y-2.5 shadow-xs">
          <div className="flex items-center justify-between gap-2">
            <div>
              <div className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
                <History className="w-3.5 h-3.5 text-blue-600" />
                Active Tab History (Private Session)
              </div>
              <div className="text-[10px] text-slate-400">
                Not saved to browser storage — automatically clears when tab closes or reloads
              </div>
            </div>
            <div className="flex items-center gap-2">
              {sessions.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    stopSpeaking();
                    const newId = `s-${Date.now()}`;
                    setSessions([]);
                    setActiveSessionId(newId);
                    setMessages([makeWelcomeMessage()]);
                    setShowHistory(false);
                  }}
                  className="text-[11px] font-semibold text-rose-600 hover:text-rose-700 px-2 py-1 rounded-lg hover:bg-rose-50 transition"
                >
                  Clear All
                </button>
              )}
              <button
                type="button"
                onClick={() => setShowHistory(false)}
                className="p-1 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100"
                aria-label="Close history"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {sessions.length === 0 ? (
            <div className="text-xs text-slate-400 py-2">No active chats in this tab yet. Ask a question to start.</div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 max-h-48 overflow-y-auto pr-1">
              {sessions.map((sess) => {
                const isActive = sess.id === activeSessionId;
                const msgCount = (sess.messages || []).filter((m) => m.sender === "user").length;
                return (
                  <div
                    key={sess.id}
                    onClick={() => {
                      stopSpeaking();
                      setActiveSessionId(sess.id);
                      setMessages(sanitizeMessagesForStorage(sess.messages));
                      setShowHistory(false);
                    }}
                    className={`group flex items-center justify-between gap-2 px-3 py-2 rounded-xl border text-left cursor-pointer transition ${
                      isActive
                        ? "bg-blue-50 border-blue-300 text-blue-900"
                        : "bg-slate-50 hover:bg-slate-100 border-slate-200 text-slate-700"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-semibold truncate">{sess.title}</div>
                      <div className="text-[10px] text-slate-400">
                        {msgCount} {msgCount === 1 ? "question" : "questions"} •{" "}
                        {new Date(sess.updatedAt).toLocaleDateString()}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        const remaining = sessions.filter((s) => s.id !== sess.id);
                        setSessions(remaining);
                        if (sess.id === activeSessionId) {
                          const fallback = remaining[0];
                          if (fallback) {
                            setActiveSessionId(fallback.id);
                            setMessages(sanitizeMessagesForStorage(fallback.messages));
                          } else {
                            const newId = `s-${Date.now()}`;
                            setActiveSessionId(newId);
                            setMessages([makeWelcomeMessage()]);
                          }
                        }
                      }}
                      title="Delete session"
                      className="p-1 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 shrink-0"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Messages Feed + Ambient 3D WebGL Neural Backdrop */}
      <div className="relative flex-1 min-h-0 flex flex-col overflow-hidden erp-chat-feed bg-gradient-to-b from-slate-50/75 via-white to-indigo-50/35">
        {fx3d && (
          <Suspense fallback={null}>
            <Scene3DBackdrop variant="chat" className="z-0 opacity-90" />
          </Suspense>
        )}
        <div className="relative z-10 flex-1 overflow-y-auto p-3 sm:p-5 space-y-4 scroll-smooth">
          {messages.map((msg) => {
            const isUser = msg.sender === "user";
            const hasData = !isUser && msg.data && msg.data.length > 0;

            return (
              <div key={msg.id} className={`flex items-start gap-2.5 animate-3d-enter ${isUser ? "justify-end" : "justify-start"}`}>
                {!isUser && (
                  <div className={`hidden sm:flex h-8 w-8 shrink-0 rounded-xl ${theme.avatarClass} items-center justify-center shadow-xs mt-0.5 depth-layer-sm`}>
                    <Sparkles className="w-4 h-4" />
                  </div>
                )}

                <div
                  className={`max-w-[92%] sm:max-w-[82%] rounded-2xl shadow-md transition-all duration-200 ${
                    isUser
                      ? `${theme.userBubbleClass} px-4 py-2.5`
                      : "bg-white text-slate-800 border border-slate-200/90 px-4 py-3 rounded-tl-sm"
                  }`}
                >
                {!isUser && (
                  <div className="flex items-center justify-between gap-3 mb-1.5 pb-1.5 border-b border-slate-100">
                    <div className="flex items-center gap-1.5">
                      <span className="text-[11px] font-bold text-slate-700">{botName}</span>
                      <span
                        className={`text-[10px] px-2 py-0.5 rounded-full font-semibold inline-flex items-center gap-1 ${
                          hasData
                            ? theme.insightBadgeClass
                            : "bg-slate-100 text-slate-600 border border-slate-200"
                        }`}
                      >
                        {hasData ? <BarChart3 className="w-2.5 h-2.5" /> : <MessageSquareText className="w-2.5 h-2.5" />}
                        {hasData ? "Portfolio Breakdown" : "Assistant"}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      {audioTtsSupported && (
                        <button
                          type="button"
                          onClick={() =>
                            speakingMsgId === msg.id
                              ? stopSpeaking({ resumeVoice: voiceAssistantActive })
                              : speakMessage(msg.speechText || msg.text, msg.id, {
                                  resumeAfter: voiceAssistantActive,
                                  langHint: msg.detectedLang || null
                                })
                          }
                          title={speakingMsgId === msg.id ? "Stop speaking" : "Listen to reply"}
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold transition ${
                            speakingMsgId === msg.id
                              ? "bg-rose-50 text-rose-600 border border-rose-200"
                              : "bg-slate-100 text-slate-600 hover:bg-blue-50 hover:text-blue-700"
                          }`}
                        >
                          {speakingMsgId === msg.id ? (
                            <>
                              <Square className="w-2.5 h-2.5 fill-current" />
                              Stop
                            </>
                          ) : (
                            <>
                              <Volume2 className="w-3 h-3" />
                              Listen
                            </>
                          )}
                        </button>
                      )}
                    </div>
                  </div>
                )}

                {isUser ? (
                  <div className="whitespace-pre-wrap leading-relaxed text-sm">{msg.text}</div>
                ) : (
                  <BotBubbleContent msg={msg} onProgress={scrollToBottom} />
                )}

                {/* Interactive 3D Neural Core Banner + Starter Cards inside first welcome */}
                {msg.isWelcome && messages.length === 1 && fx3d && (
                  <div className={`mt-3 rounded-2xl ${theme.heroClass} text-white px-4 py-3 flex items-center gap-3.5 shadow-md overflow-hidden relative`}>
                    <div className="animate-3d-float shrink-0">
                      <Suspense fallback={<div className="w-16 h-16 rounded-full bg-cyan-400/20 animate-pulse" />}>
                        <AiOrb3D state={aiOrbState} size={66} />
                      </Suspense>
                    </div>
                    <div className="min-w-0 space-y-0.5">
                      <div className="text-[10px] font-extrabold uppercase tracking-wider text-cyan-200 flex items-center gap-1.5">
                        <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                        3D AI Neural Engine Active
                      </div>
                      <div className="text-xs sm:text-sm font-bold text-white truncate">
                        {botName} — {profile.name} Portfolio Ready
                      </div>
                      <div className="text-[11px] text-slate-200/90">
                        Explore projects &amp; skills below or tap Speak for live 3D voice mode
                      </div>
                    </div>
                  </div>
                )}

                {msg.isWelcome && messages.length === 1 && visibleStarterCards.length > 0 && (
                  <div className="mt-3 pt-3 border-t border-slate-100 grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    {visibleStarterCards.map((card) => (
                      <Tilt3DCard
                        key={card.title}
                        maxTilt={7}
                        scale={1.025}
                        glowColor="rgba(99, 102, 241, 0.16)"
                        className="rounded-xl h-full"
                      >
                        <button
                          type="button"
                          onClick={() => sendQuestion(card.prompt)}
                          className={`w-full h-full text-left rounded-xl border bg-gradient-to-br p-3 hover:shadow-md transition-all duration-200 active:scale-[0.99] ${card.accent}`}
                        >
                          <div className="text-xs font-bold depth-layer-sm">{card.title}</div>
                          <div className="text-[11px] opacity-80">{card.subtitle}</div>
                        </button>
                      </Tilt3DCard>
                    ))}
                  </div>
                )}
              </div>

              {isUser && (
                <div className="hidden sm:flex h-8 w-8 shrink-0 rounded-xl bg-slate-200 text-slate-600 items-center justify-center mt-0.5 depth-layer-sm">
                  <User className="w-4 h-4" />
                </div>
              )}
            </div>
          );
        })}

        {sending && (
          <div className="flex items-start gap-2.5 justify-start animate-3d-enter">
            {fx3d ? (
              <Suspense fallback={<div className="w-8 h-8 rounded-full bg-purple-400/20 animate-pulse shrink-0" />}>
                <AiOrb3D state="thinking" size={34} />
              </Suspense>
            ) : (
              <div className={`hidden sm:flex h-8 w-8 shrink-0 rounded-xl ${theme.avatarClass} items-center justify-center shadow-xs`}>
                <Sparkles className="w-4 h-4 animate-pulse" />
              </div>
            )}
            <div className="bg-white border border-slate-200 rounded-2xl rounded-tl-sm px-4 py-3 text-xs text-slate-500 flex items-center gap-2 shadow-md">
              <span className="text-[11px] font-medium text-slate-500">Analyzing</span>
              <span className="w-1.5 h-1.5 rounded-full bg-teal-500 animate-bounce [animation-delay:-0.3s]" />
              <span className="w-1.5 h-1.5 rounded-full bg-blue-500 animate-bounce [animation-delay:-0.15s]" />
              <span className="w-1.5 h-1.5 rounded-full bg-indigo-500 animate-bounce" />
            </div>
          </div>
        )}
        <div ref={bottomRef} />
        </div>
      </div>

      {/* Category Filter + Horizontally Scrollable Quick Prompt Chips */}
      <div className="bg-white border-t border-slate-100">
        <div className="px-3 pt-2 pb-1 flex items-center gap-1.5 overflow-x-auto no-scrollbar">
          <button
            type="button"
            onClick={() => setPromptCat("all")}
            className={`shrink-0 px-2.5 py-0.5 rounded-full text-[11px] font-semibold transition ${
              promptCat === "all"
                ? theme.navActiveClass
                : "bg-slate-100 text-slate-600 hover:bg-slate-200"
            }`}
          >
            All ({visibleQuickPrompts.length})
          </button>
          {visiblePromptCategories.map((cat) => (
            <button
              key={cat.id}
              type="button"
              onClick={() => setPromptCat(cat.id)}
              className={`shrink-0 px-2.5 py-0.5 rounded-full text-[11px] font-semibold transition ${
                promptCat === cat.id
                  ? theme.pillActiveClass
                  : "bg-slate-100 text-slate-600 hover:bg-slate-200"
              }`}
            >
              {cat.label}
            </button>
          ))}
        </div>

        <div className="px-3 pt-1 pb-1.5 flex items-center gap-1.5">
          {promptOverflow.left && (
            <button
              type="button"
              onClick={() => scrollPromptsBy(-260)}
              aria-label="Scroll prompts left"
              title="Scroll left"
              className="shrink-0 w-7 h-7 rounded-full border border-slate-200 bg-slate-50 hover:bg-slate-100 text-slate-600 flex items-center justify-center shadow-xs transition mb-1.5"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
          )}
          <div
            ref={promptScrollRef}
            onScroll={syncPromptOverflow}
            className="flex-1 min-w-0 flex items-center gap-2 overflow-x-auto pb-1.5 no-scrollbar"
          >
            {(promptCat === "all"
              ? visibleQuickPrompts
              : visiblePromptCategories.find((c) => c.id === promptCat)?.prompts || visibleQuickPrompts
            ).map((qp) => (
              <button
                key={qp}
                type="button"
                disabled={sending}
                onClick={() => sendQuestion(qp)}
                className="shrink-0 px-3 py-1.5 rounded-full border text-xs font-medium transition active:scale-95 erp-prompt-pill"
              >
                {qp}
              </button>
            ))}
          </div>
          {promptOverflow.right && (
            <button
              type="button"
              onClick={() => scrollPromptsBy(260)}
              aria-label="Scroll prompts right"
              title="Scroll right"
              className="shrink-0 w-7 h-7 rounded-full border border-slate-200 bg-slate-50 hover:bg-slate-100 text-slate-600 flex items-center justify-center shadow-xs transition mb-1.5"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {/* Listening / Voice Feedback Stage */}
      {(voiceAssistantActive || voiceHint) && (
        <div
          className={`px-3.5 py-2 text-xs flex items-center justify-between border-t ${
            voiceAssistantActive
              ? "bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 border-indigo-500/30 text-white font-medium"
              : "bg-amber-50 border-amber-200 text-amber-800"
          }`}
        >
          <span className="flex items-center gap-3 min-w-0">
            {voiceAssistantActive && (
              <button
                type="button"
                onClick={handleVoiceOrbClick}
                title={
                  speakingMsgId || preparingVoice
                    ? "Tap orb to interrupt and speak"
                    : listening && liveTranscript.trim()
                    ? "Tap orb to send now"
                    : "Voice orb"
                }
                className="shrink-0 rounded-full hover:scale-105 transition-transform"
              >
                <Suspense
                  fallback={
                    <span
                      className={`w-3 h-3 rounded-full block ${
                        listening ? "bg-rose-500 animate-ping" : "bg-teal-400 animate-pulse"
                      }`}
                    />
                  }
                >
                  <AiOrb3D state={aiOrbState} size={50} />
                </Suspense>
              </button>
            )}
            <span className="min-w-0 flex items-center gap-2.5">
              {voiceAssistantActive && (
                <span className="hidden sm:flex items-center gap-0.5 h-5 shrink-0" aria-hidden="true">
                  {[0, 1, 2, 3].map((bar) => (
                    <span
                      key={bar}
                      style={{ animationDelay: `${bar * 100}ms` }}
                      className={`w-1 rounded-full transition-all ${
                        speakingMsgId
                          ? "h-4 bg-amber-400 animate-pulse"
                          : speechActive
                          ? "h-5 bg-emerald-400 animate-bounce"
                          : sending || preparingVoice
                          ? "h-3 bg-purple-400 animate-pulse"
                          : listening
                          ? "h-2.5 bg-cyan-400 animate-pulse"
                          : "h-2 bg-slate-500"
                      }`}
                    />
                  ))}
                </span>
              )}
              <span className="min-w-0">
                <span className="block truncate">
                  {voiceAssistantActive
                    ? speakingMsgId
                      ? "Speaking reply • Tap orb or Skip to interrupt"
                      : sending || preparingVoice
                      ? "Thinking & preparing voice..."
                      : liveTranscript.trim()
                      ? `Listening: "${liveTranscript.trim()}"`
                      : speechActive
                      ? "Hearing your voice..."
                      : `Voice Active (${voiceLang === "hi-IN" ? "Hindi" : "EN/Hinglish"}) • Speak anytime`
                    : voiceHint}
                </span>
                {voiceAssistantActive && (
                  <span className="block text-[10px] text-cyan-300/80 font-normal truncate">
                    Live hands-free mode • Tap orb to interrupt or send immediately
                  </span>
                )}
              </span>
            </span>
          </span>
          <div className="flex items-center gap-2.5 shrink-0 ml-2">
            {voiceAssistantActive && listening && liveTranscript.trim() && (
              <button
                type="button"
                onClick={() => commitVoiceNowRef.current?.()}
                className="px-2.5 py-1 rounded-full bg-emerald-500 hover:bg-emerald-400 text-[11px] font-bold text-slate-950 transition"
              >
                Send Now
              </button>
            )}
            {voiceAssistantActive && (speakingMsgId || preparingVoice) && (
              <button
                type="button"
                onClick={() => stopSpeaking({ resumeVoice: true })}
                className="px-2.5 py-1 rounded-full bg-white/15 hover:bg-white/25 text-[11px] font-bold text-cyan-200 transition"
              >
                Skip &amp; Listen
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                if (voiceAssistantActive) stopVoiceAssistant();
                setVoiceHint("");
              }}
              className={`text-[11px] font-semibold underline ${
                voiceAssistantActive ? "text-rose-300 hover:text-rose-200" : ""
              }`}
            >
              {voiceAssistantActive ? "Turn Off" : "Dismiss"}
            </button>
          </div>
        </div>
      )}

      {/* Chat Input Bar */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendQuestion();
        }}
        className="p-2.5 sm:p-3 bg-white border-t border-slate-200 flex items-center gap-2"
      >
        <button
          type="button"
          onClick={() => switchVoiceLang(voiceLang === "hi-IN" ? "en-IN" : "hi-IN")}
          title="Click to switch speech recognition language (EN/Hinglish vs Hindi)"
          className="px-2.5 py-2.5 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100 text-xs font-bold text-slate-700 shrink-0 transition"
        >
          <span className="sm:hidden">{voiceLang === "hi-IN" ? "HI" : "EN"}</span>
          <span className="hidden sm:inline">{voiceLang === "hi-IN" ? "हिंदी (HI)" : "EN / Hinglish"}</span>
        </button>

        <input
          ref={inputRef}
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={
            voiceAssistantActive
              ? listening
                ? "Listening... pause to send"
                : "Voice Assistant active..."
              : "Ask Saurav AI or tap Speak..."
          }
          className="flex-1 min-w-0 px-3.5 py-2.5 rounded-xl border border-slate-200 bg-slate-50 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:bg-white transition-colors"
        />

        <button
          type="button"
          onClick={toggleListening}
          aria-label={voiceAssistantActive ? "Turn off voice assistant" : "Start voice assistant"}
          title={voiceAssistantActive ? "Turn off continuous voice assistant" : "Start hands-free voice assistant"}
          className={`p-2.5 sm:px-3 rounded-xl border font-semibold text-xs flex items-center justify-center gap-1.5 transition shrink-0 ${
            voiceAssistantActive
              ? "bg-rose-600 border-rose-600 text-white animate-pulse shadow-sm"
              : "bg-slate-100 hover:bg-teal-50 border-slate-200 hover:border-teal-300 text-slate-700 hover:text-teal-700"
          }`}
        >
          {voiceAssistantActive ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
          <span className="hidden sm:inline">{voiceAssistantActive ? "Voice On" : "Speak"}</span>
        </button>

        <button
          type="submit"
          disabled={sending || !input.trim()}
          aria-label="Send message"
          className={`p-2.5 sm:px-4 sm:py-2.5 rounded-xl font-semibold text-sm flex items-center gap-1.5 transition shadow-xs disabled:opacity-50 shrink-0 ${theme.ctaBtnClass}`}
        >
          <Send className="w-4 h-4" />
          <span className="hidden sm:inline">Send</span>
        </button>
      </form>
    </div>
  );
}
