/**
 * API client and Server-Sent Events (SSE) stream parser for Buddy.
 */
window.BuddyAPI = (() => {
  async function request(url, options = {}) {
    let resp;
    try {
      resp = await fetch(url, {
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          ...(options.headers || {}),
        },
        ...options,
      });
    } catch (_) {
      const err = new Error("Cannot reach Buddy server. Make sure uvicorn is running and try again.");
      err.status = 0;
      throw err;
    }

    let data = null;
    const contentType = resp.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      data = await resp.json().catch(() => null);
    }

    if (!resp.ok) {
      const err = new Error((data && data.detail) || `Request failed (${resp.status})`);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  async function streamSSE(url, body, { signal, onEvent }) {
    const resp = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : "{}",
      signal,
    });

    if (!resp.ok) {
      const data = await resp.json().catch(() => null);
      const err = new Error((data && data.detail) || `Stream failed (${resp.status})`);
      err.status = resp.status;
      throw err;
    }

    if (!resp.body) {
      throw new Error("Streaming is not supported in this browser.");
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    const dispatchBlock = (block) => {
      const lines = block.split(/\r?\n/);
      let eventName = "message";
      const dataLines = [];

      for (const line of lines) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trimStart());
        }
      }

      if (!dataLines.length) return;
      const rawData = dataLines.join("\n");
      let parsed = rawData;
      try {
        parsed = JSON.parse(rawData);
      } catch (_) {
        // Leave as plain text if not JSON.
      }
      onEvent(eventName, parsed);
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() || "";
      for (const part of parts) {
        if (part.trim()) dispatchBlock(part);
      }
    }

    if (buffer.trim()) {
      dispatchBlock(buffer);
    }
  }

  async function uploadFile(file) {
    const form = new FormData();
    form.append("file", file);
    let resp;
    try {
      resp = await fetch("/api/uploads", {
        method: "POST",
        credentials: "same-origin",
        body: form,
      });
    } catch (_) {
      const err = new Error("Cannot reach Buddy server. Make sure uvicorn is running and try again.");
      err.status = 0;
      throw err;
    }
    const data = await resp.json().catch(() => null);
    if (!resp.ok) {
      const err = new Error((data && data.detail) || `Upload failed (${resp.status})`);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  return {
    me: () => request("/api/auth/me"),
    login: (password) => request("/api/auth/login", { method: "POST", body: JSON.stringify({ password }) }),
    logout: () => request("/api/auth/logout", { method: "POST" }),
    listChats: (q = "") => request(`/api/chats${q ? `?q=${encodeURIComponent(q)}` : ""}`),
    createChat: (title = "New Chat") => request("/api/chats", { method: "POST", body: JSON.stringify({ title }) }),
    getChat: (id) => request(`/api/chats/${encodeURIComponent(id)}`),
    renameChat: (id, title) => request(`/api/chats/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify({ title }) }),
    deleteChat: (id) => request(`/api/chats/${encodeURIComponent(id)}`, { method: "DELETE" }),
    exportChatUrl: (id) => `/api/chats/${encodeURIComponent(id)}/export?format=md`,
    getSettings: () => request("/api/settings"),
    updateSettings: (payload) => request("/api/settings", { method: "PUT", body: JSON.stringify(payload) }),
    getModels: () => request("/api/models"),
    uploadFile,
    listMemories: () => request("/api/memories"),
    createMemory: (fact, category = "general") =>
      request("/api/memories", { method: "POST", body: JSON.stringify({ fact, category }) }),
    updateMemory: (id, fact, category) =>
      request(`/api/memories/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify({ fact, category }) }),
    deleteMemory: (id) => request(`/api/memories/${encodeURIComponent(id)}`, { method: "DELETE" }),
    streamMessage: (chatId, payload, callbacks) =>
      streamSSE(`/api/chats/${encodeURIComponent(chatId)}/stream`, payload, callbacks),
    regenerate: (chatId, callbacks) =>
      streamSSE(`/api/chats/${encodeURIComponent(chatId)}/regenerate`, null, callbacks),
    editLast: (chatId, content, useWebSearch, callbacks) =>
      streamSSE(`/api/chats/${encodeURIComponent(chatId)}/edit-last`, { content, use_web_search: useWebSearch }, callbacks),
  };
})();
