<#import "pacc-brand.ftl" as pacc>
<@pacc.screen title="Acceso vencido | PACC" secondary=true>
  <h1>El acceso venció</h1>
  <#if (realm.name!'') != properties.paccRealm>
    <p>Vuelve al portal para iniciar sesión de nuevo.</p>
  </#if>
  <@pacc.returnLink />
</@pacc.screen>
