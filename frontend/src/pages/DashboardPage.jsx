import React, { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Bot,
  Calendar,
  CheckCircle2,
  Clock,
  Download,
  FileSpreadsheet,
  Filter,
  IndianRupee,
  Info,
  Layers,
  Loader2,
  Package,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  TrendingUp,
  Users
} from "lucide-react";
import { api } from "../api/client";
import { getBranchMeta } from "../constants/branches";
import { analyzeDatasetCapabilities } from "../constants/datasetCapabilities";
import { useAuth } from "../context/AuthContext";
import { useTheme } from "../context/ThemeContext";
import AnimatedCounter from "../components/3d/AnimatedCounter";
import Tilt3DCard from "../components/3d/Tilt3DCard";

const AutoCoat3DScene = lazy(() => import("../components/3d/AutoCoat3DScene"));
const Chart3DShowcase = lazy(() => import("../components/3d/Chart3DShowcase"));
const Trend3DShowcase = lazy(() => import("../components/3d/Trend3DShowcase"));

const CHART_COLORS = ["#2563eb", "#0d9488", "#f59e0b", "#7c3aed", "#ef4444", "#10b981", "#0284c7", "#ec4899"];

function formatTimestamp(ts) {
  if (!ts) return "Not synced yet";
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? String(ts) : d.toLocaleString();
}

function formatDateWithMonth(isoDate) {
  if (!isoDate) return "";
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(isoDate));
  if (!m) return String(isoDate);
  const dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  if (Number.isNaN(dt.getTime())) return String(isoDate);
  return dt.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
}

function formatINR(val, compact = false) {
  const num = Number(val || 0);
  if (compact) {
    if (num >= 10000000) return `₹${(num / 10000000).toFixed(2)} Cr`;
    if (num >= 100000) return `₹${(num / 100000).toFixed(2)} L`;
    if (num >= 1000) return `₹${(num / 1000).toFixed(1)} K`;
  }
  return `₹${num.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function formatNum2(val) {
  return Number(val || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function isMoneyMetric(colName = "") {
  return ["amount", "sale", "subtotal", "grand", "tax", "gst", "cgst", "sgst", "igst", "revenue", "value", "cost"].some((k) =>
    colName.toLowerCase().includes(k)
  );
}

/**
 * Render category labels on a single SVG line so long party/item names never wrap and collide vertically.
 */
function SingleLineYAxisTick({ x = 0, y = 0, payload }) {
  const full = String(payload?.value ?? "");
  const short = full.length > 21 ? `${full.slice(0, 20).trimEnd()}…` : full;
  return (
    <g transform={`translate(${x},${y})`}>
      <text x={-6} y={0} dy={4} textAnchor="end" fill="#334155" fontSize={11}>
        {short}
        <title>{full}</title>
      </text>
    </g>
  );
}

const INSIGHT_SHORTCUTS = [
  { bucket: "sales", requires: ["hasDate"], label: "Today's Total Sale", prompt: "What is today's total sale" },
  { bucket: "sales", requires: ["hasDate"], label: "Daily vs Yesterday", prompt: "How much is today's sale compared to yesterday?" },
  { bucket: "sales", requires: ["hasDate"], label: "Predict Next Month", prompt: "Predict next month sale" },
  { bucket: "sales", requires: ["hasParty"], label: "Top 5 Parties", prompt: "Top 5 highest volume party Sale" },
  { bucket: "sales", requires: ["hasGst"], label: "GST Breakdown", prompt: "Total GST tax breakdown (CGST, SGST, IGST)" },
  { bucket: "purchase", requires: ["hasPo", "hasPendingStatus"], label: "Pending POs", prompt: "How many Purchase Orders (PO) are pending today?" },
  { bucket: "purchase", requires: ["hasDate"], label: "Monthly Purchase", prompt: "Show month-wise purchase summary" },
  { bucket: "purchase", requires: ["hasDate"], label: "Predict Next Month", prompt: "Predict next month purchase" },
  { bucket: "purchase", requires: ["hasParty"], label: "Top Suppliers", prompt: "Top 5 suppliers by purchase amount" },
  { bucket: "purchase", requires: ["hasTransType"], label: "Trans Type Summary", prompt: "Show trans type wise summary" },
  { bucket: "store", requires: ["hasStock"], label: "Stock Summary", prompt: "Show today's total stock summary" }
];

export default function DashboardPage() {
  const { user, activeBranch } = useAuth();
  const { theme, themeId, fx3d } = useTheme();
  const isDarkTheme = themeId === "midnight-dark";
  const navigate = useNavigate();
  const branchMeta = getBranchMeta(activeBranch);
  const isAdmin = user?.role === "admin";
  const canUseChatbot = isAdmin || user?.can_use_chatbot !== false;
  const [kpis, setKpis] = useState(null);
  const [datasets, setDatasets] = useState([]);
  const [selectedTable, setSelectedTable] = useState("");
  const [filters, setFilters] = useState({
    start_date: "",
    end_date: "",
    month: "",
    inv_type: "ALL",
    unitcode: "ALL"
  });
  const [monthSearch, setMonthSearch] = useState("");
  const [trendMode, setTrendMode] = useState("value");
  const [trendView, setTrendView] = useState("area");
  const [breakdownIdx, setBreakdownIdx] = useState(0);
  const [hoveredBreakdownIdx, setHoveredBreakdownIdx] = useState(null);
  const [topChartMode, setTopChartMode] = useState("3d");
  const [preview, setPreview] = useState({ columns: [], rows: [] });
  const [loading, setLoading] = useState(true);
  const [filtering, setFiltering] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [error, setError] = useState("");

  const loadDashboard = useCallback(async (activeFilters = filters, isInitial = false) => {
    if (!activeBranch) return;
    if (isInitial) setLoading(true);
    else setFiltering(true);
    setError("");
    try {
      const [kpiData, dsData] = await Promise.all([
        api.getDashboardKpis(activeFilters, activeBranch),
        api.getDatasets(activeBranch)
      ]);
      setKpis(kpiData);
      const dsList = dsData.datasets || [];
      setDatasets(dsList);
      setSelectedTable((cur) => {
        if (dsList.length === 0) return "";
        if (!cur || !dsList.some((d) => d.table_name === cur)) return dsList[0].table_name;
        return cur;
      });
    } catch (err) {
      setError(err.message || "Failed to load dashboard");
    } finally {
      setLoading(false);
      setFiltering(false);
    }
  }, [activeBranch]);

  useEffect(() => {
    const cleared = { start_date: "", end_date: "", month: "", inv_type: "ALL", unitcode: "ALL" };
    setFilters(cleared);
    setMonthSearch("");
    setSelectedTable("");
    loadDashboard(cleared, true);
  }, [activeBranch, loadDashboard]);

  const updateFilter = (patch) => {
    const next = { ...filters, ...patch };
    setFilters(next);
    loadDashboard(next, false);
  };

  const resetFilters = () => {
    const cleared = { start_date: "", end_date: "", month: "", inv_type: "ALL", unitcode: "ALL" };
    setFilters(cleared);
    setMonthSearch("");
    loadDashboard(cleared, false);
  };

  useEffect(() => {
    setBreakdownIdx(0);
    setHoveredBreakdownIdx(null);
  }, [selectedTable]);

  useEffect(() => {
    setHoveredBreakdownIdx(null);
  }, [breakdownIdx]);

  useEffect(() => {
    if (!selectedTable || !isAdmin || !activeBranch) {
      setPreview({ columns: [], rows: [] });
      return;
    }
    let active = true;
    setPreviewLoading(true);
    api
      .getDatasetPreview(selectedTable, 15, activeBranch)
      .then((res) => {
        if (active) setPreview(res);
      })
      .catch(() => {
        if (active) setPreview({ columns: [], rows: [] });
      })
      .finally(() => {
        if (active) setPreviewLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedTable, isAdmin, activeBranch]);

  const activeTableKpi = kpis?.tables?.find((t) => t.table_name === selectedTable) || kpis?.tables?.[0];
  const primarySummary = activeTableKpi?.numeric_summaries?.[0];
  const primaryCol = activeTableKpi?.primary_metric || primarySummary?.column || "amount";
  const periodCmp = activeTableKpi?.period_comparison;
  const extra = activeTableKpi?.extra_metrics || {};
  const timeSeries = activeTableKpi?.time_series || [];
  const topEntities = activeTableKpi?.top_entities || [];
  const breakdowns = activeTableKpi?.categorical_breakdowns || [];
  const activeBreakdown = breakdowns[breakdownIdx] || breakdowns[0];
  const availFilters = activeTableKpi?.available_filters || {};
  const availMonths = availFilters.months || [];
  const alerts = activeTableKpi?.alerts || [];
  const datasetCaps = analyzeDatasetCapabilities(datasets);
  const visibleShortcuts = INSIGHT_SHORTCUTS.filter((item) => datasetCaps.supportsItem(item));
  const hasActiveFilter = Boolean(
    filters.start_date || filters.end_date || filters.month || filters.inv_type !== "ALL" || filters.unitcode !== "ALL"
  );

  const selectMonthOption = (mObj) => {
    if (!mObj) {
      setMonthSearch("");
      updateFilter({ month: "", start_date: "", end_date: "" });
      return;
    }
    setMonthSearch(mObj.label);
    updateFilter({
      month: mObj.value,
      start_date: mObj.start_date,
      end_date: mObj.end_date
    });
  };

  const handleMonthSearchChange = (rawText) => {
    setMonthSearch(rawText);
    const q = rawText.trim().toLowerCase();
    if (!q) {
      if (filters.month) {
        updateFilter({ month: "", start_date: "", end_date: "" });
      }
      return;
    }
    const exact = availMonths.find(
      (m) =>
        m.label.toLowerCase() === q ||
        m.short_label.toLowerCase() === q ||
        m.value.toLowerCase() === q ||
        m.label.split(" ")[0].toLowerCase() === q
    );
    if (exact) {
      if (exact.value !== filters.month) {
        updateFilter({ month: exact.value, start_date: exact.start_date, end_date: exact.end_date });
      }
      return;
    }
    if (q.length >= 3) {
      const prefixMatches = availMonths.filter(
        (m) =>
          m.label.toLowerCase().startsWith(q) ||
          m.short_label.toLowerCase().startsWith(q) ||
          m.value.toLowerCase().includes(q)
      );
      if (prefixMatches.length === 1 && prefixMatches[0].value !== filters.month) {
        updateFilter({
          month: prefixMatches[0].value,
          start_date: prefixMatches[0].start_date,
          end_date: prefixMatches[0].end_date
        });
      }
    }
  };
  const tableBarData = (kpis?.tables || []).map((t) => ({ name: t.table_name, records: t.row_count }));

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24 text-slate-500 gap-2.5">
        <Loader2 className="w-5 h-5 animate-spin text-blue-600" />
        <span className="text-sm font-medium">Loading live ERP analytics dashboard...</span>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Executive Hero Banner */}
      <div className={`relative overflow-hidden rounded-2xl ${theme.heroClass} text-white p-5 sm:p-6 shadow-md animate-3d-enter`}>
        {fx3d && (
          <Suspense fallback={null}>
            <AutoCoat3DScene variant="hero" className="opacity-85" />
          </Suspense>
        )}
        <div className="relative z-10 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full aci-logo-pill text-[11px] font-extrabold shadow-xs">
                <img src="/alfa-logo.png" alt="ACI" className="h-3.5 w-auto object-contain" />
                {branchMeta.name}
              </div>
              <div className={`inline-flex items-center gap-2 px-2.5 py-1 rounded-full border text-[11px] font-semibold ${theme.badgeClass}`}>
                <span className={`w-2 h-2 rounded-full ${theme.dotClass} animate-pulse`} />
                {activeTableKpi?.department || "ERP Branch"} Overview
              </div>
            </div>
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight">
              {branchMeta.name} — ERP Intelligence &amp; Analytics
            </h1>
            <p className="text-xs sm:text-sm text-slate-300 flex items-center gap-2 flex-wrap">
              <span className="inline-flex items-center gap-1">
                <Clock className="w-3.5 h-3.5 text-slate-400" />
                Synced: {formatTimestamp(kpis?.last_sync_timestamp)}
              </span>
              {(availFilters.min_date && availFilters.max_date) || timeSeries.length > 0 ? (
                <span className="inline-flex items-center gap-1 text-slate-300">
                  • <Calendar className="w-3.5 h-3.5 text-slate-400" />
                  {availFilters.min_date && availFilters.max_date
                    ? `${formatDateWithMonth(availFilters.min_date)} to ${formatDateWithMonth(availFilters.max_date)}`
                    : `${formatDateWithMonth(timeSeries[0].date)} to ${formatDateWithMonth(timeSeries[timeSeries.length - 1].date)}`}
                </span>
              ) : null}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {datasets.length > 1 && (
              <select
                value={selectedTable}
                onChange={(e) => setSelectedTable(e.target.value)}
                className="text-xs rounded-xl bg-white/10 border border-white/20 text-white px-3 py-2 font-medium focus:outline-none"
              >
                {datasets.map((d) => (
                  <option key={d.table_name} value={d.table_name} className="text-slate-900">
                    {d.department} ({d.table_name})
                  </option>
                ))}
              </select>
            )}
            {canUseChatbot && datasets.length > 0 && (
              <button
                onClick={() => navigate("/chat")}
                className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold transition shadow-sm ${theme.ctaBtnClass}`}
              >
                <Bot className="w-3.5 h-3.5" />
                Ask AI Copilot
              </button>
            )}
            <button
              onClick={() => loadDashboard(filters, false)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white/10 hover:bg-white/20 border border-white/15 text-xs font-semibold text-white transition"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${filtering ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>
        </div>
      </div>

      {/* Live Interactive Filter Bar */}
      {datasets.length > 0 && (
        <Tilt3DCard
          maxTilt={2}
          scale={1.004}
          glowColor="rgba(99, 102, 241, 0.14)"
          className="erp-surface-filter border rounded-2xl p-3.5 erp-card-3d animate-3d-enter hover:shadow-lg transition-all flex flex-wrap items-center justify-between gap-3"
        >
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="inline-flex items-center gap-1.5 text-xs font-bold text-indigo-700 mr-1">
              <span className="w-6 h-6 rounded-lg bg-gradient-to-br from-blue-600 to-indigo-600 text-white flex items-center justify-center shadow-xs depth-layer-sm">
                <Filter className="w-3.5 h-3.5" />
              </span>
              Live Filters
            </span>

            {availMonths.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <select
                  aria-label="Filter by month name"
                  value={filters.month}
                  onChange={(e) => {
                    const picked = availMonths.find((m) => m.value === e.target.value) || null;
                    selectMonthOption(picked);
                  }}
                  className="border border-slate-200 rounded-xl px-2.5 py-1.5 text-xs bg-slate-50 font-medium text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="">All Months</option>
                  {availMonths.map((m) => (
                    <option key={m.value} value={m.value}>
                      {m.label} ({m.records.toLocaleString("en-IN")})
                    </option>
                  ))}
                </select>
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                  <input
                    type="text"
                    list="dashboard-month-options"
                    value={monthSearch}
                    onChange={(e) => handleMonthSearchChange(e.target.value)}
                    placeholder="Month search (May, Oct...)"
                    className="border border-slate-200 rounded-xl pl-8 pr-2.5 py-1.5 text-xs bg-slate-50 text-slate-700 w-44 focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                  <datalist id="dashboard-month-options">
                    {availMonths.map((m) => (
                      <option key={m.value} value={m.label} />
                    ))}
                  </datalist>
                </div>
              </div>
            )}

            {availFilters.min_date && (
              <>
                <div className="flex items-center gap-1.5 text-xs">
                  <span className="text-slate-400 font-medium">From</span>
                  <input
                    type="date"
                    min={availFilters.min_date}
                    max={availFilters.max_date}
                    value={filters.start_date}
                    onChange={(e) => {
                      setMonthSearch("");
                      updateFilter({ month: "", start_date: e.target.value });
                    }}
                    className="border border-slate-200 rounded-xl px-2.5 py-1.5 text-xs bg-slate-50 text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                </div>
                <div className="flex items-center gap-1.5 text-xs">
                  <span className="text-slate-400 font-medium">To</span>
                  <input
                    type="date"
                    min={availFilters.min_date}
                    max={availFilters.max_date}
                    value={filters.end_date}
                    onChange={(e) => {
                      setMonthSearch("");
                      updateFilter({ month: "", end_date: e.target.value });
                    }}
                    className="border border-slate-200 rounded-xl px-2.5 py-1.5 text-xs bg-slate-50 text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                </div>
              </>
            )}

            {availFilters.inv_types?.length > 0 && (
              <div className="inline-flex items-center rounded-xl bg-slate-100 p-0.5 text-xs font-semibold">
                {["ALL", ...availFilters.inv_types].map((t) => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => updateFilter({ inv_type: t })}
                    className={`px-2.5 py-1 rounded-lg transition ${
                      filters.inv_type === t ? "bg-white text-blue-600 shadow-xs" : "text-slate-600 hover:text-slate-900"
                    }`}
                  >
                    {t === "ALL" ? "All Types" : t}
                  </button>
                ))}
              </div>
            )}

            {availFilters.unitcodes?.length > 1 && (
              <select
                value={filters.unitcode}
                onChange={(e) => updateFilter({ unitcode: e.target.value })}
                className="border border-slate-200 rounded-xl px-2.5 py-1.5 text-xs bg-slate-50 font-medium text-slate-700"
              >
                <option value="ALL">All Units</option>
                {availFilters.unitcodes.map((u) => (
                  <option key={u} value={u}>
                    {u}
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="flex items-center gap-2">
            {filtering && <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-600" />}
            {hasActiveFilter && (
              <button
                type="button"
                onClick={resetFilters}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-xs font-semibold text-slate-700 transition"
              >
                <RotateCcw className="w-3 h-3" />
                Clear
              </button>
            )}
          </div>
        </Tilt3DCard>
      )}

      {/* Business Alert Strip */}
      {alerts.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {alerts.map((al, i) => {
            const isWarn = al.level === "warning";
            const isSucc = al.level === "success";
            const Icon = isWarn ? AlertTriangle : isSucc ? CheckCircle2 : Info;
            const style = isWarn
              ? "erp-surface-amber text-amber-900"
              : isSucc
              ? "erp-surface-emerald text-emerald-900"
              : "erp-surface-cobalt text-blue-900";
            const iconBg = isWarn
              ? "from-amber-500 to-orange-500"
              : isSucc
              ? "from-teal-500 to-emerald-600"
              : "from-blue-500 to-indigo-600";
            return (
              <div key={i} className={`animate-3d-levitate ${i === 1 ? "float-delay-1" : i === 2 ? "float-delay-2" : ""}`}>
                <Tilt3DCard
                  maxTilt={5}
                  scale={1.018}
                  glowColor={isSucc ? "rgba(16, 185, 129, 0.22)" : isWarn ? "rgba(245, 158, 11, 0.22)" : "rgba(59, 130, 246, 0.22)"}
                  className={`flex items-start gap-3 rounded-2xl border px-4 py-3 text-xs erp-card-3d animate-3d-enter ${style}`}
                >
                  <div className={`w-7 h-7 rounded-xl bg-gradient-to-br ${iconBg} text-white flex items-center justify-center shrink-0 shadow-sm depth-layer-sm animate-3d-float`}>
                    <Icon className="w-3.5 h-3.5" />
                  </div>
                  <div>
                    <div className="font-bold text-slate-900">{al.title}</div>
                    <div className="opacity-85 text-[11px]">{al.message}</div>
                  </div>
                </Tilt3DCard>
              </div>
            );
          })}
        </div>
      )}

      {error && (
        <div className="bg-rose-50 border border-rose-200 text-rose-700 text-xs rounded-xl p-3">{error}</div>
      )}

      {/* 4 Executive KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="animate-3d-levitate h-full">
          <Tilt3DCard
            maxTilt={7}
            scale={1.022}
            glowColor="rgba(79, 70, 229, 0.24)"
            topBeamClass="bg-gradient-to-r from-blue-600 via-indigo-500 to-cyan-400"
            className="h-full erp-surface-cobalt border rounded-2xl p-4 erp-card-3d hover:shadow-2xl transition-all animate-3d-enter"
          >
            <div className="flex items-center justify-between pt-0.5">
              <span className="text-xs font-bold text-indigo-700 uppercase tracking-wide">
                Total {primaryCol.replace(/_/g, " ")}
              </span>
              <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-blue-600 via-indigo-600 to-cyan-500 text-white flex items-center justify-center shadow-lg shadow-indigo-500/30 depth-layer-md animate-3d-float">
                {isMoneyMetric(primaryCol) ? <IndianRupee className="w-4 h-4" /> : <Package className="w-4 h-4" />}
              </div>
            </div>
            <div className="text-2xl font-extrabold text-slate-900 tabular-nums mt-2 depth-layer-sm">
              {primarySummary ? (
                <AnimatedCounter
                  value={primarySummary.sum}
                  formatter={(n) =>
                    isMoneyMetric(primaryCol) ? formatINR(n, true) : formatNum2(n)
                  }
                />
              ) : (
                "0.00"
              )}
            </div>
            <div className="text-[11px] text-slate-600 mt-1 tabular-nums">
              {primarySummary
                ? `Exact: ${isMoneyMetric(primaryCol) ? formatINR(primarySummary.sum) : formatNum2(primarySummary.sum)} • Avg ${
                    isMoneyMetric(primaryCol) ? formatINR(primarySummary.avg) : formatNum2(primarySummary.avg)
                  }`
                : "Sync ERP dataset to compute metrics"}
            </div>
          </Tilt3DCard>
        </div>

        <div className="animate-3d-levitate float-delay-1 h-full">
          <Tilt3DCard
            maxTilt={7}
            scale={1.022}
            glowColor="rgba(16, 185, 129, 0.24)"
            topBeamClass="bg-gradient-to-r from-teal-500 via-emerald-500 to-cyan-400"
            className="h-full erp-surface-emerald border rounded-2xl p-4 erp-card-3d hover:shadow-2xl transition-all animate-3d-enter"
          >
            <div className="flex items-center justify-between pt-0.5">
              <span className="text-xs font-bold text-teal-700 uppercase tracking-wide">
                Latest Day Activity
              </span>
              <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-teal-500 via-emerald-500 to-green-500 text-white flex items-center justify-center shadow-lg shadow-emerald-500/30 depth-layer-md animate-3d-float float-delay-1">
                <TrendingUp className="w-4 h-4" />
              </div>
            </div>
            <div className="flex items-baseline gap-2 mt-2 depth-layer-sm">
              <span className="text-2xl font-extrabold text-slate-900 tabular-nums">
                <AnimatedCounter
                  value={periodCmp ? periodCmp.latest_value : kpis?.total_records ?? 0}
                  formatter={(n) =>
                    periodCmp
                      ? (isMoneyMetric(primaryCol) ? formatINR(n, true) : formatNum2(n))
                      : Math.round(n).toLocaleString("en-IN")
                  }
                />
              </span>
              {periodCmp && (
                <span
                  className={`inline-flex items-center gap-0.5 text-[11px] font-bold px-2 py-0.5 rounded-full border ${
                    periodCmp.change_pct >= 0
                      ? "bg-emerald-100 border-emerald-300 text-emerald-800"
                      : "bg-rose-100 border-rose-300 text-rose-800"
                  }`}
                >
                  {periodCmp.change_pct >= 0 ? (
                    <ArrowUpRight className="w-3 h-3" />
                  ) : (
                    <ArrowDownRight className="w-3 h-3" />
                  )}
                  {periodCmp.change_pct >= 0 ? "+" : ""}
                  {periodCmp.change_pct}%
                </span>
              )}
            </div>
            <div className="text-[11px] text-slate-600 mt-1">
              {periodCmp
                ? `${periodCmp.latest_date} (${periodCmp.latest_records} rows) vs ${periodCmp.prev_date}`
                : `${kpis?.total_tables ?? 0} active table(s)`}
            </div>
          </Tilt3DCard>
        </div>

        <div className="animate-3d-levitate float-delay-2 h-full">
          <Tilt3DCard
            maxTilt={7}
            scale={1.022}
            glowColor="rgba(245, 158, 11, 0.24)"
            topBeamClass="bg-gradient-to-r from-amber-500 via-orange-500 to-rose-500"
            className="h-full erp-surface-amber border rounded-2xl p-4 erp-card-3d hover:shadow-2xl transition-all animate-3d-enter"
          >
            <div className="flex items-center justify-between pt-0.5">
              <span className="text-xs font-bold text-amber-700 uppercase tracking-wide">
                {extra.total_tax !== undefined ? "Total GST / Tax" : "Active Records"}
              </span>
              <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-amber-500 via-orange-500 to-rose-500 text-white flex items-center justify-center shadow-lg shadow-amber-500/30 depth-layer-md animate-3d-float float-delay-2">
                <Layers className="w-4 h-4" />
              </div>
            </div>
            <div className="text-2xl font-extrabold text-slate-900 tabular-nums mt-2 depth-layer-sm">
              <AnimatedCounter
                value={extra.total_tax !== undefined ? extra.total_tax : kpis?.total_records ?? 0}
                formatter={(n) =>
                  extra.total_tax !== undefined ? formatINR(n, true) : Math.round(n).toLocaleString("en-IN")
                }
              />
            </div>
            <div className="text-[11px] text-slate-600 mt-1 truncate">
              {extra.tax_breakdown
                ? Object.entries(extra.tax_breakdown)
                    .slice(0, 3)
                    .map(([k, v]) => `${k.replace(/_amt/i, "").toUpperCase()}: ${formatINR(v, true)}`)
                    .join(" • ")
                : `${kpis?.total_tables ?? 0} registered tables`}
            </div>
          </Tilt3DCard>
        </div>

        <div className="animate-3d-levitate float-delay-3 h-full">
          <Tilt3DCard
            maxTilt={7}
            scale={1.022}
            glowColor="rgba(192, 38, 211, 0.24)"
            topBeamClass="bg-gradient-to-r from-violet-600 via-fuchsia-500 to-rose-500"
            className="h-full erp-surface-violet border rounded-2xl p-4 erp-card-3d hover:shadow-2xl transition-all animate-3d-enter"
          >
            <div className="flex items-center justify-between pt-0.5">
              <span className="text-xs font-bold text-violet-700 uppercase tracking-wide">
                Volume &amp; Reach
              </span>
              <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-violet-600 via-fuchsia-600 to-pink-500 text-white flex items-center justify-center shadow-lg shadow-fuchsia-500/30 depth-layer-md animate-3d-float float-delay-3">
                <Users className="w-4 h-4" />
              </div>
            </div>
            <div className="text-2xl font-extrabold text-slate-900 tabular-nums mt-2 depth-layer-sm">
              <AnimatedCounter
                value={kpis?.total_records ?? 0}
                formatter={(n) => Math.round(n).toLocaleString("en-IN")}
              />{" "}
              <span className="text-xs font-semibold text-slate-500">rows</span>
            </div>
            <div className="text-[11px] text-slate-600 mt-1 flex items-center gap-2 flex-wrap">
              {extra.unique_parties !== undefined && <span>{extra.unique_parties} Parties</span>}
              {extra.unique_items !== undefined && <span>• {extra.unique_items} Items</span>}
              {extra.total_quantity !== undefined && (
                <span>• {formatNum2(extra.total_quantity)} Qty</span>
              )}
            </div>
          </Tilt3DCard>
        </div>
      </div>

      {/* Quick AI Insights Bar */}
      {canUseChatbot && visibleShortcuts.length > 0 && (
        <Tilt3DCard
          maxTilt={2}
          scale={1.004}
          glowColor="rgba(20, 184, 166, 0.16)"
          className="erp-surface-insights border rounded-2xl px-4 py-3 erp-card-3d animate-3d-enter flex flex-wrap items-center justify-between gap-2.5"
        >
          <div className="flex items-center gap-2 text-xs font-bold text-teal-700">
            <span className="w-6 h-6 rounded-lg bg-gradient-to-br from-teal-500 to-emerald-600 text-white flex items-center justify-center shadow-xs depth-layer-sm animate-3d-float">
              <Sparkles className="w-3.5 h-3.5" />
            </span>
            <span>Quick AI Insights:</span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {visibleShortcuts.map((item) => (
              <button
                key={item.label}
                type="button"
                onClick={() => navigate("/chat", { state: { initialPrompt: item.prompt } })}
                className="erp-insight-chip px-3.5 py-1.5 rounded-full border text-xs font-semibold hover:-translate-y-0.5 hover:shadow-md transition-all duration-200 active:scale-95"
              >
                {item.label} →
              </button>
            ))}
          </div>
        </Tilt3DCard>
      )}

      {datasets.length === 0 ? (
        <div className="bg-white border border-dashed border-slate-300 rounded-2xl p-8 text-center space-y-2">
          <FileSpreadsheet className="w-8 h-8 text-slate-400 mx-auto" />
          <div className="font-semibold text-slate-800 text-sm">
            {isAdmin
              ? `No active datasets yet in ${branchMeta.name}`
              : `No datasets approved for your account in ${branchMeta.name}`}
          </div>
          <p className="text-xs text-slate-500">
            {isAdmin
              ? `Open Admin Control to run Oracle ERP sync or inspect active data in the ${branchMeta.name} section.`
              : `Once Admin assigns dataset permissions for ${branchMeta.name} to your account, Dashboard charts and data will appear here.`}
          </p>
        </div>
      ) : (
        <>
          {timeSeries.length > 0 ? (() => {
            const metricLabel = trendMode === "value" ? primaryCol.replace(/_/g, " ") : "Transactions";
            const formatTrendNum = (val, compact = false) => {
              const num = Number(val || 0);
              if (trendMode === "value") {
                return isMoneyMetric(primaryCol) ? formatINR(num, compact) : formatNum2(num);
              }
              return Math.round(num).toLocaleString("en-IN");
            };
            const trendTotal = timeSeries.reduce((s, d) => s + Number(d?.[trendMode] || 0), 0);
            const trendAvg = trendTotal / Math.max(timeSeries.length, 1);
            const peakPoint = timeSeries.reduce(
              (best, pt) => (Number(pt?.[trendMode] || 0) >= Number(best?.[trendMode] || 0) ? pt : best),
              timeSeries[0]
            );
            const gridStroke = isDarkTheme ? "rgba(148, 163, 184, 0.14)" : "#e2e8f0";
            const axisTickFill = isDarkTheme ? "#94a3b8" : "#64748b";
            const show3dTrend = fx3d && trendView === "3d";

            const renderTrendTooltip = ({ active, payload, label }) => {
              if (!active || !payload || !payload.length) return null;
              const row = payload[0]?.payload || {};
              const val = Number(row?.[trendMode] || 0);
              const diffPct = trendAvg > 0 ? ((val - trendAvg) / trendAvg) * 100 : 0;
              return (
                <div
                  className={`rounded-xl px-3.5 py-2.5 text-xs border backdrop-blur-md shadow-xl space-y-1 ${
                    isDarkTheme
                      ? "bg-slate-950/95 border-cyan-500/35 text-slate-100"
                      : "bg-white/95 border-slate-200 text-slate-900"
                  }`}
                >
                  <div className="font-bold text-[11px] opacity-80">
                    {formatDateWithMonth(label)} ({label})
                  </div>
                  <div className="text-sm font-extrabold tabular-nums text-cyan-500">
                    {formatTrendNum(val)}{" "}
                    <span className="text-[11px] font-semibold opacity-75">{metricLabel}</span>
                  </div>
                  <div className="flex items-center justify-between gap-3 text-[11px] opacity-80 pt-0.5">
                    <span>{Number(row.records || 0).toLocaleString("en-IN")} txns</span>
                    <span
                      className={`font-bold ${
                        diffPct >= 0 ? "text-emerald-400" : "text-rose-400"
                      }`}
                    >
                      {diffPct >= 0 ? "+" : ""}
                      {diffPct.toFixed(0)}% vs avg
                    </span>
                  </div>
                </div>
              );
            };

            return (
              <div className="relative erp-surface-chart-cyan border rounded-2xl p-4 sm:p-5 erp-card-3d hover:shadow-xl transition-all space-y-3 animate-3d-enter">
                <div aria-hidden="true" className="pointer-events-none absolute inset-0 rounded-[inherit] overflow-hidden z-0">
                  <div className="erp-top-beam bg-gradient-to-r from-cyan-500 via-blue-500 to-fuchsia-500" />
                </div>
                <div className="relative z-10 flex flex-wrap items-center justify-between gap-2.5 pt-0.5">
                  <div>
                    <h2 className="text-sm sm:text-base font-bold text-slate-900 flex items-center gap-2">
                      <span className="w-2 h-2 rounded-full bg-cyan-400 animate-pulse shrink-0" />
                      Daily {primaryCol.replace(/_/g, " ").toUpperCase()} Trend
                    </h2>
                    <p className="text-xs text-slate-500 mt-0.5">
                      {availFilters.min_date && availFilters.min_date < timeSeries[0].date
                        ? `Latest ${timeSeries.length} date(s) (${timeSeries[0].date} to ${timeSeries[timeSeries.length - 1].date})`
                        : `Showing ${timeSeries.length} date(s) (${timeSeries[0].date} to ${timeSeries[timeSeries.length - 1].date})`}{" "}
                      in <span className="font-semibold text-slate-700">{activeTableKpi?.table_name}</span>
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="inline-flex rounded-xl bg-slate-100 p-1 text-[11px] font-semibold">
                      <button
                        type="button"
                        onClick={() => setTrendView("area")}
                        className={`px-2.5 py-1 rounded-lg transition ${
                          trendView === "area" ? "bg-white text-cyan-600 shadow-xs" : "text-slate-600"
                        }`}
                      >
                        Neon Area
                      </button>
                      <button
                        type="button"
                        onClick={() => setTrendView("bars")}
                        className={`px-2.5 py-1 rounded-lg transition ${
                          trendView === "bars" ? "bg-white text-indigo-600 shadow-xs" : "text-slate-600"
                        }`}
                      >
                        Glow Bars
                      </button>
                      {fx3d && (
                        <button
                          type="button"
                          onClick={() => setTrendView("3d")}
                          className={`px-2.5 py-1 rounded-lg transition ${
                            trendView === "3d" ? "bg-white text-fuchsia-600 shadow-xs" : "text-slate-600"
                          }`}
                        >
                          3D Skyline
                        </button>
                      )}
                    </div>

                    <div className="inline-flex rounded-xl bg-slate-100 p-1 text-xs font-semibold">
                      <button
                        type="button"
                        onClick={() => setTrendMode("value")}
                        className={`px-3 py-1 rounded-lg transition ${
                          trendMode === "value" ? "bg-white text-blue-600 shadow-xs" : "text-slate-600"
                        }`}
                      >
                        Value
                      </button>
                      <button
                        type="button"
                        onClick={() => setTrendMode("records")}
                        className={`px-3 py-1 rounded-lg transition ${
                          trendMode === "records" ? "bg-white text-blue-600 shadow-xs" : "text-slate-600"
                        }`}
                      >
                        Transactions
                      </button>
                    </div>
                  </div>
                </div>

                {/* Peak / Daily Average / Window Total Telemetry Pills */}
                <div className="flex flex-wrap items-center gap-2 text-[11px]">
                  {peakPoint && (
                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-rose-50 border border-rose-200 text-rose-700 font-semibold tabular-nums">
                      <span className="w-1.5 h-1.5 rounded-full bg-rose-500" />
                      Peak ({String(peakPoint.date).slice(5)}): {formatTrendNum(peakPoint[trendMode], isMoneyMetric(primaryCol))}
                    </span>
                  )}
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-indigo-50 border border-indigo-200 text-indigo-700 font-semibold tabular-nums">
                    Daily Avg: {formatTrendNum(trendAvg, isMoneyMetric(primaryCol))}
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-teal-50 border border-teal-200 text-teal-700 font-semibold tabular-nums">
                    Window Total ({timeSeries.length}d): {formatTrendNum(trendTotal, isMoneyMetric(primaryCol))}
                  </span>
                </div>

                {show3dTrend ? (
                  <Suspense
                    fallback={
                      <div className="h-[285px] flex items-center justify-center rounded-2xl bg-slate-900/10 text-xs text-slate-400">
                        Loading 3D trend skyline...
                      </div>
                    }
                  >
                    <Trend3DShowcase
                      data={timeSeries}
                      dataKey={trendMode}
                      valueFormatter={(v) => formatTrendNum(v, false)}
                      dateFormatter={(d) => formatDateWithMonth(d)}
                      metricLabel={metricLabel}
                      height={285}
                    />
                  </Suspense>
                ) : trendView === "bars" ? (
                  <div className="h-64 sm:h-72">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={timeSeries} margin={{ top: 12, right: 16, left: 4, bottom: 4 }}>
                        <defs>
                          <linearGradient id="erpTrendBarGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor={theme.chartPrimary} stopOpacity={0.95} />
                            <stop offset="100%" stopColor={theme.chartSecondary} stopOpacity={0.45} />
                          </linearGradient>
                          <linearGradient id="erpTrendPeakBar" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#f43f5e" stopOpacity={1} />
                            <stop offset="100%" stopColor="#a855f7" stopOpacity={0.55} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="4 4" stroke={gridStroke} vertical={false} />
                        <XAxis
                          dataKey="date"
                          minTickGap={26}
                          axisLine={{ stroke: gridStroke }}
                          tickLine={{ stroke: gridStroke }}
                          tick={{ fontSize: 11, fill: axisTickFill }}
                          tickFormatter={(v) => String(v).slice(5)}
                        />
                        <YAxis
                          width={64}
                          axisLine={false}
                          tickLine={false}
                          tick={{ fontSize: 11, fill: axisTickFill }}
                          tickFormatter={(v) => formatTrendNum(v, true)}
                        />
                        <Tooltip content={renderTrendTooltip} cursor={{ fill: isDarkTheme ? "rgba(56,189,248,0.08)" : "rgba(59,130,246,0.06)" }} />
                        <ReferenceLine
                          y={trendAvg}
                          stroke={isDarkTheme ? "rgba(167, 139, 250, 0.55)" : "rgba(99, 102, 241, 0.45)"}
                          strokeDasharray="5 5"
                        />
                        <Bar dataKey={trendMode} radius={[6, 6, 0, 0]} maxBarSize={18}>
                          {timeSeries.map((pt) => (
                            <Cell
                              key={pt.date}
                              fill={peakPoint && pt.date === peakPoint.date ? "url(#erpTrendPeakBar)" : "url(#erpTrendBarGrad)"}
                            />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                ) : (
                  <div className="h-64 sm:h-72">
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={timeSeries} margin={{ top: 14, right: 16, left: 4, bottom: 4 }}>
                        <defs>
                          <linearGradient id="erpTrendFill" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor={theme.chartPrimary} stopOpacity={isDarkTheme ? 0.44 : 0.34} />
                            <stop offset="60%" stopColor={theme.chartSecondary} stopOpacity={isDarkTheme ? 0.14 : 0.1} />
                            <stop offset="100%" stopColor={theme.chartSecondary} stopOpacity={0.01} />
                          </linearGradient>
                          <linearGradient id="erpTrendStroke" x1="0" y1="0" x2="1" y2="0">
                            <stop offset="0%" stopColor={theme.chartPrimary} />
                            <stop offset="60%" stopColor={theme.chartSecondary} />
                            <stop offset="100%" stopColor={theme.chartPrimary} />
                          </linearGradient>
                          <filter id="erpTrendGlow" x="-10%" y="-25%" width="120%" height="150%">
                            <feGaussianBlur stdDeviation="3" result="blur" />
                            <feMerge>
                              <feMergeNode in="blur" />
                              <feMergeNode in="SourceGraphic" />
                            </feMerge>
                          </filter>
                        </defs>
                        <CartesianGrid strokeDasharray="4 4" stroke={gridStroke} vertical={false} />
                        <XAxis
                          dataKey="date"
                          minTickGap={26}
                          axisLine={{ stroke: gridStroke }}
                          tickLine={{ stroke: gridStroke }}
                          tick={{ fontSize: 11, fill: axisTickFill }}
                          tickFormatter={(v) => String(v).slice(5)}
                        />
                        <YAxis
                          width={64}
                          axisLine={false}
                          tickLine={false}
                          tick={{ fontSize: 11, fill: axisTickFill }}
                          tickFormatter={(v) => formatTrendNum(v, true)}
                        />
                        <Tooltip
                          content={renderTrendTooltip}
                          cursor={{ stroke: theme.chartPrimary, strokeWidth: 1, strokeDasharray: "4 4", strokeOpacity: 0.6 }}
                        />
                        <ReferenceLine
                          y={trendAvg}
                          stroke={isDarkTheme ? "rgba(167, 139, 250, 0.55)" : "rgba(99, 102, 241, 0.45)"}
                          strokeDasharray="5 5"
                        />
                        <Area
                          type="monotone"
                          dataKey={trendMode}
                          stroke="url(#erpTrendStroke)"
                          strokeWidth={3}
                          fill="url(#erpTrendFill)"
                          filter="url(#erpTrendGlow)"
                          activeDot={{ r: 6, fill: "#38bdf8", stroke: "#ffffff", strokeWidth: 2 }}
                        />
                        {peakPoint && (
                          <ReferenceDot
                            x={peakPoint.date}
                            y={peakPoint[trendMode]}
                            r={5.5}
                            fill="#f43f5e"
                            stroke="#ffffff"
                            strokeWidth={2}
                          />
                        )}
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </div>
            );
          })() : null}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="relative erp-surface-chart-indigo border rounded-2xl p-4 sm:p-5 erp-card-3d hover:shadow-xl transition-all animate-3d-enter">
              <div aria-hidden="true" className="pointer-events-none absolute inset-0 rounded-[inherit] overflow-hidden z-0">
                <div className="erp-top-beam bg-gradient-to-r from-indigo-500 via-violet-500 to-cyan-400" />
              </div>
              <div className="relative z-10 flex items-center justify-between gap-2 mb-3 pt-0.5">
                <div className="min-w-0">
                  <h2 className="text-sm font-bold text-slate-900 truncate">
                    {topEntities.length > 0
                      ? `Top ${topEntities.length} Contributors (${topEntities[0]?.column || "Entity"})`
                      : "Records per Dataset Table"}
                  </h2>
                  <p className="text-[11px] text-slate-500 truncate">
                    {topEntities.length > 0
                      ? `Ranked by total ${primaryCol.replace(/_/g, " ")}`
                      : "Row distribution across active tables"}
                  </p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  {fx3d && (
                    <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-[11px] font-semibold">
                      <button
                        type="button"
                        onClick={() => setTopChartMode("3d")}
                        className={`px-2 py-1 rounded-md transition ${
                          topChartMode === "3d"
                            ? "bg-white text-indigo-600 shadow-xs"
                            : "text-slate-600 hover:text-slate-900"
                        }`}
                      >
                        3D Pillars
                      </button>
                      <button
                        type="button"
                        onClick={() => setTopChartMode("2d")}
                        className={`px-2 py-1 rounded-md transition ${
                          topChartMode === "2d"
                            ? "bg-white text-blue-600 shadow-xs"
                            : "text-slate-600 hover:text-slate-900"
                        }`}
                      >
                        2D Bar
                      </button>
                    </div>
                  )}
                  <Package className="w-4 h-4 text-blue-600 shrink-0" />
                </div>
              </div>

              {fx3d && topChartMode === "3d" ? (
                <Suspense
                  fallback={
                    <div className="h-[290px] flex items-center justify-center rounded-xl bg-slate-900/5 text-xs text-slate-400">
                      Loading interactive 3D showcase...
                    </div>
                  }
                >
                  <Chart3DShowcase
                    items={
                      topEntities.length > 0
                        ? topEntities
                        : tableBarData.map((t) => ({ name: t.name, value: t.records, records: t.records }))
                    }
                    colors={CHART_COLORS}
                    valueFormatter={(v) =>
                      topEntities.length > 0
                        ? (isMoneyMetric(primaryCol) ? formatINR(v, true) : formatNum2(v))
                        : Math.round(Number(v || 0)).toLocaleString("en-IN")
                    }
                    metricLabel={topEntities.length > 0 ? primaryCol.replace(/_/g, " ") : "records"}
                    height={290}
                  />
                </Suspense>
              ) : topEntities.length > 0 ? (
                <div style={{ height: `${Math.max(264, topEntities.length * 46 + 28)}px` }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={topEntities}
                      layout="vertical"
                      barCategoryGap="24%"
                      margin={{ top: 6, right: 20, left: 6, bottom: 6 }}
                    >
                      <CartesianGrid
                        strokeDasharray="4 4"
                        stroke={isDarkTheme ? "rgba(148, 163, 184, 0.14)" : "#f1f5f9"}
                        horizontal={false}
                      />
                      <XAxis
                        type="number"
                        minTickGap={24}
                        tick={{ fontSize: 10, fill: isDarkTheme ? "#94a3b8" : "#64748b" }}
                        tickFormatter={(v) =>
                          isMoneyMetric(primaryCol) ? formatINR(v, true) : Number(v).toLocaleString("en-IN")
                        }
                      />
                      <YAxis
                        type="category"
                        dataKey="name"
                        width={158}
                        interval={0}
                        tick={<SingleLineYAxisTick />}
                      />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: isDarkTheme ? "#0f172a" : "#ffffff",
                          borderRadius: "12px",
                          borderColor: isDarkTheme ? "#334155" : "#e2e8f0",
                          color: isDarkTheme ? "#f8fafc" : "#0f172a",
                          fontSize: "12px"
                        }}
                        itemStyle={{ color: isDarkTheme ? "#cbd5e1" : "#0f172a" }}
                        labelFormatter={(label) => String(label)}
                        formatter={(val) => [
                          isMoneyMetric(primaryCol) ? formatINR(val) : formatNum2(val),
                          primaryCol
                        ]}
                      />
                      <Bar dataKey="value" barSize={22} radius={[0, 6, 6, 0]}>
                        {topEntities.map((_, idx) => (
                          <Cell key={idx} fill={CHART_COLORS[idx % CHART_COLORS.length]} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <div className="h-60">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={tableBarData} margin={{ top: 8, right: 12, left: -12, bottom: 8 }}>
                      <XAxis dataKey="name" minTickGap={16} tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => Number(v).toLocaleString("en-IN")} />
                      <Tooltip />
                      <Bar dataKey="records" fill="#2563eb" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <Tilt3DCard
              maxTilt={3}
              scale={1.006}
              glowColor="rgba(20, 184, 166, 0.16)"
              topBeamClass="bg-gradient-to-r from-teal-500 via-emerald-500 to-cyan-400"
              className="erp-surface-chart-teal border rounded-2xl p-4 sm:p-5 erp-card-3d hover:shadow-xl transition-all animate-3d-enter flex flex-col"
            >
              <div className="relative z-10 pt-0.5 flex items-center justify-between gap-2 mb-3">
                <div>
                  <h2 className="text-sm font-bold text-slate-900">
                    {activeBreakdown
                      ? `Distribution by ${activeBreakdown.column.replace(/_/g, " ")}`
                      : "Numeric Metrics Summary"}
                  </h2>
                  <p className="text-[11px] text-slate-500">
                    {activeBreakdown ? "Share by category across records" : "Aggregated table column totals"}
                  </p>
                </div>
                {breakdowns.length > 1 && (
                  <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-[11px] font-semibold">
                    {breakdowns.map((b, idx) => (
                      <button
                        key={b.column}
                        type="button"
                        onClick={() => setBreakdownIdx(idx)}
                        className={`px-2.5 py-1 rounded-md transition ${
                          breakdownIdx === idx ? "bg-white text-blue-600 shadow-xs" : "text-slate-600"
                        }`}
                      >
                        {b.column}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {activeBreakdown ? (() => {
                const items = activeBreakdown.items || [];
                const totalCount = items.reduce((sum, it) => sum + Number(it.count || 0), 0);
                const topItem = items[0];
                const runnerUp = items[1];
                const focusedItem = hoveredBreakdownIdx !== null ? items[hoveredBreakdownIdx] : null;
                const focusedPct =
                  focusedItem && totalCount > 0
                    ? ((Number(focusedItem.count || 0) / totalCount) * 100).toFixed(1)
                    : null;
                const topPct =
                  topItem && totalCount > 0
                    ? ((Number(topItem.count || 0) / totalCount) * 100).toFixed(1)
                    : "0.0";
                const runnerPct =
                  runnerUp && totalCount > 0
                    ? ((Number(runnerUp.count || 0) / totalCount) * 100).toFixed(1)
                    : null;

                return (
                  <div className="relative z-10 flex-1 flex flex-col justify-between gap-4">
                    <div className="grid grid-cols-1 sm:grid-cols-12 items-center gap-4 my-auto py-1">
                      <div className="sm:col-span-5 relative h-56 sm:h-64">
                        <ResponsiveContainer width="100%" height="100%">
                          <PieChart>
                            <Pie
                              data={items}
                              dataKey="count"
                              nameKey="label"
                              cx="50%"
                              cy="50%"
                              startAngle={90}
                              endAngle={-270}
                              innerRadius={60}
                              outerRadius={92}
                              paddingAngle={3}
                              minAngle={4}
                              animationDuration={450}
                              onMouseEnter={(_, idx) => setHoveredBreakdownIdx(idx)}
                              onMouseLeave={() => setHoveredBreakdownIdx(null)}
                            >
                              {items.map((item, idx) => (
                                <Cell
                                  key={item.label || idx}
                                  fill={CHART_COLORS[idx % CHART_COLORS.length]}
                                  fillOpacity={
                                    hoveredBreakdownIdx === null || hoveredBreakdownIdx === idx ? 1 : 0.42
                                  }
                                  stroke="none"
                                  className="cursor-pointer transition-opacity duration-200"
                                />
                              ))}
                            </Pie>
                            <Tooltip
                              wrapperStyle={{ zIndex: 20 }}
                              contentStyle={{
                                backgroundColor: isDarkTheme ? "#0f172a" : "#ffffff",
                                borderRadius: "12px",
                                borderColor: isDarkTheme ? "#334155" : "#e2e8f0",
                                color: isDarkTheme ? "#f8fafc" : "#0f172a",
                                fontSize: "12px"
                              }}
                              itemStyle={{ color: isDarkTheme ? "#cbd5e1" : "#0f172a" }}
                              formatter={(val, name) => {
                                const pct = totalCount > 0 ? ((Number(val || 0) / totalCount) * 100).toFixed(1) : "0.0";
                                return [`${Number(val || 0).toLocaleString("en-IN")} (${pct}%)`, name];
                              }}
                            />
                          </PieChart>
                        </ResponsiveContainer>

                        {/* Center Donut Metric Readout */}
                        <div className="pointer-events-none absolute inset-0 z-10 flex flex-col items-center justify-center text-center px-6">
                          <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500 max-w-[100px] truncate">
                            {focusedItem ? focusedItem.label : "Total"}
                          </span>
                          <span className="text-lg sm:text-xl font-extrabold text-slate-900 tabular-nums leading-tight mt-0.5">
                            {Number(focusedItem ? focusedItem.count : totalCount).toLocaleString("en-IN")}
                          </span>
                          <span className="text-[10px] font-semibold text-teal-600 tabular-nums mt-0.5">
                            {focusedItem ? `${focusedPct}% share` : `${items.length} categories`}
                          </span>
                        </div>
                      </div>

                      <div className="sm:col-span-7 space-y-2 max-h-64 overflow-y-auto pr-1">
                        {items.map((item, idx) => {
                          const count = Number(item.count || 0);
                          const pct = totalCount > 0 ? (count / totalCount) * 100 : 0;
                          const color = CHART_COLORS[idx % CHART_COLORS.length];
                          const isHot = hoveredBreakdownIdx === idx;
                          return (
                            <div
                              key={item.label}
                              onMouseEnter={() => setHoveredBreakdownIdx(idx)}
                              onMouseLeave={() => setHoveredBreakdownIdx(null)}
                              className={`rounded-xl px-3 py-2 border transition-all cursor-pointer space-y-1.5 ${
                                isHot
                                  ? "bg-white border-teal-300 shadow-sm -translate-y-0.5"
                                  : "bg-slate-50/90 border-slate-100 hover:bg-white hover:shadow-xs"
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2 text-xs">
                                <span className="flex items-center gap-2 font-semibold text-slate-700 min-w-0">
                                  <span
                                    className="w-2.5 h-2.5 rounded-full shrink-0"
                                    style={{ backgroundColor: color }}
                                  />
                                  <span className="truncate">{item.label}</span>
                                </span>
                                <span className="flex items-center gap-2 shrink-0 tabular-nums">
                                  <span className="font-bold text-slate-900">{count.toLocaleString("en-IN")}</span>
                                  <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-md bg-white border border-slate-200 text-slate-600">
                                    {pct.toFixed(1)}%
                                  </span>
                                </span>
                              </div>
                              <div className="h-1.5 w-full rounded-full bg-slate-200/70 overflow-hidden">
                                <div
                                  className="h-full rounded-full transition-all duration-300"
                                  style={{
                                    width: `${Math.max(pct, 2.5)}%`,
                                    backgroundColor: color
                                  }}
                                />
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    {/* Stacked Share Bar + Key Summary Footer */}
                    <div className="mt-auto pt-3 border-t border-slate-200/80 space-y-2.5">
                      <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden flex gap-0.5">
                        {items.map((item, idx) => {
                          const pct = totalCount > 0 ? (Number(item.count || 0) / totalCount) * 100 : 0;
                          return (
                            <div
                              key={item.label || idx}
                              onMouseEnter={() => setHoveredBreakdownIdx(idx)}
                              onMouseLeave={() => setHoveredBreakdownIdx(null)}
                              title={`${item.label}: ${Number(item.count || 0).toLocaleString("en-IN")} (${pct.toFixed(1)}%)`}
                              className="h-full first:rounded-l-full last:rounded-r-full transition-opacity cursor-pointer"
                              style={{
                                width: `${Math.max(pct, 1.5)}%`,
                                backgroundColor: CHART_COLORS[idx % CHART_COLORS.length],
                                opacity: hoveredBreakdownIdx === null || hoveredBreakdownIdx === idx ? 1 : 0.4
                              }}
                            />
                          );
                        })}
                      </div>

                      <div className="grid grid-cols-3 gap-2">
                        <div className="rounded-xl bg-slate-50/90 border border-slate-200/80 px-2.5 py-2 min-w-0">
                          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                            Top Leader
                          </div>
                          <div className="text-xs font-bold text-slate-900 truncate mt-0.5">
                            {topItem ? topItem.label : "—"}
                          </div>
                          <div className="text-[10px] font-semibold text-teal-600 tabular-nums">
                            {topPct}% share
                          </div>
                        </div>

                        <div className="rounded-xl bg-slate-50/90 border border-slate-200/80 px-2.5 py-2 min-w-0">
                          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                            #2 Category
                          </div>
                          <div className="text-xs font-bold text-slate-900 truncate mt-0.5">
                            {runnerUp ? runnerUp.label : "Only 1 type"}
                          </div>
                          <div className="text-[10px] font-semibold text-blue-600 tabular-nums">
                            {runnerPct !== null ? `${runnerPct}% share` : "100% total"}
                          </div>
                        </div>

                        <div className="rounded-xl bg-slate-50/90 border border-slate-200/80 px-2.5 py-2 min-w-0">
                          <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                            Classified
                          </div>
                          <div className="text-xs font-bold text-slate-900 tabular-nums mt-0.5">
                            {totalCount.toLocaleString("en-IN")}
                          </div>
                          <div className="text-[10px] font-semibold text-slate-500">
                            {items.length} active type{items.length === 1 ? "" : "s"}
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })() : (
                <div className="grid grid-cols-2 gap-2.5 pt-2 flex-1 content-start">
                  {(activeTableKpi?.numeric_summaries || []).map((ns) => (
                    <div key={ns.column} className="bg-slate-50 rounded-xl p-3 border border-slate-100 hover:-translate-y-0.5 hover:shadow-sm transition-all">
                      <div className="text-[11px] font-semibold text-slate-500 truncate">{ns.column}</div>
                      <div className="text-base font-bold text-slate-900 mt-1 tabular-nums">
                        {isMoneyMetric(ns.column) ? formatINR(ns.sum, true) : formatNum2(ns.sum)}
                      </div>
                      <div className="text-[11px] text-slate-500 tabular-nums">
                        Avg: {isMoneyMetric(ns.column) ? formatINR(ns.avg) : formatNum2(ns.avg)}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Tilt3DCard>
          </div>

          {activeTableKpi?.numeric_summaries?.length > 0 && (
            <div className="relative erp-surface-chart-indigo border rounded-2xl p-4 erp-card-3d animate-3d-enter">
              <div aria-hidden="true" className="pointer-events-none absolute inset-0 rounded-[inherit] overflow-hidden z-0">
                <div className="erp-top-beam bg-gradient-to-r from-indigo-500 via-fuchsia-500 to-cyan-400" />
              </div>
              <div className="relative z-10 pt-0.5 flex items-center justify-between mb-3">
                <h2 className="text-sm font-bold text-slate-900">Key Numeric Columns Summary</h2>
                <span className="text-[11px] text-slate-500 font-semibold">{activeTableKpi.table_name}</span>
              </div>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                {activeTableKpi.numeric_summaries.map((ns, idx) => {
                  const tileSurface = [
                    "erp-surface-cobalt",
                    "erp-surface-emerald",
                    "erp-surface-amber",
                    "erp-surface-violet"
                  ][idx % 4];
                  return (
                    <Tilt3DCard
                      key={ns.column}
                      maxTilt={6}
                      scale={1.02}
                      className={`rounded-xl border p-3 erp-card-3d transition-all ${tileSurface}`}
                    >
                      <div className="text-[11px] font-bold uppercase tracking-wide text-slate-600 truncate">
                        {ns.column.replace(/_/g, " ")}
                      </div>
                      <div className="text-base sm:text-lg font-extrabold text-slate-900 tabular-nums mt-1 depth-layer-sm">
                        {isMoneyMetric(ns.column) ? formatINR(ns.sum) : formatNum2(ns.sum)}
                      </div>
                      <div className="text-[11px] text-slate-600 tabular-nums mt-0.5">
                        Avg: {isMoneyMetric(ns.column) ? formatINR(ns.avg) : formatNum2(ns.avg)}
                      </div>
                    </Tilt3DCard>
                  );
                })}
              </div>
            </div>
          )}

          {isAdmin && (
            <div className="bg-white border border-slate-200 rounded-2xl p-4 shadow-xs space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-bold text-slate-800">Dataset Preview (Admin Only)</h2>
                  <p className="text-[11px] text-slate-500">
                    Showing up to 15 rows from <span className="font-semibold">{selectedTable}</span>
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={selectedTable}
                    onChange={(e) => setSelectedTable(e.target.value)}
                    className="text-xs border border-slate-200 rounded-xl px-2.5 py-1.5 bg-white font-medium"
                  >
                    {datasets.map((d) => (
                      <option key={d.table_name} value={d.table_name}>
                        {d.department} ({d.table_name})
                      </option>
                    ))}
                  </select>
                  {preview.rows.length > 0 && (
                    <button
                      onClick={() =>
                        api.exportExcel(preview.columns, preview.rows, `${selectedTable}_preview.xlsx`)
                      }
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold"
                    >
                      <Download className="w-3.5 h-3.5" />
                      .xlsx
                    </button>
                  )}
                </div>
              </div>

              {previewLoading ? (
                <div className="py-8 text-center text-xs text-slate-400">Loading rows...</div>
              ) : (
                <div className="overflow-x-auto border border-slate-200 rounded-xl">
                  <table className="min-w-full text-xs text-left">
                    <thead className="bg-slate-100 text-slate-700 font-semibold">
                      <tr>
                        {preview.columns.map((col) => (
                          <th key={col} className="px-3 py-2 whitespace-nowrap border-b border-slate-200">
                            {col}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {preview.rows.map((row, idx) => (
                        <tr key={idx} className="hover:bg-slate-50">
                          {preview.columns.map((col) => (
                            <td key={col} className="px-3 py-2 whitespace-nowrap text-slate-700">
                              {row[col] === null || row[col] === undefined ? (
                                <span className="text-slate-300">NULL</span>
                              ) : (
                                String(row[col])
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
