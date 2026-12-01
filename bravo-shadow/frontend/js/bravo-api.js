/**
 * Cliente HTTP comum do Bravo Shadow.
 *
 * Não persiste tokens. Recebe o cabeçalho Bearer da sessão Google em memória
 * e envia somente para a origem HTTPS configurada da API Shadow.
 */

export class BravoApiError extends Error {
  constructor(message, { status = 0, requestId = null } = {}) {
    super(message);
    this.name = "BravoApiError";
    this.status = status;
    this.requestId = requestId;
  }
}

function normalizeApiBase(apiBase) {
  if (typeof apiBase !== "string" || !apiBase.trim()) {
    throw new BravoApiError("A API Shadow não está configurada.");
  }
  let url;
  try {
    url = new URL(apiBase.trim());
  } catch {
    throw new BravoApiError("A URL da API Shadow é inválida.");
  }
  const local = ["localhost", "127.0.0.1"].includes(url.hostname);
  if (url.protocol !== "https:" && !(local && url.protocol === "http:")) {
    throw new BravoApiError("A API Shadow deve usar HTTPS.");
  }
  if (url.username || url.password || url.search || url.hash) {
    throw new BravoApiError("A URL base da API contém componentes não permitidos.");
  }
  return url.href.replace(/\/+$/, "");
}

function normalizePath(path, base) {
  if (typeof path !== "string" || !path.startsWith("/api/v1/") || path.startsWith("//")) {
    throw new BravoApiError("Caminho de API inválido.");
  }
  const url = new URL(path, base + "/");
  if (url.origin !== new URL(base).origin || !url.pathname.startsWith("/api/v1/")) {
    throw new BravoApiError("O caminho não pertence à API Shadow configurada.");
  }
  return url.href;
}

// Feedback global: somente após confirmação HTTP e leitura válida da resposta.
let feedbackTimer;
function showSaveFeedback(message, warning = false) {
  if (typeof document === "undefined" || !document.body) return;
  let card = document.getElementById("sgcondo-save-feedback");
  if (!card) {
    card = document.createElement("div");
    card.id = "sgcondo-save-feedback";
    Object.assign(card.style, {position:"fixed",right:"16px",bottom:"16px",zIndex:"10000",maxWidth:"min(380px, calc(100vw - 32px))",padding:"16px 20px",borderRadius:"14px",background:"#07182e",color:"#f1f5f9",boxShadow:"0 8px 28px #0006",font:"600 14px/1.5 system-ui"});
    document.body.append(card);
  }
  card.setAttribute("role", warning ? "alert" : "status");
  card.style.border = "1px solid " + (warning ? "#fbbf24" : "#22d3ee");
  card.textContent = message;
  card.hidden = false;
  clearTimeout(feedbackTimer);
  feedbackTimer = setTimeout(() => { card.hidden = true; }, warning ? 8000 : 4000);
}
function isCadastroMutation(method, path) {
  return ["POST","PUT","PATCH"].includes(method) &&
    /^\/api\/v1\/(?!auth(?:\/|$))[^?]+/.test(path) &&
    !/\/(?:desativar|excluir|cancelar|concluir|aprovar|rejeitar)(?:\/|$)/.test(path);
}

export function createBravoApiClient({ apiBase, getAuthorizationHeader, onExpired = () => {}, browserSession = false } = {}) {
  const base = normalizeApiBase(apiBase);
  if (browserSession && new URL(base).origin !== window.location.origin) {
    throw new BravoApiError("A sessão do navegador exige a mesma origem.");
  }
  if (!browserSession && typeof getAuthorizationHeader !== "function") {
    throw new BravoApiError("A sessão Google não forneceu o provedor de autorização.");
  }

  async function request(method, path, body, options = {}) {
    const cadastro = isCadastroMutation(method, path);
    if (cadastro && typeof navigator !== "undefined" && navigator.onLine === false) {
      showSaveFeedback("Sem conexão. O cadastro ainda não foi salvo. Mantenha o formulário aberto e tente novamente.", true);
      throw new BravoApiError("Sem conexão. O cadastro ainda não foi salvo.");
    }
    const authorization = browserSession ? null : getAuthorizationHeader();
    if (!browserSession && (
      !authorization ||
      typeof authorization.Authorization !== "string" ||
      !/^Bearer\s+\S+$/i.test(authorization.Authorization)
    )) {
      throw new BravoApiError("Sessão Google ausente ou expirada. Entre novamente.");
    }

    const headers = new Headers(options.headers || {});
    if (browserSession) headers.set("X-Bravo-Session", "1");
    else headers.set("Authorization", authorization.Authorization);
    headers.set("Accept", "application/json");

    let payload;
    if (body !== undefined && body !== null) {
      if (body instanceof FormData || body instanceof Blob) {
        payload = body;
      } else {
        headers.set("Content-Type", "application/json");
        payload = JSON.stringify(body);
      }
    }

    let response;
    try {
      response = await fetch(normalizePath(path, base), {
        method,
        headers,
        body: payload,
        cache: "no-store",
        credentials: browserSession ? "same-origin" : "omit",
        referrerPolicy: "no-referrer",
        signal: options.signal,
        redirect: "error",
      });
    } catch (error) {
      if (error?.name === "AbortError") throw error;
      if (cadastro) showSaveFeedback("Conexão instável. Não foi possível confirmar a gravação. Confira o cadastro antes de tentar novamente.", true);
      throw new BravoApiError("Não foi possível comunicar com a API Shadow.");
    }

    if (browserSession && response.status === 401) onExpired();
    const requestId = response.headers.get("X-Request-ID");
    if (response.status === 204) {
      if (!response.ok) throw new BravoApiError("A API recusou a operação.", { status: response.status, requestId });
      if (cadastro) showSaveFeedback("✓ Cadastro salvo com sucesso!");
      return null;
    }

    const contentType = response.headers.get("content-type") || "";
    if (!response.ok) {
      let errorBody = null;
      if (contentType.includes("application/json")) {
        try { errorBody = await response.json(); } catch {}
      }
      const detail = typeof errorBody?.detail === "string" ? errorBody.detail : "A API recusou a operação.";
      throw new BravoApiError(detail, { status: response.status, requestId });
    }

    if (options.responseType === "blob") return response.blob();
    if (options.responseType === "text") return response.text();
    if (contentType.includes("application/json")) {
      try { const result = await response.json(); if (cadastro) showSaveFeedback("✓ Cadastro salvo com sucesso!"); return result; } catch {
        throw new BravoApiError("A API retornou uma resposta inválida.", { status: response.status, requestId });
      }
    }
    if (cadastro) showSaveFeedback("✓ Cadastro salvo com sucesso!");
    return null;
  }

  return Object.freeze({
    get: (path, options) => request("GET", path, undefined, options),
    post: (path, body, options) => request("POST", path, body, options),
    put: (path, body, options) => request("PUT", path, body, options),
    patch: (path, body, options) => request("PATCH", path, body, options),
    delete: (path, options) => request("DELETE", path, undefined, options),
  });
}
