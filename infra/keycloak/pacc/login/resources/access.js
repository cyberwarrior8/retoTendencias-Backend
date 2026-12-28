"use strict";

// El navegador puede pintar el formulario antes de DOMContentLoaded si el HTML llega por partes.
const query = new URLSearchParams(location.search);
const key = "pacc.login";
const system = window.matchMedia("(prefers-color-scheme: dark)");
const requested = query.get("pacc_tema");
const theme = requested === "dark" || requested === "system" ? requested : "light";

function paintTheme(value) {
  const dark = value === "dark" || (value === "system" && system.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

// Las acciones secundarias no leen credenciales. El contexto solo decide la imagen y el tema.
function appearance() {
  if (query.has("pacc_entrada")) return { entry: query.get("pacc_entrada"), theme };
  const action = location.pathname.includes("/login-actions/");
  const closing = location.pathname.endsWith("/protocol/openid-connect/logout") ||
    location.pathname.endsWith("/protocol/openid-connect/logout/logout-confirm");
  if (!action && !closing) return {};
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) || "null");
    if (saved?.expires > Date.now() && (closing || saved.restart || saved.tab === query.get("tab_id")))
      return saved.context || {};
  } catch { /* El acceso gestiona por separado la disponibilidad del almacenamiento. */ }
  return {};
}
const initial = appearance();
paintTheme(initial.theme);

document.addEventListener("DOMContentLoaded", () => {
  const byId = id => document.getElementById(id);
  const main = document.querySelector("main");
  // El proveedor también usa kc-form-login para pasos separados de usuario, clave y passkeys.
  const form = document.querySelector("form[data-pacc-login]");
  if (!form) {
    // Keycloak 26.8 reutiliza el mismo atributo «for» para los dos campos de configuración.
    for (const id of ["totp", "userLabel"]) {
      const input = document.querySelector("#kc-totp-settings-form #" + id);
      const label = input?.closest(".pf-v5-c-form__group")?.querySelector("label");
      if (label) label.htmlFor = id;
    }
    if (main?.dataset.portal === "pacc") {
      const platform = initial.entry === "plataforma";
      main.dataset.entry = platform ? "platform" : "institution";
      for (const link of main.querySelectorAll(".portal-return")) {
        // Solo el origen configurado por el despliegue puede recibir el retorno.
        link.href = new URL(platform ? "/plataforma" : "/institucion", link.href).href;
      }
    }
    if (initial.theme === "system") system.addEventListener("change", () => paintTheme("system"));
    document.addEventListener("click", event => {
      const link = event.target.closest("a[data-once-link]");
      if (!link) return;
      if (link.getAttribute("aria-disabled") === "true") event.preventDefault();
      else link.setAttribute("aria-disabled", "true");
    });
    return;
  }
  const username = byId("username");
  const password = byId("password");
  const submit = byId("kc-login");
  const field = byId("institution");
  const toggle = document.querySelector('[aria-controls="password"]');

  // Keycloak conserva tab_id al volver a mostrar la pantalla después de un error.
  // Solo se conserva el contexto de navegación. Las credenciales permanecen en el formulario.
  function portalContext() {
    if (main.dataset.portal !== "pacc") return null;
    const tab = new URL(form.action).searchParams.get("tab_id");
    const remember = context => {
      sessionStorage.setItem(key, JSON.stringify({ tab, context, expires: Date.now() + 1800000 }));
    };
    if (query.has("pacc_entrada")) {
      const entry = query.get("pacc_entrada");
      const callback = new URL(query.get("redirect_uri"));
      if (!/^(plataforma|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})$/.test(entry) ||
          callback.pathname !== "/callback" || !["http:", "https:"].includes(callback.protocol))
        throw new Error("Entrada inválida");
      const context = { entry, theme };
      if (tab) remember(context);
      return context;
    }
    if (!tab || !location.pathname.includes("/login-actions/")) return null;
    const saved = JSON.parse(sessionStorage.getItem(key) || "null");
    if (saved?.restart && saved.expires <= Date.now()) {
      // Tras una espera larga, conservar solo la marca para esta pestaña del proveedor.
      sessionStorage.setItem(key, JSON.stringify({ tab, expired: true }));
      return { expired: true };
    }
    if (saved?.tab === tab && saved.expired) return { expired: true };
    if (!saved || saved.expires <= Date.now() || (saved.tab !== tab && !saved.restart)) return null;
    remember(saved.context);
    return saved.context;
  }

  let context;
  try {
    context = portalContext();
  } catch {
    byId("description").textContent = "No se pudo recuperar el acceso. Activa el almacenamiento y vuelve al portal.";
    form.hidden = true;
    return;
  }
  if (context?.expired) {
    byId("description").textContent = "El cambio de cuenta venció. Vuelve a entrar desde el portal.";
    form.hidden = true;
    return;
  }
  const restart = byId("restart");
  if (context && restart) {
    // Al cambiar de entrada, Keycloak a veces pide solo la contraseña de la cuenta anterior.
    // Usar su reinicio una vez al entrar en /auth. Nunca repetirlo en login-actions.
    const rememberRestart = () => {
      sessionStorage.setItem(key, JSON.stringify({ restart: true, context, expires: Date.now() + 30000 }));
    };
    restart.addEventListener("click", rememberRestart);
    if (query.has("pacc_entrada") && location.pathname.endsWith("/protocol/openid-connect/auth") &&
        restart.origin === location.origin) {
      try {
        rememberRestart();
        location.replace(restart.href);
        return;
      } catch {
        byId("description").textContent = "No se pudo recuperar el acceso. Activa el almacenamiento y vuelve al portal.";
        return;
      }
    }
  }
  byId("description").textContent = "Ingresa con tu cuenta.";
  form.hidden = false;
  paintTheme(context?.theme);
  if (context?.theme === "system") system.addEventListener("change", () => paintTheme(context.theme));

  const platform = context?.entry === "plataforma";
  const institutional = !!context && !platform;
  if (!institutional) byId("company").remove();
  if (context) {
    main.dataset.entry = platform ? "platform" : "institution";
    document.querySelector("h1").textContent = platform ? "Acceso de plataforma" : "Acceso institucional";
    byId("description").textContent = platform ? "Ingresa con tu cuenta de administración de plataforma."
      : "Identifica tu institución e ingresa con tu cuenta.";
  }
  toggle.addEventListener("click", () => {
    const reveal = password.type === "password";
    password.type = reveal ? "text" : "password";
    toggle.setAttribute("aria-label", reveal ? "Ocultar contraseña" : "Mostrar contraseña");
    byId("slash").toggleAttribute("hidden", !reveal);
  });

  let matched;
  let current;
  let timer;
  let busy = false;
  const term = () => field.value.trim();
  function canSubmit() {
    return !busy && (!username || !!username.value.trim()) && !!password.value &&
      (!institutional || (matched && matched.term === term()));
  }
  function update() {
    submit.disabled = !canSubmit();
  }
  function feedback(state, text) {
    field.setAttribute("aria-description", text);
    byId("institution-status").setAttribute("aria-label", text);
    byId("verified").toggleAttribute("hidden", state !== "found");
    byId("invalid").toggleAttribute("hidden", state !== "missing");
    byId("pending").toggleAttribute("hidden", state !== "pending");
    field.setAttribute("aria-invalid", String(state === "missing" || state === "failed"));
    byId("retry").hidden = state !== "failed";
    update();
  }
  async function verify(name, controller, expected) {
    try {
      const data = { institucion: name };
      if (expected) {
        data.referencia = context.entry;
        data.codigoEsperado = expected;
      }
      const response = await fetch(main.dataset.api + "/acceso/institucion", {
        method: "POST", credentials: "omit", cache: "no-store", redirect: "error",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]),
      });
      if (!response.ok) throw new Error();
      const { codigo } = await response.json();
      if (controller !== current || term() !== name) return false;
      if (codigo === null || (expected && expected !== codigo)) {
        matched = null;
        feedback("missing", "Institución no encontrada. Revisa el nombre o la sigla.");
        return false;
      }
      if (typeof codigo !== "string" || !/^[A-Z0-9_-]+$/.test(codigo)) throw new Error();
      matched = { term: name, code: codigo };
      feedback("found", "Institución verificada");
      return true;
    } catch {
      if (controller === current) {
        matched = null;
        feedback("failed", "No se pudo consultar el directorio.");
      }
      return false;
    }
  }
  function search() {
    clearTimeout(timer);
    current?.abort();
    matched = null;
    const name = term();
    const controller = current = new AbortController();
    feedback(name ? "pending" : "empty", name ? "Buscando institución…" : "");
    if (name) timer = setTimeout(() => verify(name, controller), 320);
  }
  if (institutional) {
    byId("company").hidden = false;
    field.required = true;
    field.addEventListener("input", search);
    byId("retry").addEventListener("click", () => { field.focus(); search(); });
  }
  form.addEventListener("input", update);
  form.addEventListener("change", update);
  window.addEventListener("pageshow", () => {
    busy = false;
    if (institutional && term()) search();
    update();
  });
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!canSubmit()) return;
    busy = true;
    update();
    if (institutional) {
      const controller = current;
      feedback("pending", "Comprobando institución…");
      const ok = await verify(term(), controller, matched.code);
      if (!ok || controller !== current) {
        busy = false;
        update();
        return;
      }
    }
    if (!form.reportValidity() || (username && !username.value.trim())) {
      busy = false;
      update();
      return;
    }
    HTMLFormElement.prototype.submit.call(form);
  });
  update();
}, { once: true });
