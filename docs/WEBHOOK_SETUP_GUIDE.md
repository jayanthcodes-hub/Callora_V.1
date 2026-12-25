# Webhook & CRM Integration Setup Guide

## 1. Exposing Your Local Callora Server (For Live Meta / Twilio Testing)

When running locally on `http://127.0.0.1:8000`, external services (Meta Ads, Google Ads, Twilio) need a public HTTPS URL. Use **ngrok** or **Cloudflare Tunnel**:

```powershell
ngrok http 8000
```

Copy the HTTPS URL (e.g. `https://abcd-1234.ngrok-free.app`) into `.env`:
```env
PUBLIC_BASE_URL=https://abcd-1234.ngrok-free.app
```

---

## 2. Meta Ads (Facebook & Instagram Lead Ads)

1. Go to **Meta for Developers → Your App → Webhooks → Page**.
2. Set Callback URL: `https://<your-domain>/api/webhooks/meta`
3. Set Verify Token: matches `META_VERIFY_TOKEN` in `.env` (default `callora_meta_verify_2026`).
4. Subscribe to the **`leadgen`** field.
5. Add your `META_APP_SECRET` and long-lived `META_PAGE_ACCESS_TOKEN` (with `leads_retrieval` permission) to `.env` so Callora fetches full lead fields from Graph API `v22.0` automatically.

---

## 3. Google Ads Lead Form Extensions

1. In Google Ads → Assets → Lead Form → **Webhook integration**.
2. Webhook URL: `https://<your-domain>/api/webhooks/google-ads`
3. Key: matches `GOOGLE_ADS_WEBHOOK_KEY` in `.env`.

---

## 4. LinkedIn Lead Gen, Typeform, Tally, Website Forms, Zapier / Make

- **LinkedIn**: `POST https://<your-domain>/api/webhooks/linkedin`
- **Any other form / website**: `POST https://<your-domain>/api/webhooks/forms/<source_name>`
  - Example JSON:
    ```json
    {
      "full_name": "Priya Nair",
      "phone": "+91 98765 12345",
      "email": "priya@example.in",
      "city": "Bengaluru",
      "preferred_language": "hinglish"
    }
    ```

---

## 5. Connecting Your CRM (Outbound Push)

Open **http://127.0.0.1:8000** → **🔗 CRM & Webhooks** → **Add Outbound CRM Destination**:

| CRM | Provider Type | Endpoint URL Example | Auth |
| :--- | :--- | :--- | :--- |
| **n8n / Zapier / Make / Custom** | `generic_webhook` | `https://hooks.zapier.com/...` | Optional API Key + HMAC secret |
| **HubSpot** | `hubspot` | `https://api.hubapi.com/crm/v3/objects/contacts` | Private App Bearer Token |
| **Zoho CRM (India)** | `zoho` | `https://www.zohoapis.in/crm/v6/Leads` | Zoho OAuth Token |
| **LeadSquared (India)** | `leadsquared` | `https://api-in21.leadsquared.com/v2/LeadManagement.svc/Lead.Capture?accessKey=...&secretKey=...` | Access & Secret Key |
| **Salesforce** | `salesforce` | `https://<instance>.salesforce.com/services/data/v61.0/sobjects/Lead` | Bearer Token |
| **Google Sheets** | `google_sheets` | Your Google Apps Script Web App URL | None / Header |
