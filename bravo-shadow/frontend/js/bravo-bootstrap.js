/**
 * Bootstrap opt-in da autenticação do Bravo Shadow.
 *
 * Permanece fechado sem configuração explícita. Não descobre APIs,
 * não usa endpoints de produção e não inicia rede quando desabilitado.
 */
import { initializeGoogleSession } from "./google-auth.js";
import { createBravoApiClient } from "./bravo-api.js";

const root = document.getElementById("bravo-auth-root");
if (root) {
  const status = document.createElement("span");
  status.className = "api-status";
  status.setAttribute("role", "status");
  status.setAttribute("aria-live", "polite");
  root.replaceChildren(status);

  const config = window.BRAVO_SHADOW_CONFIG;
  const disabledMessage = "O acesso está indisponível no momento. Tente novamente mais tarde.";

  function showStatus(message, state = "") {
    status.textContent = message;
    status.className = state ? `api-status ${state}` : "api-status";
  }

  function validateConfig(value) {
    if (!value || value.enabled !== true) {
      throw new Error(disabledMessage);
    }
    if (typeof value.clientId !== "string" || !value.clientId.trim()) {
      throw new Error(disabledMessage);
    }
    if (typeof value.apiBase !== "string" || !value.apiBase.trim()) {
      throw new Error(disabledMessage);
    }

    const api = new URL(value.apiBase);
    const local = ["localhost", "127.0.0.1"].includes(api.hostname);
    if (api.protocol !== "https:" && !(local && api.protocol === "http:")) {
      throw new Error(disabledMessage);
    }
    if (api.origin !== window.location.origin || api.pathname !== "/" ||
        api.search || api.hash || api.username || api.password) {
      throw new Error(disabledMessage);
    }
    return { clientId: value.clientId.trim(), apiBase: api.origin };
  }

  let sessionController = null;
  let sessionActive = false;
  let reloading = false;
  const startup = document.getElementById("bravo-startup");
  const loginGate = document.getElementById("bravo-login-gate");
  const signOut = document.getElementById("bravo-sign-out");

  function showLogin(message = "", state = "") {
    startup.hidden = true;
    loginGate.hidden = false;
    showStatus(message, state);
  }

  // Only explicitly approved catalog names; never tokens or session credentials.
  // Account-specific namespace is a UI isolation boundary, not encryption.
  async function createOfflineStore(owner) {
    if (!owner || !window.crypto?.subtle) return null;
    try {
      const digest = await window.crypto.subtle.digest("SHA-256", new TextEncoder().encode(owner));
      const accountKey = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2,"0")).join("");
      const prefix = "sgcondo-offline-v1:";
      const key = prefix + accountKey;
      const storage = window.localStorage;
      function cleanOtherAccounts() {
        try {
          // Remove expired entries for every account without exposing their contents.
          const now = Date.now();
          for (let i = storage.length - 1; i >= 0; i--) {
            const candidate = storage.key(i);
            if (!candidate?.startsWith(prefix) || candidate === key) continue;
            try {
              const data = JSON.parse(storage.getItem(candidate));
              if (!Array.isArray(data) || !data.length || data.every(item =>
                !Number.isFinite(item?.created) || now - item.created >= 86400000 || item.created > now)) {
                storage.removeItem(candidate);
              }
            } catch { storage.removeItem(candidate); }
          }
        } catch { /* A indisponibilidade do armazenamento não bloqueia o acesso. */ }
      }
      if (typeof window.requestIdleCallback === "function") {
        window.requestIdleCallback(cleanOtherAccounts, { timeout: 5000 });
      } else {
        window.setTimeout(cleanOtherAccounts, 1000);
      }
      // Detect stale snapshots; never knowingly overwrite another tab's drafts.
      // localStorage has no atomic compare-and-swap: this is conflict detection,
      // not a cross-tab transaction guarantee.
      let snapshot = storage.getItem(key);
      return {
        load() { return JSON.parse(snapshot || "[]"); },
        save(records) {
          if (!Array.isArray(records) || records.length > 50) throw new Error("Limite de rascunhos excedido.");
          if (storage.getItem(key) !== snapshot) throw new Error("Fila alterada em outra aba. Preserve os rascunhos desta página.");
          if (!records.length) storage.removeItem(key);
          else storage.setItem(key, JSON.stringify(records));
          snapshot = storage.getItem(key);
        }
      };
    } catch { return null; }
  }

  async function enter(user, settings) {
    if (user?.status !== "Ativo" || typeof user.email !== "string" ||
        typeof user.profile !== "string" || !Array.isArray(user.capabilities) ||
        user.capabilities.some(value => typeof value !== "string")) {
      throw new Error("O Bravo não conseguiu confirmar o cadastro.");
    }

    const offlineOwner = user.email.trim().toLowerCase();
    const offlineStore = await createOfflineStore(offlineOwner);
    const api = createBravoApiClient({
      offlineOwner,
      offlineStore,
      apiBase: settings.apiBase,
      browserSession: true,
      onExpired() {
        if (sessionActive && !reloading) {
          reloading = true;
          window.location.reload();
        }
      },
    });
    sessionActive = true;
    window.dispatchEvent(new CustomEvent("bravo:session-ready", {
      detail: { api, user: { ...user, isMaster: user.isMaster === true || user.is_master === true } },
    }));
    startup.hidden = true;
    root.replaceChildren(status);
  }

  async function start() {
    let settings;
    try {
      settings = validateConfig(config);
    } catch (error) {
      showLogin(error.message || disabledMessage, "err");
      return;
    }

    try {
      // AbortController also works on browsers without AbortSignal.timeout().
      // Keep the timeout through JSON decoding so a stalled body cannot block entry.
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 10000);
      let response, verifiedUser;
      try {
        response = await fetch(settings.apiBase + "/api/v1/auth/me", {
          headers: { "X-Bravo-Session": "1" },
          credentials: "same-origin",
          cache: "no-store",
          redirect: "error",
          signal: controller.signal,
        });
        if (response.ok) verifiedUser = await response.json();
      } finally {
        window.clearTimeout(timeout);
      }
      if (response.ok) {
        await enter(verifiedUser, settings);
        return;
      }
      if (response.status !== 401 && response.status !== 403) {
        throw new Error("Não foi possível verificar a sessão. Atualize a página para tentar de novo.");
      }
    } catch (error) {
      showLogin(error.name === "AbortError" || error.name === "TimeoutError" ? "A verificação demorou. Atualize a página para tentar de novo." : "Não foi possível verificar a sessão. Atualize a página para tentar novamente.", "err");
      return;
    }

    showLogin("Carregando acesso com Google…");
    const buttonHost = document.createElement("div");
    buttonHost.id = "bravo-google-button";
    root.append(buttonHost);
    try {
      sessionController = await initializeGoogleSession({
        ...settings,
        buttonElement: buttonHost,
        onPending() {
          startup.textContent = "Conectando ao Bravo…";
          startup.hidden = false;
          loginGate.hidden = true;
        },
        onAuthenticated(session) { void enter(session.user, settings).catch(error => showLogin(error.message, "err")); },
        onError(error) { showLogin(error.message || "Não foi possível autenticar.", "err"); },
      });
      if (!sessionActive) showStatus("");
    } catch (error) {
      showLogin(error.message || "Não foi possível inicializar o Google.", "err");
    }
  }

  signOut?.addEventListener("click", async () => {
    signOut.disabled = true;
    try {
      const response = await fetch("/api/v1/auth/session", {
        method: "DELETE",
        headers: { "X-Bravo-Session": "1" },
        credentials: "same-origin",
        redirect: "error",
      });
      if (!response.ok) throw new Error("Não foi possível encerrar a sessão. Tente de novo.");
      sessionActive = false;
      sessionController?.signOut();
      window.location.replace(window.location.pathname + window.location.search);
    } catch {
      window.alert("Não foi possível encerrar a sessão. Tente de novo.");
      signOut.disabled = false;
    }
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) window.location.reload();
  });

  void start();
}
