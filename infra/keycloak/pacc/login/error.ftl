<#import "pacc-brand.ftl" as pacc>
<@pacc.screen title="Revisar acceso | PACC" secondary=true>
  <#assign conflict = (message.summary!'') == msg("differentUserAuthenticated")>
  <h1 id="kc-page-title"><#if conflict>Hay otra sesión abierta<#else>No se pudo completar el acceso</#if></h1>
  <div id="kc-error-message">
    <p role="alert"><#if conflict>Cierra la sesión abierta en este navegador antes de volver a entrar. Guarda primero el trabajo pendiente en la otra pestaña.<#else>Vuelve a entrar desde PACC. Si el problema continúa, comunícate con el administrador.</#if></p>
    <#if traceId?has_content><p id="traceId">Referencia de soporte ${traceId}</p></#if>
    <#if conflict && (realm.name!'') == properties.paccRealm>
      <a class="step-action" id="previous-session" href="${url.resourcesPath?keep_before('/resources/')}/realms/${realm.name}/protocol/openid-connect/logout">Revisar el cierre de sesión</a>
    </#if>
    <@pacc.returnLink />
  </div>
</@pacc.screen>
