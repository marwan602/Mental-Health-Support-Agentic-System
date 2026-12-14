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
    if (status === 'generating') {
      setTimeout(() => { planData = null; if (location.hash.startsWith('#plan')) render(); }, 2500);
      return head('Preparing your plan', 'Building your personalized treatment plan from clinical guidelines…') +
        panel('In progress', 'This takes a moment. The page refreshes automatically.', '');
    }
    if (status === 'failed') {
      return head('Treatment plan unavailable', 'Plan generation hit an error.') +
        panel('Couldn’t generate plan', e(planData.error || 'Please try again.'),
          '<button type="button" class="button" data-journey="retry-plan">Retry plan generation</button>');
    }
    const p = planData.plan || {};
    const weeks = p.weeks || [];
    const objectives = p.objectives || [];
    const statusLabel = { approved: 'Approved plan', ready: 'Preliminary plan (ready)', returned: 'Clinician revising plan' }[status] || status;
    return head('Your treatment plan', e(p.goal || 'Structured sessions tailored to your goals.')) +
      `<div class="workspace-grid">
        <div class="stack">
          ${card('Overview', `<span class="badge">${e(statusLabel)}</span>
            ${p.problem ? `<p>${e(p.problem)}</p>` : ''}
            ${objectives.length ? `<h3>Objectives</h3><ol class="exercise-steps">${objectives.map(o => `<li><strong>${e(o.title || o)}</strong></li>`).join('')}</ol>` : ''}`, 'result-card')}
        </div>
        <div class="stack">
          ${card('Next step', status === 'returned'
            ? '<p>Your clinician is reviewing and adjusting your plan.</p>'
            : '<p>Your plan is ready for therapy sessions.</p>' + link('Open therapy hub', 'sessions'))}
          ${weeks.length ? card('Planned sessions', `<ol class="exercise-steps">${weeks.map(w => `<li><strong>${e(w.focus)}</strong>${w.summary ? `<br><small>${e(w.summary)}</small>` : ''}</li>`).join('')}</ol>`) : ''}
        </div>
      </div>`;
  }

  function therapyHubPage() {
    if (!getUser()) return head('Therapy', 'Sign in to access therapy sessions.') + link('Sign in', 'signin');
    if (!therapyOverview) {
      ensure('therapy', async () => { therapyOverview = await api('/api/therapy'); });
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

    return head('Therapy', 'AI-guided sessions grounded in your treatment plan.') +
      `<div class="workspace-grid">
        <div class="stack">
          ${card(next.focus ? `Next: Session ${next.number} — ${e(next.focus)}` : 'Your therapy sessions', primaryControls, 'therapy-feature')}
          ${card('Session history', historyRows)}
        </div>
        <div class="stack">
          ${card('CORE-10 check-in', '<p>Track how things have been over the past week.</p>' + link('Complete check-in', 'core10', true))}
          ${card('Between-session space', '<p>Check in briefly between planned sessions.</p>' + link('Talk with Haven', 'between', true), 'result-card')}
        </div>
      </div>`;
  }

  function resultsPage() {
    if (!getUser()) return head('Results & Progress', 'Sign in to view your progress.') + link('Sign in', 'signin');
    if (!progressData) {
      ensure('progress', async () => { progressData = await api('/api/progress'); });
      return head('Results & Progress', 'Loading your records…');
    }
    const checkins = progressData.checkins || [];
    const sessions = progressData.sessions || [];
    return head('Results & Progress', 'Your assessment outcome, completed sessions, and CORE-10 check-ins.') +
      `<div class="workspace-grid">
        <div class="stack">
          ${card('Assessment', link('View latest assessment outcome', 'outcome'))}
          ${card('Completed sessions', sessions.length
            ? `<ol class="version-list">${sessions.map(s => `<li><strong>Session ${s.number}</strong> · ${e(s.focus || s.state)}</li>`).join('')}</ol>`
            : '<p>No completed sessions yet.</p>')}
        </div>
        <div class="stack">
          ${card('CORE-10 check-ins', checkins.length
            ? `<ol class="version-list">${checkins.map(c => `<li><strong>Score ${c.score}</strong> · ${formatDate(c.created_at)}</li>`).join('')}</ol>`
            : '<p>No check-ins submitted yet.</p>' + link('Complete CORE-10 check-in', 'core10', true))}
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
    if (!getUser()) return head('CORE-10 check-in', 'Sign in first.') + link('Sign in', 'signin');
    if (!core10Form) {
      ensure('core10', async () => { core10Form = await api('/api/checkins/core10'); });
      return head('CORE-10 check-in', 'Loading questions…');
    }
    const items = core10Form.items || [];
    return head('CORE-10 check-in', 'Think about how you have felt over the past week.') +
      `<form class="stack" data-journey-form="core10">
        ${items.map((item, idx) => `<fieldset class="surface choice-set core-item">
          <p><strong>${idx + 1}. ${e(item.text || item)}</strong></p>
          <div class="rating-row">${choices.map((lbl, v) =>
            `<label><input type="radio" name="core${idx}" value="${v}" ${coreAnswers[idx] === v ? 'checked' : ''} required><span title="${e(lbl)}">${v}</span></label>`).join('')}</div>
        </fieldset>`).join('')}
        ${errorBox}
        <div class="button-row">${submit('Submit check-in')}${link('Back to Therapy', 'sessions', true)}</div>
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
          therapyOverview = null;
          progressData = null;
          announce('Feedback saved.');
          go('core10');
        } else if (kind === 'core10') {
          const answers = Array.from({ length: 10 }, (_, i) => Number(val('core' + i)));
          await api('/api/checkins', { method: 'POST', body: { answers } });
          coreAnswers = {};
          progressData = null;
          announce('CORE-10 check-in saved.');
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

    document.addEventListener('change', event => {
      const m = event.target.name?.match(/^core([0-9])$/);
      if (m) coreAnswers[Number(m[1])] = Number(event.target.value);
    });
  }

  return {
    attach,
    reset() { planData = null; therapyOverview = null; progressData = null; talkMessages = null; coreAnswers = {}; },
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
