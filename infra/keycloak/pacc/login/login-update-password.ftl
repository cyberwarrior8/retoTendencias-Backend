<#import "pacc-brand.ftl" as pacc>
<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="referrer" content="no-referrer">
  <title>Nueva contraseña | PACC</title>
  <link rel="stylesheet" href="${url.resourcesPath}/access.css">
  <@pacc.head />
  <script src="${url.resourcesPath}/access.js"></script>
</head>
<body>
  <main class="access" data-api="${properties.paccApi!''}" data-portal="<#if realm.name == properties.paccRealm>pacc</#if>">
    <div class="access-scene">
      <@pacc.mark />
      <p>Plan Anual de Compras<br>y Contrataciones</p>
    </div>
    <section class="access-body">
      <div class="access-panel">
        <h1>Crea tu contraseña</h1>
        <p>Elige una contraseña personal distinta de la temporal para continuar.</p>
        <#if message?has_content && message.type == 'error'>
          <p role="alert">No se pudo cambiar la contraseña. Comprueba que coincidan y que no hayas usado la misma antes.</p>
        </#if>
        <form id="kc-passwd-update-form" action="${url.loginAction}" method="post">
          <label for="password-new">Nueva contraseña</label>
          <div class="entry-field">
            <input id="password-new" name="password-new" type="password" autocomplete="new-password" required autofocus>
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
      </div>
    </section>
  </main>
</body>
</html>
