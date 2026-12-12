<#-- Arkaa e-mail frame (DEP-016): white ground, orange brand bar, Inter with system fallbacks. -->
<#macro emailLayout>
<html lang="${locale.language}" dir="${(ltr)?then('ltr','rtl')}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Arkaa</title>
</head>
<body style="margin:0;padding:0;background:#f7f2ea;font-family:Inter,Arial,sans-serif;color:#2a2320;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f7f2ea;padding:24px 12px;">
  <tr><td align="center">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#ffffff;border:1px solid #ece5dc;border-radius:10px;">
      <tr><td style="background:#bc5b00;border-radius:10px 10px 0 0;padding:16px 24px;color:#ffffff;font-size:20px;font-weight:700;letter-spacing:0.5px;">Arkaa</td></tr>
      <tr><td class="arkaa-email-body" style="padding:24px;font-size:14px;line-height:20px;">
        <#nested>
      </td></tr>
      <tr><td style="padding:0 24px 24px;font-size:12px;line-height:16px;color:#6e625b;">${msg("arkaaEmailFooter")}</td></tr>
    </table>
  </td></tr>
</table>
</body>
</html>
</#macro>
