<#import "pacc-brand.ftl" as pacc>
<#-- También las acciones del proveedor usan la pantalla de PACC y conservan su formulario original. -->
<#macro registrationLayout bodyClass="" displayInfo=false displayMessage=true displayRequiredFields=false>
  <@pacc.screen title="Acceso | PACC" secondary=true>
    <h1 id="kc-page-title"><#nested "header"></h1>
    <#if displayRequiredFields><p>* Campos obligatorios</p></#if>
    <#if auth?has_content && auth.showUsername() && !auth.showResetCredentials()>
      <#nested "show-username">
      <p id="kc-attempted-username">${auth.attemptedUsername!''}</p>
      <a id="reset-login" href="${url.loginRestartFlowUrl}">Reiniciar el acceso</a>
    </#if>
    <#if displayMessage && message?has_content && (message.type != "warning" || !isAppInitiatedAction??)>
      <p class="kc-feedback-text" role="<#if message.type == 'error'>alert<#else>status</#if>">${message.summary}</p>
    </#if>
    <#nested "form">
    <#if auth?has_content && auth.showTryAnotherWayLink()>
      <form id="kc-select-try-another-way-form" action="${url.loginAction}" method="post">
        <button id="try-another-way" type="submit" name="tryAnotherWay" value="on">Usar otro método</button>
      </form>
    </#if>
    <#if switchOrganizationEnabled?? && switchOrganizationEnabled>
      <form id="kc-switch-organization-form" action="${url.loginAction}" method="post">
        <button id="switch-organization" type="submit" name="switchOrganization" value="true">Cambiar de organización</button>
      </form>
    </#if>
    <#nested "socialProviders">
    <#if displayInfo><div id="kc-info"><#nested "info"></div></#if>
  </@pacc.screen>
</#macro>
