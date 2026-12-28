<#import "template.ftl" as layout>
<#import "field.ftl" as field>
<#import "buttons.ftl" as buttons>
<@layout.registrationLayout displayMessage=!messagesPerField.existsError('totp'); section>
  <#if section == "header">
    Verificación en dos pasos
  <#elseif section == "form">
    <form id="kc-otp-login-form" action="${url.loginAction}" method="post">
      <#assign selected=otpLogin.selectedCredentialId!''>
      <#if otpLogin.userOtpCredentials?size gt 1>
        <fieldset class="verification-devices">
          <legend>Elige tu dispositivo</legend>
          <#list otpLogin.userOtpCredentials as device>
            <label>
              <input type="radio" name="selectedCredentialId" value="${device.id}" required
                <#if selected == device.id || (!selected?has_content && device?is_first)>checked</#if>>
              <span><#if device.userLabel?has_content>${device.userLabel}<#else>Dispositivo ${device?counter}</#if></span>
            </label>
          </#list>
        </fieldset>
      <#else>
        <input type="hidden" name="selectedCredentialId" value="${selected}">
      </#if>
      <@field.input name="otp" label="Código de un solo uso" autocomplete="one-time-code" fieldName="totp" autofocus=true />
      <@buttons.loginButton />
    </form>
  </#if>
</@layout.registrationLayout>
