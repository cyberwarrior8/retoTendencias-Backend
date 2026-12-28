<#import "pacc-brand.ftl" as pacc>
<@pacc.screen title="Estado del acceso | PACC" secondary=true>
  <h1>Estado del acceso</h1>
  <div id="kc-info-message">
    <#if message?has_content>
      <p role="status">${message.summary}</p>
    </#if>
    <#if requiredActions?has_content>
      <ul><#list requiredActions as action><li>${msg("requiredAction." + action)}</li></#list></ul>
    </#if>
    <#if !skipLink?? && pageRedirectUri?has_content>
      <a class="portal-link" href="${pageRedirectUri}">Volver a PACC</a>
    <#elseif !skipLink?? && actionUri?has_content>
      <a class="step-action" href="${actionUri}">Continuar</a>
    <#else>
      <@pacc.returnLink />
    </#if>
  </div>
</@pacc.screen>
