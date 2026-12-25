"use strict";

// =============================================================================
// Callora Dashboard & Live Multilingual Voice Studio Frontend
// =============================================================================

let platformConfig = null;
let cachedLeads = [];
let cachedCalls = [];
let currentDialerStatus = null;

// Live Voice Studio State
let ws = null;
let micCtx = null;
let micStream = null;
let workletNode = null;
let playCtx = null;
let playQueueTime = 0;
let activeSources = [];
let muted = false;
let callActive = false;
let silenceTimer = null;
let silencePrompts = 0;
let turnCompleteReceived = false;
let waitRequested = false;
let toolBusy = false;
let endingCall = false;
let lastBubble = { role: null, el: null, text: "" };

const VIEW_TITLES = {
  overview: ["Mission Control", "Meta & Social Leads → Sravani Multilingual AI Calling → Classification → CRM Sync"],
  studio: ["Live Voice Studio", "Speak live in Tenglish, Hinglish, or any Indian language with Sravani (Gemini Live 1)"],
  leads: ["Leads & Social Forms", "Capture Meta Ads, Instagram, Google Ads, LinkedIn, Website forms & CSV lists"],
  campaigns: ["Campaigns & Auto-Dialer", "Configure scripts, Indian voice presets, calling hours & automated dialing queues"],
  calls: ["Calls, Recordings & AI Intelligence", "Transcripts, executive summaries, Diplomatic Client Playbooks & audio recordings"],
  integrations: ["CRM & Webhook Integrations", "Connect inbound ad forms & push transcripts, categories & recordings to your CRM"],
};

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(el._timer);
  el._timer = setTimeout(() => (el.hidden = true), 3800);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function switchView(viewName) {
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === viewName));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${viewName}`));
  const [title, sub] = VIEW_TITLES[viewName] || ["Callora", ""];
  document.getElementById("pageTitle").textContent = title;
  document.getElementById("pageSubtitle").textContent = sub;
  refreshCurrentView(viewName);
}

function openModal(id) { document.getElementById(id).hidden = false; }
function closeModal(id) { document.getElementById(id).hidden = true; }

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

// =============================================================================
// DATA LOADING & RENDERING
// =============================================================================
async function loadConfig() {
  platformConfig = await api("/api/config");

  // Populate Studio dropdowns
  const langSel = document.getElementById("studioLangSelect");
  langSel.replaceChildren();
  for (const l of platformConfig.supported_languages || []) {
    langSel.append(new Option(l.name, l.code));
  }

  const voiceSel = document.getElementById("studioVoiceSelect");
  voiceSel.replaceChildren();
  for (const v of platformConfig.voices || []) {
    const opt = new Option(v.label || v.id, v.id);
    if (v.id === platformConfig.default_voice) opt.selected = true;
    voiceSel.append(opt);
  }

  const gemPill = document.getElementById("geminiPill");
  const keyCard = document.getElementById("geminiKeySetupCard");
  if (platformConfig.gemini_configured) {
    gemPill.className = "status-pill ok";
    gemPill.innerHTML = `<span class="dot"></span><span>Gemini Live Ready</span>`;
    if (keyCard) keyCard.hidden = true;
  } else {
    gemPill.className = "status-pill";
    gemPill.innerHTML = `<span class="dot"></span><span>Setup Gemini Key (Click)</span>`;
    if (keyCard) keyCard.hidden = false;
  }
}

async function saveGeminiKeyFromUI() {
  const input = document.getElementById("geminiKeyInput");
  const apiKey = (input?.value || "").trim();
  if (!apiKey) {
    showStudioBanner("Paste your Gemini API key first (from https://aistudio.google.com/apikey).");
    return;
  }
  try {
    await api("/api/settings/gemini-key", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: apiKey }),
    });
    input.value = "";
    showStudioBanner("");
    await loadConfig();
    showToast("✅ GEMINI_API_KEY saved & activated! You can now start a Live Gemini Call.");
  } catch (err) {
    showStudioBanner(`Could not save key: ${err.message}`);
  }
}

async function refreshOverview() {
  const [stats, callsRes] = await Promise.all([api("/api/dashboard/stats"), api("/api/calls?limit=8")]);
  currentDialerStatus = stats.dialer;
  updateDialerPill(stats.dialer);

  document.getElementById("kpiTotalLeads").textContent = stats.total_leads;
  document.getElementById("kpiQueuedSub").textContent = `${stats.queued_leads} queued for auto-dial`;
  document.getElementById("kpiWilling").textContent = stats.willing_leads;
  document.getElementById("kpiDiplomatic").textContent = stats.diplomatic_leads;
  document.getElementById("kpiNotWilling").textContent = stats.not_willing_leads;
  document.getElementById("kpiCalls").textContent = stats.completed_calls;
  document.getElementById("kpiAvgScore").textContent = `Avg score: ${stats.avg_willingness_score}/100`;
  document.getElementById("kpiCrmRate").textContent = `${stats.crm_sync_success}/${stats.crm_sync_total}`;

  renderBars("categoryBars", [
    { label: "Willing / Hot Leads", value: stats.willing_leads, color: "#10b981" },
    { label: "Diplomatic (Nurture Playbook)", value: stats.diplomatic_leads, color: "#f59e0b" },
    { label: "Callback Requested", value: stats.callback_leads, color: "#3b82f6" },
    { label: "Not Willing / DND", value: stats.not_willing_leads, color: "#ef4444" },
    { label: "Uncontacted / Queued", value: stats.uncontacted_leads, color: "#64748b" },
  ]);

  const srcItems = Object.entries(stats.sources || {}).map(([k, v]) => ({
    label: k.replace(/_/g, " ").toUpperCase(),
    value: v,
    color: "#6366f1",
  }));
  renderBars("sourceBars", srcItems.length ? srcItems : [{ label: "No leads yet", value: 0, color: "#475569" }]);

  renderCallsTable("overviewRecentCalls", callsRes.calls || []);
}

function renderBars(elId, items) {
  const maxVal = Math.max(1, ...items.map((i) => i.value));
  const el = document.getElementById(elId);
  el.innerHTML = items
    .map(
      (i) => `
    <div class="bar-row">
      <div class="bar-meta"><span>${escapeHtml(i.label)}</span><strong>${i.value}</strong></div>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.round((i.value / maxVal) * 100)}%; background:${i.color}"></div></div>
    </div>`
    )
    .join("");
}

function updateDialerPill(dialer) {
  if (!dialer) return;
  const pill = document.getElementById("dialerPill");
  if (!dialer.paused) {
    pill.className = "status-pill ok";
    pill.innerHTML = `<span class="dot"></span><span>Auto-Dialer Active (${escapeHtml(dialer.provider)})</span>`;
  } else {
    pill.className = "status-pill";
    pill.innerHTML = `<span class="dot"></span><span>Auto-Dialer Paused</span>`;
  }
}

async function refreshLeads() {
  const search = document.getElementById("leadSearchInput").value.trim();
  const cat = document.getElementById("leadCategoryFilter").value;
  const src = document.getElementById("leadSourceFilter").value;
  const qs = new URLSearchParams();
  if (search) qs.set("search", search);
  if (cat) qs.set("category", cat);
  if (src) qs.set("source", src);

  const data = await api(`/api/leads?${qs.toString()}`);
  cachedLeads = data.leads || [];
  populateStudioLeadsDropdown();

  const wrap = document.getElementById("leadsTableWrap");
  if (!cachedLeads.length) {
    wrap.innerHTML = `<div class="empty-state">No leads found. Click a Social Webhook simulator button above or add a lead manually!</div>`;
    return;
  }

  wrap.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Lead</th>
          <th>Source / Campaign</th>
          <th>Category & Score</th>
          <th>Status</th>
          <th>Actions</th>
        </tr>
      </thead>
      <tbody>
        ${cachedLeads
          .map(
            (l) => `
          <tr>
            <td>
              <strong>${escapeHtml(l.full_name)}</strong><br/>
              <span class="muted small">${escapeHtml(l.normalized_phone)} ${l.city ? "· " + escapeHtml(l.city) : ""}</span>
            </td>
            <td>
              <span class="badge-soft">${escapeHtml(l.source)}</span><br/>
              <span class="muted small">${escapeHtml(l.source_campaign || "—")}</span>
            </td>
            <td>
              <span class="cat-badge cat-${escapeHtml(l.category)}">${escapeHtml(l.category)}</span>
              <span class="muted small"> ${l.willingness_score}/100</span>
            </td>
            <td>
              <span>${escapeHtml(l.status)}</span>
              ${l.dnd ? '<span class="cat-badge cat-NOT_WILLING">DND</span>' : ""}
            </td>
            <td>
              <div class="btn-group">
                <button class="btn btn-sm btn-primary" onclick="launchStudioForLead('${l.id}')">🎙️ Live Call</button>
                <button class="btn btn-sm btn-secondary" onclick="openSimCallModal('${l.id}')">🤖 Sim Call</button>
                <button class="btn btn-sm btn-ghost" onclick="deleteLead('${l.id}')">🗑</button>
              </div>
            </td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;
}

function populateStudioLeadsDropdown() {
  const sel = document.getElementById("studioLeadSelect");
  const prev = sel.value;
  sel.replaceChildren(new Option("Ad-hoc Live Test Call", ""));
  for (const l of cachedLeads) {
    sel.append(new Option(`${l.full_name} (${l.normalized_phone} · ${l.source})`, l.id));
  }
  if (prev) sel.value = prev;
}

async function refreshCampaigns() {
  const data = await api("/api/campaigns");
  currentDialerStatus = data.dialer;
  updateDialerPill(data.dialer);

  const d = data.dialer;
  document.getElementById("dialerDetailText").textContent =
    `Status: ${d.paused ? "PAUSED" : "RUNNING"} · Provider: ${d.provider} · Poll: every ${d.poll_seconds}s · Dispatched: ${d.total_dispatched} · TRAI Window: ${d.respect_trai_hours ? "Enforced (9AM–9PM IST)" : "24/7 Local Dev"}`;
  document.getElementById("toggleDialerBtn").textContent = d.paused ? "▶ Resume Dialer" : "⏸ Pause Dialer";

  const list = document.getElementById("campaignsList");
  const campaigns = data.campaigns || [];
  if (!campaigns.length) {
    list.innerHTML = `<div class="empty-state">No campaigns yet. Create one on the right.</div>`;
    return;
  }
  list.innerHTML = campaigns
    .map(
      (c) => `
    <div class="campaign-card">
      <div class="card-header" style="margin-bottom:0">
        <strong>${escapeHtml(c.name)}</strong>
        <span class="cat-badge ${c.status === "ACTIVE" ? "cat-WILLING" : "cat-DIPLOMATIC"}">${escapeHtml(c.status)}</span>
      </div>
      <p class="muted small">${escapeHtml(c.offer_summary || c.description || "")}</p>
      <div class="small muted">Agent: <strong>${escapeHtml(c.agent_name)}</strong> · Voice: <code>${escapeHtml(c.voice_name)}</code> · Lang: <strong>${escapeHtml(c.primary_language)}</strong> · Auto-Dial: ${c.auto_dial_new_leads ? "ON" : "OFF"}</div>
      <div class="btn-group">
        <button class="btn btn-sm btn-secondary" onclick="toggleCampaignStatus('${c.id}', '${c.status === "ACTIVE" ? "PAUSED" : "ACTIVE"}')">
          ${c.status === "ACTIVE" ? "Pause" : "Activate"}
        </button>
      </div>
    </div>`
    )
    .join("");
}

async function refreshCalls() {
  const cat = document.getElementById("callCategoryFilter").value;
  const qs = cat ? `?category=${encodeURIComponent(cat)}` : "";
  const data = await api(`/api/calls${qs}`);
  cachedCalls = data.calls || [];
  renderCallsTable("callsTableWrap", cachedCalls);
}

function renderCallsTable(targetId, calls) {
  const wrap = document.getElementById(targetId);
  if (!calls.length) {
    wrap.innerHTML = `<div class="empty-state">No calls yet. Click <strong>⚡ Demo: Meta Lead → AI Call → CRM</strong> in the top bar!</div>`;
    return;
  }
  wrap.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Caller / Lead</th>
          <th>Language & Mode</th>
          <th>Category & Score</th>
          <th>Recording</th>
          <th>CRM Sync</th>
          <th>Inspect</th>
        </tr>
      </thead>
      <tbody>
        ${calls
          .map(
            (c) => `
          <tr>
            <td>
              <strong>${escapeHtml(c.lead_name || "Ad-hoc Caller")}</strong><br/>
              <span class="muted small">${escapeHtml(c.lead_phone || c.id)} · ${c.duration_seconds}s</span>
            </td>
            <td>
              <strong>${escapeHtml(c.detected_language || "Auto")}</strong><br/>
              <span class="muted small">${escapeHtml(c.provider)}</span>
            </td>
            <td>
              <span class="cat-badge cat-${escapeHtml(c.category)}">${escapeHtml(c.category)}</span>
              <span class="muted small"> ${c.willingness_score}/100</span>
            </td>
            <td>
              ${c.recording_path ? `<audio controls src="/api/recordings/${encodeURIComponent(c.recording_path)}"></audio>` : `<span class="muted small">No audio</span>`}
            </td>
            <td>
              <span class="badge-soft">${escapeHtml(c.crm_sync_status)}</span>
            </td>
            <td>
              <button class="btn btn-sm btn-secondary" onclick="openCallDetail('${c.id}')">Details</button>
            </td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;
}

async function refreshIntegrations() {
  if (!platformConfig) await loadConfig();
  const wh = platformConfig.webhook_urls || {};
  document.getElementById("webhookUrlsBox").innerHTML = `
    <div class="webhook-item">
      <strong>Meta Ads (Facebook &amp; Instagram Lead Ads)</strong>
      <div class="code-line">GET / POST  ${escapeHtml(wh.meta_ads)}</div>
      <span class="muted small">Verify Token: <code>${escapeHtml(wh.meta_verify_token)}</code></span>
    </div>
    <div class="webhook-item">
      <strong>Google Ads Lead Form Extensions</strong>
      <div class="code-line">POST  ${escapeHtml(wh.google_ads)}</div>
      <span class="muted small">Google Key: <code>${escapeHtml(wh.google_ads_key)}</code></span>
    </div>
    <div class="webhook-item">
      <strong>LinkedIn Lead Gen Forms</strong>
      <div class="code-line">POST  ${escapeHtml(wh.linkedin)}</div>
    </div>
    <div class="webhook-item">
      <strong>Universal Forms (Typeform, Tally, Website, Zapier, Make)</strong>
      <div class="code-line">POST  ${escapeHtml(wh.universal_form)}</div>
    </div>`;

  const [targetsRes, logsRes, mockRes] = await Promise.all([
    api("/api/crm/targets"),
    api("/api/crm/logs?limit=20"),
    api("/api/crm/mock-inbox?limit=10"),
  ]);

  const targets = targetsRes.targets || [];
  document.getElementById("crmTargetsWrap").innerHTML = targets.length
    ? `<table>
        <thead><tr><th>Name</th><th>Provider</th><th>Endpoint</th><th>Auto-Push</th><th>Actions</th></tr></thead>
        <tbody>${targets
          .map(
            (t) => `
          <tr>
            <td><strong>${escapeHtml(t.name)}</strong></td>
            <td><span class="badge-soft">${escapeHtml(t.provider)}</span></td>
            <td><code class="small">${escapeHtml(t.endpoint_url)}</code></td>
            <td>${t.auto_push_on_call_end ? "ON" : "OFF"}</td>
            <td>
              <div class="btn-group">
                <button class="btn btn-sm btn-secondary" onclick="testCrmTarget('${t.id}')">Test Push</button>
                <button class="btn btn-sm btn-ghost" onclick="deleteCrmTarget('${t.id}')">🗑</button>
              </div>
            </td>
          </tr>`
          )
          .join("")}</tbody></table>`
    : `<div class="empty-state">No CRM targets configured.</div>`;

  const logs = logsRes.logs || [];
  document.getElementById("crmLogsWrap").innerHTML = logs.length
    ? `<table>
        <thead><tr><th>CRM Target</th><th>Call</th><th>Status</th><th>HTTP</th></tr></thead>
        <tbody>${logs
          .map(
            (l) => `
          <tr>
            <td>${escapeHtml(l.target_name || l.provider)}</td>
            <td><code>${escapeHtml(l.call_id || "—")}</code></td>
            <td><span class="cat-badge ${l.status === "SUCCESS" ? "cat-WILLING" : "cat-NOT_WILLING"}">${escapeHtml(l.status)}</span></td>
            <td>${l.http_status || l.error_message || "—"}</td>
          </tr>`
          )
          .join("")}</tbody></table>`
    : `<div class="empty-state">No CRM pushes yet.</div>`;

  const inbox = mockRes.records || [];
  document.getElementById("mockCrmInboxWrap").innerHTML = inbox.length
    ? inbox
        .map(
          (r) => `
      <div class="webhook-item">
        <div class="card-header" style="margin-bottom:4px">
          <strong>${escapeHtml(r.payload?.lead?.full_name || r.id)}</strong>
          <span class="cat-badge cat-${escapeHtml(r.payload?.classification?.category || "UNCONTACTED")}">${escapeHtml(r.payload?.classification?.category || "RECEIVED")}</span>
        </div>
        <span class="muted small">${escapeHtml(r.received_at)}</span>
        <pre class="json-view">${escapeHtml(JSON.stringify(r.payload, null, 2))}</pre>
      </div>`
        )
        .join("")
    : `<div class="empty-state">Mock CRM inbox is empty. Run a call to watch the exact JSON arrive here!</div>`;
}

async function refreshCurrentView(viewName) {
  const active = viewName || document.querySelector(".nav-item.active")?.dataset.view || "overview";
  try {
    if (active === "overview") await refreshOverview();
    else if (active === "leads") await refreshLeads();
    else if (active === "studio") await refreshLeads();
    else if (active === "campaigns") await refreshCampaigns();
    else if (active === "calls") await refreshCalls();
    else if (active === "integrations") await refreshIntegrations();
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
}

// =============================================================================
// ACTIONS: WEBHOOK SIMULATORS, CALL DETAILS, CAMPAIGNS, CRM
// =============================================================================
async function simulateWebhookLead(kind) {
  const rand = Math.floor(1000 + Math.random() * 9000);
  try {
    if (kind === "meta") {
      await api("/api/webhooks/meta", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          platform: "fb",
          campaign_name: "Hyderabad_AI_Telecalling_Meta_Q4",
          form_name: "Instant Tenglish Demo Form",
          field_data: [
            { name: "full_name", values: [`Srinivas Rao ${rand}`] },
            { name: "phone_number", values: [`+9198480${rand}1`.slice(0, 13)] },
            { name: "city", values: ["Hyderabad"] },
            { name: "company_name", values: ["Deccan Homes Realty"] },
            { name: "preferred_language", values: ["tenglish"] },
          ],
        }),
      });
      showToast("Meta Lead Ad received & queued for AI calling!");
    } else if (kind === "instagram") {
      await api("/api/webhooks/meta", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          platform: "ig",
          campaign_name: "Mumbai_Instagram_Reels_LeadGen",
          form_name: "Hinglish Quick Quote Form",
          field_data: [
            { name: "full_name", values: [`Neha Sharma ${rand}`] },
            { name: "phone_number", values: [`+9198201${rand}2`.slice(0, 13)] },
            { name: "city", values: ["Mumbai"] },
            { name: "company_name", values: ["GlowUp Aesthetics Clinic"] },
            { name: "preferred_language", values: ["hinglish"] },
          ],
        }),
      });
      showToast("Instagram Reel Lead received & queued!");
    } else if (kind === "google") {
      await api("/api/webhooks/google-ads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lead_id: `gads_${rand}`,
          campaign_id: "Google_Search_AI_Caller_India",
          user_column_data: [
            { column_id: "FULL_NAME", string_value: `Arjun Nair ${rand}` },
            { column_id: "PHONE_NUMBER", string_value: `+9199001${rand}3`.slice(0, 13) },
            { column_id: "CITY", string_value: "Bengaluru" },
            { column_id: "COMPANY_NAME", string_value: "CloudScale SaaS" },
          ],
        }),
      });
      showToast("Google Ads Lead Form ingested!");
    } else {
      await api("/api/webhooks/linkedin", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          campaignName: "LinkedIn_B2B_Founders_India",
          formName: "Enterprise Voice AI Demo",
          first_name: "Vikram",
          last_name: `Mehta ${rand}`,
          phone_number: `+9198111${rand}4`.slice(0, 13),
          company: "FinEdge Advisory",
          city: "Delhi NCR",
        }),
      });
      showToast("LinkedIn Lead Gen submission ingested!");
    }
    refreshCurrentView();
  } catch (err) {
    showToast(`Webhook failed: ${err.message}`);
  }
}

async function runQuickEndToEndDemo() {
  try {
    showToast("1/3 Ingesting Meta Ad Lead...");
    const rand = Math.floor(1000 + Math.random() * 9000);
    const metaRes = await api("/api/webhooks/meta", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        platform: "fb",
        campaign_name: "Meta_Instant_Callback_Demo",
        form_name: "Tenglish AI Caller Lead Form",
        field_data: [
          { name: "full_name", values: [`Ramesh Babu ${rand}`] },
          { name: "phone_number", values: [`+9198490${rand}9`.slice(0, 13)] },
          { name: "city", values: ["Hyderabad"] },
          { name: "company_name", values: ["Sunrise Infra Projects"] },
          { name: "preferred_language", values: ["tenglish"] },
        ],
      }),
    });
    const lead = metaRes.leads[0];
    showToast("2/3 Running Sravani Tenglish AI Call & Post-Call Classification...");
    const simRes = await api("/api/calls/simulate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lead_id: lead.id, scenario: "diplomatic", language: "tenglish", push_to_crm: true }),
    });
    showToast(`3/3 Done! Classified as ${simRes.call.category} & pushed to CRM!`);
    await refreshCurrentView();
    openCallDetail(simRes.call.id);
  } catch (err) {
    showToast(`Demo failed: ${err.message}`);
  }
}

function launchStudioForLead(leadId) {
  switchView("studio");
  setTimeout(() => {
    document.getElementById("studioLeadSelect").value = leadId;
  }, 150);
}

function openSimCallModal(leadId) {
  const lead = cachedLeads.find((l) => l.id === leadId);
  document.getElementById("simLeadId").value = leadId;
  document.getElementById("simLeadLabel").textContent = lead ? `Lead: ${lead.full_name} (${lead.normalized_phone})` : leadId;
  openModal("simCallModal");
}

async function deleteLead(leadId) {
  if (!confirm("Delete this lead?")) return;
  await api(`/api/leads/${leadId}`, { method: "DELETE" });
  showToast("Lead deleted.");
  refreshLeads();
}

async function toggleCampaignStatus(cid, newStatus) {
  await api(`/api/campaigns/${cid}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status: newStatus }),
  });
  showToast(`Campaign set to ${newStatus}`);
  refreshCampaigns();
}

async function testCrmTarget(tid) {
  const res = await api(`/api/crm/targets/${tid}/test`, { method: "POST" });
  showToast(res.ok ? "CRM test payload delivered successfully!" : `CRM test failed: ${res.sync_log?.error_message}`);
  refreshIntegrations();
}

async function deleteCrmTarget(tid) {
  await api(`/api/crm/targets/${tid}`, { method: "DELETE" });
  showToast("CRM target deleted.");
  refreshIntegrations();
}

async function openCallDetail(callId) {
  const data = await api(`/api/calls/${callId}`);
  const c = data.call;
  const l = data.lead;
  document.getElementById("callDetailTitle").textContent = `${l ? l.full_name : "Caller"} · ${c.category} (${c.willingness_score}/100)`;

  const dp = c.diplomatic_playbook;
  const playbookHtml = dp
    ? `
    <div class="playbook-box">
      <div class="card-header" style="margin-bottom:0">
        <h4>🧠 Diplomatic Client Playbook (${escapeHtml(dp.sub_type.replace(/_/g, " "))})</h4>
        <span class="badge-soft">${escapeHtml(dp.recommended_channel)}</span>
      </div>
      <p class="small"><strong>True Objection Read:</strong> ${escapeHtml(dp.true_objection_hypothesis)}</p>
      <p class="small"><strong>How to Work This Client:</strong> ${escapeHtml(dp.strategy)}</p>
      <div>
        <strong class="small">Next-Call Talking Points:</strong>
        <ul class="small" style="margin-left:18px; margin-top:4px">
          ${(dp.talking_points || []).map((pt) => `<li>${escapeHtml(pt)}</li>`).join("")}
        </ul>
      </div>
      <div class="wa-draft">
        <strong>💬 Ready-to-Send WhatsApp Follow-Up (${escapeHtml(c.detected_language)}):</strong><br/>
        <span>${escapeHtml(dp.whatsapp_followup_message)}</span>
      </div>
    </div>`
    : "";

  const turnsHtml = (c.transcript || [])
    .filter((t) => t.role !== "tool")
    .map(
      (t) => `
      <div class="msg ${t.role === "user" ? "user" : "assistant"}">
        <small>${t.role === "user" ? escapeHtml(l?.full_name || "Caller") : "Sravani (AI)"}</small>
        <p>${escapeHtml(t.text || t.raw || "")}</p>
      </div>`
    )
    .join("");

  document.getElementById("callDetailBody").innerHTML = `
    <div class="stack">
      <div style="display:flex; gap:10px; flex-wrap:wrap; align-items:center">
        <span class="cat-badge cat-${escapeHtml(c.category)}">${escapeHtml(c.category)}</span>
        <span class="badge-soft">${escapeHtml(c.detected_language || "Auto")}</span>
        <span class="badge-soft">Sentiment: ${escapeHtml(c.sentiment)}</span>
        <span class="badge-soft">CRM: ${escapeHtml(c.crm_sync_status)}</span>
        ${c.recording_path ? `<audio controls src="/api/recordings/${encodeURIComponent(c.recording_path)}"></audio>` : ""}
      </div>
      <div class="webhook-item">
        <strong>AI Executive Summary</strong>
        <p class="small">${escapeHtml(c.executive_summary || "No summary")}</p>
        <p class="small muted"><strong>Next Action:</strong> ${escapeHtml(c.next_action || "—")}</p>
      </div>
      ${playbookHtml}
      <div>
        <strong class="small">Full Transcript</strong>
        <div class="transcript-box" style="min-height:160px; max-height:280px; margin-top:6px">
          ${turnsHtml || '<div class="empty-state">Empty transcript</div>'}
        </div>
      </div>
      <div class="modal-actions">
        <button class="btn btn-secondary btn-sm" onclick="pushCallToCrm('${c.id}')">📤 Re-Push to CRM</button>
        <button class="btn btn-primary btn-sm" onclick="closeModal('callDetailModal')">Close</button>
      </div>
    </div>`;

  openModal("callDetailModal");
}

async function pushCallToCrm(callId) {
  await api(`/api/calls/${callId}/push-crm`, { method: "POST" });
  showToast("Call transcript, summary, category & recording pushed to CRM!");
  openCallDetail(callId);
  refreshCurrentView();
}

// =============================================================================
// LIVE VOICE STUDIO WEBSOCKET (Upgraded from sravani-voice-agent/web/app.js)
// =============================================================================
function setVoiceStatus(label, cls) {
  const el = document.getElementById("voiceStatusBadge");
  el.textContent = label;
  el.className = "badge " + cls;
}

function showStudioBanner(msg) {
  const el = document.getElementById("studioBanner");
  el.hidden = !msg;
  el.textContent = msg || "";
}

function appendStudioTranscript(role, chunk) {
  const box = document.getElementById("studioTranscript");
  if (box.querySelector(".empty-state")) box.replaceChildren();
  if (lastBubble.role === role && lastBubble.el) {
    const needsSpace = lastBubble.text && !/^[.,!?]/.test(chunk);
    lastBubble.text += (needsSpace ? " " : "") + chunk;
    lastBubble.el.textContent = lastBubble.text;
  } else {
    const row = document.createElement("div");
    row.className = "msg " + role;
    const small = document.createElement("small");
    small.textContent = role === "user" ? "Caller (You)" : "Sravani (AI)";
    const p = document.createElement("p");
    p.textContent = chunk;
    row.append(small, p);
    box.append(row);
    lastBubble = { role, el: p, text: chunk };
  }
  box.scrollTop = box.scrollHeight;
}

function stopPlayback(reportMetric = false) {
  const t0 = performance.now();
  const hadAudio = activeSources.length > 0;
  for (const entry of activeSources) {
    try {
      if (playCtx && entry.gain) {
        const now = playCtx.currentTime;
        entry.gain.gain.cancelScheduledValues(now);
        entry.gain.gain.setValueAtTime(entry.gain.gain.value, now);
        entry.gain.gain.linearRampToValueAtTime(0, now + 0.003);
        entry.src.stop(now + 0.004);
      } else {
        entry.src.stop();
      }
    } catch {}
  }
  activeSources = [];
  if (playCtx) playQueueTime = playCtx.currentTime;
  if (reportMetric && hadAudio && ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: "interruption_metric", stop_ms: Math.round(performance.now() - t0) }));
  }
}

function playPcm24k(arrayBuffer) {
  if (!playCtx) return;
  if (playCtx.state === "suspended") playCtx.resume().catch(() => {});
  const int16 = new Int16Array(arrayBuffer);
  if (int16.length === 0) return;

  const float32 = new Float32Array(int16.length);
  for (let i = 0; i < int16.length; i++) {
    float32[i] = Math.max(-1, Math.min(1, int16[i] / 32768));
  }
  const buffer = playCtx.createBuffer(1, float32.length, 24000);
  buffer.copyToChannel(float32, 0);

  const src = playCtx.createBufferSource();
  const gain = playCtx.createGain();
  gain.gain.value = 1.0;
  src.buffer = buffer;
  src.connect(gain);
  gain.connect(playCtx.destination);

  const now = playCtx.currentTime;
  if (playQueueTime < now + 0.04) playQueueTime = now + 0.04;
  src.start(playQueueTime);
  playQueueTime += buffer.duration;

  const entry = { src, gain };
  activeSources.push(entry);
  src.onended = () => {
    const idx = activeSources.indexOf(entry);
    if (idx >= 0) activeSources.splice(idx, 1);
    if (turnCompleteReceived && activeSources.length === 0 && callActive && !muted) {
      armSilenceTimer();
    }
  };
}

function clearSilenceTimer() {
  if (silenceTimer) {
    clearTimeout(silenceTimer);
    silenceTimer = null;
  }
}

function armSilenceTimer() {
  clearSilenceTimer();
  if (!callActive || muted || toolBusy || endingCall || activeSources.length > 0) return;
  const delayMs = waitRequested ? 25000 : silencePrompts === 0 ? 10000 : 12000;
  silenceTimer = setTimeout(() => {
    if (!callActive || muted || toolBusy || endingCall || activeSources.length > 0 || !ws || ws.readyState !== WebSocket.OPEN) return;
    silencePrompts += 1;
    waitRequested = false;
    if (silencePrompts === 1) {
      ws.send(JSON.stringify({ type: "prompt", text: "Caller has been silent for 10 seconds. Check in gently in their language: 'Hello, line lo unnaara / aawaz aa rahi hai?'" }));
    } else if (silencePrompts === 2) {
      endingCall = true;
      ws.send(JSON.stringify({ type: "prompt", text: "Still silent. Close politely and call end_call." }));
      setTimeout(endLiveCall, 2500);
    }
  }, delayMs);
}

async function startLiveCall() {
  showStudioBanner("");
  document.getElementById("studioTranscript").replaceChildren();
  document.getElementById("studioToolFeed").replaceChildren();
  document.getElementById("studioPostCallBox").hidden = true;
  lastBubble = { role: null, el: null, text: "" };
  silencePrompts = 0;
  turnCompleteReceived = false;
  waitRequested = false;
  toolBusy = false;
  endingCall = false;
  muted = false;

  document.getElementById("startLiveCallBtn").disabled = true;
  setVoiceStatus("Connecting", "connecting");

  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (err) {
    showStudioBanner("Microphone permission denied or no mic available.");
    setVoiceStatus("Ready", "idle");
    document.getElementById("startLiveCallBtn").disabled = false;
    return;
  }

  playCtx = new AudioContext({ sampleRate: 24000 });
  playQueueTime = playCtx.currentTime;

  const proto = location.protocol === "https:" ? "wss" : "ws";
  const qs = new URLSearchParams({
    voice: document.getElementById("studioVoiceSelect").value || "te-in-csagent-5",
    language: document.getElementById("studioLangSelect").value || "auto",
    direction: document.getElementById("studioDirectionSelect").value || "outbound",
  });
  const leadId = document.getElementById("studioLeadSelect").value;
  if (leadId) qs.set("lead_id", leadId);

  ws = new WebSocket(`${proto}://${location.host}/ws/voice?${qs.toString()}`);
  ws.binaryType = "arraybuffer";

  ws.onopen = async () => {
    callActive = true;
    document.getElementById("muteLiveCallBtn").disabled = false;
    document.getElementById("endLiveCallBtn").disabled = false;

    micCtx = new AudioContext();
    await micCtx.audioWorklet.addModule("/static/mic-worklet.js");
    const source = micCtx.createMediaStreamSource(micStream);
    workletNode = new AudioWorkletNode(micCtx, "mic-pcm16-processor");
    workletNode.port.onmessage = (event) => {
      if (!muted && ws && ws.readyState === WebSocket.OPEN) {
        const samples = new Int16Array(event.data);
        let sumSq = 0;
        for (let i = 0; i < samples.length; i += 4) {
          const s = samples[i] / 32768;
          sumSq += s * s;
        }
        if (Math.sqrt(sumSq / (samples.length / 4)) > 0.025) clearSilenceTimer();
        ws.send(event.data);
      }
    };
    source.connect(workletNode);
    workletNode.connect(micCtx.destination);
  };

  ws.onmessage = (event) => {
    if (event.data instanceof ArrayBuffer) {
      playPcm24k(event.data);
      return;
    }
    const msg = JSON.parse(event.data);
    if (msg.type === "call_started") {
      document.getElementById("studioCallId").textContent = `Call: ${msg.call_id}`;
    } else if (msg.type === "status") {
      setVoiceStatus(msg.state[0].toUpperCase() + msg.state.slice(1), msg.state);
      if (msg.state === "speaking") {
        turnCompleteReceived = false;
        clearSilenceTimer();
      }
    } else if (msg.type === "interrupted") {
      turnCompleteReceived = false;
      stopPlayback(true);
      clearSilenceTimer();
    } else if (msg.type === "tool_busy") {
      toolBusy = Boolean(msg.busy);
      if (toolBusy) clearSilenceTimer();
    } else if (msg.type === "tool_event") {
      const feed = document.getElementById("studioToolFeed");
      const chip = document.createElement("div");
      chip.className = "tool-chip";
      chip.textContent = `⚙️ ${msg.name}(${JSON.stringify(msg.args)}) — ${msg.ms} ms`;
      feed.prepend(chip);
    } else if (msg.type === "user_transcript") {
      silencePrompts = 0;
      turnCompleteReceived = false;
      waitRequested = Boolean(msg.wait_requested);
      if (msg.termination_requested) endingCall = true;
      if (msg.detected_language) {
        document.getElementById("studioDetectedLang").textContent = `Language: ${msg.detected_language}`;
      }
      clearSilenceTimer();
      appendStudioTranscript("user", msg.text);
    } else if (msg.type === "assistant_transcript") {
      appendStudioTranscript("assistant", msg.text);
    } else if (msg.type === "latency") {
      document.getElementById("studioLatency").textContent = `Latency: ${msg.ms} ms`;
    } else if (msg.type === "turn_complete") {
      lastBubble = { role: null, el: null, text: "" };
      turnCompleteReceived = true;
      if (activeSources.length === 0 && !endingCall) armSilenceTimer();
    } else if (msg.type === "call_ended") {
      endingCall = true;
      clearSilenceTimer();
      const rem = playCtx ? Math.max(0, Math.round((playQueueTime - playCtx.currentTime) * 1000)) : 0;
      setTimeout(endLiveCall, Math.min(1800, rem + 150));
    } else if (msg.type === "post_call_complete") {
      const c = msg.result?.call;
      if (c) {
        const box = document.getElementById("studioPostCallBox");
        box.hidden = false;
        box.innerHTML = `
          <div class="card-header" style="margin-bottom:6px">
            <strong>✅ Post-Call AI Classification & CRM Sync Complete</strong>
            <span class="cat-badge cat-${escapeHtml(c.category)}">${escapeHtml(c.category)} (${c.willingness_score}/100)</span>
          </div>
          <p class="small">${escapeHtml(c.executive_summary)}</p>
          <div style="margin-top:8px; display:flex; gap:10px; align-items:center; flex-wrap:wrap">
            ${c.recording_path ? `<audio controls src="/api/recordings/${encodeURIComponent(c.recording_path)}"></audio>` : ""}
            <button class="btn btn-sm btn-primary" onclick="openCallDetail('${c.id}')">View Full Report & Diplomatic Playbook</button>
          </div>`;
      }
    } else if (msg.type === "error") {
      showStudioBanner(msg.message);
      cleanupMediaOnly();
    } else if (msg.type === "info") {
      showStudioBanner(msg.message);
    }
  };

  ws.onerror = () => showStudioBanner("WebSocket connection error.");
  ws.onclose = () => {
    if (callActive) cleanupMediaOnly();
  };
}

function toggleMuteLiveCall() {
  muted = !muted;
  document.getElementById("muteLiveCallBtn").textContent = muted ? "🔊 Unmute" : "🔇 Mute";
  if (muted) {
    clearSilenceTimer();
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "mute" }));
    setVoiceStatus("Muted", "idle");
  } else {
    setVoiceStatus("Listening", "listening");
  }
}

function cleanupMediaOnly() {
  callActive = false;
  clearSilenceTimer();
  stopPlayback(false);
  if (workletNode) { workletNode.disconnect(); workletNode = null; }
  if (micCtx) { micCtx.close().catch(() => {}); micCtx = null; }
  if (playCtx) { playCtx.close().catch(() => {}); playCtx = null; }
  if (micStream) { micStream.getTracks().forEach((t) => t.stop()); micStream = null; }
  muted = false;
  document.getElementById("muteLiveCallBtn").textContent = "🔇 Mute";
  document.getElementById("startLiveCallBtn").disabled = false;
  document.getElementById("muteLiveCallBtn").disabled = true;
  document.getElementById("endLiveCallBtn").disabled = true;
  setVoiceStatus("Ready", "idle");
}

// Free Browser Speech Mode (Works with zero API key via Web Speech API)
let freeMicActive = false;
let freeSpeechRec = null;
let freeTranscript = [];
let freeStartedAt = 0;

function speakBrowserTts(text, langMode) {
  return new Promise((resolve) => {
    if (!("speechSynthesis" in window)) return resolve();
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = langMode === "hinglish" || langMode === "hindi" ? "hi-IN" : "en-IN";
    utter.rate = 1.03;
    utter.onstart = () => setVoiceStatus("Speaking", "speaking");
    utter.onend = () => resolve();
    utter.onerror = () => resolve();
    window.speechSynthesis.speak(utter);
  });
}

async function startFreeBrowserMicCall() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    showStudioBanner("Your browser does not support Web Speech API. Use Chrome/Edge/Opera, or add GEMINI_API_KEY above for native Gemini Live audio.");
    return;
  }
  showStudioBanner("Running in Free Local Browser Mic Mode (No API Key). Speak in Tenglish, Hinglish, or English!");
  document.getElementById("studioTranscript").replaceChildren();
  document.getElementById("studioToolFeed").replaceChildren();
  document.getElementById("studioPostCallBox").hidden = true;
  lastBubble = { role: null, el: null, text: "" };

  freeMicActive = true;
  freeTranscript = [];
  freeStartedAt = Date.now();
  document.getElementById("startLiveCallBtn").disabled = true;
  document.getElementById("startFreeMicBtn").disabled = true;
  document.getElementById("endLiveCallBtn").disabled = false;
  document.getElementById("studioCallId").textContent = "Call: Free Mic Mode";

  const langMode = document.getElementById("studioLangSelect").value || "tenglish";
  const leadId = document.getElementById("studioLeadSelect").value || null;
  const lead = cachedLeads.find((l) => l.id === leadId);
  const name = lead ? lead.full_name.split(" ")[0] : "sir";

  const greeting =
    langMode === "hinglish" || langMode === "hindi"
      ? `Hi ${name} ji! Main Sravani bol rahi hoon Callora se. Aapne Meta ad pe enquiry submit ki thi — kya aapke paas 2 minute hain?`
      : langMode === "english_in"
      ? `Hi ${name}! This is Sravani calling from Callora regarding your recent form enquiry. Do you have two quick minutes?`
      : `Hello ${name} garu! Nenu Sravani, Callora nunchi call chesthunnanu. Meeru Meta ad lo form fill chesaru kadha — oka 2 minutes maatlaadacha?`;

  appendStudioTranscript("assistant", greeting);
  freeTranscript.push({ role: "assistant", text: greeting, raw: greeting });
  await speakBrowserTts(greeting, langMode);
  if (!freeMicActive) return;

  const listenLoop = () => {
    if (!freeMicActive) return;
    setVoiceStatus("Listening", "listening");
    freeSpeechRec = new SR();
    freeSpeechRec.lang = langMode === "hinglish" || langMode === "hindi" ? "hi-IN" : "en-IN";
    freeSpeechRec.interimResults = false;
    freeSpeechRec.maxAlternatives = 1;

    freeSpeechRec.onresult = async (ev) => {
      const spoken = ev.results?.[0]?.[0]?.transcript?.trim();
      if (!spoken || !freeMicActive) return;
      const t0 = performance.now();
      lastBubble = { role: null, el: null, text: "" };
      appendStudioTranscript("user", spoken);
      freeTranscript.push({ role: "user", text: spoken, raw: spoken });
      try {
        const res = await api("/api/voice/local-reply", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ user_text: spoken, language: langMode, lead_id: leadId, history: freeTranscript }),
        });
        document.getElementById("studioLatency").textContent = `Latency: ${Math.round(performance.now() - t0)} ms`;
        if (res.detected_language) {
          document.getElementById("studioDetectedLang").textContent = `Language: ${res.detected_language}`;
        }
        lastBubble = { role: null, el: null, text: "" };
        appendStudioTranscript("assistant", res.reply);
        freeTranscript.push({ role: "assistant", text: res.reply, raw: res.reply });
        await speakBrowserTts(res.reply, langMode);
        if (res.should_end) {
          await endFreeBrowserMicCall();
        } else if (freeMicActive) {
          listenLoop();
        }
      } catch (err) {
        showStudioBanner(`Local reply error: ${err.message}`);
      }
    };

    freeSpeechRec.onerror = (ev) => {
      if (ev.error === "no-speech" && freeMicActive) {
        listenLoop();
      } else if (ev.error !== "aborted") {
        showStudioBanner(`Mic error: ${ev.error}. Click End & Classify or try again.`);
      }
    };

    try { freeSpeechRec.start(); } catch {}
  };

  listenLoop();
}

async function endFreeBrowserMicCall() {
  if (!freeMicActive) return;
  freeMicActive = false;
  if (freeSpeechRec) { try { freeSpeechRec.abort(); } catch {} freeSpeechRec = null; }
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();

  document.getElementById("startLiveCallBtn").disabled = false;
  document.getElementById("startFreeMicBtn").disabled = false;
  document.getElementById("endLiveCallBtn").disabled = true;
  setVoiceStatus("Ready", "idle");

  if (freeTranscript.length > 0) {
    showToast("Classifying call & pushing to CRM...");
    try {
      const res = await api("/api/voice/local-finish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lead_id: document.getElementById("studioLeadSelect").value || null,
          language: document.getElementById("studioLangSelect").value || "tenglish",
          direction: document.getElementById("studioDirectionSelect").value || "outbound",
          duration_seconds: Math.max(5, Math.round((Date.now() - freeStartedAt) / 1000)),
          transcript: freeTranscript,
        }),
      });
      const c = res.call;
      if (c) {
        const box = document.getElementById("studioPostCallBox");
        box.hidden = false;
        box.innerHTML = `
          <div class="card-header" style="margin-bottom:6px">
            <strong>✅ Post-Call AI Classification &amp; CRM Sync Complete</strong>
            <span class="cat-badge cat-${escapeHtml(c.category)}">${escapeHtml(c.category)} (${c.willingness_score}/100)</span>
          </div>
          <p class="small">${escapeHtml(c.executive_summary)}</p>
          <div style="margin-top:8px; display:flex; gap:10px; align-items:center; flex-wrap:wrap">
            ${c.recording_path ? `<audio controls src="/api/recordings/${encodeURIComponent(c.recording_path)}"></audio>` : ""}
            <button class="btn btn-sm btn-primary" onclick="openCallDetail('${c.id}')">View Full Report &amp; Diplomatic Playbook</button>
          </div>`;
        showToast(`Classified as ${c.category} & synced to CRM!`);
      }
    } catch (err) {
      showStudioBanner(`Post-call processing error: ${err.message}`);
    }
  }
}

function endLiveCall() {
  if (freeMicActive) {
    endFreeBrowserMicCall();
    return;
  }
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: "end" }));
  }
  cleanupMediaOnly();
  showToast("Call ended — classifying transcript & pushing to CRM...");
}

// =============================================================================
// EVENT LISTENERS & BOOTSTRAP
// =============================================================================
document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});

document.getElementById("refreshBtn").addEventListener("click", () => refreshCurrentView());
document.getElementById("quickDemoBtn").addEventListener("click", runQuickEndToEndDemo);

document.getElementById("startLiveCallBtn").addEventListener("click", () => {
  if (!platformConfig?.gemini_configured) {
    showStudioBanner("Paste your free Gemini API key above and click 'Save & Activate' — OR click '🗣️ Free Mic Mode (No Key)' right next to it to talk immediately!");
    document.getElementById("geminiKeyInput")?.focus();
    return;
  }
  startLiveCall();
});
document.getElementById("startFreeMicBtn").addEventListener("click", startFreeBrowserMicCall);
document.getElementById("saveGeminiKeyBtn").addEventListener("click", saveGeminiKeyFromUI);
document.getElementById("geminiPill").addEventListener("click", () => {
  switchView("studio");
  setTimeout(() => document.getElementById("geminiKeyInput")?.focus(), 120);
});
document.getElementById("muteLiveCallBtn").addEventListener("click", toggleMuteLiveCall);
document.getElementById("endLiveCallBtn").addEventListener("click", endLiveCall);

document.getElementById("openAddLeadBtn").addEventListener("click", () => openModal("addLeadModal"));
document.getElementById("leadSearchInput").addEventListener("input", refreshLeads);
document.getElementById("leadCategoryFilter").addEventListener("change", refreshLeads);
document.getElementById("leadSourceFilter").addEventListener("change", refreshLeads);
document.getElementById("callCategoryFilter").addEventListener("change", refreshCalls);

document.getElementById("addLeadForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const body = Object.fromEntries(fd.entries());
  body.auto_call = fd.get("auto_call") === "on";
  try {
    await api("/api/leads", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    closeModal("addLeadModal");
    e.target.reset();
    showToast("Lead added!");
    refreshLeads();
  } catch (err) {
    showToast(`Failed: ${err.message}`);
  }
});

document.getElementById("csvUploadInput").addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  fd.append("auto_call", "true");
  try {
    const res = await api("/api/leads/import-csv", { method: "POST", body: fd });
    showToast(`CSV Imported: ${res.created} new, ${res.updated} updated`);
    refreshLeads();
  } catch (err) {
    showToast(`CSV import failed: ${err.message}`);
  }
  e.target.value = "";
});

document.getElementById("simCallForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const body = Object.fromEntries(fd.entries());
  body.push_to_crm = true;
  closeModal("simCallModal");
  showToast("Running AI call simulation & CRM push...");
  try {
    const res = await api("/api/calls/simulate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    showToast(`Call complete: ${res.call.category} (${res.call.willingness_score}/100)`);
    await refreshCurrentView();
    openCallDetail(res.call.id);
  } catch (err) {
    showToast(`Simulation error: ${err.message}`);
  }
});

document.getElementById("createCampaignForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const body = Object.fromEntries(fd.entries());
  body.auto_dial_new_leads = fd.get("auto_dial_new_leads") === "on";
  await api("/api/campaigns", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  e.target.reset();
  showToast("Campaign created!");
  refreshCampaigns();
});

document.getElementById("toggleDialerBtn").addEventListener("click", async () => {
  const paused = currentDialerStatus?.paused;
  await api(`/api/campaigns/dialer/${paused ? "resume" : "pause"}`, { method: "POST" });
  showToast(paused ? "Auto-Dialer resumed!" : "Auto-Dialer paused.");
  refreshCampaigns();
});

document.getElementById("tickDialerBtn").addEventListener("click", async () => {
  const res = await api("/api/campaigns/dialer/tick", { method: "POST" });
  showToast(`Dispatched ${res.dispatched} queued lead(s)!`);
  refreshCampaigns();
});

document.getElementById("createCrmForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const body = Object.fromEntries(fd.entries());
  body.auto_push_on_call_end = fd.get("auto_push_on_call_end") === "on";
  await api("/api/crm/targets", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  e.target.reset();
  showToast("CRM destination saved!");
  refreshIntegrations();
});

(async function init() {
  await loadConfig();
  await refreshOverview();
  await refreshLeads();
})();
