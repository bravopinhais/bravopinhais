import test from "node:test";
import assert from "node:assert/strict";
import { initializeGoogleSession } from "../js/google-auth.js";

test("botão Google acompanha a largura disponível e ignora o painel oculto", async (t) => {
  const widths = [];
  let resize;
  let disconnected = false;

  class ButtonHost {
    clientWidth = 280;
    replaceChildren() {}
  }

  class Observer {
    constructor(callback) { resize = callback; }
    observe() {}
    disconnect() { disconnected = true; }
  }

  const origin = "https://shadow.example.test";
  const browserGlobals = {
    HTMLElement: ButtonHost,
    ResizeObserver: Observer,
    window: { location: { origin }, google: { accounts: { id: {
      initialize() {},
      renderButton(_host, options) { widths.push(options.width); },
      disableAutoSelect() {},
    } } } },
  };

  for (const [key, value] of Object.entries(browserGlobals)) {
    const original = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, value });
    t.after(() => {
      if (original) Object.defineProperty(globalThis, key, original);
      else delete globalThis[key];
    });
  }

  const host = new ButtonHost();
  const session = await initializeGoogleSession({
    clientId: "123-test.apps.googleusercontent.com",
    apiBase: origin,
    buttonElement: host,
  });

  resize();
  host.clientWidth = 0;
  resize();
  host.clientWidth = 245;
  resize();
  host.clientWidth = 600;
  resize();

  assert.deepEqual(widths, [280, 245, 400]);
  session.dispose();
  assert.equal(disconnected, true);
});
