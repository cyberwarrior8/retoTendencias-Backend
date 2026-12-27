<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="referrer" content="no-referrer">
  <title>Acceso · PACC</title>
  <link rel="stylesheet" href="${url.resourcesPath}/access.css">
  <script defer src="${url.resourcesPath}/access.js"></script>
</head>
<body>
  <main class="access" data-api="${properties.paccApi!''}" data-portal="<#if realm.name == 'pacc'>pacc</#if>">
    <div class="access-scene">
      <strong class="brand">
        <svg width="36" height="36" viewBox="0 0 36 36" aria-hidden="true">
          <rect width="36" height="36" rx="10" fill="#065bc7"/>
          <path d="M7 13 18 7l11 6-11 6z" fill="white"/>
          <path d="m7 18 11 6 11-6M7 23l11 6 11-6" fill="none" stroke="white" stroke-width="2.2" stroke-linejoin="round"/>
        </svg>PACC
      </strong>
      <p>Plan Anual de Compras<br>y Contrataciones</p>
    </div>
    <section class="access-body">
      <div class="access-panel">
        <h1>Acceso a PACC</h1>
        <p id="description">Ingresa con tu cuenta.</p>
        <#if message?has_content>
          <p role="alert"><#if message.type == 'error'>No se pudo iniciar sesión. Comprueba tus datos o contacta con el administrador.<#elseif usernameHidden??>Confirma tu cuenta para continuar.<#else>${kcSanitize(message.summary)?no_esc}</#if></p>
        </#if>
        <form id="kc-form-login" action="${url.loginAction}" method="post">
          <div id="company" hidden>
            <label for="institution">Institución</label>
            <div class="entry-field">
              <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M2 9l10-6 10 6H2zm3 3v6m4.7-6v6m4.6-6v6m4.7-6v6M2 21h20"/></svg>
              <input id="institution" autocomplete="organization" maxlength="200" placeholder="Sigla o nombre" aria-describedby="institution-status">
              <svg id="verified" class="icon verified" aria-hidden="true" viewBox="0 0 24 24" hidden><path d="M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM7.5 12l3 3 6-6"/></svg>
              <svg id="invalid" class="icon error" aria-hidden="true" viewBox="0 0 24 24" hidden><path d="M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9l6 6m0-6-6 6"/></svg>
              <svg id="pending" class="icon" aria-hidden="true" viewBox="0 0 24 24" hidden><circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/></svg>
              <button type="button" id="retry" class="reveal error" aria-label="Volver a consultar" title="Volver a consultar" hidden>
                <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 10a8 8 0 0 1 14-4l2 3m0-6v6h-6M20 14A8 8 0 0 1 6 18l-2-3m0 6v-6h6"/></svg>
              </button>
            </div>
            <span class="sr-only" id="institution-status" role="status"></span>
          </div>
          <#if usernameHidden??>
            <div class="account">
              <span>${(auth.attemptedUsername!'')}</span>
              <a id="restart" href="${url.loginRestartFlowUrl}">Usar otra cuenta</a>
            </div>
          <#else>
            <label for="username">Usuario o correo electrónico</label>
            <div class="entry-field">
              <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21a8 7 0 0 1 16 0"/></svg>
              <input id="username" name="username" autocomplete="username" autocapitalize="none" spellcheck="false"
                required maxlength="254" value="${(login.username!'')}" placeholder="Usuario o correo">
            </div>
          </#if>
          <label for="password">Contraseña</label>
          <div class="entry-field">
            <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><rect x="4" y="10" width="16" height="12" rx="3"/><path d="M7 10V7a5 5 0 0 1 10 0v3M12 15v2"/></svg>
            <input id="password" type="password" name="password" autocomplete="current-password" required placeholder="Contraseña">
            <button class="reveal" type="button" aria-label="Mostrar contraseña" aria-controls="password">
              <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path id="slash" hidden d="m3 3 18 18"/></svg>
            </button>
          </div>
          <input type="hidden" id="id-hidden-input" name="credentialId" value="${(auth.selectedCredential!'')}">
          <button id="kc-login" class="primary" type="submit" name="login" disabled>Iniciar sesión
            <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12h16m-6-6 6 6-6 6"/></svg>
          </button>
          <noscript>Activa JavaScript para continuar con el acceso.</noscript>
        </form>
        <a class="entry-switch" hidden>
          <svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path/></svg>
          <span></span>
        </a>
      </div>
    </section>
  </main>
</body>
</html>
