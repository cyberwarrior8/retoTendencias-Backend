<#macro head>
  <link rel="icon" type="image/png" sizes="16x16" href="${url.resourcesPath}/brand/pacc-09-v2-16.png" />
  <link rel="icon" type="image/png" sizes="32x32" href="${url.resourcesPath}/brand/pacc-09-v2-32.png" />
  <link rel="icon" type="image/png" sizes="48x48" href="${url.resourcesPath}/brand/pacc-09-v2-48.png" />
  <link rel="apple-touch-icon" type="image/png" sizes="180x180" href="${url.resourcesPath}/brand/pacc-09-v2-180.png" />
  <link rel="stylesheet" href="${url.resourcesPath}/brand-09-v2.css">
  <script src="${url.resourcesPath}/brand-09-v2.js" defer></script>
</#macro>

<#macro mark>
  <strong class="brand">
    <img src="${url.resourcesPath}/brand/pacc-09-v2-128.png"
         srcset="${url.resourcesPath}/brand/pacc-09-v2-256.png 2x"
         width="64" height="64" alt="PACC">
  </strong>
</#macro>

<#macro screen title secondary=false>
<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="referrer" content="no-referrer">
  <title>${title}</title>
  <link rel="stylesheet" href="${url.resourcesPath}/access.css">
  <@head />
  <script src="${url.resourcesPath}/access.js"></script>
  <#if secondary>
    <link rel="stylesheet" href="${url.resourcesPath}/steps.css">
    <script type="importmap">{"imports":{"rfc4648":"${url.resourcesCommonPath}/vendor/rfc4648/rfc4648.js"}}</script>
    <#list scripts![] as script>
      <script src="${script}"></script>
    </#list>
    <script type="module" src="${url.resourcesPath}/js/passwordVisibility.js"></script>
    <#if authenticationSession??>
      <script type="module">
        <#outputformat "JavaScript">
        import { checkAuthSession, startSessionPolling } from ${(url.resourcesPath + "/js/authChecker.js")?c};
        checkAuthSession(${authenticationSession.authSessionIdHash?c});
        startSessionPolling(${url.ssoLoginInOtherTabsUrl?c});
        </#outputformat>
      </script>
    </#if>
  </#if>
</head>
<body>
  <main class="access" data-api="${properties.paccApi!''}" data-portal="<#if (realm.name!'') == properties.paccRealm>pacc</#if>">
    <div class="access-scene">
      <@mark />
      <p>Plan Anual de Compras<br>y Contrataciones</p>
    </div>
    <section class="access-body">
      <div class="access-panel<#if secondary> identity-step</#if>">
        <#nested>
      </div>
    </section>
  </main>
</body>
</html>
</#macro>

<#macro returnLink>
  <#if (realm.name!'') == properties.paccRealm>
    <a class="portal-return" href="${properties.paccPortal}/">Volver al acceso</a>
  </#if>
</#macro>
