import { api, formatDate } from './api.js';

export function createHandoff(ui) {
  const { head, link, escapeText: e, go, render, announce, getUser } = ui;
  let queueData = null;
  let patientsData = null;
  let caseCache = {};
  let loading = false;
  let planViewMode = 'summary';
  let showAllPlanWeeks = false;

  const selectedCaseId = () => new URLSearchParams(location.hash.split('?')[1] ?? '').get('case');
  const section = (title, body) => `<section class="surface stack"><h2>${title}</h2>${body}</section>`;
  const field = (label, name, value = '', max = 1500, req = true) =>
    `<label class="field"><span>${label}</span><textarea name="${name}" ${req ? 'required' : ''} maxlength="${max}">${e(value)}</textarea></label>`;
  const submit = (label, name = '') =>
    `<button class="button" type="submit"${name ? ` name="decision" value="${name}"` : ''}>${label}</button>`;
  const formError = '<p data-handoff-error role="alert" hidden></p>';
  const form = (name, body, extra = '') => `<form class="stack" data-handoff-form="${name}" ${extra}>${body}${formError}</form>`;

  async function loadQueue() {
    if (getUser()?.role !== 'clinician') return;
    loading = true;
    try {
      const [q, p] = await Promise.all([api('/api/review/queue'), api('/api/review/patients')]);
      queueData = q;
      patientsData = p;
    } catch (err) {
      announce(err.message);
    } finally {
      loading = false;
      render();
    }
  }

  async function loadCase(pid) {
    if (!pid || getUser()?.role !== 'clinician') return;
    loading = true;
    try {
      const detail = await api(`/api/review/patients/${encodeURIComponent(pid)}`);
      const [plan, progress] = await Promise.all([
        api(`/api/review/patients/${encodeURIComponent(pid)}/plan`).catch(() => null),
        api(`/api/review/patients/${encodeURIComponent(pid)}/progress`).catch(() => null),
      ]);
      const latestAid = detail?.assessment?.id;
      const assessment = latestAid ? await api(`/api/review/assessments/${encodeURIComponent(latestAid)}`).catch(() => null) : null;
      caseCache[pid] = { detail, assessment, plan, progress };
    } catch (err) {
      announce(err.message);
    } finally {
      loading = false;
      render();
    }
  }

  function clinicianQueuePage() {
    if (getUser()?.role !== 'clinician') {
      return head('Clinician workspace', 'Sign in with a clinician account to review assigned cases.') + link('Sign in', 'signin');
    }
    if (!queueData && !loading) {
      loadQueue();
      return head('Review queue', 'Loading your assigned cases…');
    }
    const items = queueData?.items || [];
    const flags = queueData?.safety_flags || [];
    const flagCards = flags.length
      ? section('Safety alerts', flags.map(f =>
          `<div class="note"><strong>${e(f.patient_name || 'Patient')}</strong> · ${e(f.source)} (${e(f.detail || '')})
          <button class="button secondary" type="button" data-handoff="handle-flag" data-id="${e(f.id)}">Mark handled</button></div>`).join(''))
      : '';
    const rows = items.length
      ? items.map(item =>
          `<button class="row-link patient-row" type="button" data-handoff="case" data-id="${e(item.patient_id)}">
            <span><strong>${e(item.name || item.patient_name || 'Patient')}</strong><small>${e(item.label || item.kind || item.status || 'Needs review')}${item.due ? ' · ' + e(item.due) : ''}</small></span>
            <span aria-hidden="true">›</span>
          </button>`).join('')
      : '<p>No items waiting for review right now.</p>';
    const recent = queueData?.recent || [];
    const recentCard = recent.length
      ? section('Recent activity', `<ol class="version-list">${recent.map(r => `<li><strong>${e(r.text)}</strong> · ${formatDate(r.at)}</li>`).join('')}</ol>`)
      : '';
    return head('Review queue', `Signed in as ${e(getUser().name)}`) +
      flagCards +
      section('Pending reviews', rows) +
      recentCard +
      `<div class="button-row">${link('All assigned patients', 'clinician-patients', true)}</div>`;
  }

  function clinicianPatientsPage() {
    if (getUser()?.role !== 'clinician') {
      return head('Assigned patients', 'Sign in with a clinician account.') + link('Sign in', 'signin');
    }
    if (!patientsData && !loading) {
      loadQueue();
      return head('Assigned patients', 'Loading…');
    }
    const list = patientsData?.patients || [];
    const rows = list.length
      ? list.map(p =>
          `<button class="row-link patient-row" type="button" data-handoff="case" data-id="${e(p.id)}">
            <span><strong>${e(p.name)}</strong><small>${e(p.email)} · ${e(p.assessment_state || 'No assessment')} · Plan: ${e(p.plan_status || 'none')}</small></span>
            <span aria-hidden="true">›</span>
          </button>`).join('')
      : '<p>No patients assigned yet.</p>';
    return head('Assigned patients', 'Select a patient to review their assessment, treatment plan, and progress.') +
      section('Patients', rows);
  }

  function assessmentPanel(pid, assess) {
    if (!assess) return section('Assessment review', '<p>This patient has not completed an assessment yet.</p>');
    const handoff = assess.handoff || {};
    const outcomeState = typeof assess.outcome === 'string' ? assess.outcome : (assess.outcome?.state || '');
    const interpretation = assess.clinician_interpretation ?? assess.outcome?.interpretation ?? '';
    const infoRequest = assess.info_request ?? assess.outcome?.info_request ?? '';
    const label = handoff.assessment?.primary_label || assess.label_display || outcomeState || 'Pending review';
    const msgs = assess.messages || assess.transcript || [];
    const evidence = assess.evidence || [];
    const evidenceBlock = evidence.length
      ? `<details><summary>Supporting evidence (${evidence.length})</summary><dl class="case-evidence">${evidence.map(ev => `<dt>${e(ev.topic)} (${e(ev.message_id)})</dt><dd>${e(ev.quote)}</dd>`).join('')}</dl></details>`
      : '';
    const transcript = msgs.length
      ? `<details><summary>View assessment conversation (${msgs.length} messages)</summary><dl class="case-evidence">${msgs.map(m => `<dt>${e(m.speaker)}</dt><dd>${e(m.text)}</dd>`).join('')}</dl></details>`
      : '';
    const outcomes = [
      ['provisional_confirmed', 'Confirm provisional assessment'],
      ['insufficient_evidence', 'Insufficient evidence'],
      ['out_of_scope', 'Refer / out of scope'],
      ['no_disorder', 'No supported condition'],
    ];
    if (outcomeState && !outcomes.some(([v]) => v === outcomeState)) {
      outcomes.push([outcomeState, outcomeState]);
    }
    return section('Assessment review',
      `<span class="badge">${e(label)}</span>
      ${assess.closing_text ? `<p>${e(assess.closing_text)}</p>` : ''}
      ${outcomeState || interpretation ? `<p class="note">Recorded review: ${e(outcomeState)}${interpretation ? ' — ' + e(interpretation) : ''}</p>` : ''}
      ${infoRequest ? `<p class="note">Follow-up requested: ${e(infoRequest)}</p>` : ''}
      ${evidenceBlock}
      ${transcript}
      ${form('review-assessment',
        `<label class="field"><span>Clinical outcome</span><select name="outcome" required>
          <option value="">Choose an outcome</option>
          ${outcomes.map(([v, t]) => `<option value="${e(v)}"${v === outcomeState ? ' selected' : ''}>${e(t)}</option>`).join('')}
        </select></label>
        ${field('Clinical interpretation / rationale', 'interpretation', interpretation, 4000, false)}
        ${submit('Save assessment review')}`, `data-aid="${e(assess.id)}"`)}
      ${form('request-information',
        field('Request additional information from patient', 'note', '', 2000) + submit('Send follow-up note'),
        `data-aid="${e(assess.id)}"`)}`);
  }

  function planPanel(pid, plan) {
    if (!plan || plan.status === 'none') {
      return section('Treatment plan review', '<p>No treatment plan generated yet.</p>');
    }
    const p = plan.plan;
    const raw = plan.raw_text || plan.summary || 'Plan text unavailable.';
    if (plan.status === 'generating' || plan.status === 'failed' || !p) {
      return section('Treatment plan review',
        `<span class="badge">Status: ${e(plan.status)}</span>
        <p>${plan.status === 'generating' ? 'The treatment plan is still being generated.' : 'Structured plan details are unavailable yet.'}</p>
        ${plan.raw_text ? `<pre class="plan-raw">${e(raw)}</pre>` : ''}`);
    }

    const weeks = Array.isArray(p.weeks) ? p.weeks : [];
    const nextSteps = Array.isArray(p.next_steps) ? p.next_steps : [];
    const objectives = Array.isArray(p.objectives) ? p.objectives : [];
    const header = p.header || {};
    const diagnosis = p.diagnosis || header.diagnosis || '';
    const hasStructured = Boolean(diagnosis || p.problem || p.goal || objectives.length || weeks.length || nextSteps.length || p.safety || p.gaps || p.monitoring || p.references);
    const activeView = hasStructured ? planViewMode : 'full';
    const decisionState = plan.decision?.state || (plan.status === 'approved' ? 'approved' : plan.status === 'returned' ? 'returned' : 'pending');
    const statusLabel = { approved: 'Approved', returned: 'Returned', pending: 'Pending decision' }[decisionState] || plan.status;
    const statusSub = { approved: 'Shared with patient', returned: 'Returned for revision', pending: 'Awaiting clinician review' }[decisionState] || 'Draft plan';

    const metaItems = [
      header.client_name && header.client_name !== 'N/A' ? `<span><strong>Client:</strong> ${e(header.client_name)}</span>` : '',
      header.age && header.age !== 'N/A' ? `<span><strong>Age:</strong> ${e(header.age)}</span>` : '',
      header.date && header.date !== 'N/A' ? `<span><strong>Date:</strong> ${e(header.date)}</span>` : '',
    ].filter(Boolean).join('');

    const overviewCard = (diagnosis || metaItems || p.problem || p.goal)
      ? `<div class="plan-card sage stack">
          <div><span class="badge">AI-generated · Provisional</span></div>
          ${diagnosis ? `<div><p class="plan-eyebrow">Diagnosis</p><p><strong>${e(diagnosis)}</strong></p></div>` : ''}
          ${metaItems ? `<div class="plan-meta">${metaItems}</div>` : ''}
          ${p.problem ? `<div><p class="plan-eyebrow">Problem</p><p>${e(p.problem)}</p></div>` : ''}
          ${p.goal ? `<div><p class="plan-eyebrow">Goal</p><p>${e(p.goal)}</p></div>` : ''}
        </div>`
      : '';

    const objectiveCards = objectives.map(o => {
      const interventions = Array.isArray(o.interventions) ? o.interventions.filter(Boolean) : [];
      return `<div class="plan-card stack">
        <div class="plan-obj-head">
          <span class="plan-obj-num">${e(o.n)}</span>
          <div><h3>Objective ${e(o.n)}</h3><p class="plan-obj-title">${e(o.title || '')}</p></div>
        </div>
        ${interventions.length ? `<div><p class="plan-eyebrow">Interventions</p><div class="plan-chips">${interventions.map(i => `<span class="plan-chip">${e(i)}</span>`).join('')}</div></div>` : ''}
      </div>`;
    }).join('');

    const shownWeeks = showAllPlanWeeks ? weeks : weeks.slice(0, 4);
    const timelineCard = weeks.length
      ? `<div class="plan-card stack">
          <h3>Timeline · ${weeks.length} sessions</h3>
          <div class="plan-timeline">${shownWeeks.map(w => `
            <div class="plan-tl-row">
              <span class="plan-tl-num">${e(w.week)}</span>
              <div>
                <div class="plan-tl-head"><strong>${e(w.focus || `Session ${w.session || w.week}`)}</strong></div>
                <p class="plan-tl-meta">Week ${e(w.week)}${w.session && w.session !== w.week ? ` · Session ${e(w.session)}` : ''}</p>
                ${w.summary ? `<p class="plan-tl-summary">${e(w.summary)}</p>` : ''}
                ${w.homework ? `<div class="plan-tl-hw"><strong>Homework:</strong> ${e(w.homework)}</div>` : ''}
              </div>
            </div>`).join('')}</div>
          ${weeks.length > 4 ? `<div><button class="button secondary" type="button" data-handoff="toggle-plan-weeks">${showAllPlanWeeks ? 'Show fewer ↑' : `Show all ${weeks.length} sessions ↓`}</button></div>` : ''}
        </div>`
      : nextSteps.length
        ? `<div class="plan-card stack">
            <h3>Next-steps &amp; review plan</h3>
            <div class="plan-timeline">${nextSteps.map((s, idx) => `
              <div class="plan-tl-row">
                <span class="plan-tl-num">${idx + 1}</span>
                <div>
                  ${s.phase ? `<div class="plan-tl-head"><strong>${e(s.phase)}</strong></div>` : ''}
                  <p class="plan-tl-summary">${e(s.text)}</p>
                </div>
              </div>`).join('')}</div>
          </div>`
        : '';

    const safetyCard = p.safety
      ? `<div class="plan-card warm stack"><p class="plan-eyebrow">Safety &amp; escalation</p><p>${e(p.safety)}</p></div>`
      : '';

    const notesParts = [
      p.gaps ? `<div><p class="plan-eyebrow">Clinical information gaps</p><p>${e(p.gaps)}</p></div>` : '',
      p.monitoring ? `<div><p class="plan-eyebrow">Monitoring &amp; reassessment</p><p>${e(p.monitoring)}</p></div>` : '',
      p.references ? `<div><p class="plan-eyebrow">Evidence references</p><p>${e(p.references)}</p></div>` : '',
    ].filter(Boolean).join('');
    const detailsCard = notesParts
      ? `<details class="plan-card plan-details"><summary>Gaps · Monitoring · References</summary><div class="stack">${notesParts}</div></details>`
      : '';

    const body = activeView === 'summary'
      ? `<div class="stack">${overviewCard}${objectiveCards}${timelineCard}${safetyCard}${detailsCard}</div>`
      : `<pre class="plan-raw">${e(raw)}</pre>`;

    return section('Treatment plan review',
      `<div class="metric-grid">
        <div class="review-metric"><span>AI proposal</span><strong>${weeks.length ? `${weeks.length} weeks` : nextSteps.length ? `${nextSteps.length} next steps` : 'Draft'}</strong><small>${!weeks.length && nextSteps.length ? 'Next-steps & review pathway' : (plan.mode ? `Mode: ${e(plan.mode)}` : 'Provisional draft')}</small></div>
        <div class="review-metric neutral"><span>Review status</span><strong>${e(statusLabel)}</strong><small>${e(statusSub)}</small></div>
      </div>
      <div class="filter-group" role="tablist" aria-label="Treatment plan view">
        <button type="button" role="tab" data-handoff="plan-view" data-mode="summary" aria-pressed="${activeView === 'summary'}"${hasStructured ? '' : ' disabled'}>AI plan summary</button>
        <button type="button" role="tab" data-handoff="plan-view" data-mode="full" aria-pressed="${activeView === 'full'}">Full raw plan</button>
      </div>
      ${body}
      ${plan.rationale ? `<p class="note">Last decision rationale: ${e(plan.rationale)}</p>` : ''}
      ${form('review-plan',
        field('Decision rationale', 'rationale', plan.rationale || '', 2000, true) +
        `<div class="button-row">
          ${submit('Approve plan', 'approved')}
          <button class="button secondary" type="submit" name="decision" value="returned">Return for revision</button>
        </div>`, `data-pid="${e(pid)}"`)}`);
  }

  function progressPanel(pid, progress) {
    const checkins = progress?.checkins || [];
    const sessions = progress?.sessions || [];
    const decisions = progress?.decisions || [];
    const flags = progress?.safety_flags || [];
    const list = [
      ...sessions.map(s => `<li><strong>Session ${s.number}</strong> · ${e(s.state)}${s.feedback ? ` · Rating ${s.feedback.rating}/5` : ''}</li>`),
      ...checkins.map(c => `<li><strong>CORE-10 Check-in</strong> · Score ${c.score} (${formatDate(c.created_at)})</li>`),
    ].join('');
    const decisionList = decisions.length
      ? `<h3>Recorded progress reviews</h3><ol class="version-list">${decisions.map(d => `<li><strong>${e(d.decision)}</strong>${d.note ? ' — ' + e(d.note) : ''} (${formatDate(d.created_at)})</li>`).join('')}</ol>`
      : '';
    const flagList = flags.length
      ? `<h3>Safety alerts</h3><ol class="version-list">${flags.map(f => `<li><strong>${e(f.source)}</strong>${f.detail ? ' (' + e(f.detail) + ')' : ''} · ${f.handled ? 'Handled' : 'Open'} (${formatDate(f.at)})</li>`).join('')}</ol>`
      : '';
    return section('Progress & feedback',
      (list ? `<ol class="version-list">${list}</ol>` : '<p>No therapy sessions or check-ins recorded yet.</p>') +
      flagList +
      decisionList +
      form('review-progress',
        `<label class="field"><span>Progress decision</span><select name="decision" required>
          <option value="continue">Continue current plan</option>
          <option value="adjust">Recommend plan adjustment</option>
          <option value="followup">Schedule clinician follow-up</option>
        </select></label>
        ${field('Progress note', 'note', '', 1000, false)}
        ${submit('Record progress review')}`, `data-pid="${e(pid)}"`));
  }

  function linkedCasePage() {
    if (getUser()?.role !== 'clinician') {
      return head('Patient case', 'Sign in with a clinician account.') + link('Sign in', 'signin');
    }
    const pid = selectedCaseId();
    if (!pid) return head('Patient case', 'Select a patient from your review queue.') + link('Review queue', 'clinician');
    const cached = caseCache[pid];
    if (!cached && !loading) {
      loadCase(pid);
      return head('Patient case', 'Loading patient record…');
    }
    if (!cached) return head('Patient case', 'Loading…');
    const p = cached.detail?.patient || {};
    return head(e(p.name || 'Patient'), `${e(p.email || '')}${p.age ? ` · Age ${p.age}` : ''}`) +
      `<div class="workspace-crumb">${link('Review queue', 'clinician', true)}${link('Assigned patients', 'clinician-patients', true)}</div>
      <p id="handoff-status" class="note" tabindex="-1" hidden></p>
      <div class="workspace-grid handoff-grid">
        <div class="stack">${assessmentPanel(pid, cached.assessment)}${planPanel(pid, cached.plan)}</div>
        <div class="stack">${progressPanel(pid, cached.progress)}</div>
      </div>`;
  }

  function showStatus(msg) {
    announce(msg);
    render();
    const box = document.querySelector('#handoff-status');
    if (box) { box.textContent = msg; box.hidden = false; box.focus(); }
  }

  function attach() {
    document.addEventListener('click', async event => {
      const btn = event.target.closest('[data-handoff]');
      if (!btn) return;
      if (btn.dataset.handoff === 'case') {
        const pid = btn.dataset.id;
        delete caseCache[pid];
        planViewMode = 'summary';
        showAllPlanWeeks = false;
        go('clinician-linked-case?case=' + encodeURIComponent(pid));
      } else if (btn.dataset.handoff === 'plan-view') {
        planViewMode = btn.dataset.mode === 'full' ? 'full' : 'summary';
        render();
      } else if (btn.dataset.handoff === 'toggle-plan-weeks') {
        showAllPlanWeeks = !showAllPlanWeeks;
        render();
      } else if (btn.dataset.handoff === 'handle-flag') {
        btn.disabled = true;
        try {
          await api(`/api/review/safety/${encodeURIComponent(btn.dataset.id)}/handled`, { method: 'POST' });
          queueData = null;
          await loadQueue();
          announce('Safety alert marked handled.');
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      }
    });

    document.addEventListener('submit', async event => {
      const node = event.target;
      const command = node.dataset.handoffForm;
      if (!command) return;
      event.preventDefault();
      const fd = new FormData(node);
      const val = k => String(fd.get(k) ?? '').trim();
      const errBox = node.querySelector('[data-handoff-error]');
      const button = event.submitter;
      if (button) button.disabled = true;
      if (errBox) errBox.hidden = true;
      try {
        const pid = selectedCaseId();
        if (command === 'review-assessment') {
          await api(`/api/review/assessments/${encodeURIComponent(node.dataset.aid)}/outcome`, {
            method: 'POST',
            body: { outcome: val('outcome'), interpretation: val('interpretation') },
          });
        } else if (command === 'request-information') {
          await api(`/api/review/assessments/${encodeURIComponent(node.dataset.aid)}/request-info`, {
            method: 'POST',
            body: { note: val('note') },
          });
        } else if (command === 'review-plan') {
          await api(`/api/review/patients/${encodeURIComponent(node.dataset.pid)}/plan/decision`, {
            method: 'POST',
            body: { decision: button?.value || 'approved', rationale: val('rationale') },
          });
        } else if (command === 'review-progress') {
          await api(`/api/review/patients/${encodeURIComponent(node.dataset.pid)}/progress/decision`, {
            method: 'POST',
            body: { decision: val('decision'), note: val('note') },
          });
        }
        queueData = null;
        if (pid) await loadCase(pid);
        showStatus('Saved to patient record.');
      } catch (err) {
        if (errBox) { errBox.textContent = err.message; errBox.hidden = false; }
      } finally {
        if (button) button.disabled = false;
      }
    });
  }

  return {
    attach,
    reset() { queueData = null; patientsData = null; caseCache = {}; planViewMode = 'summary'; showAllPlanWeeks = false; },
    pages: {
      clinician: clinicianQueuePage,
      'clinician-patients': clinicianPatientsPage,
      'clinician-linked-case': linkedCasePage,
    },
  };
}
