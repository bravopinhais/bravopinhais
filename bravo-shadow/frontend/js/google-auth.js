/**
 * Sessão Google do Bravo Shadow.
 *
 * A API valida o ID token e emite o cookie HttpOnly da sessão do Bravo.
 */

let googleSdkPromise;

function loadGoogleIdentityServices() {
  if (window.google?.accounts?.id) return Promise.resolve(window.google.accounts.id);
  if (googleSdkPromise) return googleSdkPromise;

  googleSdkPromise = new Promise((resolve, reject) => {
    const existing = document.querySelector('script[data-bravo-google-identity]');
    const script = existing || document.createElement("script");
    let settled = false;

    const cleanup = () => {
      clearTimeout(timeoutId);
      script.removeEventListener("load", onLoad);
      script.removeEventListener("error", onError);
    };
    const finish = (error) => {
      if (settled) return;
      settled = true;
      cleanup();
      if (error) {
        googleSdkPromise = undefined;
        reject(error);
      } else {
        resolve(window.google.accounts.id);
      }
    };
    const onLoad = () => {
      if (window.google?.accounts?.id) finish();
      else finish(new Error("O Google Identity Services carregou sem disponibilizar a API."));
    };
    const onError = () => finish(new Error("Não foi possível carregar a autenticação Google."));
    const timeoutId = setTimeout(
      () => finish(new Error("Tempo esgotado ao carregar a autenticação Google.")),
      15000,
    );

    script.addEventListener("load", onLoad);
    script.addEventListener("error", onError);

    if (!existing) {
      script.src = "https://accounts.google.com/gsi/client";
      script.async = true;
      script.defer = true;
      script.dataset.bravoGoogleIdentity = "true";
      document.head.appendChild(script);
    }
  });

  return googleSdkPromise;
}

function validateApiBase(apiBase) {
  if (typeof apiBase !== "string" || !apiBase.trim()) {
    throw new Error("A URL da API do Bravo ainda não foi configurada.");
  }

  const url = new URL(apiBase.trim(), window.location.origin);
  const localHost = ["localhost", "127.0.0.1"].includes(url.hostname);
  if (url.protocol !== "https:" && !(url.protocol === "http:" && localHost)) {
    throw new Error("A API de autenticação precisa usar HTTPS.");
  }
  if (url.username || url.password || url.search || url.hash) {
    throw new Error("A URL da API não pode conter credenciais, parâmetros ou fragmentos.");
  }
  return url.href.replace(/\/+$/, "");
}

/**
 * Inicializa o botão Google e confirma o cadastro/estado do usuário na API.
 * @param {{clientId:string, apiBase:string, buttonElement:HTMLElement,
 * onAuthenticated:(session:object)=>void, onError:(error:Error)=>void}} options
 */
export async function initializeGoogleSession({
  clientId,
  apiBase,
  buttonElement,
  onAuthenticated,
  onPending = () => {},
  onError = () => {},
}) {
  if (
    typeof clientId !== "string" ||
    !/^\d+-[a-z0-9-]+\.apps\.googleusercontent\.com$/i.test(clientId.trim())
  ) {
    throw new Error("O Client ID público do Google não foi configurado corretamente.");
  }
  if (!(buttonElement instanceof HTMLElement)) {
    throw new Error("O espaço do botão Google não foi encontrado.");
  }

  const apiRoot = validateApiBase(apiBase);
  const googleId = await loadGoogleIdentityServices();
  let idToken = null;
  let currentUser = null;
  let disposed = false;
  let authAttempt = 0;
  let activeRequest = null;

  const clearSession = () => {
    authAttempt += 1;
    activeRequest?.abort();
    activeRequest = null;
    idToken = null;
    currentUser = null;
    googleId.disableAutoSelect();
  };

  const handleCredential = async ({ credential } = {}) => {
    if (disposed) return;
    if (typeof credential !== "string" || !credential) {
      clearSession();
      onError(new Error("O Google não retornou uma credencial válida."));
      return;
    }

    const attempt = ++authAttempt;
    activeRequest?.abort();
    activeRequest = new AbortController();
    const requestController = activeRequest;
    idToken = null;
    currentUser = null;

    try {
      onPending();
      const response = await fetch(apiRoot + "/api/v1/auth/session", {
        method: "POST",
        headers: { Authorization: "Bearer " + credential, "X-Bravo-Session": "1" },
        cache: "no-store",
        credentials: "same-origin",
        redirect: "error",
        referrerPolicy: "no-referrer",
        signal: requestController.signal,
      });

      if (!response.ok) {
        let message = "Acesso não autorizado pelo Bravo.";
        try {
          const body = await response.json();
          if (typeof body.detail === "string") message = body.detail;
        } catch {}
        throw new Error(message);
      }

      const user = await response.json();
      if (
        !user ||
        typeof user.email !== "string" ||
        user.status !== "Ativo" ||
        typeof user.profile !== "string" ||
        !Array.isArray(user.capabilities) ||
        user.capabilities.some((capability) => typeof capability !== "string" || !capability.trim()) ||
        new Set(user.capabilities).size !== user.capabilities.length
      ) {
        throw new Error("A API não confirmou um usuário ativo cadastrado no Bravo.");
      }

      if (disposed || attempt !== authAttempt) return;
      activeRequest = null;
      idToken = credential;
      currentUser = Object.freeze({
        email: user.email,
        profile: user.profile,
        isMaster: user.is_master === true,
        status: user.status,
        capabilities: Object.freeze([...user.capabilities]),
      });

      onAuthenticated({
        user: currentUser,
        getAuthorizationHeader: () =>
          idToken ? { Authorization: "Bearer " + idToken } : {},
        signOut: clearSession,
      });
    } catch (error) {
      if (disposed || attempt !== authAttempt) return;
      clearSession();
      if (error?.name !== "AbortError") {
        onError(error instanceof Error ? error : new Error("Falha na autenticação."));
      }
    }
  };

  googleId.initialize({
    client_id: clientId,
    callback: handleCredential,
    auto_select: false,
    cancel_on_tap_outside: true,
    context: "signin",
  });

  let renderedWidth = 0;
  function renderButton() {
    const width = Math.min(400, buttonElement.clientWidth);
    if (!width || width === renderedWidth) return;

    // Google adds its own frame margins around the requested button width.
    buttonElement.replaceChildren();
    googleId.renderButton(buttonElement, {
      type: "standard",
      theme: "outline",
      size: "large",
      text: "signin_with",
      shape: "rectangular",
      logo_alignment: "center",
      locale: "pt-BR",
      width,
    });
    renderedWidth = width;
  }

  renderButton();
  const resizeObserver = typeof ResizeObserver === "function"
    ? new ResizeObserver(renderButton)
    : null;
  resizeObserver?.observe(buttonElement);

  return {
    get user() {
      return currentUser;
    },
    getAuthorizationHeader: () =>
      idToken ? { Authorization: "Bearer " + idToken } : {},
    signOut: clearSession,
    dispose() {
      disposed = true;
      resizeObserver?.disconnect();
      clearSession();
      buttonElement.replaceChildren();
    },
  };
}
