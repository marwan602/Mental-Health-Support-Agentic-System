import { api, formatDate } from './api.js';
import { getSelectedAvatar, renderSessionPortraitCard, syncTalkingAnimation, stopTalkingAnimation, hasSeenContext, isMessageRevealed } from './avatars.js';

const choices = ['Not at all', 'Only occasionally', 'Sometimes', 'Often', 'Most or all of the time'];

export function createJourney(ui) {
  const { head, link, escapeText, panel, go, render, announce, getUser, onAuthenticated, onSignedOut, openSession } = ui;

  let planData = null;
  let therapyOverview = null;
  let progressData = null;
  let core10Form = null;
  let coreAnswers = {};
  let talkMessages = null;
  let feedbackSessionId = null;
  let loading = null;
  let planTab = 'focus';
  let showAllWeeks = false;
  let preparationStep = 1;
  let roadmapOffset = null;

  const field = (title, name, { type = 'text', value = '', attributes = '' } = {}) =>
    `<label class="field"><span>${title}</span><input name="${name}" type="${type}" value="${escapeText(value)}" ${attributes}></label>`;
  const submit = (text, variant = '') => `<button class="button ${variant}" type="submit">${text}</button>`;
  const card = (title, content, classes = '') => `<section class="surface stack ${classes}"><h2>${title}</h2>${content}</section>`;
  const errorBox = '<p data-form-error role="alert" hidden></p>';

  async function ensure(key, loadData) {
    if (loading === key) return;
    loading = key;
    try {
      await loadData();
    } catch (error) {
      announce(error.message);
    } finally {
      if (loading === key) loading = null;
      render();
    }
  }

  function fail(form, message) {
    const target = form.querySelector('[data-form-error]');
    if (target) { target.textContent = message; target.hidden = false; }
  }

  function accountShell(title, subtitle, body) {
    return `<div class="account-grid">
      <section class="surface stack account-form">${head(title, subtitle)}${body}</section>
      <aside class="account-art"><img src="./haven-landscape.png" alt=""><div><h2>A little space for you.</h2><p>Take the next step at your own pace.</p></div></aside>
    </div>`;
  }

  function welcomePage() {
    if (getUser()) return accountPage();
    return accountShell('Welcome to Haven', 'Sign in to pick up where you left off, or create an account to begin.',
      `<div class="button-row">${link('Sign in', 'signin')}${link('Create an account', 'signup', true)}</div>`);
  }

  function passwordField() {
    return `<div class="password-field">${field('Password', 'password', { type: 'password', attributes: 'required autocomplete="current-password" placeholder="Enter your password"' })}<button type="button" class="button secondary" data-journey="show-password" aria-pressed="false">Show</button></div>`;
  }

  function signinPage() {
    if (getUser()) return accountPage();
    return accountShell('Welcome back.', 'Sign in with your Haven account (patient or clinician).', `
      <form class="stack" data-journey-form="signin">
        ${field('Email address', 'email', { type: 'email', attributes: 'required autocomplete="email" placeholder="you@example.com"' })}
        ${passwordField()}
        ${errorBox}
        ${submit('Sign in')}
      </form>
      <p>New here? <a href="#signup">Create a patient account</a>.</p>
      ${link('Back', 'welcome', true)}`);
  }

  function signupPage() {
    if (getUser()) return accountPage();
    return accountShell('Start with a little care.', 'Create your Haven patient account.', `
      <form class="stack" data-journey-form="signup">
        ${field('Full name', 'name', { attributes: 'required maxlength="100" autocomplete="name" placeholder="Your name"' })}
        ${field('Email address', 'email', { type: 'email', attributes: 'required maxlength="254" autocomplete="email" placeholder="you@example.com"' })}
        ${field('Age (18+)', 'age', { type: 'number', attributes: 'required min="18" max="130" placeholder="25"' })}
        ${passwordField()}
        <p class="workspace-note">At least 8 characters with uppercase, lowercase, and a number.</p>
        ${errorBox}
        ${submit('Create account')}
      </form>
      <p>Already have an account? <a href="#signin">Sign in</a>.</p>`);
  }

  function accountPage() {
    const user = getUser();
    if (!user) return signinPage();
    const roleLabel = user.role ? user.role[0].toUpperCase() + user.role.slice(1) : '';
    return accountShell('You’re signed in.', `${escapeText(user.name)} · ${escapeText(user.email)} (${escapeText(roleLabel)})`,
      `<div class="button-row">
        ${user.role === 'clinician' ? link('Open review queue', 'clinician') : link('Go to Home', 'home')}
        ${link('Profile & settings', user.role === 'clinician' ? 'clinician-profile' : 'profile', true)}
        <button class="button secondary" type="button" data-journey="signout">Sign out</button>
      </div>`);
  }

  function planPage() {
    if (!getUser()) return head('My treatment plan', 'Sign in to view your plan.') + link('Sign in', 'signin');
    if (!planData) {
      ensure('plan', async () => { planData = await api('/api/plan'); });
      return head('My treatment plan', 'Loading your treatment plan…');
    }
    const status = planData.status || 'none';
    if (status === 'none') {
      return head('My treatment plan', 'Complete your assessment first to generate a personalized plan.') +
        panel('No plan yet', 'Once your assessment is finished, your treatment plan will be generated here.', link('Open assessment', 'assessment'));
    }
    if (status === 'none' || !planData.plan) {
      return head('Therapy', 'A planned session, your personal roadmap, or a little support in between.') +
        `<div class="sub-tabs" role="tablist" aria-label="Therapy sections">
          <a class="sub-tab" href="#sessions">Sessions</a>
          <a class="sub-tab active" href="#plan">My Plan</a>
        </div>
        <section class="surface stack" style="padding:2rem;max-width:640px">
          <div><span class="h-rm-status">No plan yet</span></div>
          <h2>My Plan</h2>
          <p>Your session count, goals, and roadmap will appear here once your assessment is complete and your plan is ready.</p>
          <div class="button-row">${link('Go to Assessment', 'assessment', true)}</div>
        </section>`;
    }
    if (status === 'generating') {
      const steps = [
        ['Reading what you shared', 'Your own words, nothing added'],
        ['Checking care guidelines', 'Evidence-based approaches'],
        ['Drafting your sessions', 'Goals, weekly focus and small practices'],
        ['Ready for you', 'A clinician reviews it before it’s final'],
      ];
      setTimeout(() => {
        preparationStep = Math.min(3, preparationStep + 1);
        planData = null;
        if (location.hash.startsWith('#plan')) render();
      }, 2500);
      return head('Shaping your plan', 'This usually takes a moment. You can leave and we’ll keep it ready for you.') +
        `<div class="stack">
          <section class="surface stack" role="status" aria-live="polite">
            <div class="plan-prep-list">${steps.map(([stepTitle, stepDescription], stepIndex) => `
              <div class="plan-prep-row${stepIndex > preparationStep ? ' dim' : ''}">
                <span class="plan-prep-mark${stepIndex < preparationStep ? ' done' : ''}">${stepIndex < preparationStep ? '✓' : stepIndex + 1}</span>
                <div><h3>${stepTitle}</h3><small>${stepDescription}</small></div>
              </div>`).join('')}</div>
          </section>
          <div class="button-row">${link('Go to Home while I wait', 'home', true)}</div>
        </div>`;
    }
    if (status === 'failed') {
      return head('Treatment plan unavailable', 'Plan generation hit an error.') +
        panel('Couldn’t generate plan', escapeText(planData.error || 'Please try again.'),
          '<button type="button" class="button" data-journey="retry-plan">Retry plan generation</button>');
    }
    preparationStep = 1;
    const plan = planData.plan || {};
    const weeks = Array.isArray(plan.weeks) ? plan.weeks : [];
    const nextSteps = Array.isArray(plan.next_steps) ? plan.next_steps : [];
    const objectives = Array.isArray(plan.objectives) ? plan.objectives : [];
    const approved = status === 'approved' && planData.decision?.state !== 'pending';
    const returned = status === 'returned' || planData.decision?.state === 'returned';
    const isNextStepsOnly = !weeks.length && nextSteps.length > 0;
    const eyebrow = `${weeks.length ? `${weeks.length} sessions · ` : isNextStepsOnly ? 'Next-steps plan · ' : ''}${approved ? 'Reviewed plan' : 'Preliminary plan'}`;

    const banner = returned
      ? `<div class="plan-card warm stack"><p class="plan-eyebrow">Clinician revising plan</p><p>Your clinician is adjusting your plan. Sessions are paused until the updated version is approved.</p>${planData.decision?.rationale ? `<p><strong>Note:</strong> ${escapeText(planData.decision.rationale)}</p>` : ''}</div>`
      : (!approved ? '<div><span class="badge">Preliminary · a clinician reviews it before it’s final</span></div>' : '');

    const focusContent = objectives.length
      ? objectives.map(objective => {
          const interventions = Array.isArray(objective.interventions) ? objective.interventions.filter(Boolean) : [];
          return `<section class="surface stack">
            <div class="plan-obj-head">
              <span class="plan-obj-num">${escapeText(objective.n)}</span>
              <div><h3>Objective ${escapeText(objective.n)}</h3><p class="plan-obj-title">${escapeText(objective.title || objective)}</p></div>
            </div>
            ${interventions.length ? `<div><p class="plan-eyebrow">Interventions</p><div class="plan-chips">${interventions.map(intervention => `<span class="plan-chip">${escapeText(intervention)}</span>`).join('')}</div></div>` : ''}
          </section>`;
        }).join('')
      : card('Objectives', '<p>Your clinician will share detailed objectives once review is complete.</p>');

    const safetyPanel = plan.safety
      ? `<section class="surface warm-panel stack"><h2>Safety &amp; support</h2><p>${escapeText(plan.safety)}</p></section>`
      : '';

    const shownWeeks = showAllWeeks ? weeks : weeks.slice(0, 4);
    const sessionsContent = weeks.length
      ? `<section class="surface stack">
          <div class="plan-timeline"${returned ? ' style="opacity:.65"' : ''}>${shownWeeks.map((weekEntry, index) => `
            <div class="plan-tl-row">
              <span class="plan-tl-num">${escapeText(weekEntry.session || weekEntry.week)}</span>
              <div>
                <div class="plan-tl-head">
                  <strong>${escapeText(weekEntry.focus || `Session ${weekEntry.session || weekEntry.week}`)}</strong>
                  ${index === 0 && !returned ? '<span class="badge">Next</span>' : ''}
                </div>
                <p class="plan-tl-meta">Week ${escapeText(weekEntry.week)}</p>
                ${weekEntry.summary ? `<p class="plan-tl-summary">${escapeText(weekEntry.summary)}</p>` : ''}
                ${weekEntry.homework ? `<div class="plan-tl-hw"><strong>Homework:</strong> ${escapeText(weekEntry.homework)}</div>` : ''}
              </div>
            </div>`).join('')}</div>
          ${weeks.length > 4 ? `<div><button class="button secondary" type="button" data-journey="toggle-weeks">${showAllWeeks ? 'Show fewer ↑' : `Show weeks 5–${weeks.length} ↓`}</button></div>` : ''}
          <p class="workspace-note">Session names and homework come from your plan. Your clinician may adjust them after review.</p>
        </section>`
      : isNextStepsOnly
        ? `<section class="surface stack">
            <div class="plan-timeline"${returned ? ' style="opacity:.65"' : ''}>${nextSteps.map((step, index) => `
              <div class="plan-tl-row">
                <span class="plan-tl-num">${index + 1}</span>
                <div>
                  ${step.phase ? `<div class="plan-tl-head"><strong>${escapeText(step.phase)}</strong></div>` : ''}
                  <p class="plan-tl-summary">${escapeText(step.text)}</p>
                </div>
              </div>`).join('')}</div>
            <p class="workspace-note">${approved
              ? 'Your clinician approved this plan. You can begin your therapy sessions from the Therapy hub.'
              : 'Your clinician will confirm these next steps with you before weekly therapy sessions begin.'}</p>
          </section>`
        : card('Sessions', '<p>Your weekly session schedule will appear here once finalized.</p>');

    const therapySubTabs = active => `<div class="sub-tabs" role="tablist" aria-label="Therapy sections">
      <a class="sub-tab${active === 'sessions' ? ' active' : ''}" href="#sessions">Sessions</a>
      <a class="sub-tab${active === 'plan' ? ' active' : ''}" href="#plan">My Plan</a>
    </div>`;

    const softenGoal = text => String(text || '')
      .replace(/\s*\([^)]*(?:anhedonia|diagnostic|clarification|phq|dsm|icd|contingent|clinical)[^)]*\)/gi, '')
      .replace(/Resolve diagnostic uncertainty and establish safety\.?/gi, 'Create a steady, supportive foundation first')
      .replace(/Address core depressive symptoms\.?/gi, 'Work through low mood and unhelpful patterns gently')
      .replace(/\s{2,}/g, ' ')
      .trim();

    const cleanObjectives = objectives.length
      ? `<ul class="goal-checklist">${objectives.map(objective => `<li>${escapeText(softenGoal(objective.title || objective))}</li>`).join('')}</ul>`
      : '<ul class="goal-checklist"><li>Create a steady, supportive foundation first</li><li>Work through low mood and unhelpful patterns gently</li></ul>';

    const totalSessions = planData.total_sessions || weeks.length || 12;
    const doneSessions = planData.completed_sessions ?? (therapyOverview?.completed_sessions ?? (therapyOverview?.sessions || []).filter(session => session.state === 'complete').length);
    const planPercentage = Math.min(100, Math.round((doneSessions / Math.max(1, totalSessions)) * 100));
    const phaseOneEnd = Math.max(2, Math.round(totalSessions / 3));
    const phaseTwoEnd = Math.max(phaseOneEnd + 2, Math.round((totalSessions * 2) / 3));
    const rawGroupedPhases = Array.isArray(plan.grouped_phases) && plan.grouped_phases.length
      ? plan.grouped_phases
      : [
          { label: `Sessions 1–${phaseOneEnd}`, focus: 'Foundation & Grounding', summary: 'Building steady routines and practical coping tools.' },
          { label: `Sessions ${phaseOneEnd + 1}–${phaseTwoEnd}`, focus: 'Building Skills', summary: 'Working through unhelpful thought patterns and avoidance.' },
          { label: `Sessions ${phaseTwoEnd + 1}–${totalSessions}`, focus: 'Consolidation & Staying Well', summary: 'Strengthening habits and planning for lasting steadiness.' },
        ];

    // Parse start/end bounds for ALL phases so >12-session plans (4+ phases) are never truncated
    const phasesWithBounds = rawGroupedPhases.map((group, index) => {
      const numbers = String(group.label || '').match(/\d+/g);
      const start = group.start != null ? Number(group.start) : (numbers ? Number(numbers[0]) : (index === 0 ? 1 : index === 1 ? phaseOneEnd + 1 : phaseTwoEnd + 1));
      const end = group.end != null ? Number(group.end) : (numbers && numbers[1] ? Number(numbers[1]) : (numbers ? Number(numbers[0]) : (index === 0 ? phaseOneEnd : index === 1 ? phaseTwoEnd : totalSessions)));
      const span = Math.max(1, end - start + 1);
      const inPhaseDone = Math.max(0, Math.min(span, doneSessions - (start - 1)));
      const isDone = doneSessions >= end;
      const isCurrent = !isDone && doneSessions >= start - 1;
      const isNext = !isDone && !isCurrent && index > 0 && doneSessions < start - 1;
      return { ...group, phaseNumber: index + 1, start, end, span, inPhaseDone, isDone, isCurrent, isNext };
    });
    // Ensure at least one phase is marked current if not all sessions are done
    if (!phasesWithBounds.some(phase => phase.isCurrent) && doneSessions < totalSessions && phasesWithBounds.length) {
      const firstUndone = phasesWithBounds.find(phase => !phase.isDone) || phasesWithBounds[0];
      firstUndone.isCurrent = true;
    }

    const currentPhaseIdx = phasesWithBounds.findIndex(item => item.isCurrent);
    const pageSize = 3;
    const totalPages = Math.max(1, Math.ceil(phasesWithBounds.length / pageSize));
    if (roadmapOffset === null) {
      roadmapOffset = currentPhaseIdx >= 0 ? Math.floor(currentPhaseIdx / pageSize) : 0;
    }
    const pageIndex = Math.max(0, Math.min(totalPages - 1, roadmapOffset));
    roadmapOffset = pageIndex;
    const startIdx = pageIndex * pageSize;
    const visiblePhases = phasesWithBounds.slice(startIdx, startIdx + pageSize);
    const hasPrev = pageIndex > 0;
    const hasNext = pageIndex < totalPages - 1;
    const rangeLabel = visiblePhases.length === 1
      ? `Phase ${startIdx + 1} of ${phasesWithBounds.length}`
      : `Phases ${startIdx + 1}–${startIdx + visiblePhases.length} of ${phasesWithBounds.length}`;
    const navHtml = totalPages > 1
      ? `<div class="h-rm-nav" aria-label="Roadmap pages">
          <button type="button" class="h-rm-nav-btn" data-journey="roadmap-prev" aria-label="Previous phases"${hasPrev ? '' : ' disabled'}>‹</button>
          <span class="h-rm-nav-label">${rangeLabel}</span>
          <button type="button" class="h-rm-nav-btn" data-journey="roadmap-next" aria-label="Next phases"${hasNext ? '' : ' disabled'}>›</button>
        </div>`
      : '';

    const roadmapHtml = `<section class="surface stack" style="margin-top:1.25rem;padding:1.75rem">
      <div class="h-rm-head">
        <div>
          <h2>Session Roadmap</h2>
          <p style="font-size:.9rem;margin-top:.2rem">Your ${totalSessions}-session journey, broken into ${phasesWithBounds.length} steady phase${phasesWithBounds.length === 1 ? '' : 's'}.</p>
        </div>
        ${navHtml}
      </div>
      <div class="h-roadmap${hasPrev ? ' has-prev' : ''}${hasNext ? ' has-next' : ''}${visiblePhases.length === 1 ? ' is-single' : visiblePhases.length === 2 ? ' is-pair' : ''}"${totalPages === 1 && visiblePhases.length < 3 ? ` style="--rm-cols:${visiblePhases.length}"` : ''}>
        ${visiblePhases.map(phase => {
          const globalIdx = phase.phaseNumber - 1;
          const statusLabel = phase.isDone ? 'Completed' : phase.isCurrent ? 'Current phase' : (currentPhaseIdx >= 0 && globalIdx === currentPhaseIdx + 1 ? 'Up next' : 'Ahead');
          const phasePercentage = Math.min(100, Math.round((phase.inPhaseDone / phase.span) * 100));
          return `<div class="h-rm-col">
            <div class="h-rm-node-wrap">
              <span class="h-rm-node${phase.isCurrent || phase.isDone ? ' active' : ''}">${String(phase.phaseNumber).padStart(2, '0')}</span>
            </div>
            <article class="h-rm-card${phase.isCurrent ? ' active' : ''}">
              <div class="h-rm-pills">
                <span class="h-rm-range">${escapeText(phase.label)}</span>
                <span class="h-rm-status${phase.isCurrent ? ' active' : ''}">${statusLabel}</span>
              </div>
              <h3>${escapeText(phase.focus)}</h3>
              ${phase.summary ? `<p>${escapeText(phase.summary)}</p>` : ''}
              ${(phase.isCurrent || phase.isDone) ? `<div class="h-rm-prog"><span>${phase.inPhaseDone} of ${phase.span} complete</span><div class="progress-track"><div class="progress-fill" style="width:${phasePercentage}%"></div></div></div>` : ''}
            </article>
          </div>`;
        }).join('')}
      </div>
    </section>`;

    const goalCopy = softenGoal(plan.goal) || 'Build safety and steadiness while gradually easing low mood and daily stress.';

    return head('Therapy', 'A planned session, your personal roadmap, or a little support in between.') +
      therapySubTabs('plan') +
      `${banner}
      <div class="therapy-grid assess-grid">
        <section class="surface stack" style="padding:1.75rem">
          <p class="eyebrow-caps">Personal Roadmap</p>
          <h2 style="font-size:1.55rem">Main Goal</h2>
          <p style="font-size:1rem;color:var(--ink)">${escapeText(goalCopy)}</p>
          <hr class="soft-divider">
          <h3 style="font-size:1.05rem;font-family:var(--sans);font-weight:650">How we’ll get there</h3>
          ${cleanObjectives}
        </section>
        <section class="surface stack" style="padding:1.75rem">
          <h2>My Plan</h2>
          <p><strong>${doneSessions} of ${totalSessions} sessions completed</strong></p>
          <div class="progress-track"><div class="progress-fill" style="width:${planPercentage}%"></div></div>
          <p style="font-size:.9rem">${returned
            ? 'Your clinician is adjusting your plan. Sessions will resume once ready.'
            : 'Ready for weekly sessions at your own pace.'}</p>
          <div class="button-row" style="margin-top:auto;padding-top:.5rem">${!returned ? link('Open sessions →', 'sessions') : ''}${link('Back to Home', 'home', true)}</div>
        </section>
      </div>
      ${roadmapHtml}`;
  }

  function therapyHubPage() {
    if (!getUser()) return head('Therapy', 'Sign in to access therapy sessions.') + link('Sign in', 'signin');
    if (!therapyOverview) {
      ensure('therapy', async () => {
        const [overviewResponse, planResponse] = await Promise.all([api('/api/therapy'), api('/api/plan').catch(() => null)]);
        therapyOverview = overviewResponse;
        if (planResponse) planData = planResponse;
      });
      return head('Therapy', 'Loading your therapy hub…');
    }
    const nextSession = therapyOverview.next_session || {};
    const activeSessionId = therapyOverview.active_session_id;
    const pastSessions = therapyOverview.sessions || [];
    const failedSession = [...pastSessions].reverse().find(session => session.state === 'failed');

    let primaryControls = '';
    if (activeSessionId) {
      primaryControls = `<button type="button" class="button" data-journey="open-session" data-id="${escapeText(activeSessionId)}">Resume active session</button>`;
    } else if (failedSession) {
      primaryControls = `<button type="button" class="button" data-journey="open-session" data-id="${escapeText(failedSession.session_id)}">Open & retry Session ${failedSession.number}</button>`;
    } else if (nextSession.can_start) {
      primaryControls = `<button type="button" class="button" data-journey="start-session">Start Session ${nextSession.number}</button>`;
    } else {
      primaryControls = `<p>${escapeText(nextSession.reason_blocked || 'Complete your assessment and plan first.')}</p>${link('View my plan', 'plan', true)}`;
    }

    const historyRows = pastSessions.length
      ? pastSessions.map(session => `<div class="row-link">
          <span><strong>Session ${session.number}${session.patient_summary ? ' · ' + escapeText(session.patient_summary) : session.focus ? ' · ' + escapeText(session.focus) : ''}</strong><small>${escapeText(session.state)}${session.completed_at ? ' · ' + formatDate(session.completed_at) : ''}</small></span>
          <div class="button-row">
            <button type="button" class="button secondary" data-journey="open-session" data-id="${escapeText(session.session_id)}">Open</button>
            ${session.state === 'complete' ? `<button type="button" class="button secondary" data-journey="open-feedback" data-id="${escapeText(session.session_id)}">Feedback</button>` : ''}
          </div>
        </div>`).join('')
      : '<p>No sessions yet.</p>';

    const completedCount = therapyOverview.completed_sessions ?? pastSessions.filter(session => session.state === 'complete').length;
    const totalPlanned = therapyOverview.total_sessions || planData?.total_sessions || (planData?.plan?.weeks?.length) || 0;
    const hasActivePlan = Boolean((planData?.status === 'ready' || planData?.status === 'approved') && totalPlanned > 0);
    const hasAssessment = Boolean(planData?.gate?.allowed || planData?.status === 'generating' || planData?.status === 'ready' || planData?.status === 'approved' || planData?.status === 'returned');
    const completionPercentage = hasActivePlan ? Math.min(100, Math.round((completedCount / Math.max(1, totalPlanned)) * 100)) : 0;
    const focusGoals = (planData?.plan?.objectives || []).map(objective => objective.title).filter(Boolean).slice(0, 4);

    let primaryButtonHtml = primaryControls;
    if (nextSession.can_start && !activeSessionId && !failedSession) {
      primaryButtonHtml = `<button type="button" class="button btn-wide" data-journey="start-session">Start Session ${nextSession.number} →</button>`;
    }

    const weeklyCard = hasActivePlan
      ? `<section class="surface stack">
          <p class="eyebrow-caps">Once a week · AI Therapist</p>
          <h2>Your weekly session${nextSession.focus ? `: ${escapeText(nextSession.focus)}` : ''}</h2>
          <p>Session ${nextSession.number || completedCount + 1} of ${totalPlanned} · Work through your plan with your AI therapist, once a week.</p>
          ${primaryButtonHtml}
        </section>`
      : `<section class="surface stack">
          <p class="eyebrow-caps">Once a week · AI Therapist</p>
          <h2>Your weekly session</h2>
          ${hasAssessment
            ? `<p>Your plan is being prepared. Guided weekly sessions will open once it is ready.</p>
               <div class="button-row">${link('View assessment summary →', 'outcome', true)}</div>`
            : `<p>Complete your assessment first to unlock your personal plan and weekly sessions.</p>
               <div class="button-row">${link('Start assessment →', 'assessment')}</div>`}
        </section>`;

    const planSidebarCard = hasActivePlan
      ? `<section class="surface stack">
          <h2>My Plan</h2>
          <p><strong>${completedCount} of ${totalPlanned} sessions complete</strong></p>
          <div class="progress-track"><div class="progress-fill" style="width:${completionPercentage}%"></div></div>
          ${focusGoals.length ? `<p><strong>Current focus goals</strong></p><ul class="goal-checklist">${focusGoals.map(goal => `<li>${escapeText(goal)}</li>`).join('')}</ul>` : ''}
          <a class="text-link" href="#plan">View full plan →</a>
        </section>`
      : `<section class="surface stack">
          <div class="home-card-head">
            <h2>My Plan</h2>
            <span class="h-rm-status">${hasAssessment ? 'Preparing plan' : 'No plan yet'}</span>
          </div>
          <p style="font-size:.9rem">Your session count, goals, and roadmap will appear here once your assessment is complete and your plan is ready.</p>
          <div class="button-row">${link('Go to Assessment', 'assessment', true)}</div>
        </section>`;

    return head('Therapy', 'A planned session, your personal roadmap, or a little support in between.') +
      `<div class="sub-tabs" role="tablist" aria-label="Therapy sections">
        <a class="sub-tab active" href="#sessions">Sessions</a>
        <a class="sub-tab" href="#plan">My Plan</a>
      </div>
      <div class="therapy-grid">
        <div class="stack">
          ${weeklyCard}
          <section class="sage-tint-card stack">
            <p class="eyebrow-caps">Between sessions</p>
            <h2>You don’t have to carry it alone.</h2>
            <p>Talk about what’s on your mind, without starting a planned session.</p>
            ${link('Talk it through →', 'between', true)}
          </section>
          ${card('Session history', historyRows)}
        </div>
        <div class="stack">
          ${planSidebarCard}
        </div>
      </div>`;
  }

  function resultsPage() {
    if (!getUser()) return head('Progress', 'Sign in to view your progress.') + link('Sign in', 'signin');
    if (!progressData) {
      ensure('progress', async () => { progressData = await api('/api/progress'); });
      return head('Progress', 'Loading your progress…');
    }
    const totalWeeks = progressData.total_sessions || progressData.weeks_total || 0;
    const hasActivePlan = Boolean(progressData.has_plan && totalWeeks > 0);
    const doneSessions = progressData.completed_sessions ?? progressData.sessions_completed ?? 0;
    const remaining = Math.max(0, totalWeeks - doneSessions);
    const completionPercentage = hasActivePlan ? Math.min(100, Math.round((doneSessions / Math.max(1, totalWeeks)) * 100)) : 0;
    const checkinsCount = progressData.checkins_saved || 0;
    const weeklyTotal = progressData.weekly_total || 0;
    const doneThisWeek = Boolean(progressData.checkin_completed_this_week || progressData.days_until_next_checkin > 0);
    const nextCheckinLabel = progressData.next_checkin_label || 'Monday';
    const wellbeingPoints = Array.isArray(progressData.points) ? progressData.points : [];

    // Wellbeing over time SVG (upward = improvement; inverted CORE-10 level 0-100)
    const chartWidth = 540, chartHeight = 190, paddingLeft = 68, paddingRight = 24, paddingTop = 18, paddingBottom = 28;
    const plotWidth = chartWidth - paddingLeft - paddingRight, plotHeight = chartHeight - paddingTop - paddingBottom;
    const getYPosition = level => paddingTop + plotHeight - (Math.max(0, Math.min(100, level)) / 100) * plotHeight;
    let svgContent = '';
    if (wellbeingPoints.length >= 1) {
      const slotCount = Math.max(wellbeingPoints.length + 1, 6);
      const coordinates = wellbeingPoints.map((point, index) => [paddingLeft + (index / (slotCount - 1)) * plotWidth, getYPosition(point.level)]);
      const linePath = coordinates.map(([pointX, pointY], index) => `${index === 0 ? 'M' : 'L'}${pointX.toFixed(1)},${pointY.toFixed(1)}`).join(' ');
      const lastPoint = coordinates[coordinates.length - 1];
      const projectedX = paddingLeft + (Math.min(slotCount - 1, wellbeingPoints.length) / (slotCount - 1)) * plotWidth;
      const projectedY = Math.max(paddingTop + 12, lastPoint[1] - 14);
      const areaPath = `${linePath} L${lastPoint[0].toFixed(1)},${paddingTop + plotHeight} L${coordinates[0][0].toFixed(1)},${paddingTop + plotHeight} Z`;
      svgContent = `
        <path d="${areaPath}" fill="url(#sageGrad)" opacity="0.45"/>
        <path d="${linePath}" fill="none" stroke="#6F8A7B" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M${lastPoint[0].toFixed(1)},${lastPoint[1].toFixed(1)} L${projectedX.toFixed(1)},${projectedY.toFixed(1)}" fill="none" stroke="#8CA396" stroke-width="2" stroke-dasharray="4 5"/>
        ${coordinates.map(([pointX, pointY]) => `<circle cx="${pointX.toFixed(1)}" cy="${pointY.toFixed(1)}" r="4.5" fill="#6F8A7B"/>`).join('')}
        <circle cx="${projectedX.toFixed(1)}" cy="${projectedY.toFixed(1)}" r="4" fill="#FFFFFF" stroke="#8CA396" stroke-width="2"/>`;
    } else {
      const baselineY = getYPosition(45);
      svgContent = `
        <path d="M${paddingLeft},${baselineY} L${paddingLeft + plotWidth * 0.25},${baselineY}" fill="none" stroke="#6F8A7B" stroke-width="2.4"/>
        <path d="M${paddingLeft + plotWidth * 0.25},${baselineY} L${paddingLeft + plotWidth},${getYPosition(62)}" fill="none" stroke="#8CA396" stroke-width="2" stroke-dasharray="5 6"/>
        <circle cx="${paddingLeft + plotWidth * 0.25}" cy="${baselineY}" r="4.5" fill="#6F8A7B"/>`;
    }

    const weeklyRhythm = Array.isArray(progressData.weekly_rhythm) && progressData.weekly_rhythm.length === 7 ? progressData.weekly_rhythm : [0, 0, 0, 0, 0, 0, 0];
    const maxDailyMoments = Math.max(1, ...weeklyRhythm);
    const dayAbbreviations = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];
    const dayNames = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
    const peakDayIndex = weeklyRhythm.indexOf(Math.max(...weeklyRhythm));
    const rhythmMessage = weeklyTotal > 0
      ? `${weeklyTotal} moment${weeklyTotal === 1 ? '' : 's'} of care this week. ${dayNames[peakDayIndex]} held the most space.`
      : 'Complete a self-care practice, journal entry, or session to build your rhythm.';

    const checkinControl = doneThisWeek
      ? `<div class="done-banner"><strong>✓ Completed this week</strong><p style="font-size:.86rem;margin-top:.25rem">Next check-in available ${escapeText(nextCheckinLabel)}</p></div>`
      : `<a class="button btn-wide" href="#core10">Complete weekly check-in →</a><small style="color:var(--muted)">Available once per calendar week</small>`;

    const activeDaysThisWeek = weeklyRhythm.filter(momentCount => momentCount > 0).length;

    return head('Progress', 'A gentle look at your wellbeing, sessions, and weekly rhythm.') +
      `<div class="stat-grid">
        <section class="surface stat-card">
          <p class="eyebrow-caps">Sessions Completed</p>
          ${hasActivePlan
            ? `<strong class="stat-num">${doneSessions} of ${totalWeeks}</strong>
               <small>${remaining} session${remaining === 1 ? '' : 's'} remaining in your plan</small>
               <div class="progress-track"><div class="progress-fill" style="width:${completionPercentage}%"></div></div>`
            : `<strong class="stat-num">Not started</strong>
               <small>Available once your plan is ready</small>`}
        </section>
        <section class="surface stat-card">
          <p class="eyebrow-caps">Days Active</p>
          <strong class="stat-num">${activeDaysThisWeek} of 7</strong>
          <small>Active days this week</small>
          <div class="day-dots" aria-label="${activeDaysThisWeek} of 7 days active">${weeklyRhythm.map((momentCount, dayIndex) => `<span class="day-dot${momentCount > 0 ? ' active' : ''}" title="${dayNames[dayIndex]}"></span>`).join('')}</div>
        </section>
        <section class="surface stat-card">
          <p class="eyebrow-caps">Self-Care Moments</p>
          <strong class="stat-num">${weeklyTotal} this week</strong>
          <small>Active practices from your routine</small>
        </section>
      </div>
      <div class="therapy-grid" style="margin-top:1.25rem">
        <section class="surface stack">
          <div>
            <h2>Wellbeing over time</h2>
            <p style="font-size:.9rem">Higher reflects steadier mood and comfort.</p>
          </div>
          <svg viewBox="0 0 ${chartWidth} ${chartHeight}" width="100%" role="img" aria-label="Wellbeing over time chart">
            <defs><linearGradient id="sageGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#8CA396"/><stop offset="100%" stop-color="#EAF0E9" stop-opacity="0"/></linearGradient></defs>
            ${[['Steady', 85], ['Moderate', 50], ['Low', 15]].map(([levelLabel, levelValue]) => `
              <line x1="${paddingLeft}" y1="${getYPosition(levelValue)}" x2="${chartWidth - paddingRight}" y2="${getYPosition(levelValue)}" stroke="#E6E9E4" stroke-width="1"/>
              <text x="${paddingLeft - 8}" y="${getYPosition(levelValue) + 4}" text-anchor="end" fill="#636E67" font-size="11">${levelLabel}</text>`).join('')}
            ${svgContent}
          </svg>
          <small style="color:var(--muted)">${wellbeingPoints.length ? 'Weekly trend based on your check-ins' : 'Complete your first weekly check-in to start tracking your trend.'}</small>
        </section>
        <div class="stack">
          <section class="surface stack">
            <h2>Weekly Check-in</h2>
            <p>Track how things have been over the past week.</p>
            ${checkinControl}
          </section>
          <section class="surface stack">
            <div class="home-card-head"><h2>Your quiet rhythm</h2><span>This week</span></div>
            <div class="rhythm-bars">
              ${dayAbbreviations.map((dayLabel, dayIndex) => {
                const momentCount = weeklyRhythm[dayIndex];
                const barHeight = momentCount > 0 ? Math.max(18, Math.round((momentCount / maxDailyMoments) * 54)) : 10;
                return `<div class="rhythm-col" title="${dayNames[dayIndex]}: ${momentCount}"><span class="rhythm-bar${momentCount === 0 ? ' low' : ''}" style="height:${barHeight}px"></span><span>${dayLabel}</span></div>`;
              }).join('')}
            </div>
            <p class="rhythm-note">${rhythmMessage}</p>
          </section>
        </div>
      </div>`;
  }

  function feedbackPage() {
    const sessionId = feedbackSessionId || new URLSearchParams(location.hash.split('?')[1] ?? '').get('sid');
    if (!sessionId) return head('Session feedback', 'Select a completed session from Therapy.') + link('Open therapy hub', 'sessions');
    return head('Session feedback', 'Let us know how this session felt.') +
      `<form class="stack" data-journey-form="feedback" data-sid="${escapeText(sessionId)}">
        ${card('How helpful did this session feel? (1–5)',
          `<div class="rating-row">${[1, 2, 3, 4, 5].map(rating =>
            `<label><input type="radio" name="rating" value="${rating}" required><span>${rating}</span></label>`).join('')}</div>`)}
        ${card('Optional note', `<label class="field"><span>Anything you’d like to share?</span><textarea name="note" maxlength="1000"></textarea></label>${errorBox}
          <div class="button-row">${submit('Save feedback')}${link('Skip to Therapy', 'sessions', true)}</div>`)}
      </form>`;
  }

  function core10Page() {
    if (!getUser()) return head('Weekly Check-in', 'Sign in first.') + link('Sign in', 'signin');
    if (!core10Form) {
      ensure('core10', async () => { core10Form = await api('/api/checkins/core10'); });
      return head('Weekly Check-in', 'Loading questions…');
    }
    const items = core10Form.items || [];
    const fromSession = new URLSearchParams(location.hash.split('?')[1] ?? '').get('from') === 'session';
    return head('Weekly Check-in', 'Think about how you have felt over the past week.') +
      `<form class="stack" data-journey-form="core10">
        ${items.map((item, questionIndex) => `<fieldset class="surface choice-set core-item">
          <p><strong>${questionIndex + 1}. ${escapeText(item.text || item)}</strong></p>
          <div class="rating-row">${choices.map((choiceLabel, scoreValue) =>
            `<label><input type="radio" name="core${questionIndex}" value="${scoreValue}" ${coreAnswers[questionIndex] === scoreValue ? 'checked' : ''} required><span title="${escapeText(choiceLabel)}">${scoreValue}</span></label>`).join('')}</div>
        </fieldset>`).join('')}
        ${errorBox}
        <div class="button-row">${submit('Submit check-in')}${fromSession ? link('Skip check-in', 'sessions', true) : link('Back to Progress', 'results', true)}</div>
        <p style="font-size:.82rem;color:var(--muted);margin-top:.5rem">Based on the CORE-10 wellbeing measure.</p>
      </form>`;
  }

  function betweenPage() {
    const user = getUser();
    if (!user) return head('Between-session support', 'Sign in first.') + link('Sign in', 'signin');
    if (!talkMessages) {
      ensure('talk', async () => { talkMessages = (await api('/api/talk')).messages || []; });
      return head('Between-session support', 'Loading…');
    }
    const avatar = getSelectedAvatar(user);
    const seenBefore = hasSeenContext('talk');
    let tIdx = 0;
    const allKeys = [];
    const exchange = talkMessages.map(message => {
      if (message.speaker === 'patient') {
        return `<div class="bubble user"><strong>You</strong><p>${escapeText(message.text)}</p></div>`;
      }
      tIdx += 1;
      const msgKey = `talk:t:${tIdx}:${String(message.text || '').slice(0, 32)}`;
      allKeys.push(msgKey);
      const hideInitially = seenBefore && !isMessageRevealed(msgKey);
      return `<div class="bubble"><strong>${escapeText(avatar.name)}</strong><p data-reveal-key="${escapeText(msgKey)}">${hideInitially ? '' : escapeText(message.text)}</p></div>`;
    }).join('');
    const tMsgs = talkMessages.filter(m => m.speaker !== 'patient');
    const lastT = tMsgs[tMsgs.length - 1];
    queueMicrotask(() => {
      syncTalkingAnimation({
        contextKey: 'talk',
        allTherapistKeys: allKeys,
        messageKey: allKeys.length ? allKeys[allKeys.length - 1] : '',
        messageText: lastT?.text || '',
        isThinking: false,
        user,
      });
    });
    return head('Between-session support', 'A quick space to check in between planned sessions.') +
      `<div class="columns">
        <section class="surface stack">
          <div class="chat-history">${exchange || '<p>Send a message to start.</p>'}</div>
          <form class="composer" data-journey-form="talk">
            <label><span>Your message</span><input name="text" type="text" maxlength="2000" required placeholder="What’s on your mind?"></label>
            <button class="button" type="submit">Send</button>
          </form>
          ${errorBox}
        </section>
        <aside class="stack">
          ${renderSessionPortraitCard(user, {
            contextKey: 'talk',
            isThinking: false,
            switcherOpen: Boolean(window.__havenAvatarSwitcherOpen),
          })}
        </aside>
      </div>`;
  }

  function attach() {
    document.addEventListener('click', async event => {
      const button = event.target.closest('[data-journey]');
      if (!button) return;
      const kind = button.dataset.journey;
      if (kind === 'show-password') {
        const input = button.closest('.password-field')?.querySelector('input');
        if (input) {
          const show = input.type === 'password';
          input.type = show ? 'text' : 'password';
          button.textContent = show ? 'Hide' : 'Show';
        }
      } else if (kind === 'signout') {
        await api('/api/auth/logout', { method: 'POST' }).catch(() => {});
        onSignedOut();
      } else if (kind === 'retry-plan') {
        button.disabled = true;
        try {
          await api('/api/plan/generate', { method: 'POST' });
          planData = { status: 'generating' };
          render();
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      } else if (kind === 'start-session') {
        button.disabled = true;
        try {
          const createdSession = await api('/api/therapy/sessions', { method: 'POST' });
          therapyOverview = null;
          openSession(createdSession.session_id);
        } catch (error) {
          announce(error.message);
          render();
        } finally {
          button.disabled = false;
        }
      } else if (kind === 'open-session') {
        openSession(button.dataset.id);
      } else if (kind === 'open-feedback') {
        feedbackSessionId = button.dataset.id;
        go('feedback?sid=' + encodeURIComponent(button.dataset.id));
      } else if (kind === 'plan-tab') {
        planTab = button.dataset.tab === 'sessions' ? 'sessions' : 'focus';
        render();
      } else if (kind === 'toggle-weeks') {
        showAllWeeks = !showAllWeeks;
        render();
      } else if (kind === 'roadmap-prev') {
        roadmapOffset = Math.max(0, (roadmapOffset || 0) - 1);
        render();
      } else if (kind === 'roadmap-next') {
        roadmapOffset = (roadmapOffset || 0) + 1;
        render();
      }
    });

    document.addEventListener('submit', async event => {
      const form = event.target;
      const kind = form.dataset.journeyForm;
      if (!kind) return;
      event.preventDefault();
      const formData = new FormData(form);
      const getFieldValue = fieldName => String(formData.get(fieldName) ?? '').trim();
      const submitButton = event.submitter;
      if (submitButton) submitButton.disabled = true;
      try {
        if (kind === 'signin') {
          const response = await api('/api/auth/login', { method: 'POST', body: { email: getFieldValue('email'), password: getFieldValue('password') } });
          await onAuthenticated(response.user);
        } else if (kind === 'signup') {
          const response = await api('/api/auth/signup', {
            method: 'POST',
            body: { name: getFieldValue('name'), email: getFieldValue('email'), age: Number(getFieldValue('age')), password: getFieldValue('password') },
          });
          await onAuthenticated(response.user);
        } else if (kind === 'feedback') {
          await api(`/api/therapy/sessions/${encodeURIComponent(form.dataset.sid)}/feedback`, {
            method: 'POST',
            body: { rating: Number(getFieldValue('rating')), note: getFieldValue('note') },
          });
          const progressResponse = await api('/api/progress').catch(() => null);
          therapyOverview = null;
          progressData = progressResponse;
          planData = null;
          window.dispatchEvent(new CustomEvent('haven:data-changed'));
          announce('Feedback saved.');
          if (progressResponse && progressResponse.checkin_completed_this_week) {
            go('sessions');
          } else {
            go('core10?from=session');
          }
        } else if (kind === 'core10') {
          const answers = Array.from({ length: 10 }, (_, questionIndex) => Number(getFieldValue('core' + questionIndex)));
          await api('/api/checkins', { method: 'POST', body: { answers } });
          coreAnswers = {};
          progressData = null;
          window.dispatchEvent(new CustomEvent('haven:data-changed'));
          announce('Weekly check-in saved.');
          go('results');
        } else if (kind === 'talk') {
          stopTalkingAnimation({ isThinking: true, flush: true });
          await api('/api/talk', { method: 'POST', body: { text: getFieldValue('text') } });
          talkMessages = (await api('/api/talk')).messages || [];
          form.reset();
          render();
        }
      } catch (error) {
        fail(form, error.message);
      } finally {
        if (submitButton) submitButton.disabled = false;
      }
    });

    window.addEventListener('haven:data-changed', () => {
      progressData = null;
      therapyOverview = null;
      planData = null;
    });

    document.addEventListener('change', event => {
      const match = event.target.name?.match(/^core([0-9])$/);
      if (match) coreAnswers[Number(match[1])] = Number(event.target.value);
    });
  }

  return {
    attach,
    reset() { planData = null; therapyOverview = null; progressData = null; talkMessages = null; coreAnswers = {}; planTab = 'focus'; showAllWeeks = false; preparationStep = 1; roadmapOffset = null; },
    pages: {
      welcome: welcomePage,
      signin: signinPage,
      signup: signupPage,
      account: accountPage,
      plan: planPage,
      sessions: therapyHubPage,
      results: resultsPage,
      feedback: feedbackPage,
      core10: core10Page,
      between: betweenPage,
    },
  };
}
