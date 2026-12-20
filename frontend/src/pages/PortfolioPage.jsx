import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowRight,
  ArrowUpRight,
  Award,
  Bot,
  Brain,
  Briefcase,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  ExternalLink,
  Github,
  Globe,
  GraduationCap,
  Linkedin,
  Mail,
  MapPin,
  Phone,
  Send,
  Sparkles,
  Terminal,
  Trophy,
  X
} from "lucide-react";
import { api } from "../api/client";
import AnimatedCounter from "../components/3d/AnimatedCounter";
import { PORTFOLIO_FALLBACK } from "../data/portfolioFallback";

const PROJECT_CATEGORIES = ["All", "Generative AI", "Computer Vision", "Deep Learning", "Full Stack"];

const SKILL_TABS = [
  {
    id: "genai",
    label: "Generative AI & RAG",
    headline: "Private LLM pipelines & natural-language interfaces",
    description:
      "Designing retrieval-augmented generation workflows with locally hosted models (Ollama), LangChain orchestration, and vector search.",
    categories: ["Generative AI"],
    proof: "Applied in ERP Chatbot using Local LLMs"
  },
  {
    id: "vision",
    label: "ML & Computer Vision",
    headline: "High-accuracy object detection & medical image classification",
    description:
      "Building end-to-end training, OpenCV preprocessing, data augmentation, and evaluation pipelines with TensorFlow/Keras, PyTorch, and YOLO.",
    categories: ["ML / Deep Learning", "Data & Analysis"],
    proof: "95% YOLO Defect Detection & 93.6% Brain Tumor CNN"
  },
  {
    id: "fullstack",
    label: "Full-Stack Web",
    headline: "Responsive interfaces, async APIs & relational schemas",
    description:
      "Shipping production web apps from MySQL & MongoDB database design and RESTful Node.js/Express/FastAPI/PHP backends to modern React frontends.",
    categories: ["Languages", "Frontend", "Backend & Databases"],
    proof: "Live launches: Exam Portal & spcreative.in + NIELIT Patna"
  },
  {
    id: "devops",
    label: "DevOps & Core CS",
    headline: "Deployment, SEO & strong algorithmic foundations",
    description:
      "Containerizing and deploying apps on Linux/Streamlit/Web Hosting with strong fundamentals in DSA, OOP, DBMS, and OS.",
    categories: ["Deployment & Tools", "Core CS"],
    proof: "200+ LeetCode DSA solved • Cisco CCNA certified"
  }
];

function ProjectVisualPreview({ project }) {
  if (project.id === "erp-chatbot") {
    return (
      <div className="relative h-48 rounded-2xl bg-[#181A1F] p-5 flex flex-col justify-between overflow-hidden">
        <div className="flex items-center justify-between text-[10px] font-mono text-[#4EC6E8]">
          <span>LOCAL_RAG_PIPELINE</span>
          <span className="px-2.5 py-0.5 rounded-full bg-[#4EC6E8]/15 text-[#4EC6E8] border border-[#4EC6E8]/30">
            Ollama + LangChain
          </span>
        </div>
        <div className="grid grid-cols-3 gap-2.5 items-center my-auto">
          <div className="rounded-xl bg-white/10 border border-white/15 p-2.5 text-center">
            <div className="text-[10px] text-slate-300">Query</div>
            <div className="text-xs font-mono font-bold text-white mt-0.5">NLP</div>
          </div>
          <div className="rounded-xl bg-[#FFD25A]/20 border border-[#FFD25A]/45 p-2.5 text-center">
            <div className="text-[10px] text-[#FFD25A]">Vector DB</div>
            <div className="text-xs font-mono font-bold text-white mt-0.5">RAG</div>
          </div>
          <div className="rounded-xl bg-[#FF9166]/20 border border-[#FF9166]/45 p-2.5 text-center">
            <div className="text-[10px] text-[#FF9166]">Ollama</div>
            <div className="text-xs font-mono font-bold text-white mt-0.5">Reply</div>
          </div>
        </div>
        <div className="text-[11px] text-slate-300 font-mono truncate">
          &gt; Query ERP data in natural language
        </div>
      </div>
    );
  }

  if (project.id === "defect-detection") {
    return (
      <div className="relative h-48 rounded-2xl bg-[#181A1F] p-5 flex flex-col justify-between overflow-hidden">
        <div className="flex items-center justify-between text-[10px] font-mono text-[#FFD25A]">
          <span>YOLO_VISION_INSPECT</span>
          <span className="px-2.5 py-0.5 rounded-full bg-[#FFD25A]/20 text-[#FFD25A] border border-[#FFD25A]/40">
            95% Accuracy
          </span>
        </div>
        <div className="relative my-auto h-20 rounded-xl border border-dashed border-[#FFD25A]/55 bg-[#FFD25A]/5 flex items-center justify-center">
          <div className="px-3.5 py-1.5 rounded-lg border-2 border-[#FFD25A] bg-[#FFD25A]/15 text-xs font-mono font-bold text-[#FFD25A]">
            DEFECT_DETECTED • conf 0.95
          </div>
        </div>
        <div className="flex items-center justify-between text-[11px] font-mono text-slate-300">
          <span>YOLO + OpenCV</span>
          <span className="text-[#4EC6E8]">Evaluation Passed</span>
        </div>
      </div>
    );
  }

  if (project.id === "brain-tumor-cnn") {
    const classes = [
      { name: "Glioma", pct: 94 },
      { name: "Meningioma", pct: 93 },
      { name: "Pituitary", pct: 95 },
      { name: "No Tumor", pct: 92 }
    ];
    return (
      <div className="relative h-48 rounded-2xl bg-[#181A1F] p-5 flex flex-col justify-between overflow-hidden">
        <div className="flex items-center justify-between text-[10px] font-mono text-[#FF9166]">
          <span>5-LAYER CNN • 688K PARAMS</span>
          <span className="px-2.5 py-0.5 rounded-full bg-[#FF9166]/20 text-[#FF9166] border border-[#FF9166]/40">
            93.6% Test Acc
          </span>
        </div>
        <div className="space-y-1.5 my-auto">
          {classes.map((c) => (
            <div key={c.name} className="flex items-center gap-2 text-[10px] font-mono text-slate-200">
              <span className="w-20 truncate">{c.name}</span>
              <div className="flex-1 h-1.5 rounded-full bg-white/10 overflow-hidden">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-[#FFD25A] via-[#FF9166] to-[#4EC6E8]"
                  style={{ width: `${c.pct}%` }}
                />
              </div>
              <span className="w-8 text-right text-[#FFD25A]">{c.pct}%</span>
            </div>
          ))}
        </div>
        <div className="text-[11px] font-mono text-slate-300">
          5,600+ MRI Scans • Streamlit Demo
        </div>
      </div>
    );
  }

  if (project.id === "exam-portal") {
    return (
      <div className="relative h-48 rounded-2xl bg-[#181A1F] p-5 flex flex-col justify-between overflow-hidden">
        <div className="flex items-center gap-2">
          <span className="w-2.5 h-2.5 rounded-full bg-[#FF9166]" />
          <span className="w-2.5 h-2.5 rounded-full bg-[#FFD25A]" />
          <span className="w-2.5 h-2.5 rounded-full bg-[#4EC6E8]" />
          <span className="ml-2 flex-1 rounded-md bg-white/10 px-2.5 py-0.5 text-[10px] font-mono text-slate-200 truncate">
            https://exam-portal-hazel-sigma.vercel.app
          </span>
        </div>
        <div className="rounded-xl bg-white/10 border border-white/15 p-3 space-y-1.5 my-auto">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold text-white">Online Examination Portal</span>
            <span className="px-2 py-0.5 rounded-full bg-[#4EC6E8]/15 text-[#4EC6E8] border border-[#4EC6E8]/30 text-[9px] font-mono">
              Teacher • Student • Admin
            </span>
          </div>
          <div className="text-[11px] text-slate-300">
            React + Express + MongoDB • JWT RBAC &amp; Auto-Grading
          </div>
        </div>
        <div className="flex items-center justify-between text-[11px] font-mono text-[#4EC6E8]">
          <span>Live Proctoring</span>
          <span className="text-[#FFD25A]">Deployed on Vercel</span>
        </div>
      </div>
    );
  }

  return (
    <div className="relative h-48 rounded-2xl bg-[#181A1F] p-5 flex flex-col justify-between overflow-hidden">
      <div className="flex items-center gap-2">
        <span className="w-2.5 h-2.5 rounded-full bg-[#FF9166]" />
        <span className="w-2.5 h-2.5 rounded-full bg-[#FFD25A]" />
        <span className="w-2.5 h-2.5 rounded-full bg-[#4EC6E8]" />
        <span className="ml-2 flex-1 rounded-md bg-white/10 px-2.5 py-0.5 text-[10px] font-mono text-slate-200 truncate">
          https://spcreative.in
        </span>
      </div>
      <div className="rounded-xl bg-white/10 border border-white/15 p-3 space-y-1 my-auto">
        <div className="text-xs font-bold text-white">BEU Results Portal</div>
        <div className="text-[11px] text-slate-300">
          Solo end-to-end production build • React + PHP + MySQL
        </div>
      </div>
      <div className="flex items-center justify-between text-[11px] font-mono text-[#4EC6E8]">
        <span>Live Production</span>
        <span className="text-[#FFD25A]">SEO Indexed in 2 wks</span>
      </div>
    </div>
  );
}

export default function PortfolioPage() {
  const navigate = useNavigate();

  const [portfolio, setPortfolio] = useState(PORTFOLIO_FALLBACK);
  const [selectedCategory, setSelectedCategory] = useState("All");
  const [activeSkillTab, setActiveSkillTab] = useState("genai");
  const [activeProjectModal, setActiveProjectModal] = useState(null);
  const [copiedEmail, setCopiedEmail] = useState(false);

  const [contactForm, setContactForm] = useState({
    name: "",
    email: "",
    subject: "",
    message: ""
  });
  const [sendingContact, setSendingContact] = useState(false);
  const [contactStatus, setContactStatus] = useState(null);

  useEffect(() => {
    let active = true;
    api
      .getPortfolio()
      .then((data) => {
        if (active && data?.profile) {
          setPortfolio(data);
        }
      })
      .catch(() => {
        // Fallback already loaded
      });
    return () => {
      active = false;
    };
  }, []);

  const { profile, skills, experience, projects, education, certifications } = portfolio;

  const filteredProjects =
    selectedCategory === "All"
      ? projects
      : projects.filter((p) => p.category === selectedCategory);

  const currentTab = SKILL_TABS.find((t) => t.id === activeSkillTab) || SKILL_TABS[0];
  const tabSkillGroups = skills.filter((s) => currentTab.categories.includes(s.category));

  const askBot = (prompt) => {
    navigate("/chat", { state: { initialPrompt: prompt } });
  };

  const copyEmail = () => {
    navigator.clipboard?.writeText(profile.email).catch(() => {});
    setCopiedEmail(true);
    window.setTimeout(() => setCopiedEmail(false), 2000);
  };

  const handleContactSubmit = async (e) => {
    e.preventDefault();
    if (!contactForm.name.trim() || !contactForm.email.trim() || !contactForm.message.trim()) return;
    setSendingContact(true);
    setContactStatus(null);
    try {
      const res = await api.sendContact({
        name: contactForm.name.trim(),
        email: contactForm.email.trim(),
        subject: contactForm.subject.trim() || "Portfolio Inquiry",
        message: contactForm.message.trim()
      });
      setContactStatus({ ok: true, text: res.message || "Message sent successfully!" });
      setContactForm({ name: "", email: "", subject: "", message: "" });
    } catch (err) {
      setContactStatus({
        ok: false,
        text: err.message || `Could not send right now. Email directly at ${profile.email}`
      });
    } finally {
      setSendingContact(false);
    }
  };

  return (
    <>
    <div className="space-y-24 sm:space-y-28 pb-12 text-[#181A1F]">
      {/* 1. ALI ABDAAL INSPIRED EDITORIAL HERO */}
      <section className="relative pt-4 sm:pt-10 pb-4">
        <div className="grid grid-cols-1 md:grid-cols-12 gap-10 lg:gap-14 items-center">
          {/* Left: Sunny Yellow Speech-Bubble Cutout Portrait */}
          <div className="md:col-span-5 flex justify-center">
            <div className="relative w-72 h-72 sm:w-80 sm:h-80 lg:w-[22rem] lg:h-[22rem] flex items-center justify-center">
              <img
                src="/saurav-ali-style.png"
                alt={profile.name}
                className="w-full h-full object-contain drop-shadow-sm select-none"
              />
            </div>
          </div>

          {/* Right: "Hey Friends 👋" Editorial Headline & Intro */}
          <div className="md:col-span-7 space-y-6 text-center md:text-left">
            <h1 className="font-editorial text-4xl sm:text-5xl lg:text-6xl font-extrabold tracking-tight text-[#181A1F] leading-tight inline-flex flex-wrap items-center justify-center md:justify-start gap-2.5 sm:gap-3">
              <span>Hey</span>
              <span className="whitespace-nowrap inline-flex items-center gap-2 sm:gap-3">
                <span className="relative inline-block">
                  <span>Friends</span>
                  {/* Sky-Blue Double Hand-Drawn Underline */}
                  <svg
                    aria-hidden="true"
                    viewBox="0 0 220 22"
                    fill="none"
                    className="absolute -bottom-2 left-0 w-full h-5"
                  >
                    <path
                      d="M4 9 C 60 3, 150 3, 214 7"
                      stroke="#4EC6E8"
                      strokeWidth="4"
                      strokeLinecap="round"
                    />
                    <path
                      d="M16 17 C 72 11, 145 12, 204 14"
                      stroke="#4EC6E8"
                      strokeWidth="2.8"
                      strokeLinecap="round"
                    />
                  </svg>
                </span>
                <span className="inline-block animate-bounce [animation-duration:2.6s]" role="img" aria-label="wave">
                  👋
                </span>
              </span>
            </h1>

            <p className="text-xl sm:text-2xl text-[#242730] leading-relaxed font-normal max-w-2xl mx-auto md:mx-0">
              I&apos;m <strong className="font-bold">Saurav</strong>. I&apos;m an{" "}
              <strong className="font-bold">AI/ML Engineer</strong>,{" "}
              <strong className="font-bold">Full-Stack Developer</strong>, and the creator of{" "}
              <span className="font-bold underline decoration-[#181A1F] decoration-2 underline-offset-4">
                {profile.chatbot_name}
              </span>
              .
            </p>

            <p className="text-sm sm:text-base text-[#525866] leading-relaxed max-w-xl mx-auto md:mx-0">
              Based in Gurugram, India — building RAG-powered LLM assistants, a 95%-accurate YOLO defect detector, a 93.6%-accurate Brain Tumor CNN, and live web products.
            </p>

            {/* Primary Actions */}
            <div className="flex flex-wrap items-center justify-center md:justify-start gap-3.5 pt-1">
              <button
                type="button"
                onClick={() => navigate("/chat")}
                className="inline-flex items-center gap-2 px-6 py-3.5 rounded-full bg-[#FF9166] hover:bg-[#F27D52] text-[#181A1F] text-sm font-bold shadow-sm transition hover:scale-[1.02] active:scale-[0.98]"
              >
                <Bot className="w-4 h-4" />
                Talk to {profile.chatbot_name}
                <Sparkles className="w-3.5 h-3.5" />
              </button>

              <a
                href="#work"
                className="inline-flex items-center gap-2 px-6 py-3.5 rounded-full bg-white hover:bg-[#F7F1EB] border border-[#E5DDD5] text-[#181A1F] text-sm font-bold transition"
              >
                Explore Projects
                <ArrowRight className="w-4 h-4" />
              </a>

              <button
                type="button"
                onClick={copyEmail}
                className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-bold text-[#525866] hover:text-[#181A1F] transition"
              >
                {copiedEmail ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                {copiedEmail ? "Copied!" : profile.email}
              </button>
            </div>
          </div>
        </div>

        {/* Playful Coral Squiggle Doodle (bottom-right, matching reference) */}
        <svg
          aria-hidden="true"
          viewBox="0 0 90 90"
          fill="none"
          className="hidden sm:block absolute -bottom-4 right-2 w-16 h-16 text-[#FF9166] opacity-90 pointer-events-none"
        >
          <path
            d="M12 10 C 48 16, 42 52, 22 48 C 8 45, 16 24, 36 30 C 56 36, 56 68, 72 80"
            stroke="currentColor"
            strokeWidth="3.5"
            strokeLinecap="round"
          />
        </svg>
      </section>

      {/* 2. HOW CAN I HELP / CORE HIGHLIGHTS (WARM 3-CARD ROW) */}
      <section className="space-y-8">
        <div className="text-center max-w-2xl mx-auto space-y-2">
          <h2 className="font-editorial text-3xl sm:text-4xl font-extrabold text-[#181A1F]">
            How I Build &amp; Deliver
          </h2>
          <p className="text-sm sm:text-base text-[#525866]">
            Combining practical Generative AI, Computer Vision, and end-to-end Full-Stack Engineering.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          <div className="bg-white border border-[#EAE1D8] rounded-3xl p-6 shadow-xs space-y-3 hover:shadow-md transition">
            <div className="w-11 h-11 rounded-2xl bg-[#4EC6E8]/20 text-[#0E7490] flex items-center justify-center">
              <Brain className="w-5 h-5" />
            </div>
            <h3 className="font-editorial text-xl font-bold text-[#181A1F]">Generative AI &amp; RAG</h3>
            <p className="text-sm text-[#525866] leading-relaxed">
              Local LLMs with Ollama, LangChain pipelines, and Vector Databases for grounded natural-language chat.
            </p>
          </div>

          <div className="bg-white border border-[#EAE1D8] rounded-3xl p-6 shadow-xs space-y-3 hover:shadow-md transition">
            <div className="w-11 h-11 rounded-2xl bg-[#FFD25A]/35 text-[#854D0E] flex items-center justify-center">
              <Cpu className="w-5 h-5" />
            </div>
            <h3 className="font-editorial text-xl font-bold text-[#181A1F]">Computer Vision &amp; DL</h3>
            <p className="text-sm text-[#525866] leading-relaxed">
              <strong className="text-[#181A1F]">
                <AnimatedCounter value={95} formatter={(v) => `${Math.round(v)}%`} />
              </strong>{" "}
              YOLO defect detection and{" "}
              <strong className="text-[#181A1F]">
                <AnimatedCounter value={93.6} formatter={(v) => `${Number(v).toFixed(1)}%`} />
              </strong>{" "}
              4-class Brain Tumor CNN classification.
            </p>
          </div>

          <div className="bg-white border border-[#EAE1D8] rounded-3xl p-6 shadow-xs space-y-3 hover:shadow-md transition">
            <div className="w-11 h-11 rounded-2xl bg-[#FF9166]/25 text-[#9A3412] flex items-center justify-center">
              <Globe className="w-5 h-5" />
            </div>
            <h3 className="font-editorial text-xl font-bold text-[#181A1F]">Full-Stack Web Products</h3>
            <p className="text-sm text-[#525866] leading-relaxed">
              End-to-end React, Node.js, Express, FastAPI, PHP, MongoDB &amp; MySQL products — shipped live at{" "}
              <a
                href={profile.links.live_portal}
                target="_blank"
                rel="noreferrer"
                className="underline decoration-[#FF9166] decoration-2 font-semibold text-[#181A1F]"
              >
                spcreative.in
              </a>{" "}
              and{" "}
              <a
                href="https://exam-portal-hazel-sigma.vercel.app"
                target="_blank"
                rel="noreferrer"
                className="underline decoration-[#4EC6E8] decoration-2 font-semibold text-[#181A1F]"
              >
                Exam Portal
              </a>
              .
            </p>
          </div>
        </div>
      </section>

      {/* 3. FEATURED PROJECTS — WARM EDITORIAL SHOWCASE */}
      <section id="work" className="space-y-8 scroll-mt-24">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-2">
            <h2 className="font-editorial text-3xl sm:text-4xl font-extrabold text-[#181A1F] inline-block relative">
              <span>Selected Work</span>
              <svg aria-hidden="true" viewBox="0 0 220 14" fill="none" className="w-40 h-3 mt-1">
                <path d="M2 8 C 70 2, 150 2, 214 9" stroke="#FFD25A" strokeWidth="4" strokeLinecap="round" />
              </svg>
            </h2>
            <p className="text-sm text-[#525866]">
              Click any project to read the full breakdown or discuss it with {profile.chatbot_name}.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {PROJECT_CATEGORIES.map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setSelectedCategory(cat)}
                className={`px-4 py-1.5 rounded-full text-xs font-bold transition ${
                  selectedCategory === cat
                    ? "bg-[#FF9166] text-[#181A1F] shadow-xs"
                    : "bg-white border border-[#EAE1D8] text-[#525866] hover:bg-[#F7F1EB]"
                }`}
              >
                {cat}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-7">
          {filteredProjects.map((proj) => (
            <article
              key={proj.id}
              className="group bg-white border border-[#EAE1D8] rounded-3xl p-5 shadow-xs hover:shadow-lg transition-all duration-300 flex flex-col justify-between gap-5"
            >
              <div className="space-y-4">
                <div
                  onClick={() => setActiveProjectModal(proj)}
                  className="cursor-pointer transition-transform duration-300 group-hover:scale-[1.01]"
                >
                  <ProjectVisualPreview project={proj} />
                </div>

                <div className="space-y-2 px-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="px-2.5 py-0.5 rounded-full bg-[#4EC6E8]/15 text-[#0E7490] text-[11px] font-bold">
                      {proj.category}
                    </span>
                    <span className="text-[11px] font-semibold text-[#666D7A]">
                      {proj.role}
                    </span>
                  </div>

                  <h3 className="font-editorial text-xl font-extrabold text-[#181A1F]">
                    {proj.title}
                  </h3>

                  <p className="text-sm text-[#525866] leading-relaxed">
                    {proj.summary}
                  </p>
                </div>
              </div>

              <div className="space-y-4 px-1 pt-3 border-t border-[#F1E9E1]">
                <div className="flex flex-wrap gap-1.5">
                  {proj.stack.map((tech) => (
                    <span
                      key={tech}
                      className="px-2.5 py-1 rounded-full bg-[#FCF8F5] border border-[#EAE1D8] text-[#3A3F4B] text-[11px] font-semibold"
                    >
                      {tech}
                    </span>
                  ))}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2.5 sm:gap-3 text-xs font-bold">
                    <button
                      type="button"
                      onClick={() => setActiveProjectModal(proj)}
                      className="inline-flex items-center gap-1 text-[#181A1F] hover:text-[#E66C3E] transition whitespace-nowrap"
                    >
                      <span className="md:hidden lg:inline">Case Study</span>
                      <span className="hidden md:inline lg:hidden">Details</span>
                      <ArrowUpRight className="w-3.5 h-3.5" />
                    </button>
                    {proj.github_url && (
                      <a
                        href={proj.github_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[#525866] hover:text-[#181A1F] whitespace-nowrap"
                      >
                        <Github className="w-3.5 h-3.5" />
                        GitHub
                      </a>
                    )}
                    {proj.live_url && (
                      <a
                        href={proj.live_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[#0E7490] hover:underline whitespace-nowrap"
                      >
                        <ExternalLink className="w-3.5 h-3.5" />
                        Live
                      </a>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={() => askBot(`Explain the architecture and results of ${proj.title}`)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[#FF9166]/20 hover:bg-[#FF9166]/35 text-[11px] font-bold text-[#181A1F] transition whitespace-nowrap shrink-0"
                  >
                    <Bot className="w-3.5 h-3.5" />
                    Ask AI
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      </section>

      {/* 4. SKILLS & TECH STACK TABS */}
      <section id="capabilities" className="space-y-8 scroll-mt-24">
        <div className="space-y-2">
          <h2 className="font-editorial text-3xl sm:text-4xl font-extrabold text-[#181A1F]">
            Technical Skills &amp; Stack
          </h2>
          <p className="text-sm text-[#525866]">
            Explore my toolkit across AI, Machine Learning, Web Development, and Core CS.
          </p>
        </div>

        <div className="bg-white border border-[#EAE1D8] rounded-3xl p-6 sm:p-8 shadow-xs space-y-6">
          <div className="flex flex-wrap gap-2 border-b border-[#F1E9E1] pb-4">
            {SKILL_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveSkillTab(tab.id)}
                className={`px-4 py-2 rounded-full text-xs font-bold transition ${
                  activeSkillTab === tab.id
                    ? "bg-[#FF9166] text-[#181A1F]"
                    : "bg-[#FCF8F5] border border-[#EAE1D8] text-[#525866] hover:bg-[#F7F1EB]"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
            <div className="lg:col-span-5 space-y-3">
              <h3 className="font-editorial text-2xl font-bold text-[#181A1F]">
                {currentTab.headline}
              </h3>
              <p className="text-sm text-[#525866] leading-relaxed">{currentTab.description}</p>
              <div className="inline-flex items-center gap-2 px-3.5 py-2 rounded-2xl bg-[#FFD25A]/25 border border-[#FFD25A]/60 text-xs font-bold text-[#181A1F]">
                <CheckCircle2 className="w-4 h-4 text-[#181A1F]" />
                {currentTab.proof}
              </div>
            </div>

            <div className="lg:col-span-7 grid grid-cols-1 sm:grid-cols-2 gap-4">
              {tabSkillGroups.map((group) => (
                <div
                  key={group.category}
                  className={`rounded-2xl bg-[#FCF8F5] border border-[#EAE1D8] p-4 space-y-3 ${
                    tabSkillGroups.length === 1 ? "sm:col-span-2" : ""
                  }`}
                >
                  <div className="text-xs font-extrabold uppercase tracking-wider text-[#666D7A]">
                    {group.category}
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {group.items.map((item) => (
                      <span
                        key={item}
                        className="px-3 py-1.5 rounded-xl bg-white border border-[#EAE1D8] text-xs font-semibold text-[#181A1F]"
                      >
                        {item}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 5. EXPERIENCE, EDUCATION & ACHIEVEMENTS */}
      <section id="experience" className="grid grid-cols-1 lg:grid-cols-12 gap-10 scroll-mt-24">
        <div className="lg:col-span-6 space-y-6">
          <h2 className="font-editorial text-3xl font-extrabold text-[#181A1F] flex items-center gap-2.5">
            <Briefcase className="w-6 h-6 text-[#FF9166]" />
            Experience &amp; Leadership
          </h2>

          <div className="space-y-5">
            {experience.map((exp) => (
              <div
                key={exp.role + exp.organization}
                className="bg-white border border-[#EAE1D8] rounded-3xl p-6 shadow-xs space-y-3"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h3 className="text-base font-extrabold text-[#181A1F]">{exp.role}</h3>
                    <p className="text-xs font-bold text-[#666D7A] mt-0.5">{exp.organization}</p>
                  </div>
                  <span className="px-3 py-1 rounded-full bg-[#FFD25A]/30 text-[#181A1F] text-[11px] font-bold">
                    {exp.period}
                  </span>
                </div>
                <ul className="space-y-2 text-sm text-[#525866]">
                  {exp.highlights.map((h) => (
                    <li key={h} className="flex items-start gap-2">
                      <CheckCircle2 className="w-4 h-4 text-[#4EC6E8] shrink-0 mt-0.5" />
                      <span>{h}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>

        <div className="lg:col-span-6 space-y-6">
          <h2 className="font-editorial text-3xl font-extrabold text-[#181A1F] flex items-center gap-2.5">
            <GraduationCap className="w-6 h-6 text-[#4EC6E8]" />
            Education &amp; Achievements
          </h2>

          <div className="bg-white border border-[#EAE1D8] rounded-3xl p-6 shadow-xs space-y-4">
            {education.map((edu) => (
              <div key={edu.degree} className="pb-4 border-b border-[#F1E9E1] last:border-b-0 last:pb-0">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-extrabold text-[#181A1F]">{edu.degree}</h3>
                  <span className="px-2.5 py-0.5 rounded-full bg-[#4EC6E8]/20 text-[#0E7490] text-[11px] font-bold">
                    {edu.score}
                  </span>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#666D7A] mt-1">
                  <span>{edu.institution}</span>
                  <span>{edu.period}</span>
                </div>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {certifications.map((cert) => (
              <div
                key={cert.title}
                className="bg-white border border-[#EAE1D8] rounded-2xl p-5 shadow-xs flex flex-col justify-between gap-3"
              >
                <div className="flex items-start gap-3">
                  <div className="w-9 h-9 rounded-xl bg-[#FFD25A]/30 text-[#181A1F] flex items-center justify-center shrink-0">
                    {cert.title.includes("LeetCode") ? <Trophy className="w-4 h-4" /> : <Award className="w-4 h-4" />}
                  </div>
                  <div>
                    <div className="text-xs font-extrabold text-[#181A1F]">{cert.title}</div>
                    <div className="text-[11px] text-[#525866] mt-1">{cert.detail}</div>
                  </div>
                </div>
                {cert.url && (
                  <a
                    href={cert.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-xs font-bold text-[#0E7490] hover:underline"
                  >
                    View Profile
                    <ArrowUpRight className="w-3 h-3" />
                  </a>
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* 6. WARM CONTACT SECTION ("SAY HELLO") */}
      <section id="contact" className="scroll-mt-24">
        <div className="bg-white border border-[#EAE1D8] rounded-3xl p-6 sm:p-10 shadow-xs grid grid-cols-1 lg:grid-cols-12 gap-10 items-center">
          <div className="lg:col-span-5 space-y-5">
            <div className="flex items-center gap-4">
              <div className="w-16 h-16 rounded-full bg-[#FFD25A] p-1 shadow-xs shrink-0">
                <img
                  src="/saurav-photo.jpg"
                  alt={profile.name}
                  className="w-full h-full rounded-full object-cover object-top"
                />
              </div>
              <div>
                <h2 className="font-editorial text-3xl font-extrabold text-[#181A1F]">
                  Say Hello 👋
                </h2>
                <p className="text-xs font-semibold text-[#666D7A] mt-0.5">
                  {profile.availability}
                </p>
              </div>
            </div>

            <p className="text-sm text-[#525866] leading-relaxed">
              Have an AI/ML Engineering, GenAI/RAG, or Full-Stack role or collaboration in mind? Drop a message or chat with {profile.chatbot_name}.
            </p>

            <div className="space-y-3 text-sm">
              <a
                href={`mailto:${profile.email}`}
                className="flex items-center gap-3 font-semibold text-[#181A1F] hover:text-[#E66C3E] transition"
              >
                <Mail className="w-4 h-4 text-[#FF9166]" />
                {profile.email}
              </a>
              <a
                href={`tel:${profile.phone}`}
                className="flex items-center gap-3 font-semibold text-[#181A1F] hover:text-[#E66C3E] transition"
              >
                <Phone className="w-4 h-4 text-[#FF9166]" />
                {profile.phone}
              </a>
              <div className="flex items-center gap-3 font-semibold text-[#525866]">
                <MapPin className="w-4 h-4 text-[#4EC6E8]" />
                {profile.location}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <a
                href={profile.links.github}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full bg-[#FCF8F5] border border-[#EAE1D8] hover:bg-[#F7F1EB] text-xs font-bold text-[#181A1F] transition"
              >
                <Github className="w-3.5 h-3.5" />
                GitHub
              </a>
              <a
                href={profile.links.linkedin}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full bg-[#FCF8F5] border border-[#EAE1D8] hover:bg-[#F7F1EB] text-xs font-bold text-[#181A1F] transition"
              >
                <Linkedin className="w-3.5 h-3.5" />
                LinkedIn
              </a>
              <a
                href={profile.links.leetcode}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full bg-[#FCF8F5] border border-[#EAE1D8] hover:bg-[#F7F1EB] text-xs font-bold text-[#181A1F] transition"
              >
                <Terminal className="w-3.5 h-3.5" />
                LeetCode
              </a>
            </div>
          </div>

          <form onSubmit={handleContactSubmit} className="lg:col-span-7 space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-bold text-[#181A1F] mb-1.5">Name</label>
                <input
                  type="text"
                  required
                  value={contactForm.name}
                  onChange={(e) => setContactForm((p) => ({ ...p, name: e.target.value }))}
                  placeholder="Your Name"
                  className="w-full px-4 py-2.5 rounded-xl border border-[#EAE1D8] bg-[#FCF8F5] text-sm text-[#181A1F] focus:outline-none focus:ring-2 focus:ring-[#FF9166]"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-[#181A1F] mb-1.5">Email</label>
                <input
                  type="email"
                  required
                  value={contactForm.email}
                  onChange={(e) => setContactForm((p) => ({ ...p, email: e.target.value }))}
                  placeholder="you@company.com"
                  className="w-full px-4 py-2.5 rounded-xl border border-[#EAE1D8] bg-[#FCF8F5] text-sm text-[#181A1F] focus:outline-none focus:ring-2 focus:ring-[#FF9166]"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-bold text-[#181A1F] mb-1.5">Subject</label>
              <input
                type="text"
                value={contactForm.subject}
                onChange={(e) => setContactForm((p) => ({ ...p, subject: e.target.value }))}
                placeholder="Role / Collaboration"
                className="w-full px-4 py-2.5 rounded-xl border border-[#EAE1D8] bg-[#FCF8F5] text-sm text-[#181A1F] focus:outline-none focus:ring-2 focus:ring-[#FF9166]"
              />
            </div>

            <div>
              <label className="block text-xs font-bold text-[#181A1F] mb-1.5">Message</label>
              <textarea
                rows={4}
                required
                value={contactForm.message}
                onChange={(e) => setContactForm((p) => ({ ...p, message: e.target.value }))}
                placeholder="Write a message for Saurav Poddar..."
                className="w-full px-4 py-2.5 rounded-xl border border-[#EAE1D8] bg-[#FCF8F5] text-sm text-[#181A1F] focus:outline-none focus:ring-2 focus:ring-[#FF9166]"
              />
            </div>

            {contactStatus && (
              <div
                className={`text-xs font-semibold px-4 py-2.5 rounded-xl border ${
                  contactStatus.ok
                    ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                    : "bg-rose-50 border-rose-200 text-rose-700"
                }`}
              >
                {contactStatus.text}
              </div>
            )}

            <button
              type="submit"
              disabled={sendingContact}
              className="inline-flex items-center gap-2 px-7 py-3 rounded-full bg-[#FF9166] hover:bg-[#F27D52] text-[#181A1F] text-sm font-bold shadow-xs transition disabled:opacity-60"
            >
              <Send className="w-4 h-4" />
              {sendingContact ? "Sending..." : "Send Message"}
            </button>
          </form>
        </div>
      </section>

      {/* Warm Editorial Footer */}
      <footer className="border-t border-[#EAE1D8] pt-8 flex flex-wrap items-center justify-between gap-4 text-xs text-[#666D7A]">
        <div>
          © {new Date().getFullYear()} <strong className="text-[#181A1F]">{profile.name}</strong>
        </div>
        <div className="flex items-center gap-5">
          <a href={profile.links.github} target="_blank" rel="noreferrer" className="hover:text-[#181A1F] transition">
            GitHub
          </a>
          <a href={profile.links.linkedin} target="_blank" rel="noreferrer" className="hover:text-[#181A1F] transition">
            LinkedIn
          </a>
          <a href={profile.links.live_portal} target="_blank" rel="noreferrer" className="hover:text-[#181A1F] transition">
            spcreative.in
          </a>
          <button type="button" onClick={() => navigate("/chat")} className="font-bold text-[#181A1F] hover:text-[#E66C3E] transition">
            {profile.chatbot_name}
          </button>
        </div>
      </footer>
    </div>

      {/* Case Study Modal (outside space-y container so fixed inset-0 covers full viewport) */}
      {activeProjectModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`${activeProjectModal.title} case study`}
          className="fixed inset-0 z-[60] bg-[#181A1F]/70 backdrop-blur-xs flex items-center justify-center p-3 sm:p-5"
          onClick={() => setActiveProjectModal(null)}
        >
          <div
            className="bg-[#FCF8F5] border border-[#EAE1D8] rounded-3xl max-w-2xl w-full max-h-[calc(100dvh-2rem)] overflow-y-auto p-5 sm:p-8 shadow-2xl space-y-5"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <span className="text-xs font-bold uppercase tracking-wider text-[#0E7490]">
                  {activeProjectModal.category} • {activeProjectModal.role}
                </span>
                <h3 className="font-editorial text-2xl font-extrabold text-[#181A1F] mt-1">
                  {activeProjectModal.title}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setActiveProjectModal(null)}
                aria-label="Close case study"
                className="p-2 rounded-full bg-white border border-[#EAE1D8] text-[#525866] hover:text-[#181A1F]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <ProjectVisualPreview project={activeProjectModal} />

            <p className="text-sm text-[#525866] leading-relaxed">
              {activeProjectModal.summary}
            </p>

            <div className="space-y-2">
              <div className="text-xs font-extrabold uppercase tracking-wider text-[#666D7A]">
                Architecture &amp; Outcomes
              </div>
              <ul className="space-y-2 text-sm text-[#181A1F]">
                {activeProjectModal.highlights.map((item) => (
                  <li key={item} className="flex items-start gap-2.5">
                    <CheckCircle2 className="w-4 h-4 text-[#4EC6E8] shrink-0 mt-0.5" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {activeProjectModal.stack.map((tech) => (
                <span
                  key={tech}
                  className="px-3 py-1 rounded-full bg-white border border-[#EAE1D8] text-[#181A1F] text-xs font-semibold"
                >
                  {tech}
                </span>
              ))}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-[#EAE1D8]">
              <div className="flex items-center gap-2">
                {activeProjectModal.github_url && (
                  <a
                    href={activeProjectModal.github_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full border border-[#EAE1D8] bg-white hover:bg-[#F7F1EB] text-xs font-bold text-[#181A1F]"
                  >
                    <Github className="w-3.5 h-3.5" />
                    Source Code
                  </a>
                )}
                {activeProjectModal.live_url && (
                  <a
                    href={activeProjectModal.live_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full border border-[#4EC6E8]/40 bg-[#4EC6E8]/15 text-xs font-bold text-[#0E7490]"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                    Visit Live Site
                  </a>
                )}
              </div>

              <button
                type="button"
                onClick={() => {
                  const title = activeProjectModal.title;
                  setActiveProjectModal(null);
                  askBot(`Tell me in detail about Saurav's ${title} project`);
                }}
                className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-full bg-[#FF9166] hover:bg-[#F27D52] text-[#181A1F] text-xs font-bold"
              >
                <Sparkles className="w-3.5 h-3.5" />
                Discuss with {profile.chatbot_name}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
