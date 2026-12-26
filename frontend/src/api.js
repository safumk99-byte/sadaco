const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api";

function readCookie(name) {
  return document.cookie.split("; ").find((row) => row.startsWith(name + "="))?.split("=")[1];
}

async function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  headers.set("Accept", "application/json");
  if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const method = (options.method || "GET").toUpperCase();
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrf = readCookie("csrftoken");
    if (csrf) headers.set("X-CSRFToken", decodeURIComponent(csrf));
  }
  const response = await fetch(`${API_BASE}${path}`, {
    ...options, headers, credentials: "include"
  });
  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = typeof payload === "string" ? payload : payload.detail || Object.entries(payload).map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(", ") : value}`).join(" · ");
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return payload;
}

export const api = {
  get: (path) => request(path),
  post: (path, body) => request(path, { method: "POST", body: JSON.stringify(body) }),
  upload: (path, formData) => request(path, { method: "POST", body: formData }),
  patch: (path, body) => request(path, { method: "PATCH", body: JSON.stringify(body) }),
  download: async (path, filename) => {
    // OperationalExportView is a DRF APIView that returns a raw HttpResponse.
    // Its renderer negotiation does not include binary export media types, so
    // requesting the XLSX/PDF MIME type causes HTTP 406 before the view runs.
    // Accept any representation; the response Content-Type identifies the file.
    const headers = new Headers({ Accept: "*/*" });
    const csrf = readCookie("csrftoken");
    if (csrf) headers.set("X-CSRFToken", decodeURIComponent(csrf));
    const response = await fetch(`${API_BASE}${path}`, { headers, credentials: "include" });
    if (!response.ok) {
      const message = await response.text();
      throw new Error(message || `Download failed (${response.status})`);
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    link.remove();
    // Let the browser begin consuming the Blob URL before revoking it.
    window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
  },
  csrf: () => fetch(`${API_BASE}/auth/csrf/`, { credentials: "include" }),
  login: (username, password) => request("/auth/login/", { method: "POST", body: JSON.stringify({ username, password }) }),
  logout: () => request("/auth/logout/", { method: "POST", body: "{}" })
};