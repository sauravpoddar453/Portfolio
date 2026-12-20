import React, { createContext, useContext, useEffect, useState } from "react";

const THEME_STORAGE_KEY = "sp_portfolio_theme_v2";
const FX3D_STORAGE_KEY = "sp_portfolio_3d_fx_v2";

function detectInitialFx3d() {
  try {
    const saved = localStorage.getItem(FX3D_STORAGE_KEY);
    if (saved === "0" || saved === "false") return false;
    if (saved === "1" || saved === "true") return true;
  } catch {
    // ignore
  }
  return true;
}

export const THEMES = {
  "ali-warm": {
    id: "ali-warm",
    label: "Warm Editorial",
    swatch: "linear-gradient(135deg, #FCF8F5, #FFD25A, #FF9166, #4EC6E8)",
    heroClass: "bg-gradient-to-br from-[#1E2028] via-[#262934] to-[#181A1F]",
    sidebarClass: "bg-[#FCF8F5]",
    badgeClass: "bg-[#FFD25A]/25 border-[#FFD25A]/50 text-[#181A1F]",
    dotClass: "bg-emerald-500",
    navActiveClass: "bg-[#FF9166] text-white shadow-sm",
    mobileActiveClass: "text-[#FF8559]",
    ctaBtnClass: "bg-[#FF9166] hover:bg-[#F27D52] text-[#181A1F] font-extrabold shadow-sm",
    userBubbleClass: "bg-[#181A1F] text-white shadow-sm rounded-br-sm",
    avatarClass: "bg-gradient-to-br from-[#FFD25A] via-[#FF9166] to-[#4EC6E8] text-[#181A1F]",
    insightBadgeClass: "bg-[#4EC6E8]/15 text-[#0E7490] border border-[#4EC6E8]/40",
    pillActiveClass: "bg-[#FF9166] text-[#181A1F] shadow-xs",
    accentTextClass: "text-[#E66C3E]",
    chartPrimary: "#FF9166",
    chartSecondary: "#4EC6E8"
  },
  "aci-vibrant": {
    id: "aci-vibrant",
    label: "Vibrant",
    swatch: "linear-gradient(135deg, #4f46e5, #e11d48, #f97316)",
    heroClass: "bg-[radial-gradient(ellipse_at_top_right,_#e11d48_0%,_#5b21b6_48%,_#1e1b4b_100%)]",
    sidebarClass: "bg-gradient-to-b from-white via-white to-rose-50/50",
    badgeClass: "bg-white/15 border-white/25 text-amber-200",
    dotClass: "bg-emerald-400",
    navActiveClass: "bg-gradient-to-r from-rose-600 to-orange-500 text-white shadow-md shadow-rose-500/20",
    mobileActiveClass: "text-rose-600",
    ctaBtnClass: "bg-gradient-to-r from-rose-600 via-pink-600 to-orange-500 hover:brightness-110 text-white shadow-md shadow-rose-500/25",
    userBubbleClass: "bg-gradient-to-r from-indigo-600 via-purple-600 to-rose-600 text-white shadow-md rounded-br-sm",
    avatarClass: "bg-gradient-to-br from-rose-500 via-amber-500 to-indigo-600 text-white",
    insightBadgeClass: "bg-gradient-to-r from-indigo-50 to-rose-50 text-rose-700 border border-rose-200",
    pillActiveClass: "bg-gradient-to-r from-purple-600 to-rose-600 text-white shadow-xs",
    accentTextClass: "text-rose-600",
    chartPrimary: "#e11d48",
    chartSecondary: "#7c3aed"
  },
  "ocean-teal": {
    id: "ocean-teal",
    label: "Ocean",
    swatch: "linear-gradient(135deg, #0284c7, #0d9488, #10b981)",
    heroClass: "bg-[radial-gradient(ellipse_at_top_right,_#10b981_0%,_#0369a1_50%,_#082f49_100%)]",
    sidebarClass: "bg-gradient-to-b from-white via-white to-cyan-50/50",
    badgeClass: "bg-white/15 border-white/25 text-emerald-200",
    dotClass: "bg-amber-300",
    navActiveClass: "bg-gradient-to-r from-cyan-600 to-emerald-500 text-white shadow-md shadow-cyan-500/20",
    mobileActiveClass: "text-cyan-600",
    ctaBtnClass: "bg-gradient-to-r from-cyan-600 to-emerald-500 hover:brightness-110 text-white shadow-md",
    userBubbleClass: "bg-gradient-to-r from-sky-600 to-teal-600 text-white shadow-md rounded-br-sm",
    avatarClass: "bg-gradient-to-br from-sky-500 via-cyan-500 to-emerald-500 text-white",
    insightBadgeClass: "bg-gradient-to-r from-cyan-50 to-emerald-50 text-teal-700 border border-teal-200",
    pillActiveClass: "bg-gradient-to-r from-cyan-600 to-emerald-600 text-white shadow-xs",
    accentTextClass: "text-cyan-600",
    chartPrimary: "#0891b2",
    chartSecondary: "#10b981"
  },
  "royal-sunset": {
    id: "royal-sunset",
    label: "Sunset",
    swatch: "linear-gradient(135deg, #2563eb, #9333ea, #f59e0b)",
    heroClass: "bg-[radial-gradient(ellipse_at_top_right,_#f59e0b_0%,_#3730a3_50%,_#0f172a_100%)]",
    sidebarClass: "bg-gradient-to-b from-white via-white to-amber-50/40",
    badgeClass: "bg-white/15 border-white/25 text-amber-200",
    dotClass: "bg-emerald-400",
    navActiveClass: "bg-gradient-to-r from-blue-600 to-amber-500 text-white shadow-md shadow-blue-500/20",
    mobileActiveClass: "text-blue-600",
    ctaBtnClass: "bg-gradient-to-r from-blue-600 via-indigo-600 to-amber-500 hover:brightness-110 text-white shadow-md",
    userBubbleClass: "bg-gradient-to-r from-blue-600 to-violet-600 text-white shadow-md rounded-br-sm",
    avatarClass: "bg-gradient-to-br from-blue-600 via-indigo-500 to-amber-500 text-white",
    insightBadgeClass: "bg-gradient-to-r from-blue-50 to-amber-50 text-indigo-700 border border-indigo-200",
    pillActiveClass: "bg-gradient-to-r from-blue-600 to-amber-500 text-white shadow-xs",
    accentTextClass: "text-blue-600",
    chartPrimary: "#2563eb",
    chartSecondary: "#f59e0b"
  },
  "midnight-dark": {
    id: "midnight-dark",
    label: "Neon Dark",
    swatch: "linear-gradient(135deg, #070b15, #4f46e5, #d946ef)",
    heroClass: "bg-[radial-gradient(ellipse_at_top_right,_#9333ea_0%,_#1e1b4b_50%,_#090d1f_100%)] border-b border-fuchsia-500/35 shadow-lg shadow-indigo-950/50",
    sidebarClass: "bg-gradient-to-b from-[#070b15] via-[#0b1122] to-[#130f29] border-r border-indigo-500/25",
    badgeClass: "bg-fuchsia-500/20 border-fuchsia-400/35 text-fuchsia-200",
    dotClass: "bg-cyan-400",
    navActiveClass: "bg-gradient-to-r from-fuchsia-600 via-purple-600 to-indigo-600 text-white shadow-lg shadow-fuchsia-500/25 ring-1 ring-fuchsia-400/35",
    mobileActiveClass: "text-fuchsia-400",
    ctaBtnClass: "bg-gradient-to-r from-cyan-500 via-blue-600 to-fuchsia-600 hover:brightness-110 text-white shadow-md shadow-cyan-500/20",
    userBubbleClass: "bg-gradient-to-r from-indigo-600 to-fuchsia-600 text-white shadow-md rounded-br-sm",
    avatarClass: "bg-gradient-to-br from-cyan-500 to-fuchsia-600 text-white",
    insightBadgeClass: "bg-indigo-500/20 text-cyan-300 border border-cyan-500/30",
    pillActiveClass: "bg-gradient-to-r from-fuchsia-600 to-indigo-600 text-white shadow-xs",
    accentTextClass: "text-cyan-400",
    chartPrimary: "#38bdf8",
    chartSecondary: "#e879f9"
  }
};

const ThemeContext = createContext(null);

export function ThemeProvider({ children }) {
  const [themeId, setThemeId] = useState(() => {
    try {
      const saved = localStorage.getItem(THEME_STORAGE_KEY);
      if (saved && THEMES[saved]) return saved;
    } catch {
      // ignore
    }
    return "ali-warm";
  });

  const [fx3d, setFx3d] = useState(detectInitialFx3d);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", themeId);
    try {
      localStorage.setItem(THEME_STORAGE_KEY, themeId);
    } catch {
      // ignore
    }
  }, [themeId]);

  useEffect(() => {
    document.documentElement.setAttribute("data-3d-fx", fx3d ? "on" : "off");
    try {
      localStorage.setItem(FX3D_STORAGE_KEY, fx3d ? "1" : "0");
    } catch {
      // ignore
    }
  }, [fx3d]);

  const theme = THEMES[themeId] || THEMES["ali-warm"];

  return (
    <ThemeContext.Provider
      value={{
        themeId,
        theme,
        themes: THEMES,
        setThemeId,
        fx3d,
        setFx3d,
        toggleFx3d: () => setFx3d((prev) => !prev)
      }}
    >
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme() {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used inside ThemeProvider");
  }
  return ctx;
}
