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

export function createBravoApiClient({ apiBase, getAuthorizationHeader, onExpired = () => {}, browserSession = false, offlineStore = null, offlineOwner = null } = {}) {
  const base = normalizeApiBase(apiBase);
  if (browserSession && new URL(base).origin !== window.location.origin) {
    throw new BravoApiError("A sessão do navegador exige a mesma origem.");
  }
  if (!browserSession && typeof getAuthorizationHeader !== "function") {
    throw new BravoApiError("A sessão Google não forneceu o provedor de autorização.");
  }

  // Rascunhos temporários por instância autenticada. Não persistir dados pessoais
  // nem repetir solicitações com resultado desconhecido.
  const pending = new Map();
  const safeCatalogs = new Set(["/api/v1/categorias", "/api/v1/motivos-acerto-estoque"]);
  const ttl = 24 * 60 * 60 * 1000;
  const draftId = (path, name) => path + ":" + name.normalize("NFKC").trim().toLocaleLowerCase("pt-BR");
  let persisted = false;
  let automaticSync = false;
  let automaticRunning = false;
  function persistPending() {
    if (!offlineStore) return false;
    try {
      offlineStore.save([...pending.values()].map(item => ({
        path:item.path, nome:item.body.nome, created:item.created,
        uncertain:item.uncertain || item.busy
      })));
      return true;
    } catch {
      showSaveFeedback("Não foi possível guardar os rascunhos no dispositivo. Mantenha a página aberta.", true);
      return false;
    }
  }
  if (browserSession && offlineStore) {
    try {
      const records = offlineStore.load();
      for (const item of records.slice(0, 50)) {
        if (safeCatalogs.has(item?.path) && typeof item.nome === "string" &&
            item.nome.trim() && item.nome.length <= 200 &&
            Number.isFinite(item.created) && item.created <= Date.now() && Date.now() - item.created < ttl) {
          pending.set(draftId(item.path,item.nome), {path:item.path, body:{nome:item.nome.trim()},
            created:item.created, busy:false, uncertain:item.uncertain === true});
        }
      }
      persisted = records.length ? persistPending() : true;
    } catch { persisted = false; }
  }
  function renderPending() {
    if (typeof document === "undefined" || !document.body) return;
    let panel = document.getElementById("sgcondo-offline-pending");
    if (!panel && !pending.size) return;
    if (!panel) {
      panel = document.createElement("aside");
      panel.id = "sgcondo-offline-pending";
      panel.setAttribute("aria-label", "Cadastros offline pendentes");
      Object.assign(panel.style, {position:"fixed",left:"16px",bottom:"16px",zIndex:"9999",maxWidth:"min(340px, calc(100vw - 32px))",padding:"14px",background:"#07182e",color:"#f1f5f9",border:"1px solid #fbbf24",borderRadius:"14px",font:"14px/1.5 system-ui"});
      document.body.append(panel);
    }
    panel.replaceChildren();
    panel.hidden = !pending.size;
    if (!pending.size) return;
    const title = document.createElement("strong");
    title.textContent = pending.size + (persisted ? " rascunho(s) neste dispositivo — validade 24h" : " rascunho(s) offline — mantenha esta página aberta");
    panel.append(title);
    const autoLabel = document.createElement("label");
    const auto = document.createElement("input");
    auto.type = "checkbox";
    auto.checked = automaticSync;
    auto.disabled = automaticRunning || !offlineOwner;
    auto.onchange = () => {
      automaticSync = auto.checked;
      if (automaticSync) void syncPendingAutomatically();
    };
    autoLabel.append(auto, document.createTextNode(" Sincronizar automaticamente nesta sessão"));
    panel.append(autoLabel);
    for (const [key, item] of pending) {
      const row = document.createElement("div");
      const label = document.createElement("span");
      label.textContent = item.body.nome + " ";
      const send = document.createElement("button");
      send.type = "button";
      send.textContent = item.uncertain ? "Verifique na lista" : "Sincronizar";
      send.disabled = item.busy || item.uncertain || navigator.onLine === false;
      item.send = async (automatic = false) => {
        if (item.busy || item.uncertain || navigator.onLine === false) return;
        if (automatic && (!automaticSync || !offlineOwner)) return;
        if (!automatic && !window.confirm("Confira se este cadastro já existe. Enviar agora?")) return;
        if (Date.now() - item.created >= ttl) {
          pending.delete(key);
          persisted = persistPending();
          renderPending();
          showSaveFeedback("Rascunho vencido. Faça um novo cadastro.", true);
          return;
        }
        item.busy = true;
        persisted = persistPending();
        renderPending();
        try {
          if (offlineOwner) {
            const identity = await request("GET", "/api/v1/auth/me");
            if (identity?.email?.trim().toLowerCase() !== offlineOwner || identity?.status !== "Ativo")
              throw new BravoApiError("A conta atual não corresponde ao rascunho.", {status:403});
          }
          const existing = await request("GET", item.path);
          if (!Array.isArray(existing)) throw new BravoApiError("Não foi possível consultar os cadastros existentes.", {status: 409});
          const normalize = value => String(value ?? "").normalize("NFKC").trim().toLocaleLowerCase("pt-BR");
          if (existing.some(record => normalize(record.nome) === normalize(item.body.nome))) {
            item.uncertain = true;
            showSaveFeedback("Já existe um cadastro com esse nome. Confira a lista e descarte o rascunho se apropriado.", true);
            return;
          }
          await request("POST", item.path, item.body, { offlineRetry: true });
          pending.delete(key);
          showSaveFeedback("✓ Cadastro sincronizado. Atualize a lista do módulo.");
        } catch (error) {
          // Uma falha de transporte pode ocorrer após a gravação no servidor.
          item.uncertain = !error.status || error.status >= 500;
          showSaveFeedback(item.uncertain ? "Gravação não confirmada. Confira a lista antes de descartar o rascunho." : "Sincronização recusada. Rascunho mantido.", true);
        } finally {
          item.busy = false;
          persisted = persistPending();
          renderPending();
        }
      };
      send.onclick = () => void item.send(false);
      const discard = document.createElement("button");
      discard.type = "button";
      discard.textContent = "Descartar";
      discard.disabled = item.busy;
      discard.onclick = () => {
        if (!item.busy && window.confirm("Descartar este rascunho local?")) {
          pending.delete(key);
          persisted = persistPending();
          renderPending();
        }
      };
      row.append(label,send,discard);
      panel.append(row);
    }
  }
  async function syncPendingAutomatically() {
    if (!automaticSync || automaticRunning || !offlineOwner || navigator.onLine === false) return;
    automaticRunning = true;
    try {
      for (const item of [...pending.values()]) {
        if (!automaticSync || navigator.onLine === false) break;
        if (!item.busy && !item.uncertain && typeof item.send === "function") await item.send(true);
      }
    } finally {
      automaticRunning = false;
      renderPending();
    }
  }
  if (typeof window !== "undefined") {
    if (browserSession) window.addEventListener("online", () => {
      renderPending();
      if (pending.size) {
        if (automaticSync) void syncPendingAutomatically();
        else showSaveFeedback("Conexão restabelecida. Confira os cadastros pendentes e sincronize.", true);
      }
    });
    window.addEventListener("offline", renderPending);
    window.addEventListener("beforeunload", event => {
      if (pending.size && (!persisted || [...pending.values()].some(item => item.busy))) { event.preventDefault(); event.returnValue = ""; }
    });
  }

  if (browserSession) renderPending();

  async function request(method, path, body, options = {}) {
    const cadastro = isCadastroMutation(method, path);
    // A mesma entrada pendente não pode ser enviada paralelamente pelo formulário.
    const draftKey = method === "POST" && safeCatalogs.has(path) && typeof body?.nome === "string"
      ? path + ":" + body.nome.normalize("NFKC").trim().toLocaleLowerCase("pt-BR") : null;
    if (draftKey && pending.has(draftKey) && !options.offlineRetry) {
      showSaveFeedback("Este cadastro já está na fila offline. Use Sincronizar ou Descartar no painel.", true);
      throw new BravoApiError("Cadastro já pendente na fila offline.", {status:409});
    }
    if (cadastro && typeof navigator !== "undefined" && navigator.onLine === false) {
      if (browserSession && method === "POST" && !options.offlineRetry && safeCatalogs.has(path) &&
          body && Object.keys(body).length === 1 && typeof body.nome === "string" &&
          body.nome.trim() && body.nome.length <= 200 && typeof window !== "undefined" &&
          window.confirm(offlineStore ? "Guardar um rascunho por até 24 horas neste dispositivo? Use apenas nomes de categorias sem dados pessoais ou confidenciais e somente em dispositivo de confiança." : "Guardar este cadastro como rascunho temporário nesta página?")) {
        const key = path + ":" + body.nome.normalize("NFKC").trim().toLocaleLowerCase("pt-BR");
        if (!pending.has(key)) pending.set(key, {path, body:{nome:body.nome.trim()}, busy:false, uncertain:false, created:Date.now()});
        persisted = persistPending();
        renderPending();
        showSaveFeedback(persisted ? "Rascunho guardado neste dispositivo. Ainda não foi salvo na nuvem." : "Rascunho guardado apenas nesta página. Ainda não foi salvo na nuvem.", true);
        throw new BravoApiError("Rascunho guardado. Sincronize quando a conexão voltar.");
      }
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

    // Bound both response headers and body consumption, while respecting navigation cancellation.
    const controller = new AbortController();
    const parentSignal = options.signal;
    const cancel = () => controller.abort();
    if (parentSignal?.aborted) cancel();
    else parentSignal?.addEventListener("abort", cancel, {once:true});
    let timedOut = false;
    const timeout = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, method === "GET" ? 20000 : 60000);
    try {
    let response;
    try {
      response = await fetch(normalizePath(path, base), {
        method,
        headers,
        body: payload,
        cache: "no-store",
        credentials: browserSession ? "same-origin" : "omit",
        referrerPolicy: "no-referrer",
        signal: controller.signal,
        redirect: "error",
      });
    } catch (error) {
      if (error?.name === "AbortError") throw error;
      if (cadastro) showSaveFeedback("Conexão instável. Não foi possível confirmar a gravação. Confira o cadastro antes de tentar novamente.", true);
      throw new BravoApiError("Não foi possível conectar ao Bravo. Tente novamente.");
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
      const detail = response.status >= 500
        ? "O Bravo não conseguiu concluir a operação agora. Tente novamente em instantes."
        : typeof errorBody?.detail === "string" ? errorBody.detail : "Não foi possível concluir a operação.";
      throw new BravoApiError(detail, { status: response.status, requestId });
    }

    if (options.responseType === "blob") return await response.blob();
    if (options.responseType === "text") return await response.text();
    if (contentType.includes("application/json")) {
      try { const result = await response.json(); if (cadastro) showSaveFeedback("✓ Cadastro salvo com sucesso!"); return result; } catch (error) {
        if (controller.signal.aborted) throw error;
        throw new BravoApiError("A API retornou uma resposta inválida.", { status: response.status, requestId });
      }
    }
    if (cadastro) showSaveFeedback("✓ Cadastro salvo com sucesso!");
    return null;
    } catch (error) {
      if (parentSignal?.aborted) throw error;
      if (timedOut) {
        if (method !== "GET") {
          const message = "A confirmação demorou. Confira o histórico ou o cadastro antes de repetir a operação.";
          if (cadastro) showSaveFeedback(message, true);
          throw new BravoApiError(message, {status: 504});
        }
        throw new BravoApiError("A consulta demorou além do esperado. Tente novamente.", {status: 504});
      }
      throw error;
    } finally {
      clearTimeout(timeout);
      parentSignal?.removeEventListener("abort", cancel);
    }
  }

  return Object.freeze({
    get: (path, options) => request("GET", path, undefined, options),
    post: (path, body, options) => request("POST", path, body, options),
    put: (path, body, options) => request("PUT", path, body, options),
    patch: (path, body, options) => request("PATCH", path, body, options),
    delete: (path, options) => request("DELETE", path, undefined, options),
  });
}
