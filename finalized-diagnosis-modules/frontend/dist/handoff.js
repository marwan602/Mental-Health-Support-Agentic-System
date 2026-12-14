import { api, formatDate } from './api.js';

export function createHandoff(ui) {
  const { head, link, escapeText: e, go, render, announce, getUser } = ui;
  let queueData = null;
  let patientsData = null;
  let caseCache = {};
  let loading = false;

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
    return head('Review queue', `Signed in as ${e(getUser().name)}`) +
      flagCards +
      section('Pending reviews', rows) +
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
    const label = handoff.assessment?.primary_label || assess.outcome || 'Pending review';
    const msgs = assess.messages || [];
    const transcript = msgs.length
      ? `<details><summary>View assessment conversation (${msgs.length} messages)</summary><dl class="case-evidence">${msgs.map(m => `<dt>${e(m.speaker)}</dt><dd>${e(m.text)}</dd>`).join('')}</dl></details>`
      : '';
    const outcomes = [
      ['provisional_confirmed', 'Confirm provisional assessment'],
      ['insufficient_evidence', 'Insufficient evidence'],
      ['out_of_scope', 'Refer / out of scope'],
      ['no_disorder', 'No supported condition'],
    ];
    return section('Assessment review',
      `<span class="badge">${e(label)}</span>
      ${assess.closing_text ? `<p>${e(assess.closing_text)}</p>` : ''}
      ${assess.clinician_interpretation ? `<p class="note">Recorded review: ${e(assess.outcome || '')} — ${e(assess.clinician_interpretation)}</p>` : ''}
      ${transcript}
      ${form('review-assessment',
        `<label class="field"><span>Clinical outcome</span><select name="outcome" required>
          <option value="">Choose an outcome</option>
          ${outcomes.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}
        </select></label>
        ${field('Clinical interpretation / rationale', 'interpretation', assess.clinician_interpretation || '', 4000, false)}
        ${submit('Save assessment review')}`, `data-aid="${e(assess.id)}"`)}
      ${form('request-information',
        field('Request additional information from patient', 'note', '', 2000) + submit('Send follow-up note'),
        `data-aid="${e(assess.id)}"`)}`);
  }

  function planPanel(pid, plan) {
    if (!plan || plan.status === 'none') {
      return section('Treatment plan review', '<p>No treatment plan generated yet.</p>');
    }
    const text = plan.raw_text || plan.summary || 'Plan text unavailable.';
    return section('Treatment plan review',
      `<span class="badge">Status: ${e(plan.status)}</span>
      <pre style="white-space:pre-wrap;font-family:inherit;margin:0">${e(text)}</pre>
      ${plan.rationale ? `<p class="note">Last decision rationale: ${e(plan.rationale)}</p>` : ''}
      ${form('review-plan',
        field('Decision rationale', 'rationale', plan.rationale || '', 2000, false) +
        `<div class="button-row">
          ${submit('Approve plan', 'approved')}
          <button class="button secondary" type="submit" name="decision" value="returned">Return for revision</button>
        </div>`, `data-pid="${e(pid)}"`)}`);
  }

  function progressPanel(pid, progress) {
    const checkins = progress?.checkins || [];
    const sessions = progress?.sessions || [];
    const list = [
      ...sessions.map(s => `<li><strong>Session ${s.number}</strong> · ${e(s.state)}${s.feedback ? ` · Rating ${s.feedback.rating}/5` : ''}</li>`),
      ...checkins.map(c => `<li><strong>CORE-10 Check-in</strong> · Score ${c.score} (${formatDate(c.created_at)})</li>`),
    ].join('');
    return section('Progress & feedback',
      (list ? `<ol class="version-list">${list}</ol>` : '<p>No therapy sessions or check-ins recorded yet.</p>') +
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
        go('clinician-linked-case?case=' + encodeURIComponent(pid));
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
    reset() { queueData = null; patientsData = null; caseCache = {}; },
    pages: {
      clinician: clinicianQueuePage,
      'clinician-patients': clinicianPatientsPage,
      'clinician-linked-case': linkedCasePage,
    },
  };
}
