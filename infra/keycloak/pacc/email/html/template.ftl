<#macro emailLayout>
<html lang="${locale.language}" dir="${(ltr)?then('ltr','rtl')}">
<body>
    <div style="margin:0 0 20px;color:#0c345d;font:600 18px/1.4 Arial,sans-serif">
        <img src="${url.resourcesUrl}/brand/pacc-09-v2-128.png" alt="PACC" width="56" height="56"
             style="display:block;background:white;border-radius:12px;margin-bottom:8px">
        Plan Anual de Compras y Contrataciones
    </div>
    <#nested>
</body>
</html>
</#macro>
