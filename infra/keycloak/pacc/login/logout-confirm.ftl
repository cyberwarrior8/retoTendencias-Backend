<#import "pacc-brand.ftl" as pacc>
<@pacc.screen title="Cerrar sesión | PACC" secondary=true>
  <h1>Cerrar sesión</h1>
  <div id="kc-logout-confirm">
    <p>Se cerrará la sesión abierta en este navegador. Guarda cualquier cambio pendiente antes de continuar.</p>
    <form action="${url.logoutConfirmAction}" method="post">
      <input type="hidden" name="session_code" value="${logoutConfirm.code}">
      <button class="primary" name="confirmLogout" id="kc-logout" type="submit">Cerrar sesión</button>
    </form>
    <@pacc.returnLink />
  </div>
</@pacc.screen>
