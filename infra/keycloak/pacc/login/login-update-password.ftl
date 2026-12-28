<#import "pacc-brand.ftl" as pacc>
<@pacc.screen title="Nueva contraseña | PACC">
  <h1>Crea tu contraseña</h1>
  <#if message?has_content && message.type == 'error'>
    <p role="alert">No se pudo cambiar la contraseña. Comprueba que coincidan y que no hayas usado la misma antes.</p>
  </#if>
  <form id="kc-passwd-update-form" action="${url.loginAction}" method="post">
    <label for="password-new">Nueva contraseña</label>
    <div class="entry-field">
      <input id="password-new" name="password-new" type="password" autocomplete="new-password"
        placeholder="Distinta de la temporal" aria-description="Usa una contraseña distinta de la temporal." required autofocus>
    </div>
    <label for="password-confirm">Confirmar contraseña</label>
    <div class="entry-field">
      <input id="password-confirm" name="password-confirm" type="password" autocomplete="new-password" required>
    </div>
    <input type="hidden" name="logout-sessions" value="on">
    <button type="submit" name="login" class="primary">Guardar contraseña</button>
    <#if isAppInitiatedAction??>
      <button type="submit" name="cancel-aia" value="true" formnovalidate>Cancelar</button>
    </#if>
  </form>
</@pacc.screen>
