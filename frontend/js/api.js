const API_URL = window.CALYPSO_API_URL || "";

export async function request(path, init = {}) {
  const headers = { "Content-Type": "application/json", ...(init.headers || {}) };
  if (init.auth) {
    const token = localStorage.getItem("calypso_token");
    if (token) headers["Authorization"] = `Bearer ${token}`;
  }
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers,
    cache: "no-store",
    credentials: "same-origin",
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `Request failed: ${res.status}`);
  }
  return res.json();
}

export const api = {
  register: (data) =>
    request("/api/register", { method: "POST", body: JSON.stringify(data) }),
  login: (email, password) =>
    request("/api/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  status: () =>
    request("/api/status", { auth: true }),
  logs: (depId) =>
    request(`/api/logs/${depId}`, { auth: true }),
};

export const getToken  = () => localStorage.getItem("calypso_token");
export const setToken  = (t) => localStorage.setItem("calypso_token", t);
export const clearToken= () => localStorage.removeItem("calypso_token");
export const setEmail  = (e) => localStorage.setItem("calypso_email", e);
export const getEmail  = () => localStorage.getItem("calypso_email");
