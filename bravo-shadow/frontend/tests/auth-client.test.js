import test, { afterEach } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createBravoApiClient, BravoApiError } from "../js/bravo-api.js";

const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });

test("cliente envia Bearer somente à origem HTTPS configurada", async () => {
  let captured;
  globalThis.fetch = async (url, options) => {
    captured = { url: String(url), options };
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { "content-type": "application/json", "X-Request-ID": "req-test-1" },
    });
  };

  const api = createBravoApiClient({
    apiBase: "https://shadow.example.test",
    getAuthorizationHeader: () => ({ Authorization: "Bearer id-token-de-teste" }),
  });
  const result = await api.get("/api/v1/auth/me");

  assert.deepEqual(result, { ok: true });
  assert.equal(captured.url, "https://shadow.example.test/api/v1/auth/me");
  assert.equal(captured.options.headers.get("Authorization"), "Bearer id-token-de-teste");
  assert.equal(captured.options.credentials, "omit");
  assert.equal(captured.options.cache, "no-store");
  assert.equal(captured.options.redirect, "error");
  assert.equal(captured.options.referrerPolicy, "no-referrer");
});

test("cliente serializa JSON sem armazenar nem transportar cookies", async () => {
  let captured;
  globalThis.fetch = async (_url, options) => {
    captured = options;
    return new Response(null, { status: 204 });
  };
  const api = createBravoApiClient({
    apiBase: "https://shadow.example.test",
    getAuthorizationHeader: () => ({ Authorization: "Bearer token" }),
  });

  assert.equal(await api.post("/api/v1/example", { nome: "Teste" }), null);
  assert.equal(captured.headers.get("Content-Type"), "application/json");
  assert.equal(captured.body, JSON.stringify({ nome: "Teste" }));
  assert.equal(captured.credentials, "omit");
});

test("cliente falha fechado sem token Bearer", async () => {
  let requested = false;
  globalThis.fetch = async () => { requested = true; };
  const api = createBravoApiClient({
    apiBase: "https://shadow.example.test",
    getAuthorizationHeader: () => ({}),
  });
  await assert.rejects(api.get("/api/v1/auth/me"), BravoApiError);
  assert.equal(requested, false);
});

test("cliente rejeita base insegura e caminhos fora da API", async () => {
  assert.throws(() => createBravoApiClient({
    apiBase: "http://shadow.example.test",
    getAuthorizationHeader: () => ({ Authorization: "Bearer token" }),
  }), BravoApiError);

  const api = createBravoApiClient({
    apiBase: "https://shadow.example.test",
    getAuthorizationHeader: () => ({ Authorization: "Bearer token" }),
  });
  await assert.rejects(api.get("//attacker.example/api/v1/auth/me"), BravoApiError);
  await assert.rejects(api.get("/api/v1/../../outside"), BravoApiError);
});

test("cliente preserva status HTTP e request ID em erros", async () => {
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: "Sem permissão" }), {
    status: 403,
    headers: { "content-type": "application/json", "X-Request-ID": "req-denied" },
  });
  const api = createBravoApiClient({
    apiBase: "https://shadow.example.test",
    getAuthorizationHeader: () => ({ Authorization: "Bearer token" }),
  });
  await assert.rejects(api.get("/api/v1/auth/me"), error => {
    assert.equal(error.status, 403);
    assert.equal(error.requestId, "req-denied");
    assert.match(error.message, /Sem permissão/);
    return true;
  });
});

test("módulo Google não persiste token em storage ou cookie", async () => {
  const source = await readFile(new URL("../js/google-auth.js", import.meta.url), "utf8");
  const executableSource = source
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|[^:])\/\/.*$/gm, "$1");
  assert.doesNotMatch(executableSource, /localStorage|sessionStorage|document\.cookie/);
  assert.match(source, /credentials:\s*"same-origin"/);
  assert.match(source, /apiRoot \+ "\/api\/v1\/auth\/session"/);
  assert.match(source, /redirect:\s*"error"/);
  assert.match(source, /cache:\s*"no-store"/);
  assert.match(source, /referrerPolicy:\s*"no-referrer"/);
});


test("fila offline recupera somente rascunhos válidos e impede reenvio pelo formulário", async () => {
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, "window");
  Object.defineProperty(globalThis, "window", {configurable:true, value:{
    location:{origin:"https://shadow.example.test"}, addEventListener(){},
  }});
  try {
    const now = Date.now();
    let saved;
    let requested = 0;
    globalThis.fetch = async () => {
      requested++;
      return new Response(JSON.stringify({ok:true}), {
        status:200, headers:{"content-type":"application/json"},
      });
    };
    const api = createBravoApiClient({
      apiBase:"https://shadow.example.test", browserSession:true,
      offlineOwner:"teste@example.test",
      offlineStore:{
        load:()=>[
          {path:"/api/v1/categorias",nome:"Manutenção",created:now,uncertain:false},
          {path:"/api/v1/categorias",nome:"Vencido",created:now-86400001},
          {path:"/api/v1/moradores",nome:"Não permitido",created:now},
          {path:"/api/v1/motivos-acerto-estoque",nome:"Futuro",created:now+86400000},
          {path:"/api/v1/motivos-acerto-estoque",nome:"Conferência",created:now,uncertain:true},
        ],
        save:records=>{saved=records;},
      },
    });
    assert.equal(saved.length,2);
    assert.equal(saved[1].uncertain,true);
    assert.equal(saved[0].nome,"Manutenção");
    await assert.rejects(api.post("/api/v1/categorias",{nome:" MANUTENÇÃO "}),error=>error.status===409);
    await assert.rejects(api.post("/api/v1/motivos-acerto-estoque",{nome:"Conferência"}),error=>error.status===409);
    assert.equal(requested,0);
  } finally {
    if(previousWindow) Object.defineProperty(globalThis,"window",previousWindow);
    else delete globalThis.window;
  }
});

test("falha no armazenamento offline não impede a inicialização da API", async () => {
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis,"window");
  Object.defineProperty(globalThis,"window",{configurable:true,value:{
    location:{origin:"https://shadow.example.test"},addEventListener(){},
  }});
  try {
    globalThis.fetch=async()=>new Response(JSON.stringify({ok:true}),{
      status:200,headers:{"content-type":"application/json"},
    });
    const api=createBravoApiClient({
      apiBase:"https://shadow.example.test",browserSession:true,
      offlineStore:{load(){throw new Error("storage unavailable");},save(){throw new Error("storage unavailable");}},
    });
    assert.deepEqual(await api.get("/api/v1/categorias"),{ok:true});
  } finally {
    if(previousWindow) Object.defineProperty(globalThis,"window",previousWindow);
    else delete globalThis.window;
  }
});
