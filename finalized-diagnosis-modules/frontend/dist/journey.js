import { api, formatDate } from './api.js';

const choices = ['Not at all', 'Only occasionally', 'Sometimes', 'Often', 'Most or all of the time'];

export function createJourney(ui) {
  const { head, link, escapeText: e, panel, go, render, announce, getUser, onAuthenticated, onSignedOut, openSession } = ui;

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
  let prepStep = 1;

  const field = (title, name, { type = 'text', value = '', attrs = '' } = {}) =>
    `<label class="field"><span>${title}</span><input name="${name}" type="${type}" value="${e(value)}" ${attrs}></label>`;
  const submit = (text, variant = '') => `<button class="button ${variant}" type="submit">${text}</button>`;
  const card = (title, content, classes = '') => `<section class="surface stack ${classes}"><h2>${title}</h2>${content}</section>`;
  const errorBox = '<p data-form-error role="alert" hidden></p>';

  async function ensure(key, fn) {
    if (loading === key) return;
    loading = key;
    try {
      await fn();
    } catch (err) {
      announce(err.message);
    } finally {
      if (loading === key) loading = null;
      render();
    }
  }

  function fail(form, msg) {
    const target = form.querySelector('[data-form-error]');
    if (target) { target.textContent = msg; target.hidden = false; }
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
    return `<div class="password-field">${field('Password', 'password', { type: 'password', attrs: 'required autocomplete="current-password" placeholder="Enter your password"' })}<button type="button" class="button secondary" data-journey="show-password" aria-pressed="false">Show</button></div>`;
  }

  function signinPage() {
    if (getUser()) return accountPage();
    return accountShell('Welcome back.', 'Sign in with your Haven account (patient or clinician).', `
      <form class="stack" data-journey-form="signin">
        ${field('Email address', 'email', { type: 'email', attrs: 'required autocomplete="email" placeholder="you@example.com"' })}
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
        ${field('Full name', 'name', { attrs: 'required maxlength="100" autocomplete="name" placeholder="Your name"' })}
        ${field('Email address', 'email', { type: 'email', attrs: 'required maxlength="254" autocomplete="email" placeholder="you@example.com"' })}
        ${field('Age (18+)', 'age', { type: 'number', attrs: 'required min="18" max="130" placeholder="25"' })}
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
    return accountShell('You’re signed in.', `${e(user.name)} · ${e(user.email)} (${e(user.role)})`,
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
        prepStep = Math.min(3, prepStep + 1);
        planData = null;
        if (location.hash.startsWith('#plan')) render();
      }, 2500);
      return head('Shaping your plan', 'This usually takes a moment. You can leave and we’ll keep it ready for you.') +
        `<div class="stack">
          <section class="surface stack" role="status" aria-live="polite">
            <div class="plan-prep-list">${steps.map(([t, d], i) => `
              <div class="plan-prep-row${i > prepStep ? ' dim' : ''}">
                <span class="plan-prep-mark${i < prepStep ? ' done' : ''}">${i < prepStep ? '✓' : i + 1}</span>
                <div><h3>${t}</h3><small>${d}</small></div>
              </div>`).join('')}</div>
          </section>
          <div class="button-row">${link('Go to Home while I wait', 'home', true)}</div>
        </div>`;
    }
    if (status === 'failed') {
      return head('Treatment plan unavailable', 'Plan generation hit an error.') +
        panel('Couldn’t generate plan', e(planData.error || 'Please try again.'),
          '<button type="button" class="button" data-journey="retry-plan">Retry plan generation</button>');
    }
    prepStep = 1;
    const p = planData.plan || {};
    const weeks = Array.isArray(p.weeks) ? p.weeks : [];
    const nextSteps = Array.isArray(p.next_steps) ? p.next_steps : [];
    const objectives = Array.isArray(p.objectives) ? p.objectives : [];
    const approved = status === 'approved' && planData.decision?.state !== 'pending';
    const returned = status === 'returned' || planData.decision?.state === 'returned';
    const isNextStepsOnly = !weeks.length && nextSteps.length > 0;
    const eyebrow = `${weeks.length ? `${weeks.length} sessions · ` : isNextStepsOnly ? 'Next-steps plan · ' : ''}${approved ? 'Reviewed plan' : 'Preliminary plan'}`;

    const banner = returned
      ? `<div class="plan-card warm stack"><p class="plan-eyebrow">Clinician revising plan</p><p>Your clinician is adjusting your plan. Sessions are paused until the updated version is approved.</p>${planData.decision?.rationale ? `<p><strong>Note:</strong> ${e(planData.decision.rationale)}</p>` : ''}</div>`
      : (!approved ? '<div><span class="badge">Preliminary · a clinician reviews it before it’s final</span></div>' : '');

    const focusContent = objectives.length
      ? objectives.map(o => {
          const interventions = Array.isArray(o.interventions) ? o.interventions.filter(Boolean) : [];
          return `<section class="surface stack">
            <div class="plan-obj-head">
              <span class="plan-obj-num">${e(o.n)}</span>
              <div><h3>Objective ${e(o.n)}</h3><p class="plan-obj-title">${e(o.title || o)}</p></div>
            </div>
            ${interventions.length ? `<div><p class="plan-eyebrow">Interventions</p><div class="plan-chips">${interventions.map(i => `<span class="plan-chip">${e(i)}</span>`).join('')}</div></div>` : ''}
          </section>`;
        }).join('')
      : card('Objectives', '<p>Your clinician will share detailed objectives once review is complete.</p>');

    const safetyPanel = p.safety
      ? `<section class="surface warm-panel stack"><h2>Safety &amp; support</h2><p>${e(p.safety)}</p></section>`
      : '';

    const shownWeeks = showAllWeeks ? weeks : weeks.slice(0, 4);
    const sessionsContent = weeks.length
      ? `<section class="surface stack">
          <div class="plan-timeline"${returned ? ' style="opacity:.65"' : ''}>${shownWeeks.map((w, idx) => `
            <div class="plan-tl-row">
              <span class="plan-tl-num">${e(w.session || w.week)}</span>
              <div>
                <div class="plan-tl-head">
                  <strong>${e(w.focus || `Session ${w.session || w.week}`)}</strong>
                  ${idx === 0 && !returned ? '<span class="badge">Next</span>' : ''}
                </div>
                <p class="plan-tl-meta">Week ${e(w.week)}</p>
                ${w.summary ? `<p class="plan-tl-summary">${e(w.summary)}</p>` : ''}
                ${w.homework ? `<div class="plan-tl-hw"><strong>Homework:</strong> ${e(w.homework)}</div>` : ''}
              </div>
            </div>`).join('')}</div>
          ${weeks.length > 4 ? `<div><button class="button secondary" type="button" data-journey="toggle-weeks">${showAllWeeks ? 'Show fewer ↑' : `Show weeks 5–${weeks.length} ↓`}</button></div>` : ''}
          <p class="workspace-note">Session names and homework come from your plan. Your clinician may adjust them after review.</p>
        </section>`
      : isNextStepsOnly
        ? `<section class="surface stack">
            <div class="plan-timeline"${returned ? ' style="opacity:.65"' : ''}>${nextSteps.map((s, idx) => `
              <div class="plan-tl-row">
                <span class="plan-tl-num">${idx + 1}</span>
                <div>
                  ${s.phase ? `<div class="plan-tl-head"><strong>${e(s.phase)}</strong></div>` : ''}
                  <p class="plan-tl-summary">${e(s.text)}</p>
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
      ? `<ul class="goal-checklist">${objectives.map(o => `<li>${e(softenGoal(o.title || o))}</li>`).join('')}</ul>`
      : '<ul class="goal-checklist"><li>Create a steady, supportive foundation first</li><li>Work through low mood and unhelpful patterns gently</li></ul>';

    const totalSessions = planData.total_sessions || weeks.length || 12;
    const doneSessions = planData.completed_sessions ?? (therapyOverview?.completed_sessions ?? (therapyOverview?.sessions || []).filter(s => s.state === 'complete').length);
    const planPct = Math.min(100, Math.round((doneSessions / Math.max(1, totalSessions)) * 100));
    const p1End = Math.max(2, Math.round(totalSessions / 3));
    const p2End = Math.max(p1End + 2, Math.round((totalSessions * 2) / 3));
    const rawGrouped = Array.isArray(p.grouped_phases) && p.grouped_phases.length
      ? p.grouped_phases
      : [
          { label: `Sessions 1–${p1End}`, focus: 'Foundation & Grounding', summary: 'Building steady routines and practical coping tools.' },
          { label: `Sessions ${p1End + 1}–${p2End}`, focus: 'Building Skills', summary: 'Working through unhelpful thought patterns and avoidance.' },
          { label: `Sessions ${p2End + 1}–${totalSessions}`, focus: 'Consolidation & Staying Well', summary: 'Strengthening habits and planning for lasting steadiness.' },
        ];

    // Parse start/end bounds for each phase so active phase and mini progress bar are computed dynamically
    const phasesWithBounds = rawGrouped.slice(0, 3).map((g, idx) => {
      const nums = String(g.label || '').match(/\d+/g);
      const start = nums ? Number(nums[0]) : (idx === 0 ? 1 : idx === 1 ? p1End + 1 : p2End + 1);
      const end = nums && nums[1] ? Number(nums[1]) : (nums ? Number(nums[0]) : (idx === 0 ? p1End : idx === 1 ? p2End : totalSessions));
      const span = Math.max(1, end - start + 1);
      const inPhaseDone = Math.max(0, Math.min(span, doneSessions - (start - 1)));
      const isDone = doneSessions >= end;
      const isCurrent = !isDone && doneSessions >= start - 1;
      const isNext = !isDone && !isCurrent && idx > 0 && doneSessions < start - 1;
      return { ...g, start, end, span, inPhaseDone, isDone, isCurrent, isNext };
    });
    // Ensure at least one phase is marked current if not all sessions are done
    if (!phasesWithBounds.some(ph => ph.isCurrent) && doneSessions < totalSessions && phasesWithBounds.length) {
      const firstUndone = phasesWithBounds.find(ph => !ph.isDone) || phasesWithBounds[0];
      firstUndone.isCurrent = true;
    }

    const roadmapHtml = `<section class="surface stack" style="margin-top:1.25rem;padding:1.75rem">
      <div>
        <h2>Session Roadmap</h2>
        <p style="font-size:.9rem;margin-top:.2rem">Your ${totalSessions}-session journey, broken into ${phasesWithBounds.length} steady phases.</p>
      </div>
      <div class="h-roadmap">
        ${phasesWithBounds.map((ph, idx) => {
          const statusLabel = ph.isDone ? 'Completed' : ph.isCurrent ? 'Current phase' : (idx === phasesWithBounds.findIndex(x => x.isCurrent) + 1 ? 'Up next' : 'Ahead');
          const phasePct = Math.min(100, Math.round((ph.inPhaseDone / ph.span) * 100));
          return `<div class="h-rm-col">
            <div class="h-rm-node-wrap">
              <span class="h-rm-node${ph.isCurrent || ph.isDone ? ' active' : ''}">${String(idx + 1).padStart(2, '0')}</span>
            </div>
            <article class="h-rm-card${ph.isCurrent ? ' active' : ''}">
              <div class="h-rm-pills">
                <span class="h-rm-range">${e(ph.label)}</span>
                <span class="h-rm-status${ph.isCurrent ? ' active' : ''}">${statusLabel}</span>
              </div>
              <h3>${e(ph.focus)}</h3>
              ${ph.summary ? `<p>${e(ph.summary)}</p>` : ''}
              ${(ph.isCurrent || ph.isDone) ? `<div class="h-rm-prog"><span>${ph.inPhaseDone} of ${ph.span} complete</span><div class="progress-track"><div class="progress-fill" style="width:${phasePct}%"></div></div></div>` : ''}
            </article>
          </div>`;
        }).join('')}
      </div>
    </section>`;

    const goalCopy = softenGoal(p.goal) || 'Build safety and steadiness while gradually easing low mood and daily stress.';

    return head('Therapy', 'A planned session, your personal roadmap, or a little support in between.') +
      therapySubTabs('plan') +
      `${banner}
      <div class="therapy-grid assess-grid">
        <section class="surface stack" style="padding:1.75rem">
          <p class="eyebrow-caps">Personal Roadmap</p>
          <h2 style="font-size:1.55rem">Main Goal</h2>
          <p style="font-size:1rem;color:var(--ink)">${e(goalCopy)}</p>
          <hr class="soft-divider">
          <h3 style="font-size:1.05rem;font-family:var(--sans);font-weight:650">How we’ll get there</h3>
          ${cleanObjectives}
        </section>
        <section class="surface stack" style="padding:1.75rem">
          <h2>My Plan</h2>
          <p><strong>${doneSessions} of ${totalSessions} sessions completed</strong></p>
          <div class="progress-track"><div class="progress-fill" style="width:${planPct}%"></div></div>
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
        const [ov, pl] = await Promise.all([api('/api/therapy'), api('/api/plan').catch(() => null)]);
        therapyOverview = ov;
        if (pl) planData = pl;
      });
      return head('Therapy', 'Loading your therapy hub…');
    }
    const next = therapyOverview.next_session || {};
    const activeId = therapyOverview.active_session_id;
    const past = therapyOverview.sessions || [];
    const failedSession = [...past].reverse().find(s => s.state === 'failed');

    let primaryControls = '';
    if (activeId) {
      primaryControls = `<button type="button" class="button" data-journey="open-session" data-id="${e(activeId)}">Resume active session</button>`;
    } else if (failedSession) {
      primaryControls = `<button type="button" class="button" data-journey="open-session" data-id="${e(failedSession.session_id)}">Open & retry Session ${failedSession.number}</button>`;
    } else if (next.can_start) {
      primaryControls = `<button type="button" class="button" data-journey="start-session">Start Session ${next.number}</button>`;
    } else {
      primaryControls = `<p>${e(next.reason_blocked || 'Complete your assessment and plan first.')}</p>${link('View my plan', 'plan', true)}`;
    }

    const historyRows = past.length
      ? past.map(s => `<div class="row-link">
          <span><strong>Session ${s.number}${s.focus ? ' · ' + e(s.focus) : ''}</strong><small>${e(s.state)}${s.completed_at ? ' · ' + formatDate(s.completed_at) : ''}</small></span>
          <div class="button-row">
            <button type="button" class="button secondary" data-journey="open-session" data-id="${e(s.session_id)}">Open</button>
            ${s.state === 'complete' ? `<button type="button" class="button secondary" data-journey="open-feedback" data-id="${e(s.session_id)}">Feedback</button>` : ''}
          </div>
        </div>`).join('')
      : '<p>No sessions yet.</p>';

    const completedCount = therapyOverview.completed_sessions ?? past.filter(s => s.state === 'complete').length;
    const totalPlanned = therapyOverview.total_sessions || planData?.total_sessions || (planData?.plan?.weeks?.length) || 0;
    const hasActivePlan = Boolean((planData?.status === 'ready' || planData?.status === 'approved') && totalPlanned > 0);
    const hasAssessment = Boolean(planData?.gate?.allowed || planData?.status === 'generating' || planData?.status === 'ready' || planData?.status === 'approved' || planData?.status === 'returned');
    const pct = hasActivePlan ? Math.min(100, Math.round((completedCount / Math.max(1, totalPlanned)) * 100)) : 0;
    const focusGoals = (planData?.plan?.objectives || []).map(o => o.title).filter(Boolean).slice(0, 4);

    let primaryBtn = primaryControls;
    if (next.can_start && !activeId && !failedSession) {
      primaryBtn = `<button type="button" class="button btn-wide" data-journey="start-session">Start Session ${next.number} →</button>`;
    }

    const weeklyCard = hasActivePlan
      ? `<section class="surface stack">
          <p class="eyebrow-caps">Once a week · AI Therapist</p>
          <h2>Your weekly session${next.focus ? `: ${e(next.focus)}` : ''}</h2>
          <p>Session ${next.number || completedCount + 1} of ${totalPlanned} · Work through your plan with your AI therapist, once a week.</p>
          ${primaryBtn}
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
          <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
          ${focusGoals.length ? `<p><strong>Current focus goals</strong></p><ul class="goal-checklist">${focusGoals.map(g => `<li>${e(g)}</li>`).join('')}</ul>` : ''}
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
    const pct = hasActivePlan ? Math.min(100, Math.round((doneSessions / Math.max(1, totalWeeks)) * 100)) : 0;
    const checkinsCount = progressData.checkins_saved || 0;
    const weeklyTotal = progressData.weekly_total || 0;
    const doneThisWeek = Boolean(progressData.checkin_completed_this_week || progressData.days_until_next_checkin > 0);
    const nextCheckinLabel = progressData.next_checkin_label || 'Monday';
    const pts = Array.isArray(progressData.points) ? progressData.points : [];

    // Wellbeing over time SVG (upward = improvement; inverted CORE-10 level 0-100)
    const W = 540, H = 190, padL = 68, padR = 24, padT = 18, padB = 28;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const yFor = lvl => padT + plotH - (Math.max(0, Math.min(100, lvl)) / 100) * plotH;
    let svgContent = '';
    if (pts.length >= 1) {
      const nSlots = Math.max(pts.length + 1, 6);
      const coords = pts.map((p, i) => [padL + (i / (nSlots - 1)) * plotW, yFor(p.level)]);
      const dLine = coords.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
      const last = coords[coords.length - 1];
      const nextX = padL + (Math.min(nSlots - 1, pts.length) / (nSlots - 1)) * plotW;
      const nextY = Math.max(padT + 12, last[1] - 14);
      const area = `${dLine} L${last[0].toFixed(1)},${padT + plotH} L${coords[0][0].toFixed(1)},${padT + plotH} Z`;
      svgContent = `
        <path d="${area}" fill="url(#sageGrad)" opacity="0.45"/>
        <path d="${dLine}" fill="none" stroke="#6F8A7B" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M${last[0].toFixed(1)},${last[1].toFixed(1)} L${nextX.toFixed(1)},${nextY.toFixed(1)}" fill="none" stroke="#8CA396" stroke-width="2" stroke-dasharray="4 5"/>
        ${coords.map(([x, y]) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="#6F8A7B"/>`).join('')}
        <circle cx="${nextX.toFixed(1)}" cy="${nextY.toFixed(1)}" r="4" fill="#FFFFFF" stroke="#8CA396" stroke-width="2"/>`;
    } else {
      const baseY = yFor(45);
      svgContent = `
        <path d="M${padL},${baseY} L${padL + plotW * 0.25},${baseY}" fill="none" stroke="#6F8A7B" stroke-width="2.4"/>
        <path d="M${padL + plotW * 0.25},${baseY} L${padL + plotW},${yFor(62)}" fill="none" stroke="#8CA396" stroke-width="2" stroke-dasharray="5 6"/>
        <circle cx="${padL + plotW * 0.25}" cy="${baseY}" r="4.5" fill="#6F8A7B"/>`;
    }

    const rawRhythm = Array.isArray(progressData.weekly_rhythm) && progressData.weekly_rhythm.length === 7 ? progressData.weekly_rhythm : [0, 0, 0, 0, 0, 0, 0];
    const maxR = Math.max(1, ...rawRhythm);
    const days = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];
    const dayNames = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    const peakIdx = rawRhythm.indexOf(Math.max(...rawRhythm));
    const rhythmMsg = weeklyTotal > 0
      ? `${weeklyTotal} moment${weeklyTotal === 1 ? '' : 's'} of care this week. ${dayNames[peakIdx]} held the most space.`
      : 'Complete a self-care practice, journal entry, or session to build your rhythm.';

    const checkinControl = doneThisWeek
      ? `<div class="done-banner"><strong>✓ Completed this week</strong><p style="font-size:.86rem;margin-top:.25rem">Next check-in available ${e(nextCheckinLabel)}</p></div>`
      : `<a class="button btn-wide" href="#core10">Complete weekly check-in →</a><small style="color:var(--muted)">Available once per calendar week</small>`;

    const activeDaysThisWeek = rawRhythm.filter(v => v > 0).length;

    return head('Progress', 'A gentle look at your wellbeing, sessions, and weekly rhythm.') +
      `<div class="stat-grid">
        <section class="surface stat-card">
          <p class="eyebrow-caps">Sessions Completed</p>
          ${hasActivePlan
            ? `<strong class="stat-num">${doneSessions} of ${totalWeeks}</strong>
               <small>${remaining} session${remaining === 1 ? '' : 's'} remaining in your plan</small>
               <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>`
            : `<strong class="stat-num">Not started</strong>
               <small>Available once your plan is ready</small>`}
        </section>
        <section class="surface stat-card">
          <p class="eyebrow-caps">Days Active</p>
          <strong class="stat-num">${activeDaysThisWeek} of 7</strong>
          <small>Active days this week</small>
          <div class="day-dots" aria-label="${activeDaysThisWeek} of 7 days active">${rawRhythm.map((v, i) => `<span class="day-dot${v > 0 ? ' active' : ''}" title="${dayNames[i]}"></span>`).join('')}</div>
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
          <svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Wellbeing over time chart">
            <defs><linearGradient id="sageGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#8CA396"/><stop offset="100%" stop-color="#EAF0E9" stop-opacity="0"/></linearGradient></defs>
            ${[['Steady', 85], ['Moderate', 50], ['Low', 15]].map(([lbl, v]) => `
              <line x1="${padL}" y1="${yFor(v)}" x2="${W - padR}" y2="${yFor(v)}" stroke="#E6E9E4" stroke-width="1"/>
              <text x="${padL - 8}" y="${yFor(v) + 4}" text-anchor="end" fill="#636E67" font-size="11">${lbl}</text>`).join('')}
            ${svgContent}
          </svg>
          <small style="color:var(--muted)">${pts.length ? 'Weekly trend based on your check-ins' : 'Complete your first weekly check-in to start tracking your trend.'}</small>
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
              ${days.map((d, i) => {
                const val = rawRhythm[i];
                const h = val > 0 ? Math.max(18, Math.round((val / maxR) * 54)) : 10;
                return `<div class="rhythm-col" title="${dayNames[i]}: ${val}"><span class="rhythm-bar${val === 0 ? ' low' : ''}" style="height:${h}px"></span><span>${d}</span></div>`;
              }).join('')}
            </div>
            <p class="rhythm-note">${rhythmMsg}</p>
          </section>
        </div>
      </div>`;
  }

  function feedbackPage() {
    const sid = feedbackSessionId || new URLSearchParams(location.hash.split('?')[1] ?? '').get('sid');
    if (!sid) return head('Session feedback', 'Select a completed session from Therapy.') + link('Open therapy hub', 'sessions');
    return head('Session feedback', 'Let us know how this session felt.') +
      `<form class="stack" data-journey-form="feedback" data-sid="${e(sid)}">
        ${card('How helpful did this session feel? (1–5)',
          `<div class="rating-row">${[1, 2, 3, 4, 5].map(n =>
            `<label><input type="radio" name="rating" value="${n}" required><span>${n}</span></label>`).join('')}</div>`)}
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
        ${items.map((item, idx) => `<fieldset class="surface choice-set core-item">
          <p><strong>${idx + 1}. ${e(item.text || item)}</strong></p>
          <div class="rating-row">${choices.map((lbl, v) =>
            `<label><input type="radio" name="core${idx}" value="${v}" ${coreAnswers[idx] === v ? 'checked' : ''} required><span title="${e(lbl)}">${v}</span></label>`).join('')}</div>
        </fieldset>`).join('')}
        ${errorBox}
        <div class="button-row">${submit('Submit check-in')}${fromSession ? link('Skip check-in', 'sessions', true) : link('Back to Progress', 'results', true)}</div>
        <p style="font-size:.82rem;color:var(--muted);margin-top:.5rem">Based on the CORE-10 wellbeing measure.</p>
      </form>`;
  }

  function betweenPage() {
    if (!getUser()) return head('Between-session support', 'Sign in first.') + link('Sign in', 'signin');
    if (!talkMessages) {
      ensure('talk', async () => { talkMessages = (await api('/api/talk')).messages || []; });
      return head('Between-session support', 'Loading…');
    }
    const exchange = talkMessages.map(m =>
      `<div class="bubble ${m.speaker === 'patient' ? 'user' : ''}"><strong>${m.speaker === 'patient' ? 'You' : 'Haven'}</strong><p>${e(m.text)}</p></div>`).join('');
    return head('Between-session support', 'A quick space to check in between planned sessions.') +
      `<section class="surface stack">
        <div class="chat-history">${exchange || '<p>Send a message to start.</p>'}</div>
        <form class="composer" data-journey-form="talk">
          <label><span>Your message</span><input name="text" type="text" maxlength="2000" required placeholder="What’s on your mind?"></label>
          <button class="button" type="submit">Send</button>
        </form>
        ${errorBox}
      </section>`;
  }

  function attach() {
    document.addEventListener('click', async event => {
      const btn = event.target.closest('[data-journey]');
      if (!btn) return;
      const kind = btn.dataset.journey;
      if (kind === 'show-password') {
        const input = btn.closest('.password-field')?.querySelector('input');
        if (input) {
          const show = input.type === 'password';
          input.type = show ? 'text' : 'password';
          btn.textContent = show ? 'Hide' : 'Show';
        }
      } else if (kind === 'signout') {
        await api('/api/auth/logout', { method: 'POST' }).catch(() => {});
        onSignedOut();
      } else if (kind === 'retry-plan') {
        btn.disabled = true;
        try {
          await api('/api/plan/generate', { method: 'POST' });
          planData = { status: 'generating' };
          render();
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      } else if (kind === 'start-session') {
        btn.disabled = true;
        try {
          const s = await api('/api/therapy/sessions', { method: 'POST' });
          therapyOverview = null;
          openSession(s.session_id);
        } catch (err) {
          announce(err.message);
          render();
        } finally {
          btn.disabled = false;
        }
      } else if (kind === 'open-session') {
        openSession(btn.dataset.id);
      } else if (kind === 'open-feedback') {
        feedbackSessionId = btn.dataset.id;
        go('feedback?sid=' + encodeURIComponent(btn.dataset.id));
      } else if (kind === 'plan-tab') {
        planTab = btn.dataset.tab === 'sessions' ? 'sessions' : 'focus';
        render();
      } else if (kind === 'toggle-weeks') {
        showAllWeeks = !showAllWeeks;
        render();
      }
    });

    document.addEventListener('submit', async event => {
      const form = event.target;
      const kind = form.dataset.journeyForm;
      if (!kind) return;
      event.preventDefault();
      const fd = new FormData(form);
      const val = k => String(fd.get(k) ?? '').trim();
      const btn = event.submitter;
      if (btn) btn.disabled = true;
      try {
        if (kind === 'signin') {
          const res = await api('/api/auth/login', { method: 'POST', body: { email: val('email'), password: val('password') } });
          await onAuthenticated(res.user);
        } else if (kind === 'signup') {
          const res = await api('/api/auth/signup', {
            method: 'POST',
            body: { name: val('name'), email: val('email'), age: Number(val('age')), password: val('password') },
          });
          await onAuthenticated(res.user);
        } else if (kind === 'feedback') {
          await api(`/api/therapy/sessions/${encodeURIComponent(form.dataset.sid)}/feedback`, {
            method: 'POST',
            body: { rating: Number(val('rating')), note: val('note') },
          });
          const prog = await api('/api/progress').catch(() => null);
          therapyOverview = null;
          progressData = prog;
          planData = null;
          window.dispatchEvent(new CustomEvent('haven:data-changed'));
          announce('Feedback saved.');
          if (prog && prog.checkin_completed_this_week) {
            go('sessions');
          } else {
            go('core10?from=session');
          }
        } else if (kind === 'core10') {
          const answers = Array.from({ length: 10 }, (_, i) => Number(val('core' + i)));
          await api('/api/checkins', { method: 'POST', body: { answers } });
          coreAnswers = {};
          progressData = null;
          window.dispatchEvent(new CustomEvent('haven:data-changed'));
          announce('Weekly check-in saved.');
          go('results');
        } else if (kind === 'talk') {
          await api('/api/talk', { method: 'POST', body: { text: val('text') } });
          talkMessages = (await api('/api/talk')).messages || [];
          form.reset();
          render();
        }
      } catch (err) {
        fail(form, err.message);
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    window.addEventListener('haven:data-changed', () => {
      progressData = null;
      therapyOverview = null;
      planData = null;
    });

    document.addEventListener('change', event => {
      const m = event.target.name?.match(/^core([0-9])$/);
      if (m) coreAnswers[Number(m[1])] = Number(event.target.value);
    });
  }

  return {
    attach,
    reset() { planData = null; therapyOverview = null; progressData = null; talkMessages = null; coreAnswers = {}; planTab = 'focus'; showAllWeeks = false; prepStep = 1; },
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
