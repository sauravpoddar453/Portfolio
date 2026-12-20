import { CapacitorHttp } from "@capacitor/core";

const SERVER_URL_STORAGE_KEY = "erp_server_base_url";

export function isNativeApp() {
  if (typeof window === "undefined") return false;
  return Boolean(window.Capacitor?.isNativePlatform?.() || window.location?.protocol === "capacitor:");
}

export function normalizeServerUrl(rawUrl) {
  const cleaned = String(rawUrl || "").trim().replace(/\/+$/, "");
  if (!cleaned) return "";
  if (/^https?:\/\//i.test(cleaned)) return cleaned;
  return `http://${cleaned}`;
}

export function getSavedServerUrl() {
  try {
    return normalizeServerUrl(localStorage.getItem(SERVER_URL_STORAGE_KEY) || "");
  } catch {
    return "";
  }
}

export function setApiBaseUrl(rawUrl) {
  const normalized = normalizeServerUrl(rawUrl);
  try {
    if (!normalized) {
      localStorage.removeItem(SERVER_URL_STORAGE_KEY);
    } else {
      localStorage.setItem(SERVER_URL_STORAGE_KEY, normalized);
    }
  } catch {
    // ignore storage failures
  }
  return normalized;
}

export function getApiBaseUrl() {
  const saved = getSavedServerUrl();
  if (saved) return saved;
  const envUrl = normalizeServerUrl(import.meta.env.VITE_API_BASE_URL || "");
  if (envUrl) return envUrl;
  if (isNativeApp()) {
    return "http://192.168.1.55:8000";
  }
  const defaultHost = typeof window !== "undefined" ? window.location.hostname : "127.0.0.1";
  const isViteOrigin =
    typeof window !== "undefined" &&
    (["5173", "5174", "4173"].includes(window.location.port) || window.location.protocol === "https:");
  return isViteOrigin ? "" : `http://${defaultHost}:8000`;
}

function base64ToBlob(base64Str, mimeType = "application/octet-stream") {
  const binary = window.atob(String(base64Str || "").replace(/\s+/g, ""));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new Blob([bytes], { type: mimeType });
}

function getHeaderIgnoreCase(headersObj, name) {
  if (!headersObj || !name) return "";
  const target = name.toLowerCase();
  const key = Object.keys(headersObj).find((k) => k.toLowerCase() === target);
  return key ? String(headersObj[key] || "") : "";
}

async function nativeHttpRequest(url, options = {}, responseType = "json") {
  const method = String(options.method || "GET").toUpperCase();
  const plainHeaders = {};
  new Headers(options.headers || {}).forEach((val, key) => {
    plainHeaders[key] = val;
  });

  let data;
  let dataType;
  if (options.body instanceof FormData) {
    const entries = [];
    for (const [key, value] of options.body.entries()) {
      if (value instanceof Blob) {
        entries.push({
          key,
          value: await blobToBase64(value),
          type: "base64File",
          contentType: value.type || "application/octet-stream",
          fileName: value.name || "upload.xlsx"
        });
      } else {
        entries.push({ key, value: String(value), type: "string" });
      }
    }
    data = entries;
    dataType = "formData";
    if (!getHeaderIgnoreCase(plainHeaders, "content-type")) {
      plainHeaders["Content-Type"] = "multipart/form-data";
    }
  } else if (typeof options.body === "string" && options.body.length > 0) {
    try {
      data = JSON.parse(options.body);
    } catch {
      data = options.body;
    }
  }

  const res = await CapacitorHttp.request({
    url,
    method,
    headers: plainHeaders,
    data,
    dataType,
    responseType,
    connectTimeout: options.connectTimeout || 15000,
    readTimeout: options.readTimeout || 45000
  });

  const respHeaders = res.headers || {};
  const contentType = getHeaderIgnoreCase(respHeaders, "content-type") || "application/octet-stream";
  return {
    ok: res.status >= 200 && res.status < 300,
    status: res.status,
    headers: {
      get: (k) => getHeaderIgnoreCase(respHeaders, k) || null
    },
    json: async () => (typeof res.data === "string" ? JSON.parse(res.data) : res.data),
    blob: async () =>
      typeof res.data === "string"
        ? base64ToBlob(res.data, contentType)
        : new Blob([JSON.stringify(res.data ?? {})], { type: "application/json" })
  };
}

export async function testServerConnection(candidateUrl = "") {
  const base = normalizeServerUrl(candidateUrl) || getApiBaseUrl();
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 5000);
  try {
    const res = isNativeApp()
      ? await nativeHttpRequest(`${base}/health`, { method: "GET", connectTimeout: 5000, readTimeout: 5000 }, "json")
      : await fetch(`${base}/health`, { method: "GET", signal: controller.signal });
    if (!res.ok) {
      throw new Error(`Server responded with status ${res.status}`);
    }
    const data = await res.json().catch(() => ({}));
    if (data?.status !== "ok") {
      throw new Error("Unexpected health response from server");
    }
    return { ok: true, baseUrl: base || window.location.origin };
  } catch (err) {
    if (err?.name === "AbortError") {
      throw new Error(`Connection timed out (${base || window.location.origin}). Check Wi-Fi and port 8000.`);
    }
    throw new Error(`Cannot reach ${base || window.location.origin}: ${err?.message || "Network error"}`);
  } finally {
    window.clearTimeout(timer);
  }
}

export const API_BASE_URL = getApiBaseUrl();

const AUTH_STORAGE_KEY = "erp_chatbot_auth";

export function getStoredAuth() {
  try {
    const raw = localStorage.getItem(AUTH_STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function setStoredAuth(auth) {
  if (!auth) {
    localStorage.removeItem(AUTH_STORAGE_KEY);
  } else {
    localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(auth));
  }
}

async function apiRequest(path, options = {}) {
  const auth = getStoredAuth();
  const headers = new Headers(options.headers || {});
  if (auth?.access_token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${auth.access_token}`);
  }
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const base = getApiBaseUrl();
  const responseType = options.responseType || "json";
  let res;
  try {
    res = isNativeApp()
      ? await nativeHttpRequest(`${base}${path}`, { ...options, headers }, responseType)
      : await fetch(`${base}${path}`, {
          ...options,
          headers
        });
  } catch (err) {
    throw new Error(`Cannot reach server (${base || window.location.origin}): ${err?.message || "Network error"}`);
  }

  if (res.status === 401 && !path.startsWith("/auth/login") && !path.startsWith("/auth/register")) {
    setStoredAuth(null);
    window.dispatchEvent(new Event("erp-auth-expired"));
  }

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) message = errBody.detail;
    } catch {
      // ignore parse failure
    }
    throw new Error(message);
  }

  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    return res.json();
  }
  return res;
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const dataUrl = String(reader.result || "");
      const commaIdx = dataUrl.indexOf(",");
      resolve(commaIdx >= 0 ? dataUrl.slice(commaIdx + 1) : dataUrl);
    };
    reader.onerror = () => reject(reader.error || new Error("Failed to read file blob"));
    reader.readAsDataURL(blob);
  });
}

async function downloadBlobFromApi(path, options = {}, fallbackFilename = "erp_export.xlsx") {
  const res = await apiRequest(path, { ...options, responseType: "blob" });
  const blob = await res.blob();
  const nativeDownloader = typeof window !== "undefined" ? window.Capacitor?.Plugins?.NativeDownloader : null;
  if (isNativeApp() && nativeDownloader?.saveFile) {
    const base64Data = await blobToBase64(blob);
    return nativeDownloader.saveFile({
      filename: fallbackFilename,
      mimeType: blob.type || "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      base64Data
    });
  }
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fallbackFilename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

export const api = {
  login(employeeId, password) {
    return apiRequest("/auth/login", {
      method: "POST",
      body: JSON.stringify({ employee_id: employeeId, username: employeeId, password })
    });
  },
  register(payload) {
    return apiRequest("/auth/register", {
      method: "POST",
      body: JSON.stringify(payload)
    });
  },
  getMe() {
    return apiRequest("/auth/me");
  },
  getAdminUsers(statusFilter = "") {
    const qs = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
    return apiRequest(`/api/admin/users${qs}`);
  },
  approveUser(userId, payload) {
    return apiRequest(`/api/admin/users/${encodeURIComponent(userId)}/approve`, {
      method: "POST",
      body: JSON.stringify(payload)
    });
  },
  rejectUser(userId) {
    return apiRequest(`/api/admin/users/${encodeURIComponent(userId)}/reject`, {
      method: "POST"
    });
  },
  updateUser(userId, payload) {
    return apiRequest(`/api/admin/users/${encodeURIComponent(userId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    });
  },
  deleteUser(userId) {
    return apiRequest(`/api/admin/users/${encodeURIComponent(userId)}`, {
      method: "DELETE"
    });
  },
  getPortfolio() {
    return apiRequest("/api/portfolio");
  },
  sendContact(payload) {
    return apiRequest("/api/contact", {
      method: "POST",
      body: JSON.stringify(payload)
    });
  },
  getBranches() {
    return apiRequest("/api/branches");
  },
  getDatasets(branch = null) {
    const qs = branch ? `?branch=${encodeURIComponent(branch)}` : "";
    return apiRequest(`/api/datasets${qs}`);
  },
  getDatasetPreview(tableName, limit = 15, branch = null) {
    const params = new URLSearchParams({ limit: String(limit) });
    if (branch) params.set("branch", branch);
    return apiRequest(`/api/datasets/${encodeURIComponent(tableName)}/preview?${params.toString()}`);
  },
  getDashboardKpis(filters = {}, branch = null) {
    const params = new URLSearchParams();
    if (branch) params.set("branch", branch);
    if (filters.start_date) params.set("start_date", filters.start_date);
    if (filters.end_date) params.set("end_date", filters.end_date);
    if (filters.month) params.set("month", filters.month);
    if (filters.inv_type && filters.inv_type !== "ALL") params.set("inv_type", filters.inv_type);
    if (filters.unitcode && filters.unitcode !== "ALL") params.set("unitcode", filters.unitcode);
    const qs = params.toString();
    return apiRequest(`/api/dashboard-kpis${qs ? `?${qs}` : ""}`);
  },
  chat(question, history = [], branch = null) {
    return apiRequest("/api/chat", {
      method: "POST",
      body: JSON.stringify({ question, history, branch })
    });
  },
  submitChatFeedback({ question, memory_id = null, is_helpful = true, correction_note = null, branch = null }) {
    return apiRequest("/api/chat/feedback", {
      method: "POST",
      body: JSON.stringify({ question, memory_id, is_helpful, correction_note, branch })
    });
  },
  getLearningSummary(limit = 25, branch = null) {
    const params = new URLSearchParams({ limit: String(limit) });
    if (branch) params.set("branch", branch);
    return apiRequest(`/api/admin/learning?${params.toString()}`);
  },
  teachQA(question, sql_query, branch = null) {
    return apiRequest("/api/admin/learning/teach-qa", {
      method: "POST",
      body: JSON.stringify({ question, sql_query, branch })
    });
  },
  addGlossaryRule(payload) {
    return apiRequest("/api/admin/learning/glossary", {
      method: "POST",
      body: JSON.stringify(payload)
    });
  },
  deleteGlossaryRule(ruleId) {
    return apiRequest(`/api/admin/learning/glossary/${encodeURIComponent(ruleId)}`, {
      method: "DELETE"
    });
  },
  deleteLearnedQA(memoryId) {
    return apiRequest(`/api/admin/learning/qa/${encodeURIComponent(memoryId)}`, {
      method: "DELETE"
    });
  },
  getQuestionAnalytics(limit = 10, branch = null) {
    const params = new URLSearchParams({ limit: String(limit) });
    if (branch) params.set("branch", branch);
    return apiRequest(`/api/admin/question-analytics?${params.toString()}`);
  },
  async synthesizeSpeech(text, lang = "en-IN", gender = "male", rate = "+12%") {
    const auth = getStoredAuth();
    const headers = { "Content-Type": "application/json" };
    if (auth?.access_token) {
      headers.Authorization = `Bearer ${auth.access_token}`;
    }
    const url = `${getApiBaseUrl()}/api/tts`;
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timeoutId = controller ? window.setTimeout(() => controller.abort(), 4500) : null;
    let res;
    try {
      res = isNativeApp()
        ? await nativeHttpRequest(url, { method: "POST", headers, body: JSON.stringify({ text, lang, gender, rate }) }, "blob")
        : await fetch(url, {
            method: "POST",
            headers,
            signal: controller?.signal,
            body: JSON.stringify({ text, lang, gender, rate })
          });
    } finally {
      if (timeoutId) window.clearTimeout(timeoutId);
    }
    if (res.status === 401) {
      setStoredAuth(null);
      window.dispatchEvent(new Event("erp-auth-expired"));
    }
    if (!res.ok) {
      throw new Error(`TTS failed (${res.status})`);
    }
    return res.blob();
  },
  uploadExcel(formData) {
    return apiRequest("/api/upload-excel", {
      method: "POST",
      body: formData
    });
  },
  getUploadHistory(branch = null) {
    const qs = branch ? `?branch=${encodeURIComponent(branch)}` : "";
    return apiRequest(`/api/upload-history${qs}`);
  },
  rollbackBatch(batchId) {
    return apiRequest(`/api/rollback/${encodeURIComponent(batchId)}`, {
      method: "POST"
    });
  },
  deleteDataset(tableName, branch = null) {
    const qs = branch ? `?branch=${encodeURIComponent(branch)}` : "";
    return apiRequest(`/api/datasets/${encodeURIComponent(tableName)}${qs}`, {
      method: "DELETE"
    });
  },
  getAdminReports(branch = null) {
    const qs = branch ? `?branch=${encodeURIComponent(branch)}` : "";
    return apiRequest(`/api/admin/reports${qs}`);
  },
  downloadAdminDatasetExcel(tableName, branch = null) {
    const qs = branch ? `?branch=${encodeURIComponent(branch)}` : "";
    const prefix = branch ? `${branch}_` : "";
    return downloadBlobFromApi(
      `/api/admin/datasets/${encodeURIComponent(tableName)}/export${qs}`,
      {},
      `${prefix}${tableName}_full_report.xlsx`
    );
  },
  downloadAllAdminReports(branch = null) {
    const qs = branch ? `?branch=${encodeURIComponent(branch)}` : "";
    const dlName = branch ? `${branch}_reports.xlsx` : "erp_all_reports.xlsx";
    return downloadBlobFromApi(
      `/api/admin/reports/export-all${qs}`,
      {},
      dlName
    );
  },
  exportExcel(columns, data, filename = "erp_export.xlsx") {
    return downloadBlobFromApi(
      "/api/export-excel",
      {
        method: "POST",
        body: JSON.stringify({ columns, data })
      },
      filename
    );
  },
  getOracleSyncStatus() {
    return apiRequest("/api/admin/oracle-sync/status");
  },
  triggerOracleSyncNow() {
    return apiRequest("/api/admin/oracle-sync/now", {
      method: "POST"
    });
  },
  updateOracleSyncSchedule(payload) {
    return apiRequest("/api/admin/oracle-sync/schedule", {
      method: "PATCH",
      body: JSON.stringify(payload)
    });
  }
};
