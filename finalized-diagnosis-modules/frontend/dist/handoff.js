import { api, formatDate } from './api.js';

export function createHandoff(ui) {
  const { head, link, escapeText, go, render, announce, getUser } = ui;
  let queueData = null;
  let patientsData = null;
  let caseCache = {};
  let sessionCache = {};
  let openSessionId = null;
  let loading = false;
  let planViewMode = 'summary';
  let showAllPlanWeeks = false;
  let activeCaseTab = 'assessment';
  let monitoringData = null;
  let monitoringLoading = false;
  let monitoringFilter = 'all';
  let openMonitoringTabs = {};
  let monitoringSessionCache = {};
  let monitoringPollTimer = null;
  let monitoringSnapshot = '';
  let monitoringRefreshTimer = null;
  let activeMonitoringView = 'live';
  let rubricMonitoringData = null;
  let rubricMonitoringLoading = false;
  let rubricModalityFilter = 'all';
  let rubricInspectEvaluation = null;
  let rubricPollTimer = null;

  function formatAssessmentStatus(state) {
    const normalizedState = String(state || '').toLowerCase();
    if (normalizedState === 'failed' || normalizedState === 'flagged') return { label: 'Assessment: Needs attention', warn: true };
    if (normalizedState === 'complete') return { label: 'Assessment: Complete', warn: false };
    if (normalizedState === 'awaiting_reply' || normalizedState === 'processing' || normalizedState === 'paused') return { label: 'Assessment: In progress', warn: false };
    return { label: 'Assessment: Not started', warn: false };
  }

  function formatPlanStatus(status) {
    const normalizedStatus = String(status || 'none').toLowerCase();
    const statusLabels = { approved: 'Approved', ready: 'Ready', generating: 'Preparing', returned: 'Returned', failed: 'Needs attention', none: 'None' };
    return `Plan: ${statusLabels[normalizedStatus] || normalizedStatus}`;
  }

  function coreBand(score) {
    const numericScore = Number(score);
    if (Number.isNaN(numericScore)) return '';
    if (numericScore <= 10) return 'Low';
    if (numericScore <= 14) return 'Mild';
    if (numericScore <= 19) return 'Moderate';
    if (numericScore <= 24) return 'Moderate-to-severe';
    return 'Severe';
  }

  const selectedCaseId = () => new URLSearchParams(location.hash.split('?')[1] ?? '').get('case');
  const section = (title, body) => `<section class="surface stack"><h2>${title}</h2>${body}</section>`;
  const field = (label, name, value = '', maxLength = 1500, required = true) =>
    `<label class="field"><span>${label}</span><textarea name="${name}" ${required ? 'required' : ''} maxlength="${maxLength}">${escapeText(value)}</textarea></label>`;
  const submit = (label, name = '') =>
    `<button class="button" type="submit"${name ? ` name="decision" value="${name}"` : ''}>${label}</button>`;
  const formError = '<p data-handoff-error role="alert" hidden></p>';
  const form = (name, body, extra = '') => `<form class="stack" data-handoff-form="${name}" ${extra}>${body}${formError}</form>`;

  async function loadQueue() {
    if (getUser()?.role !== 'clinician') return;
    loading = true;
    try {
      const [queueResponse, patientsResponse] = await Promise.all([api('/api/review/queue'), api('/api/review/patients')]);
      queueData = queueResponse;
      patientsData = patientsResponse;
    } catch (error) {
      announce(error.message);
    } finally {
      loading = false;
      render();
    }
  }

  async function loadCase(patientId) {
    if (!patientId || getUser()?.role !== 'clinician') return;
    loading = true;
    try {
      const detail = await api(`/api/review/patients/${encodeURIComponent(patientId)}`);
      const [plan, progress] = await Promise.all([
        api(`/api/review/patients/${encodeURIComponent(patientId)}/plan`).catch(() => null),
        api(`/api/review/patients/${encodeURIComponent(patientId)}/progress`).catch(() => null),
      ]);
      const latestAssessmentId = detail?.assessment?.id;
      const assessment = latestAssessmentId ? await api(`/api/review/assessments/${encodeURIComponent(latestAssessmentId)}`).catch(() => null) : null;
      caseCache[patientId] = { detail, assessment, plan, progress };
    } catch (error) {
      announce(error.message);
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
      ? section('Safety alerts', flags.map(flag =>
          `<div class="note"><strong>${escapeText(flag.patient_name || 'Patient')}</strong> · ${escapeText(flag.source)} (${escapeText(flag.detail || '')})
          <button class="button secondary" type="button" data-handoff="handle-flag" data-id="${escapeText(flag.id)}">Mark handled</button></div>`).join(''))
      : '';
    const rows = items.length
      ? items.map(item =>
          `<button class="row-link patient-row" type="button" data-handoff="case" data-id="${escapeText(item.patient_id)}">
            <span><strong>${escapeText(item.name || item.patient_name || 'Patient')}</strong><small>${escapeText(item.label || item.kind || item.status || 'Needs review')}${item.due ? ' · ' + escapeText(item.due) : ''}</small></span>
            <span aria-hidden="true">›</span>
          </button>`).join('')
      : '<p>No items waiting for review right now.</p>';
    const recent = queueData?.recent || [];
    const recentCard = recent.length
      ? section('Recent activity', `<ol class="version-list">${recent.map(recentItem => `<li><strong>${escapeText(recentItem.text)}</strong> · ${formatDate(recentItem.at)}</li>`).join('')}</ol>`)
      : '';
    return head('Review queue', `Signed in as ${escapeText(getUser().name)}`) +
      `<div class="stack" style="gap:1.25rem">` +
      flagCards +
      section('Pending reviews', rows) +
      recentCard +
      `<div class="button-row">${link('All assigned patients', 'clinician-patients', true)}</div>` +
      `</div>`;
  }

  function clinicianPatientsPage() {
    if (getUser()?.role !== 'clinician') {
      return head('Assigned patients', 'Sign in with a clinician account.') + link('Sign in', 'signin');
    }
    if (!patientsData && !loading) {
      loadQueue();
      return head('Assigned patients', 'Loading…');
    }
    const patients = patientsData?.patients || [];
    const rows = patients.length
      ? patients.map(patient => {
          const initial = (patient.name || 'P').trim().charAt(0).toUpperCase();
          const assessmentStatus = formatAssessmentStatus(patient.assessment_state);
          const planStatus = formatPlanStatus(patient.plan_status);
          return `<button class="clin-patient-row" type="button" data-handoff="case" data-id="${escapeText(patient.id)}">
            <span class="clin-avatar" aria-hidden="true">${escapeText(initial)}</span>
            <span class="clin-patient-meta">
              <strong>${escapeText(patient.name)}</strong>
              <small>${escapeText(patient.email)}${patient.age ? ` · Age ${escapeText(patient.age)}` : ''}</small>
            </span>
            <span class="clin-badges">
              <span class="clin-pill${assessmentStatus.warn ? ' warn' : ''}">${escapeText(assessmentStatus.label)}</span>
              <span class="clin-pill">${escapeText(planStatus)}</span>
            </span>
            <span class="clin-chev" aria-hidden="true">›</span>
          </button>`;
        }).join('')
      : '<p>No patients assigned yet.</p>';
    return head('Assigned patients', 'Select a patient to review their assessment, plan, and progress.') +
      section('Patients', `<div class="clin-patient-list">${rows}</div>`);
  }

  function stopMonitoringPoll() {
    if (monitoringPollTimer) {
      clearTimeout(monitoringPollTimer);
      monitoringPollTimer = null;
    }
  }

  function clearMonitoringRefreshTimer() {
    if (monitoringRefreshTimer) {
      clearTimeout(monitoringRefreshTimer);
      monitoringRefreshTimer = null;
    }
  }

  function showMonitoringRefreshNotice() {
    announce('Monitoring view refreshed.');
    clearMonitoringRefreshTimer();
    monitoringRefreshTimer = setTimeout(() => {
      monitoringRefreshTimer = null;
      const messageBox = document.querySelector('#workspace-message');
      if (messageBox && messageBox.textContent === 'Monitoring view refreshed.') {
        messageBox.textContent = '';
        messageBox.hidden = true;
      }
    }, 3000);
  }

  function buildMonitoringSnapshot() {
    const patientEntries = (monitoringData?.patients || []).map(patient => ({
      id: patient.id,
      severity: patient.severity,
      flags: (patient.open_safety_flags || []).length,
      sessions: (patient.sessions || []).map(session => [
        session.kind,
        session.id,
        session.state,
        session.clinician_intervening,
        session.message_count,
        session.safety_triggered,
        session.updated_at,
      ]),
    }));
    const openEntries = Object.values(openMonitoringTabs).map(selectedTab => {
      const cacheKey = `${selectedTab.kind}:${selectedTab.id}`;
      const cached = monitoringSessionCache[cacheKey];
      if (!cached) return [cacheKey, null];
      const lastMessage = (cached.messages || [])[cached.messages.length - 1];
      return [
        cacheKey,
        cached.state,
        cached.clinician_intervening,
        cached.intervening_clinician_name,
        cached.safety_triggered,
        (cached.messages || []).length,
        lastMessage ? `${lastMessage.id}:${lastMessage.speaker}` : '',
        (cached.open_safety_flags || []).length,
      ];
    });
    return JSON.stringify({ patientEntries, openEntries });
  }

  function renderWithPreservedMonitoringState() {
    const activeElement = document.activeElement;
    let draftState = null;
    if (activeElement && activeElement.name === 'text') {
      const activeForm = activeElement.closest('[data-handoff-form="monitoring-message"]');
      if (activeForm) {
        draftState = {
          kind: activeForm.dataset.kind,
          id: activeForm.dataset.id,
          value: activeElement.value,
          selectionStart: activeElement.selectionStart,
          selectionEnd: activeElement.selectionEnd,
        };
      }
    }
    const scrollPositions = {};
    document.querySelectorAll('.mon-timeline[data-session-key]').forEach(timelineElement => {
      scrollPositions[timelineElement.dataset.sessionKey] = {
        top: timelineElement.scrollTop,
        atBottom: timelineElement.scrollHeight - timelineElement.scrollTop - timelineElement.clientHeight < 40,
      };
    });

    render();

    if (monitoringRefreshTimer) {
      const messageBox = document.querySelector('#workspace-message');
      if (messageBox) {
        messageBox.textContent = 'Monitoring view refreshed.';
        messageBox.hidden = false;
      }
    }

    document.querySelectorAll('.mon-timeline[data-session-key]').forEach(timelineElement => {
      const previous = scrollPositions[timelineElement.dataset.sessionKey];
      if (!previous) return;
      if (previous.atBottom) {
        timelineElement.scrollTop = timelineElement.scrollHeight;
      } else {
        timelineElement.scrollTop = previous.top;
      }
    });

    if (draftState) {
      const restoredInput = document.querySelector(
        `[data-handoff-form="monitoring-message"][data-kind="${draftState.kind}"][data-id="${draftState.id}"] input[name="text"]`
      );
      if (restoredInput) {
        restoredInput.value = draftState.value;
        restoredInput.focus({ preventScroll: true });
        if (typeof draftState.selectionStart === 'number' && typeof draftState.selectionEnd === 'number') {
          restoredInput.setSelectionRange(draftState.selectionStart, draftState.selectionEnd);
        }
      }
    }
  }

  async function loadMonitoring({ silent = false } = {}) {
    if (getUser()?.role !== 'clinician') return;
    if (!silent) monitoringLoading = true;
    try {
      const openTabList = Object.values(openMonitoringTabs);
      const [overviewResponse, ...sessionResponses] = await Promise.all([
        api('/api/review/monitoring'),
        ...openTabList.map(selectedTab =>
          api(`/api/review/monitoring/sessions/${encodeURIComponent(selectedTab.kind)}/${encodeURIComponent(selectedTab.id)}`).catch(() => null)
        ),
      ]);
      monitoringData = overviewResponse;
      openTabList.forEach((selectedTab, index) => {
        if (sessionResponses[index]) {
          monitoringSessionCache[`${selectedTab.kind}:${selectedTab.id}`] = sessionResponses[index];
        }
      });
      const nextSnapshot = buildMonitoringSnapshot();
      if (!silent || nextSnapshot !== monitoringSnapshot) {
        monitoringSnapshot = nextSnapshot;
        if (location.hash.startsWith('#clinician-monitoring')) {
          renderWithPreservedMonitoringState();
        }
      }
    } catch (error) {
      if (!silent) announce(error.message);
    } finally {
      if (!silent) monitoringLoading = false;
    }
  }

  function startMonitoringPoll() {
    stopMonitoringPoll();
    if (!location.hash.startsWith('#clinician-monitoring') || getUser()?.role !== 'clinician') return;
    monitoringPollTimer = setTimeout(async () => {
      if (!location.hash.startsWith('#clinician-monitoring') || getUser()?.role !== 'clinician') {
        stopMonitoringPoll();
        return;
      }
      await loadMonitoring({ silent: true });
      startMonitoringPoll();
    }, 2500);
  }

  function formatStateLabel(state) {
    const normalizedState = String(state || '').toLowerCase();
    const stateLabels = {
      preparing: 'Preparing',
      awaiting_reply: 'Live',
      processing: 'AI thinking…',
      paused: 'Paused',
      failed: 'Needs attention',
      complete: 'Completed',
    };
    return stateLabels[normalizedState] || state || 'Unknown';
  }

  function renderReasoningCard(reasoning, isLatest) {
    if (!reasoning) return '';
    const decisionText = reasoning.reason || reasoning.next_action || '';
    const goalText = reasoning.information_goal || reasoning.effective_goal || '';
    const actionBadge = reasoning.session_control || (reasoning.action ? reasoning.action.toUpperCase() : '');
    const contextBadge = reasoning.topic || reasoning.phase || '';
    const interventionBadge = reasoning.intervention_id && reasoning.intervention_id !== 'NONE'
      ? reasoning.intervention_id
      : '';
    const findings = Array.isArray(reasoning.new_findings) ? reasoning.new_findings : [];
    const events = Array.isArray(reasoning.events) ? reasoning.events : [];
    const missingInformation = Array.isArray(reasoning.missing_information) ? reasoning.missing_information : [];
    const plannedObjectives = Array.isArray(reasoning.planned_objectives) ? reasoning.planned_objectives : [];
    const thinkingTrace = reasoning.model_thinking || '';

    return `<details class="mon-reasoning-card"${isLatest ? ' open' : ''}>
      <summary>
        <span class="mon-reasoning-title">AI Model Reasoning · Before responding</span>
        <span class="mon-reasoning-pills">
          ${actionBadge ? `<span class="mon-r-pill">${escapeText(actionBadge)}</span>` : ''}
          ${contextBadge ? `<span class="mon-r-pill neutral">${escapeText(String(contextBadge).replace(/_/g, ' '))}</span>` : ''}
          ${interventionBadge ? `<span class="mon-r-pill neutral">${escapeText(interventionBadge)}</span>` : ''}
          ${reasoning.safety_triggered ? '<span class="mon-r-pill danger">Safety alert</span>' : ''}
        </span>
      </summary>
      <div class="mon-reasoning-body">
        ${decisionText ? `<div class="mon-r-row"><strong>Decision / Rationale</strong><span>${escapeText(decisionText)}</span></div>` : ''}
        ${goalText ? `<div class="mon-r-row"><strong>Goal</strong><span>${escapeText(goalText)}</span></div>` : ''}
        ${reasoning.listening_quote ? `<div class="mon-r-row"><strong>Anchored quote</strong><span>“${escapeText(reasoning.listening_quote)}”</span></div>` : ''}
        ${reasoning.provisional_label ? `<div class="mon-r-row"><strong>Provisional label</strong><span>${escapeText(reasoning.provisional_label)}</span></div>` : ''}
        ${reasoning.rationale && reasoning.rationale !== decisionText ? `<div class="mon-r-row"><strong>Synthesis rationale</strong><span>${escapeText(reasoning.rationale)}</span></div>` : ''}
        ${typeof reasoning.covered_topics === 'number' ? `<div class="mon-r-row"><strong>Topics covered</strong><span>${escapeText(reasoning.covered_topics)}</span></div>` : ''}
        ${typeof reasoning.evidence_count === 'number' ? `<div class="mon-r-row"><strong>Evidence items</strong><span>${escapeText(reasoning.evidence_count)}</span></div>` : ''}
        ${findings.length ? `<div class="mon-r-row"><strong>Extracted findings</strong><ul>${findings.map(finding => `<li><strong>${escapeText(finding.topic || 'Finding')}:</strong> “${escapeText(finding.quote || '')}”</li>`).join('')}</ul></div>` : ''}
        ${plannedObjectives.length ? `<div class="mon-r-row"><strong>Session plan</strong><ul>${plannedObjectives.map(objectiveTitle => `<li>${escapeText(objectiveTitle)}</li>`).join('')}</ul></div>` : ''}
        ${events.length ? `<div class="mon-r-row"><strong>Engine events</strong><span>${events.map(eventItem => escapeText(eventItem.event || '')).filter(Boolean).join(', ')}</span></div>` : ''}
        ${missingInformation.length ? `<div class="mon-r-row"><strong>Open gaps</strong><ul>${missingInformation.map(gapText => `<li>${escapeText(gapText)}</li>`).join('')}</ul></div>` : ''}
        ${thinkingTrace ? `<details class="mon-thinking-details"><summary>Raw model thinking trace</summary><pre class="mon-thinking-trace">${escapeText(thinkingTrace)}</pre></details>` : ''}
      </div>
    </details>`;
  }

  function renderMonitoringSessionPanel(patientId, sessionDetail) {
    const cacheKey = `${sessionDetail.kind}:${sessionDetail.id}`;
    const messages = sessionDetail.messages || [];
    const lastAiIndex = messages.reduce((latestIndex, message, index) => (
      message.speaker === 'interviewer' || message.speaker === 'therapist' ? index : latestIndex
    ), -1);

    const timelineHtml = messages.length
      ? messages.map((message, index) => {
          if (message.speaker === 'patient') {
            return `<div class="bubble user${message.safety ? ' safety-flag' : ''}">
              <strong>Patient${message.safety ? ' · Safety wording detected' : ''}</strong>
              <p>${escapeText(message.text)}</p>
            </div>`;
          }
          if (message.speaker === 'clinician') {
            return `<div class="bubble clinician">
              <strong>${escapeText(message.clinician_name || 'Clinician')} · Clinician</strong>
              <p>${escapeText(message.text)}</p>
            </div>`;
          }
          const speakerLabel = message.speaker === 'interviewer' ? 'Haven AI · Assessment' : 'Haven AI · Therapist';
          return `<div class="mon-ai-turn">
            ${renderReasoningCard(message.reasoning, index === lastAiIndex)}
            <div class="bubble ai">
              <strong>${speakerLabel}</strong>
              <p>${escapeText(message.text)}</p>
            </div>
          </div>`;
        }).join('')
      : '<p class="quiet-footnote">No messages recorded in this session yet.</p>';

    const interventionBar = sessionDetail.clinician_intervening
      ? `<div class="mon-intervention-bar active">
          <div>
            <strong>Clinician active · AI paused</strong>
            <small>${escapeText(sessionDetail.intervening_clinician_name || 'Clinician')} is talking directly with the patient. Patient replies will not trigger the AI.</small>
          </div>
          <div class="button-row">
            <button type="button" class="button secondary" data-handoff="monitoring-release" data-kind="${escapeText(sessionDetail.kind)}" data-id="${escapeText(sessionDetail.id)}">Hand back to AI</button>
            <button type="button" class="button secondary mon-end-btn" data-handoff="monitoring-end" data-kind="${escapeText(sessionDetail.kind)}" data-id="${escapeText(sessionDetail.id)}">End session</button>
          </div>
        </div>`
      : sessionDetail.is_live
        ? `<div class="mon-intervention-bar${sessionDetail.severity === 'severe' ? ' alert' : ''}">
            <div>
              <strong>${sessionDetail.severity === 'severe' ? 'Safety concern detected in this patient case' : 'AI is currently guiding this session'}</strong>
              <small>${sessionDetail.severity === 'severe' ? 'You can take over immediately to pause the AI and speak with the patient directly.' : 'Monitor reasoning live or intervene at any time to pause the AI and respond yourself.'}</small>
            </div>
            <div class="button-row">
              <button type="button" class="button${sessionDetail.severity === 'severe' ? ' btn-terracotta' : ''}" data-handoff="monitoring-intervene" data-kind="${escapeText(sessionDetail.kind)}" data-id="${escapeText(sessionDetail.id)}">Intervene &amp; take over</button>
              <button type="button" class="button secondary mon-end-btn" data-handoff="monitoring-end" data-kind="${escapeText(sessionDetail.kind)}" data-id="${escapeText(sessionDetail.id)}">End session</button>
            </div>
          </div>`
        : `<div class="mon-intervention-bar completed">
            <div>
              <strong>Session completed · Read-only transcript</strong>
              <small>AI reasoning traces before each response remain available above for clinical review.</small>
            </div>
          </div>`;

    const composerHtml = sessionDetail.clinician_intervening && sessionDetail.is_live
      ? `<form class="composer mon-composer" data-handoff-form="monitoring-message" data-kind="${escapeText(sessionDetail.kind)}" data-id="${escapeText(sessionDetail.id)}" data-patient-id="${escapeText(patientId)}">
          <label><span>Message patient directly (as Clinician)</span><input name="text" type="text" maxlength="4000" placeholder="Type a calm, direct message to the patient…" autocomplete="off" required></label>
          <button class="button" type="submit">Send to patient</button>
          <p data-handoff-error role="alert" hidden></p>
        </form>`
      : '';

    return `<div class="mon-session-panel">
      <div class="mon-session-panel-head">
        <div>
          <h3>${escapeText(sessionDetail.label)}</h3>
          ${sessionDetail.focus ? `<p>${escapeText(sessionDetail.focus)}</p>` : ''}
        </div>
        <div class="clin-badges">
          <span class="clin-pill${sessionDetail.clinician_intervening ? ' intervening' : sessionDetail.is_live ? ' live' : ''}">${sessionDetail.clinician_intervening ? 'Clinician active' : escapeText(formatStateLabel(sessionDetail.state))}</span>
          ${sessionDetail.phase ? `<span class="clin-pill">Phase: ${escapeText(sessionDetail.phase.replace(/_/g, ' '))}</span>` : ''}
          ${sessionDetail.mode ? `<span class="clin-pill">Mode: ${escapeText(sessionDetail.mode)}</span>` : ''}
        </div>
      </div>
      ${interventionBar}
      <div class="mon-timeline" data-session-key="${escapeText(cacheKey)}">${timelineHtml}</div>
      ${composerHtml}
    </div>`;
  }

  function stopRubricPoll() {
    if (rubricPollTimer) {
      clearTimeout(rubricPollTimer);
      rubricPollTimer = null;
    }
  }

  function formatDeltaPill(deltaValue, suffix = '', isPercent = false) {
    if (deltaValue === null || deltaValue === undefined) return '';
    const numericValue = Number(deltaValue);
    if (Number.isNaN(numericValue)) return '';
    const formatted = isPercent ? `${Math.abs(numericValue)}%` : Math.abs(numericValue).toFixed(1);
    if (numericValue > 0) return `<span class="mon-delta up">↑ +${formatted}${suffix}</span>`;
    if (numericValue < 0) return `<span class="mon-delta down">↓ -${formatted}${suffix}</span>`;
    return `<span class="mon-delta flat">0.0${suffix}</span>`;
  }

  function renderDotMeter(score) {
    if (score === null || score === undefined) return '';
    const filledCount = Math.round(Number(score));
    return `<span class="mon-dots" aria-label="${score} out of 5">${[1, 2, 3, 4, 5].map(dotIndex => `<span class="mon-dot${dotIndex <= filledCount ? ' on' : ''}"></span>`).join('')}</span>`;
  }

  function renderUniversalRadarSvg(profile, hasScores, hasPriorWeek) {
    const axes = ['WAI', 'TES', 'HTAIS', 'PCEPS', 'RRO'];
    const centerX = 180;
    const centerY = 150;
    const radius = 92;
    const getVertexPoint = (axisIndex, distance) => {
      const angle = -Math.PI / 2 + (axisIndex * 2 * Math.PI) / 5;
      return [centerX + distance * Math.cos(angle), centerY + distance * Math.sin(angle)];
    };
    const buildPolygonPoints = values => values.map((scoreValue, axisIndex) => getVertexPoint(axisIndex, (Math.max(0, Math.min(5, scoreValue)) / 5) * radius).map(coordinate => coordinate.toFixed(1)).join(',')).join(' ');
    const gridRings = [1, 2, 3, 4, 5].map(level => `<polygon points="${buildPolygonPoints([level, level, level, level, level])}" fill="none" stroke="#CBD3CB" stroke-width="1"/>`).join('');
    const spokeLines = axes.map((_axisName, axisIndex) => {
      const [endX, endY] = getVertexPoint(axisIndex, radius);
      return `<line x1="${centerX}" y1="${centerY}" x2="${endX.toFixed(1)}" y2="${endY.toFixed(1)}" stroke="#CBD3CB" stroke-width="1"/>`;
    }).join('');
    const priorPolygon = hasScores && hasPriorWeek
      ? `<polygon points="${buildPolygonPoints(axes.map(axisName => profile[axisName]?.prior ?? 0))}" fill="none" stroke="#7A847D" stroke-width="1.6" stroke-dasharray="4 4"/>`
      : '';
    const currentValues = axes.map(axisName => profile[axisName]?.current ?? 0);
    const currentPolygon = hasScores
      ? `<polygon points="${buildPolygonPoints(currentValues)}" fill="rgba(74, 99, 85, 0.22)" stroke="#4A6355" stroke-width="2.2"/>` +
        currentValues.map((scoreValue, axisIndex) => {
          const [pointX, pointY] = getVertexPoint(axisIndex, (Math.max(0, Math.min(5, scoreValue)) / 5) * radius);
          return `<circle cx="${pointX.toFixed(1)}" cy="${pointY.toFixed(1)}" r="3.5" fill="#4A6355"/>`;
        }).join('')
      : '';
    const axisLabels = axes.map((axisName, axisIndex) => {
      const [labelX, labelY] = getVertexPoint(axisIndex, radius + 24);
      const textAnchor = axisIndex === 0 ? 'middle' : (axisIndex === 1 || axisIndex === 2 ? 'start' : 'end');
      const currentScore = profile[axisName]?.current;
      const scoreDelta = profile[axisName]?.delta;
      let labelText = axisName;
      let labelColor = '#4B5650';
      if (hasScores && currentScore !== null && currentScore !== undefined) {
        if (hasPriorWeek && scoreDelta !== null && scoreDelta !== undefined) {
          const arrow = scoreDelta > 0 ? '↑' : scoreDelta < 0 ? '↓' : '';
          const sign = scoreDelta > 0 ? '+' : '';
          labelText = `${axisName} ${Number(currentScore).toFixed(1)} (${sign}${Number(scoreDelta).toFixed(1)}${arrow ? ' ' + arrow : ''})`;
          if (scoreDelta > 0) labelColor = '#4A6355';
          else if (scoreDelta < 0) labelColor = '#8C4639';
        } else {
          labelText = `${axisName} ${Number(currentScore).toFixed(1)}`;
        }
      }
      return `<text x="${labelX.toFixed(1)}" y="${labelY.toFixed(1)}" text-anchor="${textAnchor}" fill="${labelColor}" font-size="11.5" font-weight="600">${escapeText(labelText)}</text>`;
    }).join('');
    return `<svg viewBox="0 0 360 300" width="100%" style="max-width:380px" role="img" aria-label="Universal Profile Radar Chart">${gridRings}${spokeLines}${priorPolygon}${currentPolygon}${axisLabels}</svg>`;
  }

  function formatTurns(val) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
    const num = Number(val);
    const label = Number.isInteger(num) ? String(num) : num.toFixed(1).replace(/\.0$/, '');
    return `${label} ${Math.abs(num) === 1 ? 'turn' : 'turns'}`;
  }

  function formatTurnsDeltaPill(delta) {
    if (delta === null || delta === undefined || Number.isNaN(Number(delta))) return '';
    const num = Number(delta);
    const absLabel = Number.isInteger(num) ? String(Math.abs(num)) : Math.abs(num).toFixed(1).replace(/\.0$/, '');
    const sign = num > 0 ? '+' : num < 0 ? '−' : '';
    const unit = Math.abs(num) === 1 ? 'turn' : 'turns';
    const cls = num > 0 ? 'up' : num < 0 ? 'down' : 'flat';
    return `<span class="mon-delta ${cls}">${sign}${absLabel} ${unit}</span>`;
  }

  function renderTrendSparkSvg(trendItems) {
    const items = Array.isArray(trendItems) && trendItems.length === 4
      ? trendItems
      : [1, 2, 3, 4].map(i => ({ week_key: '', week_label: `W${i}`, avg_score: null, included_scales: [], session_count: 0 }));
    const width = 200;
    const height = 74;
    const padLeft = 22;
    const padRight = 22;
    const padTop = 18;
    const padBottom = 18;
    const plotW = width - padLeft - padRight;
    const plotH = height - padTop - padBottom;
    const baselineY = height - padBottom;

    const slots = items.map((item, idx) => {
      const x = padLeft + (idx / 3) * plotW;
      const hasScore = item.avg_score !== null && item.avg_score !== undefined && !Number.isNaN(Number(item.avg_score));
      const clamped = hasScore ? Math.max(1, Math.min(5, Number(item.avg_score))) : null;
      const y = hasScore ? (baselineY - ((clamped - 1) / 4) * plotH) : baselineY;
      return { ...item, idx, x, y, hasScore, score: clamped };
    });

    const populated = slots.filter(s => s.hasScore);
    const segments = [];
    for (let i = 1; i < populated.length; i += 1) {
      const prev = populated[i - 1];
      const curr = populated[i];
      const skipped = (curr.idx - prev.idx) > 1;
      segments.push(
        `<line x1="${prev.x.toFixed(1)}" y1="${prev.y.toFixed(1)}" x2="${curr.x.toFixed(1)}" y2="${curr.y.toFixed(1)}" stroke="#4A6355" stroke-width="${skipped ? '1.5' : '2'}" ${skipped ? 'stroke-dasharray="3 3" stroke-opacity="0.65"' : ''} stroke-linecap="round"/>`
      );
    }

    const nodes = slots.map(s => {
      const labelHtml = `<text x="${s.x.toFixed(1)}" y="${height - 3}" text-anchor="middle" fill="#4B5650" font-size="9.5" font-weight="500">${escapeText(s.week_label || `W${s.idx + 1}`)}</text>`;
      if (!s.hasScore) {
        const emptyTip = s.week_key ? `Week of ${s.week_key}: No evaluated sessions` : 'No evaluated sessions';
        return `<g><title>${escapeText(emptyTip)}</title><line x1="${s.x.toFixed(1)}" y1="${(baselineY - 2).toFixed(1)}" x2="${s.x.toFixed(1)}" y2="${(baselineY + 2).toFixed(1)}" stroke="#8FA197" stroke-width="1.2" opacity="0.65"/><circle cx="${s.x.toFixed(1)}" cy="${baselineY.toFixed(1)}" r="2" fill="#B5C4BC"/>${labelHtml}</g>`;
      }
      const scalesTxt = Array.isArray(s.included_scales) && s.included_scales.length ? s.included_scales.join(', ') : 'Intervention scales';
      const tip = `${s.week_key ? `Week of ${s.week_key} · ` : ''}Intervention avg ${s.score.toFixed(2)} / 5.0 · ${scalesTxt} · ${s.session_count || 0} session${s.session_count === 1 ? '' : 's'}`;
      const valY = Math.max(10, s.y - 7);
      return `<g><title>${escapeText(tip)}</title><circle cx="${s.x.toFixed(1)}" cy="${s.y.toFixed(1)}" r="3.6" fill="#4A6355" stroke="#F9F8F4" stroke-width="1.2"/><text x="${s.x.toFixed(1)}" y="${valY.toFixed(1)}" text-anchor="middle" fill="#2E3F35" font-size="9.5" font-weight="600">${s.score.toFixed(1)}</text>${labelHtml}</g>`;
    }).join('');

    return `<svg viewBox="0 0 ${width} ${height}" width="100%" style="max-width:210px;height:74px;display:block" role="img" aria-label="4-week intervention trend">
      <line x1="${padLeft}" y1="${baselineY.toFixed(1)}" x2="${width - padRight}" y2="${baselineY.toFixed(1)}" stroke="#C8D4CD" stroke-width="1"/>
      <line x1="${padLeft}" y1="${(padTop + plotH / 2).toFixed(1)}" x2="${width - padRight}" y2="${(padTop + plotH / 2).toFixed(1)}" stroke="#DCE5DF" stroke-width="0.75" stroke-dasharray="2 3"/>
      ${segments.join('')}
      ${nodes}
    </svg>`;
  }

  async function loadRubricMonitoring() {
    if (getUser()?.role !== 'clinician') return;
    stopRubricPoll();
    rubricMonitoringLoading = true;
    try {
      rubricMonitoringData = await api(`/api/clinician/model-monitoring?modality=${encodeURIComponent(rubricModalityFilter)}`);
      if (rubricMonitoringData?.batch_running && location.hash.startsWith('#clinician-monitoring') && activeMonitoringView === 'rubrics') {
        rubricPollTimer = setTimeout(async () => {
          if (location.hash.startsWith('#clinician-monitoring') && activeMonitoringView === 'rubrics') {
            await loadRubricMonitoring();
          }
        }, 4000);
      }
    } catch (error) {
      announce(error.message);
    } finally {
      rubricMonitoringLoading = false;
      if (location.hash.startsWith('#clinician-monitoring')) render();
    }
  }

  function renderRubricMonitoringContent() {
    if (!rubricMonitoringData && !rubricMonitoringLoading) {
      loadRubricMonitoring();
    }
    if (!rubricMonitoringData) {
      return '<p class="mon-sub">Loading weekly clinical rubric evaluations…</p>';
    }
    const monitoring = rubricMonitoringData || {};
    const hasScores = Boolean(monitoring.has_scores);
    const hasPriorWeek = Boolean(monitoring.has_prior_week);
    const sessionCounts = monitoring.session_counts || {};
    const universalProfile = monitoring.universal_profile || {};
    const modalityBreakdown = monitoring.modality_breakdown || {};
    const cbtBreakdown = modalityBreakdown.cbt_ba || {};
    const iptBreakdown = modalityBreakdown.ipt || {};
    const evaluatedSessions = monitoring.sessions || [];

    const errorBannerHtml = monitoring.batch_error
      ? `<div class="mon-error-banner" role="alert"><strong>Last rubric batch failed:</strong> ${escapeText(monitoring.batch_error)}</div>`
      : '';

    const overviewBandHtml = hasScores
      ? `<div class="mon-band">
          <div class="mon-band-cell">
            <p class="eyebrow-caps">Overall Rubric Score</p>
            <div class="mon-big-row"><strong class="mon-big">${Number(monitoring.overall_score).toFixed(1)}</strong><span>/ 5.0</span>${hasPriorWeek ? formatDeltaPill(monitoring.overall_delta, ' vs last wk') : ''}</div>
            <small>${hasPriorWeek ? 'Gemini 3.5 Flash-Lite · Weekly batch' : 'Baseline week · Comparison starts next week'}</small>
          </div>
          <div class="mon-band-cell">
            <p class="eyebrow-caps">Avg Session Length</p>
            <div class="mon-big-row"><strong class="mon-big">${escapeText(formatTurns(monitoring.avg_session_turns))}</strong>${hasPriorWeek ? formatTurnsDeltaPill(monitoring.avg_session_turns_delta) : ''}</div>
            <small>Last run ${escapeText(monitoring.last_run_label || 'Today')} · Next run ${escapeText(monitoring.next_run_label || 'Sun')}</small>
          </div>
          <div class="mon-band-cell mon-trend-cell" style="flex-direction:column;align-items:flex-start;gap:.35rem">
            <p class="eyebrow-caps" style="margin:0">4-Week Trend</p>
            ${renderTrendSparkSvg(monitoring.weekly_trend)}
            <small>${sessionCounts.total || 0} session${sessionCounts.total === 1 ? '' : 's'} this wk · ${sessionCounts.cbt_ba || 0} CBT/BA · ${sessionCounts.ipt || 0} IPT</small>
          </div>
        </div>`
      : `<div class="mon-band mon-band-empty">
          <div>
            <h2>No previous scores yet</h2>
            <p>Weekly batched rubric scores will populate once completed therapy sessions are evaluated.</p>
          </div>
          <div class="mon-empty-stats">
            <div><strong>0</strong><small>sessions</small></div>
            <div><strong>—</strong><small>Avg length</small></div>
            <div>${renderTrendSparkSvg(monitoring.weekly_trend)}<small>4-week trend</small></div>
          </div>
        </div>`;

    const renderModalityCard = (title, count, panelClass, scalesObject, emptyLabel) => `
      <div class="mon-mod-panel ${panelClass}">
        <p class="mon-mod-head">${title} · ${count} session${count === 1 ? '' : 's'}</p>
        <div class="mon-mod-cols">
          ${Object.entries(scalesObject).map(([scaleName, scaleInfo]) => {
            const scaleScore = scaleInfo?.current;
            return `<div>
              <div class="mon-mod-title"><span>${escapeText(scaleName)}</span>${hasPriorWeek ? formatDeltaPill(scaleInfo?.delta) : ''}</div>
              ${scaleScore !== null && scaleScore !== undefined
                ? `<div class="mon-mod-score"><strong class="mon-med">${Number(scaleScore).toFixed(1)}</strong>${renderDotMeter(scaleScore)}</div>`
                : `<div class="mon-mod-empty"><strong>—</strong><small>${escapeText(emptyLabel)}</small></div>`}
            </div>`;
          }).join('')}
        </div>
      </div>`;

    const sessionsTableHtml = evaluatedSessions.length
      ? `<table class="mon-table">
          <thead><tr><th>Session</th><th>Modality</th><th>Universal</th><th>Modality Scores</th><th>Length</th><th>Date</th><th></th></tr></thead>
          <tbody>
            ${evaluatedSessions.map(sessionRow => {
              const modalityScoreText = Object.entries(sessionRow.modality_scores || {})
                .map(([scaleKey, scaleValue]) => `${scaleKey} ${Number(scaleValue).toFixed(1)}`)
                .join(' · ') || '—';
              return `<tr>
                <td><strong>${escapeText(sessionRow.patient_name)} · Session ${escapeText(sessionRow.session_number)}</strong></td>
                <td><span class="mon-mod-tag">${escapeText(sessionRow.modality)}</span></td>
                <td>${Number(sessionRow.universal_avg).toFixed(1)} / 5 ${hasPriorWeek ? formatDeltaPill(sessionRow.universal_delta) : ''}</td>
                <td>${escapeText(modalityScoreText)}</td>
                <td>${escapeText(formatTurns(sessionRow.turn_count))}</td>
                <td>${formatDate(sessionRow.date)}</td>
                <td style="text-align:right"><button type="button" class="mon-inspect-btn" data-handoff="inspect-eval" data-id="${escapeText(sessionRow.session_id)}">Inspect →</button></td>
              </tr>`;
            }).join('')}
          </tbody>
        </table>`
      : '<p class="mon-sub">No previous session evaluations recorded yet.</p>';

    const inspectDrawerHtml = rubricInspectEvaluation
      ? `<div class="mon-drawer-backdrop" data-handoff="close-inspect">
          <aside class="mon-drawer" onclick="event.stopPropagation()">
            <div class="home-card-head">
              <h2>${escapeText(rubricInspectEvaluation.patient_name)} · Session ${escapeText(rubricInspectEvaluation.session_number)}</h2>
              <button type="button" class="button secondary" data-handoff="close-inspect">Close</button>
            </div>
            <p class="mon-sub">Modality: <strong>${escapeText(rubricInspectEvaluation.modality)}</strong> · Length: <strong>${escapeText(formatTurns(rubricInspectEvaluation.turn_count))}</strong> · Week: ${escapeText(rubricInspectEvaluation.week_key)}</p>
            <div style="margin-top:1rem">
              ${Object.entries(rubricInspectEvaluation.scores || {}).map(([scaleName, normalizedScore]) => {
                const scaleDetail = rubricInspectEvaluation.details?.[scaleName] || null;
                const scaleRationale = rubricInspectEvaluation.rationales?.[scaleName];
                const items = Array.isArray(scaleDetail?.items) ? scaleDetail.items : [];
                const nativeInfo = scaleDetail?.native_mean !== null && scaleDetail?.native_mean !== undefined
                  ? `Native mean ${Number(scaleDetail.native_mean).toFixed(2)} (range ${escapeText(scaleDetail.native_range || '—')}) · ${escapeText(scaleDetail.valid_item_count ?? 0)}/${escapeText(scaleDetail.total_item_count ?? 0)} items scored`
                  : (scaleDetail?.native_range ? `Range ${escapeText(scaleDetail.native_range)}` : '');
                return `<div class="mon-drawer-item">
                  <div class="home-card-head">
                    <strong>${escapeText(scaleName)}</strong>
                    <span>${normalizedScore !== null && normalizedScore !== undefined ? `${Number(normalizedScore).toFixed(1)} / 5.0` : 'N/A'}</span>
                  </div>
                  ${nativeInfo ? `<p class="mon-drawer-meta">${nativeInfo}</p>` : ''}
                  ${scaleDetail?.error ? `<div class="mon-drawer-error">${escapeText(scaleDetail.error)}</div>` : (scaleRationale ? `<p>${escapeText(scaleRationale)}</p>` : '<p class="mon-sub">Not applicable to this modality.</p>')}
                  ${items.length ? `<details class="mon-evidence-details">
                    <summary>Item-level scores &amp; evidence (${items.length})</summary>
                    <div class="mon-evidence-list">
                      ${items.map(item => `<div class="mon-evidence-row${item.excluded ? ' excluded' : ''}">
                        <div class="mon-evidence-head">
                          <span>${escapeText(item.item || 'Item')}</span>
                          <span>${item.score !== null && item.score !== undefined ? escapeText(item.score) : '—'}${item.reversed && item.raw_score !== undefined ? ` (R, raw ${escapeText(item.raw_score)})` : ''}${item.flag ? ` · ${escapeText(item.flag)}` : ''}</span>
                        </div>
                        ${item.evidence ? `<div class="mon-evidence-quote">“${escapeText(item.evidence)}”</div>` : ''}
                        ${item.rationale ? `<p>${escapeText(item.rationale)}</p>` : ''}
                      </div>`).join('')}
                    </div>
                  </details>` : ''}
                </div>`;
              }).join('')}
            </div>
          </aside>
        </div>`
      : '';

    return `<div class="mon-header">
        <div>
          <h2 style="margin:0;font-size:1.45rem">Clinical Rubric Evaluation</h2>
          <p class="mon-sub">Weekly batched Gemini 3.5 Flash-Lite</p>
        </div>
        <div class="mon-controls">
          <div class="mon-seg" role="tablist" aria-label="Modality filter">
            ${[['all', 'All'], ['cbt_ba', 'CBT / BA'], ['ipt', 'IPT']].map(([filterKey, filterLabel]) =>
              `<button type="button" class="mon-seg-btn${rubricModalityFilter === filterKey ? ' active' : ''}" data-handoff="mon-filter" data-val="${filterKey}">${filterLabel}</button>`).join('')}
          </div>
          <button type="button" class="button secondary" data-handoff="run-batch"${monitoring.batch_running ? ' disabled' : ''}>${monitoring.batch_running ? 'Evaluating sessions…' : '↻ Run batch now'}</button>
        </div>
      </div>
      ${errorBannerHtml}
      ${overviewBandHtml}
      <div class="mon-mid-grid">
        <section>
          <h2>Universal Profile</h2>
          <p class="mon-sub">Scored on all sessions</p>
          ${hasScores ? `<div class="mon-legend"><span>● This week</span>${hasPriorWeek ? '<span>--- Last week</span>' : '<span>Baseline week</span>'}</div>` : ''}
          ${renderUniversalRadarSvg(universalProfile, hasScores, hasPriorWeek)}
          ${!hasScores ? '<p class="mon-sub" style="text-align:center">Awaiting first evaluated session</p>' : ''}
        </section>
        <section>
          <h2>Modality Breakdown</h2>
          <p class="mon-sub">Specific clinical protocols</p>
          <div class="stack" style="margin-top:.85rem">
            ${renderModalityCard('CBT / BA', modalityBreakdown.cbt_ba_sessions || 0, 'cbt', cbtBreakdown, 'No CBT/BA scores yet')}
            ${renderModalityCard('IPT', modalityBreakdown.ipt_sessions || 0, 'ipt', iptBreakdown, 'No IPT scores yet')}
          </div>
        </section>
      </div>
      <section style="margin-top:1.75rem">
        <h2>Evaluated Sessions</h2>
        ${sessionsTableHtml}
      </section>
      ${inspectDrawerHtml}`;
  }

  function clinicianMonitoringPage() {
    if (getUser()?.role !== 'clinician') {
      return head('Model monitoring', 'Sign in with a clinician account.') + link('Sign in', 'signin');
    }

    const viewTabsHtml = `<div class="sub-tabs mon-view-tabs" role="tablist" aria-label="Model monitoring views">
      <button type="button" role="tab" aria-selected="${activeMonitoringView === 'live'}" class="sub-tab${activeMonitoringView === 'live' ? ' active' : ''}" data-handoff="monitoring-view" data-view="live">Live Session Oversight</button>
      <button type="button" role="tab" aria-selected="${activeMonitoringView === 'rubrics'}" class="sub-tab${activeMonitoringView === 'rubrics' ? ' active' : ''}" data-handoff="monitoring-view" data-view="rubrics">Clinical Rubric Evaluation</button>
    </div>`;

    if (activeMonitoringView === 'rubrics') {
      stopMonitoringPoll();
      return head('Model monitoring', 'Oversee live sessions and review weekly clinical rubric evaluations.') +
        viewTabsHtml +
        renderRubricMonitoringContent();
    }

    stopRubricPoll();
    if (!monitoringData && !monitoringLoading) {
      loadMonitoring();
    }
    startMonitoringPoll();

    if (!monitoringData) {
      return head('Model monitoring', 'Loading live sessions and AI reasoning traces…') + viewTabsHtml;
    }

    const summary = monitoringData.summary || {};
    const allPatients = monitoringData.patients || [];
    const filteredPatients = allPatients.filter(patient => {
      if (monitoringFilter === 'live') return patient.has_active_session || patient.has_clinician_intervention;
      if (monitoringFilter === 'severe') return patient.severity === 'severe' || (patient.open_safety_flags || []).length > 0;
      return true;
    });

    const patientCards = filteredPatients.length
      ? filteredPatients.map(patient => {
          const initial = (patient.name || 'P').trim().charAt(0).toUpperCase();
          const sessions = patient.sessions || [];
          const selectedTab = openMonitoringTabs[patient.id] || null;
          const openDetail = selectedTab ? monitoringSessionCache[`${selectedTab.kind}:${selectedTab.id}`] : null;
          const flagBanner = (patient.open_safety_flags || []).length
            ? `<div class="note mon-safety-banner"><strong>Open safety alert:</strong> ${patient.open_safety_flags.map(flag => `${escapeText(flag.source)}${flag.detail ? ` (${escapeText(flag.detail)})` : ''}`).join(' · ')}</div>`
            : '';

          const sessionTabsHtml = sessions.length
            ? `<div class="mon-session-tabs" role="tablist" aria-label="Sessions for ${escapeText(patient.name)}">
                ${sessions.map(session => {
                  const isOpen = selectedTab && selectedTab.kind === session.kind && selectedTab.id === session.id;
                  const statusClass = session.clinician_intervening
                    ? 'intervening'
                    : session.severity === 'severe'
                      ? 'severe'
                      : session.is_live
                        ? 'live'
                        : 'done';
                  return `<button type="button" role="tab" aria-selected="${isOpen}" class="mon-session-tab ${statusClass}${isOpen ? ' active' : ''}" data-handoff="monitoring-tab" data-patient-id="${escapeText(patient.id)}" data-kind="${escapeText(session.kind)}" data-id="${escapeText(session.id)}">
                    <span class="mon-tab-dot" aria-hidden="true"></span>
                    <span>${escapeText(session.label)}</span>
                    <small>${session.clinician_intervening ? 'Clinician active' : escapeText(formatStateLabel(session.state))} · ${escapeText(session.message_count)} msgs</small>
                  </button>`;
                }).join('')}
              </div>`
            : '<p class="quiet-footnote">No assessment or therapy sessions started yet.</p>';

          const panelHtml = selectedTab
            ? (openDetail
                ? renderMonitoringSessionPanel(patient.id, openDetail)
                : '<div class="mon-session-panel"><p class="quiet-footnote">Loading session reasoning &amp; conversation…</p></div>')
            : '';

          return `<section class="surface mon-patient-card${patient.severity === 'severe' ? ' severe' : ''}">
            <div class="mon-patient-head">
              <div class="mon-patient-identity">
                <span class="clin-avatar" aria-hidden="true">${escapeText(initial)}</span>
                <div>
                  <h2>${escapeText(patient.name)}</h2>
                  <small>${escapeText(patient.email)}${patient.age ? ` · Age ${escapeText(patient.age)}` : ''}${typeof patient.latest_core_score === 'number' ? ` · CORE-10: ${escapeText(patient.latest_core_score)}/40` : ''}</small>
                </div>
              </div>
              <div class="clin-badges">
                ${patient.has_clinician_intervention ? '<span class="clin-pill intervening">Clinician active</span>' : ''}
                ${patient.severity === 'severe' ? '<span class="clin-pill warn">Severe / Safety alert</span>' : patient.severity === 'moderate' ? '<span class="clin-pill">Needs attention</span>' : ''}
                ${patient.has_active_session ? '<span class="clin-pill live">Live session</span>' : ''}
                <button type="button" class="button secondary" data-handoff="case" data-id="${escapeText(patient.id)}">Open record</button>
              </div>
            </div>
            ${flagBanner}
            ${sessionTabsHtml}
            ${panelHtml}
          </section>`;
        }).join('')
      : `<section class="surface"><p>No assigned patients match this filter right now.</p></section>`;

    return head('Model monitoring', 'Inspect live AI reasoning before each response across assigned patient sessions, and intervene directly when needed.') +
      viewTabsHtml +
      `<div class="mon-toolbar">
        <div class="mon-live-pill"><span class="mon-live-dot" aria-hidden="true"></span><span>Live updates · every 2.5s</span></div>
        <div class="clin-badges">
          <span class="clin-pill">${escapeText(summary.total_patients || 0)} patients</span>
          <span class="clin-pill live">${escapeText(summary.live_sessions || 0)} live</span>
          <span class="clin-pill${(summary.severe_alerts || 0) > 0 ? ' warn' : ''}">${escapeText(summary.severe_alerts || 0)} severe alerts</span>
          <span class="clin-pill${(summary.active_interventions || 0) > 0 ? ' intervening' : ''}">${escapeText(summary.active_interventions || 0)} active interventions</span>
          <button type="button" class="button secondary" data-handoff="monitoring-refresh">Refresh now</button>
        </div>
      </div>
      <div class="sub-tabs" role="tablist" aria-label="Filter monitored patients">
        <button type="button" role="tab" class="sub-tab${monitoringFilter === 'all' ? ' active' : ''}" data-handoff="monitoring-filter" data-filter="all">All patients</button>
        <button type="button" role="tab" class="sub-tab${monitoringFilter === 'live' ? ' active' : ''}" data-handoff="monitoring-filter" data-filter="live">Live sessions</button>
        <button type="button" role="tab" class="sub-tab${monitoringFilter === 'severe' ? ' active' : ''}" data-handoff="monitoring-filter" data-filter="severe">Severe / Alerts</button>
      </div>
      <div class="stack">${patientCards}</div>`;
  }

  function assessmentPanel(patientId, assessment) {
    if (!assessment) return section('Assessment review', '<p>This patient has not completed an assessment yet.</p>');
    const handoff = assessment.handoff || {};
    const outcomeState = typeof assessment.outcome === 'string' ? assessment.outcome : (assessment.outcome?.state || '');
    const interpretation = assessment.clinician_interpretation ?? assessment.outcome?.interpretation ?? '';
    const infoRequest = assessment.info_request ?? assessment.outcome?.info_request ?? '';
    const label = handoff.assessment?.primary_label || assessment.label_display || outcomeState || 'Pending review';
    const messages = assessment.messages || assessment.transcript || [];
    const evidence = assessment.evidence || [];
    const evidenceBlock = evidence.length
      ? `<details><summary>Supporting evidence (${evidence.length})</summary><dl class="case-evidence">${evidence.map(evidenceItem => `<dt>${escapeText(evidenceItem.topic)} (${escapeText(evidenceItem.message_id)})</dt><dd>${escapeText(evidenceItem.quote)}</dd>`).join('')}</dl></details>`
      : '';
    const formatSpeakerLabel = speaker => {
      if (speaker === 'interviewer' || speaker === 'therapist') return 'Haven AI · Therapist';
      if (speaker === 'patient') return 'Patient';
      if (speaker === 'clinician') return 'Clinician';
      return speaker;
    };
    const transcript = messages.length
      ? `<details><summary>View assessment conversation (${messages.length} messages)</summary><dl class="case-evidence">${messages.map(message => `<dt>${escapeText(formatSpeakerLabel(message.speaker))}</dt><dd>${escapeText(message.text)}</dd>`).join('')}</dl></details>`
      : '';
    const outcomes = [
      ['provisional_confirmed', 'Confirm provisional assessment'],
      ['insufficient_evidence', 'Insufficient evidence'],
      ['out_of_scope', 'Refer / out of scope'],
      ['no_disorder', 'No supported condition'],
    ];
    if (outcomeState && !outcomes.some(([outcomeValue]) => outcomeValue === outcomeState)) {
      outcomes.push([outcomeState, outcomeState]);
    }
    return section('Assessment review',
      `<span class="badge">${escapeText(label)}</span>
      ${assessment.closing_text ? `<p>${escapeText(assessment.closing_text)}</p>` : ''}
      ${outcomeState || interpretation ? `<p class="note">Recorded review: ${escapeText(outcomeState)}${interpretation ? ' — ' + escapeText(interpretation) : ''}</p>` : ''}
      ${infoRequest ? `<p class="note">Follow-up requested: ${escapeText(infoRequest)}</p>` : ''}
      ${evidenceBlock}
      ${transcript}
      ${form('review-assessment',
        `<label class="field"><span>Clinical outcome</span><select name="outcome" required>
          <option value="">Choose an outcome</option>
          ${outcomes.map(([outcomeValue, outcomeLabel]) => `<option value="${escapeText(outcomeValue)}"${outcomeValue === outcomeState ? ' selected' : ''}>${escapeText(outcomeLabel)}</option>`).join('')}
        </select></label>
        ${field('Clinical interpretation / rationale', 'interpretation', interpretation, 4000, false)}
        ${submit('Save assessment review')}`, `data-aid="${escapeText(assessment.id)}"`)}
      ${form('request-information',
        field('Request additional information from patient', 'note', '', 2000) + submit('Send follow-up note'),
        `data-aid="${escapeText(assessment.id)}"`)}`);
  }

  function planPanel(patientId, plan) {
    if (!plan || plan.status === 'none') {
      return section('Treatment plan review', '<p>No treatment plan generated yet.</p>');
    }
    const planData = plan.plan;
    const rawText = plan.raw_text || plan.summary || 'Plan text unavailable.';
    if (plan.status === 'generating' || plan.status === 'failed' || !planData) {
      return section('Treatment plan review',
        `<span class="badge">Status: ${escapeText(plan.status)}</span>
        <p>${plan.status === 'generating' ? 'The treatment plan is still being generated.' : 'Structured plan details are unavailable yet.'}</p>
        ${plan.raw_text ? `<pre class="plan-raw">${escapeText(rawText)}</pre>` : ''}`);
    }

    const weeks = Array.isArray(planData.weeks) ? planData.weeks : [];
    const nextSteps = Array.isArray(planData.next_steps) ? planData.next_steps : [];
    const objectives = Array.isArray(planData.objectives) ? planData.objectives : [];
    const header = planData.header || {};
    const diagnosis = planData.diagnosis || header.diagnosis || '';
    const hasStructured = Boolean(diagnosis || planData.problem || planData.goal || objectives.length || weeks.length || nextSteps.length || planData.safety || planData.gaps || planData.monitoring || planData.references);
    const activeView = hasStructured ? planViewMode : 'full';
    const decisionState = plan.decision?.state || (plan.status === 'approved' ? 'approved' : plan.status === 'returned' ? 'returned' : 'pending');
    const statusLabel = { approved: 'Approved', returned: 'Returned', pending: 'Pending decision' }[decisionState] || plan.status;
    const statusSubtitle = { approved: 'Shared with patient', returned: 'Returned for revision', pending: 'Awaiting clinician review' }[decisionState] || 'Draft plan';

    const metadataItems = [
      header.client_name && header.client_name !== 'N/A' ? `<span><strong>Client:</strong> ${escapeText(header.client_name)}</span>` : '',
      header.age && header.age !== 'N/A' ? `<span><strong>Age:</strong> ${escapeText(header.age)}</span>` : '',
      header.date && header.date !== 'N/A' ? `<span><strong>Date:</strong> ${escapeText(header.date)}</span>` : '',
    ].filter(Boolean).join('');

    const overviewCard = (diagnosis || metadataItems || planData.problem || planData.goal)
      ? `<div class="plan-card sage stack">
          <div><span class="badge">AI-generated · Provisional</span></div>
          ${diagnosis ? `<div><p class="plan-eyebrow">Diagnosis</p><p><strong>${escapeText(diagnosis)}</strong></p></div>` : ''}
          ${metadataItems ? `<div class="plan-meta">${metadataItems}</div>` : ''}
          ${planData.problem ? `<div><p class="plan-eyebrow">Problem</p><p>${escapeText(planData.problem)}</p></div>` : ''}
          ${planData.goal ? `<div><p class="plan-eyebrow">Goal</p><p>${escapeText(planData.goal)}</p></div>` : ''}
        </div>`
      : '';

    const objectiveCards = objectives.map(objective => {
      const interventions = Array.isArray(objective.interventions) ? objective.interventions.filter(Boolean) : [];
      return `<div class="plan-card stack">
        <div class="plan-obj-head">
          <span class="plan-obj-num">${escapeText(objective.n)}</span>
          <div><h3>Objective ${escapeText(objective.n)}</h3><p class="plan-obj-title">${escapeText(objective.title || '')}</p></div>
        </div>
        ${interventions.length ? `<div><p class="plan-eyebrow">Interventions</p><div class="plan-chips">${interventions.map(intervention => `<span class="plan-chip">${escapeText(intervention)}</span>`).join('')}</div></div>` : ''}
      </div>`;
    }).join('');

    const shownWeeks = showAllPlanWeeks ? weeks : weeks.slice(0, 4);
    const timelineCard = weeks.length
      ? `<div class="plan-card stack">
          <h3>Timeline · ${weeks.length} sessions</h3>
          <div class="plan-timeline">${shownWeeks.map(weekEntry => `
            <div class="plan-tl-row">
              <span class="plan-tl-num">${escapeText(weekEntry.week)}</span>
              <div>
                <div class="plan-tl-head"><strong>${escapeText(weekEntry.focus || `Session ${weekEntry.session || weekEntry.week}`)}</strong></div>
                <p class="plan-tl-meta">Week ${escapeText(weekEntry.week)}${weekEntry.session && weekEntry.session !== weekEntry.week ? ` · Session ${escapeText(weekEntry.session)}` : ''}</p>
                ${weekEntry.summary ? `<p class="plan-tl-summary">${escapeText(weekEntry.summary)}</p>` : ''}
                ${weekEntry.homework ? `<div class="plan-tl-hw"><strong>Homework:</strong> ${escapeText(weekEntry.homework)}</div>` : ''}
              </div>
            </div>`).join('')}</div>
          ${weeks.length > 4 ? `<div><button class="button secondary" type="button" data-handoff="toggle-plan-weeks">${showAllPlanWeeks ? 'Show fewer ↑' : `Show all ${weeks.length} sessions ↓`}</button></div>` : ''}
        </div>`
      : nextSteps.length
        ? `<div class="plan-card stack">
            <h3>Next-steps &amp; review plan</h3>
            <div class="plan-timeline">${nextSteps.map((step, index) => `
              <div class="plan-tl-row">
                <span class="plan-tl-num">${index + 1}</span>
                <div>
                  ${step.phase ? `<div class="plan-tl-head"><strong>${escapeText(step.phase)}</strong></div>` : ''}
                  <p class="plan-tl-summary">${escapeText(step.text)}</p>
                </div>
              </div>`).join('')}</div>
          </div>`
        : '';

    const safetyCard = planData.safety
      ? `<div class="plan-card warm stack"><p class="plan-eyebrow">Safety &amp; escalation</p><p>${escapeText(planData.safety)}</p></div>`
      : '';

    const notesParts = [
      planData.gaps ? `<div><p class="plan-eyebrow">Clinical information gaps</p><p>${escapeText(planData.gaps)}</p></div>` : '',
      planData.monitoring ? `<div><p class="plan-eyebrow">Monitoring &amp; reassessment</p><p>${escapeText(planData.monitoring)}</p></div>` : '',
      planData.references ? `<div><p class="plan-eyebrow">Evidence references</p><p>${escapeText(planData.references)}</p></div>` : '',
    ].filter(Boolean).join('');
    const detailsCard = notesParts
      ? `<details class="plan-card plan-details"><summary>Gaps · Monitoring · References</summary><div class="stack">${notesParts}</div></details>`
      : '';

    const body = activeView === 'summary'
      ? `<div class="stack">${overviewCard}${objectiveCards}${timelineCard}${safetyCard}${detailsCard}</div>`
      : `<pre class="plan-raw">${escapeText(rawText)}</pre>`;

    return section('Treatment plan review',
      `<div class="metric-grid">
        <div class="review-metric"><span>AI proposal</span><strong>${weeks.length ? `${weeks.length} weeks` : nextSteps.length ? `${nextSteps.length} next steps` : 'Draft'}</strong><small>${!weeks.length && nextSteps.length ? 'Next-steps & review pathway' : (plan.mode ? `Mode: ${escapeText(plan.mode)}` : 'Provisional draft')}</small></div>
        <div class="review-metric neutral"><span>Review status</span><strong>${escapeText(statusLabel)}</strong><small>${escapeText(statusSubtitle)}</small></div>
      </div>
      <div class="filter-group" role="tablist" aria-label="Treatment plan view">
        <button type="button" role="tab" data-handoff="plan-view" data-mode="summary" aria-pressed="${activeView === 'summary'}"${hasStructured ? '' : ' disabled'}>AI plan summary</button>
        <button type="button" role="tab" data-handoff="plan-view" data-mode="full" aria-pressed="${activeView === 'full'}">Full raw plan</button>
      </div>
      ${body}
      ${plan.rationale ? `<p class="note">Last decision rationale: ${escapeText(plan.rationale)}</p>` : ''}
      ${form('review-plan',
        field('Decision rationale', 'rationale', plan.rationale || '', 2000, true) +
        `<div class="button-row">
          ${submit('Approve plan', 'approved')}
          <button class="button secondary" type="submit" name="decision" value="returned">Return for revision</button>
        </div>`, `data-pid="${escapeText(patientId)}"`)}`);
  }

  function progressPanel(patientId, progress) {
    const checkins = progress?.checkins || [];
    const sessions = progress?.sessions || [];
    const decisions = progress?.decisions || [];
    const flags = progress?.safety_flags || [];

    const checkinRows = checkins.length
      ? checkins.map(checkin => {
          const band = coreBand(checkin.score);
          return `<div class="clin-checkin-row">
            <div>
              <strong>CORE-10 Check-in</strong>
              <small>${formatDate(checkin.created_at)}</small>
            </div>
            <span class="clin-score-pill">${escapeText(checkin.score)} / 40${band ? ` · ${escapeText(band)}` : ''}</span>
          </div>`;
        }).join('')
      : '<p style="font-size:.9rem;color:var(--muted)">No weekly check-ins recorded yet.</p>';

    const sessionRows = sessions.length
      ? `<div class="stack" style="margin-top:1.15rem">
          <h3>Therapy sessions</h3>
          <div class="clin-patient-list">${sessions.map(session => {
            const sessionId = session.session_id || session.id;
            const isOpen = openSessionId === sessionId;
            const fullSession = sessionCache[sessionId];
            const detailHtml = isOpen
              ? (fullSession
                  ? `<div class="clin-session-detail stack">
                      ${fullSession.goal ? `<p><strong>Goal:</strong> ${escapeText(fullSession.goal)}</p>` : ''}
                      ${fullSession.delivered?.length ? `<p><strong>Interventions:</strong> ${escapeText(fullSession.delivered.join(', '))}</p>` : ''}
                      ${fullSession.updates?.homework?.length ? `<p><strong>Homework:</strong> ${escapeText(fullSession.updates.homework.join('; '))}</p>` : ''}
                      ${fullSession.feedback ? `<p><strong>Patient feedback:</strong> ${escapeText(fullSession.feedback.rating)}/5${fullSession.feedback.note ? ' — ' + escapeText(fullSession.feedback.note) : ''}</p>` : ''}
                      <div class="chat-history" style="max-height:360px;overflow-y:auto">
                        ${(fullSession.transcript || []).length
                          ? fullSession.transcript.map(message => `<div class="bubble ${message.speaker === 'patient' ? 'user' : message.speaker === 'clinician' ? 'clinician' : ''}"><strong>${message.speaker === 'patient' ? 'Patient' : message.speaker === 'clinician' ? 'Clinician' : 'Haven AI · Therapist'}</strong><p>${escapeText(message.text)}</p></div>`).join('')
                          : '<p>No messages recorded in this session.</p>'}
                      </div>
                    </div>`
                  : '<p class="quiet-footnote">Loading full session transcript…</p>')
              : '';
            return `<div class="clin-session-item">
              <div class="clin-checkin-row" style="border-bottom:0;padding:.4rem 0">
                <div>
                  <strong>Session ${escapeText(session.number)}</strong>
                  <small>${escapeText(session.state)}${session.feedback ? ` · Rating ${escapeText(session.feedback.rating)}/5` : ''}</small>
                </div>
                ${sessionId ? `<button type="button" class="button secondary" data-handoff="view-session" data-id="${escapeText(sessionId)}">${isOpen ? 'Hide transcript' : 'View full session'}</button>` : ''}
              </div>
              ${detailHtml}
            </div>`;
          }).join('')}</div>
        </div>`
      : '';
    const decisionList = decisions.length
      ? `<div class="stack" style="margin-top:1rem"><h3>Recorded progress reviews</h3><ol class="version-list">${decisions.map(decisionRecord => `<li><strong>${escapeText(decisionRecord.decision)}</strong>${decisionRecord.note ? ' — ' + escapeText(decisionRecord.note) : ''} (${formatDate(decisionRecord.created_at)})</li>`).join('')}</ol></div>`
      : '';
    const flagList = flags.length
      ? `<div class="stack" style="margin-top:1rem"><h3>Safety alerts</h3><ol class="version-list">${flags.map(flag => `<li><strong>${escapeText(flag.source)}</strong>${flag.detail ? ' (' + escapeText(flag.detail) + ')' : ''} · ${flag.handled ? 'Handled' : 'Open'} (${formatDate(flag.at)})</li>`).join('')}</ol></div>`
      : '';

    return `<div class="therapy-grid assess-grid">
      <section class="surface stack" style="padding:1.75rem">
        <h2>Weekly Check-ins &amp; Trend</h2>
        <div class="clin-checkin-list">${checkinRows}</div>
        ${checkins.length < 2 ? '<p class="quiet-footnote">Additional trend data will appear as weekly check-ins are completed.</p>' : ''}
        ${sessionRows}
        ${flagList}
        ${decisionList}
      </section>
      <section class="surface stack" style="padding:1.75rem">
        <h2>Record progress review</h2>
        ${form('review-progress',
          `<label class="field"><span>Progress decision</span><select name="decision" required>
            <option value="continue">Continue current plan</option>
            <option value="adjust">Recommend plan adjustment</option>
            <option value="followup">Schedule clinician follow-up</option>
          </select></label>
          <label class="field"><span>Progress note</span><textarea name="note" maxlength="1000" placeholder="Write clinical notes or plan adjustments..."></textarea></label>
          <button class="button btn-wide" type="submit">Record progress review</button>`, `data-pid="${escapeText(patientId)}"`)}
      </section>
    </div>`;
  }

  function linkedCasePage() {
    if (getUser()?.role !== 'clinician') {
      return head('Patient case', 'Sign in with a clinician account.') + link('Sign in', 'signin');
    }
    const patientId = selectedCaseId();
    if (!patientId) return head('Patient case', 'Select a patient from your review queue.') + link('Review queue', 'clinician');
    const cached = caseCache[patientId];
    if (!cached && !loading) {
      loadCase(patientId);
      return head('Patient case', 'Loading patient record…');
    }
    if (!cached) return head('Patient case', 'Loading…');
    const patient = cached.detail?.patient || {};
    const assessmentStatus = formatAssessmentStatus(cached.detail?.assessment_state || cached.detail?.assessment?.state || cached.assessment?.state);
    const planStatus = formatPlanStatus(cached.plan?.status);
    const activeBody = activeCaseTab === 'plan'
      ? planPanel(patientId, cached.plan)
      : activeCaseTab === 'progress'
        ? progressPanel(patientId, cached.progress)
        : assessmentPanel(patientId, cached.assessment);

    return `<a class="sc-breadcrumb" href="#clinician-patients">← Back to Assigned patients</a>
      <div class="clin-case-head">
        <div>
          <h1 style="margin:0">${escapeText(patient.name || 'Patient')}</h1>
          <p style="margin-top:.25rem;color:var(--muted)">${escapeText(patient.email || '')}${patient.age ? ` · Age ${patient.age}` : ''}</p>
        </div>
        <div class="clin-badges">
          <span class="clin-pill${assessmentStatus.warn ? ' warn' : ''}">${escapeText(assessmentStatus.label)}</span>
          <span class="clin-pill">${escapeText(planStatus)}</span>
        </div>
      </div>
      <div class="sub-tabs" role="tablist" aria-label="Patient record sections">
        <button type="button" role="tab" class="sub-tab${activeCaseTab === 'assessment' ? ' active' : ''}" data-handoff="case-tab" data-tab="assessment">Assessment</button>
        <button type="button" role="tab" class="sub-tab${activeCaseTab === 'plan' ? ' active' : ''}" data-handoff="case-tab" data-tab="plan">Treatment Plan</button>
        <button type="button" role="tab" class="sub-tab${activeCaseTab === 'progress' ? ' active' : ''}" data-handoff="case-tab" data-tab="progress">Progress &amp; Feedback</button>
      </div>
      <p id="handoff-status" class="note" tabindex="-1" hidden></p>
      ${activeBody}`;
  }

  function showStatus(message) {
    announce(message);
    render();
    const statusBox = document.querySelector('#handoff-status');
    if (statusBox) { statusBox.textContent = message; statusBox.hidden = false; statusBox.focus(); }
  }

  function attach() {
    document.addEventListener('click', async event => {
      const button = event.target.closest('[data-handoff]');
      if (!button) return;
      if (button.dataset.handoff === 'case') {
        const patientId = button.dataset.id;
        delete caseCache[patientId];
        planViewMode = 'summary';
        showAllPlanWeeks = false;
        activeCaseTab = 'assessment';
        go('clinician-linked-case?case=' + encodeURIComponent(patientId));
      } else if (button.dataset.handoff === 'case-tab') {
        activeCaseTab = button.dataset.tab || 'assessment';
        render();
      } else if (button.dataset.handoff === 'view-session') {
        const sessionId = button.dataset.id;
        if (openSessionId === sessionId) {
          openSessionId = null;
          render();
        } else {
          openSessionId = sessionId;
          render();
          if (!sessionCache[sessionId]) {
            try {
              sessionCache[sessionId] = await api(`/api/review/sessions/${encodeURIComponent(sessionId)}`);
            } catch (error) {
              announce(error.message);
            }
            render();
          }
        }
      } else if (button.dataset.handoff === 'plan-view') {
        planViewMode = button.dataset.mode === 'full' ? 'full' : 'summary';
        render();
      } else if (button.dataset.handoff === 'toggle-plan-weeks') {
        showAllPlanWeeks = !showAllPlanWeeks;
        render();
      } else if (button.dataset.handoff === 'handle-flag') {
        button.disabled = true;
        try {
          await api(`/api/review/safety/${encodeURIComponent(button.dataset.id)}/handled`, { method: 'POST' });
          queueData = null;
          await loadQueue();
          announce('Safety alert marked handled.');
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      } else if (button.dataset.handoff === 'monitoring-view') {
        activeMonitoringView = button.dataset.view === 'rubrics' ? 'rubrics' : 'live';
        if (activeMonitoringView === 'rubrics') {
          stopMonitoringPoll();
          rubricInspectEvaluation = null;
          render();
          await loadRubricMonitoring();
        } else {
          stopRubricPoll();
          rubricInspectEvaluation = null;
          render();
        }
      } else if (button.dataset.handoff === 'mon-filter') {
        rubricModalityFilter = button.dataset.val || 'all';
        await loadRubricMonitoring();
      } else if (button.dataset.handoff === 'run-batch') {
        button.disabled = true;
        try {
          const response = await api('/api/clinician/model-monitoring/run-batch', { method: 'POST' });
          announce(response.message || `Batch ${response.state || 'submitted'}.`);
          await loadRubricMonitoring();
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      } else if (button.dataset.handoff === 'inspect-eval') {
        try {
          rubricInspectEvaluation = await api(`/api/clinician/model-monitoring/sessions/${encodeURIComponent(button.dataset.id)}`);
          render();
        } catch (error) {
          announce(error.message);
        }
      } else if (button.dataset.handoff === 'close-inspect') {
        rubricInspectEvaluation = null;
        render();
      } else if (button.dataset.handoff === 'monitoring-filter') {
        monitoringFilter = button.dataset.filter || 'all';
        render();
      } else if (button.dataset.handoff === 'monitoring-refresh') {
        await loadMonitoring();
        showMonitoringRefreshNotice();
      } else if (button.dataset.handoff === 'monitoring-tab') {
        const patientId = button.dataset.patientId;
        const kind = button.dataset.kind;
        const sessionId = button.dataset.id;
        const currentTab = openMonitoringTabs[patientId];
        if (currentTab && currentTab.kind === kind && currentTab.id === sessionId) {
          delete openMonitoringTabs[patientId];
          monitoringSnapshot = buildMonitoringSnapshot();
          render();
        } else {
          openMonitoringTabs[patientId] = { kind, id: sessionId };
          render();
          try {
            const detail = await api(`/api/review/monitoring/sessions/${encodeURIComponent(kind)}/${encodeURIComponent(sessionId)}`);
            monitoringSessionCache[`${kind}:${sessionId}`] = detail;
            monitoringSnapshot = buildMonitoringSnapshot();
            renderWithPreservedMonitoringState();
          } catch (error) {
            announce(error.message);
          }
        }
      } else if (button.dataset.handoff === 'monitoring-intervene') {
        const kind = button.dataset.kind;
        const sessionId = button.dataset.id;
        button.disabled = true;
        try {
          const detail = await api(`/api/review/monitoring/sessions/${encodeURIComponent(kind)}/${encodeURIComponent(sessionId)}/intervene`, {
            method: 'POST',
            body: { message: '' },
          });
          monitoringSessionCache[`${kind}:${sessionId}`] = detail;
          await loadMonitoring({ silent: true });
          monitoringSnapshot = buildMonitoringSnapshot();
          announce('You have taken over this session. AI responses are paused.');
          renderWithPreservedMonitoringState();
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      } else if (button.dataset.handoff === 'monitoring-release') {
        const kind = button.dataset.kind;
        const sessionId = button.dataset.id;
        button.disabled = true;
        try {
          const detail = await api(`/api/review/monitoring/sessions/${encodeURIComponent(kind)}/${encodeURIComponent(sessionId)}/release`, {
            method: 'POST',
          });
          monitoringSessionCache[`${kind}:${sessionId}`] = detail;
          await loadMonitoring({ silent: true });
          monitoringSnapshot = buildMonitoringSnapshot();
          announce('Session handed back to the AI therapist.');
          renderWithPreservedMonitoringState();
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      } else if (button.dataset.handoff === 'monitoring-end') {
        const kind = button.dataset.kind;
        const sessionId = button.dataset.id;
        if (!window.confirm('End this session for the patient now? This cannot be undone.')) return;
        button.disabled = true;
        try {
          const detail = await api(`/api/review/monitoring/sessions/${encodeURIComponent(kind)}/${encodeURIComponent(sessionId)}/end`, {
            method: 'POST',
          });
          monitoringSessionCache[`${kind}:${sessionId}`] = detail;
          await loadMonitoring({ silent: true });
          monitoringSnapshot = buildMonitoringSnapshot();
          announce('Session ended.');
          renderWithPreservedMonitoringState();
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      }
    });

    window.addEventListener('hashchange', () => {
      if (!location.hash.startsWith('#clinician-monitoring')) {
        stopMonitoringPoll();
        stopRubricPoll();
        clearMonitoringRefreshTimer();
      }
    });

    document.addEventListener('submit', async event => {
      const formElement = event.target;
      const command = formElement.dataset.handoffForm;
      if (!command) return;
      event.preventDefault();
      const formData = new FormData(formElement);
      const getFieldValue = fieldName => String(formData.get(fieldName) ?? '').trim();
      const errorBox = formElement.querySelector('[data-handoff-error]');
      const button = event.submitter;
      if (button) button.disabled = true;
      if (errorBox) errorBox.hidden = true;
      try {
        if (command === 'monitoring-message') {
          const kind = formElement.dataset.kind;
          const sessionId = formElement.dataset.id;
          const text = getFieldValue('text');
          if (!text) return;
          const detail = await api(`/api/review/monitoring/sessions/${encodeURIComponent(kind)}/${encodeURIComponent(sessionId)}/message`, {
            method: 'POST',
            body: { text },
          });
          monitoringSessionCache[`${kind}:${sessionId}`] = detail;
          formElement.reset();
          await loadMonitoring({ silent: true });
          monitoringSnapshot = buildMonitoringSnapshot();
          announce('Message sent to patient.');
          renderWithPreservedMonitoringState();
          return;
        }
        const patientId = selectedCaseId();
        if (command === 'review-assessment') {
          await api(`/api/review/assessments/${encodeURIComponent(formElement.dataset.aid)}/outcome`, {
            method: 'POST',
            body: { outcome: getFieldValue('outcome'), interpretation: getFieldValue('interpretation') },
          });
        } else if (command === 'request-information') {
          await api(`/api/review/assessments/${encodeURIComponent(formElement.dataset.aid)}/request-info`, {
            method: 'POST',
            body: { note: getFieldValue('note') },
          });
        } else if (command === 'review-plan') {
          await api(`/api/review/patients/${encodeURIComponent(formElement.dataset.pid)}/plan/decision`, {
            method: 'POST',
            body: { decision: button?.value || 'approved', rationale: getFieldValue('rationale') },
          });
        } else if (command === 'review-progress') {
          await api(`/api/review/patients/${encodeURIComponent(formElement.dataset.pid)}/progress/decision`, {
            method: 'POST',
            body: { decision: getFieldValue('decision'), note: getFieldValue('note') },
          });
        }
        queueData = null;
        if (patientId) await loadCase(patientId);
        showStatus('Saved to patient record.');
      } catch (error) {
        if (errorBox) { errorBox.textContent = error.message; errorBox.hidden = false; }
      } finally {
        if (button) button.disabled = false;
      }
    });
  }

  return {
    attach,
    reset() {
      stopMonitoringPoll();
      stopRubricPoll();
      clearMonitoringRefreshTimer();
      queueData = null;
      patientsData = null;
      caseCache = {};
      sessionCache = {};
      monitoringData = null;
      monitoringFilter = 'all';
      openMonitoringTabs = {};
      monitoringSessionCache = {};
      monitoringSnapshot = '';
      activeMonitoringView = 'live';
      rubricMonitoringData = null;
      rubricModalityFilter = 'all';
      rubricInspectEvaluation = null;
      planViewMode = 'summary';
      showAllPlanWeeks = false;
    },
    pages: {
      clinician: clinicianQueuePage,
      'clinician-patients': clinicianPatientsPage,
      'clinician-monitoring': clinicianMonitoringPage,
      'clinician-linked-case': linkedCasePage,
    },
  };
}
