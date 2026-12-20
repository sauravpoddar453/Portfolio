import React, { Suspense, lazy, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { ArrowLeft, Bot, Menu, Sparkles, X } from "lucide-react";
import { useTheme } from "../context/ThemeContext";
import { PORTFOLIO_FALLBACK } from "../data/portfolioFallback";

const Scene3DBackdrop = lazy(() => import("./3d/Scene3DBackdrop"));

const NAV_SECTIONS = [
  { id: "work", label: "Projects" },
  { id: "capabilities", label: "Skills" },
  { id: "experience", label: "Experience" },
  { id: "contact", label: "Contact" }
];

export default function Layout() {
  const { themeId, fx3d } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();
  const isChatRoute = location.pathname.startsWith("/chat");
  const isWarm = themeId === "ali-warm";
  const profile = PORTFOLIO_FALLBACK.profile;
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const jumpToSection = (sectionId) => {
    setMobileMenuOpen(false);
    if (isChatRoute || location.pathname !== "/") {
      navigate("/");
      window.setTimeout(() => {
        document.getElementById(sectionId)?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 140);
      return;
    }
    document.getElementById(sectionId)?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <div className="relative min-h-screen flex flex-col">
      {/* Ambient 3D backdrop only for non-editorial themes */}
      {fx3d && !isWarm && !isChatRoute && (
        <div
          aria-hidden="true"
          className="pointer-events-none fixed inset-0 z-0 overflow-hidden opacity-40"
        >
          <Suspense fallback={null}>
            <Scene3DBackdrop variant="chat" />
          </Suspense>
        </div>
      )}

      {/* Clean Editorial Header matching Ali Abdaal style */}
      <header
        className={`sticky top-0 z-40 backdrop-blur-md ${
          isWarm ? "bg-[#FCF8F5]/90 border-b border-[#EFE6DD]" : "bg-white/85 border-b border-slate-200/70"
        }`}
      >
        <div className="max-w-6xl mx-auto px-5 sm:px-8 h-20 flex items-center justify-between gap-4">
          {/* Editorial Serif Brand with Sky-Blue Swoosh */}
          <button
            type="button"
            onClick={() => {
              setMobileMenuOpen(false);
              if (isChatRoute) navigate("/");
              else window.scrollTo({ top: 0, behavior: "smooth" });
            }}
            className="relative inline-flex items-center text-left group shrink-0 py-1"
          >
            <svg
              aria-hidden="true"
              viewBox="0 0 180 28"
              fill="none"
              className="pointer-events-none absolute -top-0.5 left-0 w-full h-7 opacity-90"
            >
              <path
                d="M4 21 C 45 2, 115 2, 168 18"
                stroke="#4EC6E8"
                strokeWidth="3.2"
                strokeLinecap="round"
              />
            </svg>
            <span className="relative z-10 font-editorial text-2xl font-extrabold tracking-tight text-[#181A1F]">
              {profile.name}
            </span>
          </button>

          {/* Right Navigation + Coral Pill CTA */}
          <div className="hidden md:flex items-center gap-7">
            <nav className="flex items-center gap-6">
              {isChatRoute ? (
                <button
                  type="button"
                  onClick={() => navigate("/")}
                  className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-[#181A1F]/80 hover:text-[#181A1F] transition"
                >
                  <ArrowLeft className="w-3.5 h-3.5" />
                  Back to Portfolio
                </button>
              ) : (
                NAV_SECTIONS.map((sec) => (
                  <button
                    key={sec.id}
                    type="button"
                    onClick={() => jumpToSection(sec.id)}
                    className="text-[13px] font-semibold text-[#181A1F]/80 hover:text-[#181A1F] transition"
                  >
                    {sec.label}
                  </button>
                ))
              )}
            </nav>

            <button
              type="button"
              onClick={() => navigate("/chat")}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-full bg-[#FF9166] hover:bg-[#F27D52] text-[#181A1F] text-[13px] font-bold shadow-xs transition hover:scale-[1.02] active:scale-[0.98]"
            >
              <Bot className="w-4 h-4" />
              <span>Ask {profile.chatbot_name}</span>
            </button>
          </div>

          {/* Mobile Menu Toggle */}
          <div className="flex md:hidden items-center gap-2">
            <button
              type="button"
              onClick={() => navigate("/chat")}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full bg-[#FF9166] text-[#181A1F] text-xs font-bold"
            >
              <Bot className="w-3.5 h-3.5" />
              {profile.chatbot_name}
            </button>
            <button
              type="button"
              onClick={() => setMobileMenuOpen((v) => !v)}
              aria-label="Toggle navigation menu"
              className="p-2 rounded-xl border border-[#E5DDD5] bg-white text-[#181A1F]"
            >
              {mobileMenuOpen ? <X className="w-4 h-4" /> : <Menu className="w-4 h-4" />}
            </button>
          </div>
        </div>

        {/* Mobile Dropdown */}
        {mobileMenuOpen && (
          <div className="md:hidden border-t border-[#EFE6DD] bg-[#FCF8F5] px-5 py-4 space-y-2 shadow-md">
            <div className="grid grid-cols-2 gap-2">
              {NAV_SECTIONS.map((sec) => (
                <button
                  key={sec.id}
                  type="button"
                  onClick={() => jumpToSection(sec.id)}
                  className="px-3 py-2.5 rounded-xl text-xs font-bold text-[#181A1F] bg-white border border-[#EAE1D8] text-left"
                >
                  {sec.label}
                </button>
              ))}
            </div>
          </div>
        )}
      </header>

      {/* Main Content */}
      <main className="relative flex-1 w-full">
        <div
          className={
            isChatRoute
              ? "max-w-5xl mx-auto px-3 sm:px-6 py-4"
              : "max-w-6xl mx-auto px-5 sm:px-8 py-8 sm:py-12"
          }
        >
          <Outlet />
        </div>
      </main>

      {/* Floating Saurav AI Button (Desktop/Tablet only; mobile uses top navbar pill) */}
      {!isChatRoute && (
        <button
          type="button"
          onClick={() => navigate("/chat")}
          className="hidden md:inline-flex fixed bottom-6 right-6 z-30 items-center gap-2 px-4 py-3 rounded-full bg-[#FF9166] hover:bg-[#F27D52] text-[#181A1F] text-xs font-extrabold shadow-xl transition hover:scale-105 active:scale-95"
        >
          <Bot className="w-4 h-4" />
          <span>{profile.chatbot_name}</span>
          <Sparkles className="w-3.5 h-3.5" />
        </button>
      )}
    </div>
  );
}
