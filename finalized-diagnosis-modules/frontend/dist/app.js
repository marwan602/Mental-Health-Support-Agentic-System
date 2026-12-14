import { api, uid } from './api.js';
import { createWorkspace } from './workspace.js';
import { createJourney } from './journey.js';
import { createHandoff } from './handoff.js';

const icons = {
  heart: '<path d="M20.8 5.8a4.8 4.8 0 0 0-6.8 0L12 7.9l-2-2.1a4.8 4.8 0 0 0-6.8 6.8L12 21l8.8-8.4a4.8 4.8 0 0 0 0-6.8Z"/>',
  journal: '<path d="M5 3h13v18H5zM8 3v18m3-12h4m-4 4h4"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4"/>',
  trash: '<path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/>',
  home: '<path d="m3 10 9-7 9 7v10H3z"/><path d="M9 20v-6h6v6"/>',
  chat: '<path d="M21 11a8 8 0 0 1-8 8h-3l-5 2 1-5a8 8 0 1 1 15-5Z"/><path d="M8 10h8m-8 4h5"/>',
  plan: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6m-6 4h6m-6 4h4"/>',
  sessions: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18m-13 5h2m4 0h2"/>',
  activities: '<path d="M7 20h10m-5 0v-8m0 1C6 13 4 10 4 5c5 0 8 2 8 8Zm0-2c0-5 3-7 8-7 0 5-3 7-8 7Z"/>',
  profile: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  dot: '<circle cx="12" cy="12" r="4"/>',
  clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
};

const patientTabs = [
  ['home', 'Home', 'home'], ['assessment', 'Assessment', 'chat'], ['plan', 'My plan', 'plan'],
  ['sessions', 'Therapy', 'sessions'], ['results', 'Results', 'journal'],
  ['activities', 'Activities', 'activities'], ['journal', 'Journal', 'journal'],
  ['profile', 'Profile', 'profile'], ['crisis', 'Crisis Help', 'heart'],
];
const clinicianTabs = [
  ['clinician', 'Review queue', 'home'], ['clinician-patients', 'Assigned patients', 'profile'],
  ['clinician-profile', 'Clinician profile', 'profile'], ['crisis', 'Crisis Help', 'heart'],
];

const main = document.querySelector('main');
const nav = document.querySelector('#navigation');
const dialog = document.querySelector('#dialog');
const accountAccess = document.querySelector('#account-access');
const statusEl = document.querySelector('#status');

let currentUser = null;
let homeData = null;
let currentAssessment = null;
let currentSession = null;
let activeSessionId = null;
let pollTimer = null;
let lastRoute = '';

const icon = name => `<svg class="ico" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${icons[name] || ''}</svg>`;
const link = (text, route, secondary = false) => `<a class="button${secondary ? ' secondary' : ''}" href="#${route}">${text}</a>`;
const action = (text, name, secondary = false) => `<button class="button${secondary ? ' secondary' : ''}" type="button" data-action="${name}">${text}</button>`;
const head = (name, copy) => `<header class="page-head"><h1>${name}</h1>${copy ? `<p>${copy}</p>` : ''}</header>`;
const escapeText = text => String(text ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
const panel = (title, copy, controls) => `<section class="surface stack"><h2>${title}</h2><p>${copy}</p>${controls}</section>`;
const announce = copy => {
  statusEl.textContent = copy;
  const box = document.querySelector('#workspace-message');
  if (box && copy) {
    box.textContent = copy;
    box.hidden = false;
  }
};

function stopPoll() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
}

function go(route) {
  stopPoll();
  if (location.hash === '#' + route) render();
  else location.hash = route;
}

async function refreshHome() {
  if (currentUser?.role !== 'patient') return;
  homeData = await api('/api/home').catch(() => null);
}

async function refreshAssessment(aid = null) {
  if (currentUser?.role !== 'patient') return;
  try {
    currentAssessment = await api(aid ? `/api/assessments/${encodeURIComponent(aid)}` : '/api/assessments/current');
  } catch (err) {
    if (err.code === 'NONE') currentAssessment = null;
    else announce(err.message);
  }
}

async function refreshSession(sid) {
  if (!sid || currentUser?.role !== 'patient') return;
  try {
    currentSession = await api(`/api/therapy/sessions/${encodeURIComponent(sid)}`);
  } catch (err) {
    announce(err.message);
  }
}

function scheduleAssessmentPoll(aid) {
  stopPoll();
  pollTimer = setTimeout(async () => {
    await refreshAssessment(aid);
    render();
  }, 1200);
}

function scheduleSessionPoll(sid) {
  stopPoll();
  pollTimer = setTimeout(async () => {
    await refreshSession(sid);
    render();
  }, 1200);
}

function homePage() {
  if (!currentUser) {
    return `<section class="hero">
      <div class="hero-copy">
        <p class="eyebrow">Your space to begin</p>
        <h1>Make yourself at home.</h1>
        <p>Start with an assessment conversation, receive a structured treatment plan, and work through guided therapy sessions at your pace.</p>
        <div class="button-row">${link('Sign in', 'signin')}${link('Create an account', 'signup', true)}</div>
      </div>
      <div class="hero-media"><img src="./haven-landscape.png" alt="" width="960" height="640"></div>
    </section>`;
  }
  if (currentUser.role === 'clinician') {
    go('clinician');
    return '';
  }
  if (!homeData) {
    refreshHome().then(() => render());
    return head('Welcome', 'Loading your space…');
  }
  const stageMap = {
    assessment_not_started: [1, 'Start my assessment', 'assessment', 'Begin with a conversation about how things have been feeling.'],
    assessment_in_progress: [1, 'Continue my assessment', 'assessment', 'Pick up your assessment right where you left off.'],
    assessment_done_no_plan: [2, 'View my results', 'outcome', 'Your assessment summary is ready.'],
    plan_generating: [2, 'View my plan', 'plan', 'Your personalized treatment plan is being prepared.'],
    plan_ready: [4, 'Open therapy hub', 'sessions', 'Your treatment plan is ready. Start your next therapy session.'],
    plan_approved: [4, 'Open therapy hub', 'sessions', 'Your approved treatment plan is active.'],
    plan_returned: [3, 'View my plan', 'plan', 'Your clinician is updating your treatment plan.'],
  };
  const [stepNum, ctaLabel, ctaRoute, copy] = stageMap[homeData.stage] || stageMap.assessment_not_started;
  const practices = homeData.practices || [];
  const practiceBlock = practices.length
    ? `<section class="surface stack"><h2>Between-session practices</h2>${practices.map(p =>
        `<label class="settings-row"><span><strong>${escapeText(p.text)}</strong><small>From session ${p.from_session}</small></span>
        <input type="checkbox" class="toggle" data-action="toggle-practice" data-id="${escapeText(p.id)}" ${p.done ? 'checked' : ''}></label>`).join('')}</section>`
    : '';

  return `<section class="hero">
    <div class="hero-copy">
      <p class="eyebrow">Your space to begin</p>
      <h1>Welcome, ${escapeText(currentUser.name.split(' ')[0])}.</h1>
      <p>${copy}</p>
      ${link(ctaLabel, ctaRoute)}
    </div>
    <div class="hero-media"><img src="./haven-landscape.png" alt="" width="960" height="640"></div>
  </section>
  ${practiceBlock}`;
}

function assessmentPage() {
  if (!currentUser) {
    return head('Assessment', 'Sign in or create an account to begin your assessment.') + link('Sign in / Sign up', 'welcome');
  }
  if (currentAssessment === undefined) return head('Assessment', 'Loading…');
  if (!currentAssessment) {
    return head('How are you feeling today?', 'Haven will ask about what you’ve noticed and how it affects your day-to-day life.') +
      panel('Ready when you are', 'Your responses are saved automatically after every turn so you can pause or recover if your connection drops.',
        action('Begin assessment', 'begin-assessment'));
  }
  const a = currentAssessment;
  if (a.state === 'complete') {
    return head('Assessment complete', 'Your provisional summary is saved.') +
      panel('Saved', 'Review your assessment outcome and treatment plan status.', link('View assessment outcome', 'outcome'));
  }
  if (a.state === 'processing') scheduleAssessmentPoll(a.assessment_id);

  const exchange = (a.messages || []).map(m =>
    `<div class="bubble ${m.speaker === 'patient' ? 'user' : ''}">
      <strong>${m.speaker === 'patient' ? 'You' : 'Haven'}</strong>
      <p>${escapeText(m.text)}</p>
    </div>`).join('');

  let controls = '';
  if (a.state === 'processing') {
    controls = `<p class="note">${a.reconnecting ? 'Reconnecting to the AI provider… your reply is saved.' : 'Thinking…'}</p>`;
  } else if (a.state === 'failed') {
    controls = `<div class="stack">
      <p class="note" role="alert">${escapeText(a.error || 'Something went wrong while processing your reply.')}</p>
      <div class="button-row">
        ${a.can_retry ? action('Retry saved reply', 'retry-assessment') : link('Return Home', 'home', true)}
      </div>
    </div>`;
  } else if (a.state === 'paused') {
    controls = `<div class="stack">
      <p class="note">Assessment paused.</p>
      ${action('Resume assessment', 'resume-assessment')}
    </div>`;
  } else if (a.question) {
    controls = `<form class="composer" data-conversation="assessment">
      <label><span>Your reply</span><input name="reply" type="text" maxlength="4000" placeholder="Type your reply…" autocomplete="off" required></label>
      <button class="button" type="submit">Send reply</button>
    </form>`;
  }

  return head('Your assessment conversation', 'Take a moment to read each question before you reply.') +
    `<div class="columns">
      <section class="surface"><div class="chat-history" aria-label="Assessment conversation">${exchange}</div>${controls}</section>
      <aside class="surface stack">
        <h2>At your pace</h2>
        <p>Replies recorded: ${a.accepted_replies || 0}</p>
        ${a.state === 'awaiting_reply' ? action('End assessment early', 'end-assessment', true) : ''}
        ${link('Crisis Help', 'crisis', true)}
      </aside>
    </div>`;
}

function outcomePage() {
  if (!currentUser) return head('Assessment results', 'Sign in first.') + link('Sign in', 'signin');
  if (!currentAssessment || currentAssessment.state !== 'complete') {
    return head('Assessment results', 'Complete your assessment to see your summary.') + link('Open assessment', 'assessment');
  }
  const r = currentAssessment.result || {};
  return head('Assessment results', 'A provisional summary of what you shared.') +
    `<div class="workspace-grid">
      <section class="surface result-card stack">
        <span class="badge">Provisional summary</span>
        <h2>${escapeText(r.title || 'Assessment complete')}</h2>
        <p>${escapeText(r.summary || currentAssessment.closing_text || '')}</p>
        <p class="result-disclaimer">${escapeText(r.not_diagnosis_notice || 'This is not a confirmed clinical diagnosis.')}</p>
      </section>
      <div class="stack">
        ${panel('Next step', r.plan_available
          ? 'Your treatment plan is being prepared or is ready to view.'
          : 'A clinician will review your assessment before a treatment plan is created.',
          `<div class="button-row">${r.plan_available ? link('Open my treatment plan', 'plan') : ''}${link('Back to Home', 'home', true)}</div>`)}
      </div>
    </div>`;
}

function sessionPage() {
  if (!currentUser) return head('Therapy session', 'Sign in first.') + link('Sign in', 'signin');
  const sid = activeSessionId || new URLSearchParams(location.hash.split('?')[1] ?? '').get('sid');
  if (!sid) return journey.pages.sessions();
  if (!currentSession || currentSession.session_id !== sid) {
    refreshSession(sid).then(() => render());
    return head('Therapy session', 'Loading session…');
  }
  const s = currentSession;
  if (s.state === 'preparing' || s.state === 'processing') scheduleSessionPoll(sid);

  const exchange = (s.messages || []).map(m =>
    `<div class="bubble ${m.speaker === 'patient' ? 'user' : ''}">
      <strong>${m.speaker === 'patient' ? 'You' : 'Haven'}</strong>
      <p>${escapeText(m.text)}</p>
    </div>`).join('');

  let controls = '';
  if (s.state === 'preparing' || s.state === 'processing') {
    controls = `<p class="note">${s.reconnecting ? 'Reconnecting to the AI provider… your reply is saved.' : s.state === 'preparing' ? 'Preparing your session agenda…' : 'Thinking…'}</p>`;
  } else if (s.state === 'failed') {
    controls = `<div class="stack">
      <p class="note" role="alert">${escapeText(s.error || 'The therapist turn failed.')}</p>
      <div class="button-row">${action('Retry last turn', 'retry-session')}</div>
    </div>`;
  } else if (s.state === 'complete') {
    const sum = s.summary || {};
    controls = `<div class="stack">
      <p class="note"><strong>Session complete.</strong> ${escapeText(sum.focus || sum.note || '')}</p>
      ${Array.isArray(sum.homework) && sum.homework.length ? `<p><strong>Practice:</strong> ${escapeText(sum.homework.join('; '))}</p>` : ''}
      <div class="button-row">
        <button type="button" class="button" data-journey="open-feedback" data-id="${escapeText(sid)}">Leave session feedback</button>
        ${link('Back to Therapy', 'sessions', true)}
      </div>
    </div>`;
  } else {
    controls = `<form class="composer" data-conversation="session">
      <label><span>Your reply</span><input name="reply" type="text" maxlength="4000" placeholder="Type your reply…" autocomplete="off" required></label>
      <button class="button" type="submit">Send reply</button>
    </form>`;
  }

  return head(`Session ${s.number}`, s.agenda?.goal ? escapeText(s.agenda.goal) : 'AI-guided therapy session') +
    `<div class="columns">
      <section class="surface"><div class="chat-history" aria-label="Therapy conversation">${exchange}</div>${controls}</section>
      <aside class="surface stack">
        <h2>Session guide</h2>
        <span class="badge">Phase: ${escapeText(s.phase || 'check_in')}</span>
        ${s.safety_triggered ? `<p class="note">Crisis support is available at any time. ${link('Crisis Help', 'crisis', true)}</p>` : ''}
        ${s.state === 'awaiting_reply' ? action('End session', 'end-session', true) : ''}
        ${link('Back to Therapy', 'sessions', true)}
      </aside>
    </div>`;
}

function openSession(sid) {
  activeSessionId = sid;
  currentSession = null;
  go('session?sid=' + encodeURIComponent(sid));
}

async function onAuthenticated(user) {
  currentUser = user;
  homeData = null;
  currentAssessment = null;
  currentSession = null;
  workspace.reset();
  journey.reset();
  handoff.reset();
  if (user.role === 'clinician') {
    go('clinician');
  } else {
    await Promise.all([refreshHome(), refreshAssessment()]);
    go('home');
  }
}

function onSignedOut() {
  stopPoll();
  currentUser = null;
  homeData = null;
  currentAssessment = null;
  currentSession = null;
  activeSessionId = null;
  workspace.reset();
  journey.reset();
  handoff.reset();
  go('welcome');
}

const handoff = createHandoff({ head, link, escapeText, go, render, announce, getUser: () => currentUser });
const journey = createJourney({
  head, link, escapeText, panel, go, render, announce,
  getUser: () => currentUser, onAuthenticated, onSignedOut, openSession,
});
const workspace = createWorkspace({
  head, link, icon, escapeText, go, render, announce,
  getUser: () => currentUser, onSignedOut,
});

const pages = {
  home: homePage,
  assessment: assessmentPage,
  outcome: outcomePage,
  session: sessionPage,
  ...workspace.pages,
  ...journey.pages,
  ...handoff.pages,
};

function render({ focus = false } = {}) {
  const requested = location.hash.slice(1).split('?')[0];
  const route = Object.hasOwn(pages, requested) ? requested : (currentUser?.role === 'clinician' ? 'clinician' : 'home');
  const isClinician = currentUser?.role === 'clinician';
  const navigation = isClinician ? clinicianTabs : patientTabs;

  accountAccess.hidden = false;
  accountAccess.href = currentUser ? '#account' : '#welcome';
  accountAccess.textContent = currentUser ? currentUser.name.split(' ')[0] : 'Sign in / Sign up';

  document.querySelector('.site-header').classList.toggle('patient-nav', !isClinician);
  const brand = document.querySelector('.brand');
  brand.href = isClinician ? '#clinician' : '#home';
  main.classList.toggle('layout-home', route === 'home');

  nav.innerHTML = navigation.map(([path, label, name]) =>
    `<a href="#${path}"${route === path ? ' aria-current="page"' : ''}>${icon(name)}${label}</a>`).join('');

  main.innerHTML = `<div class="${route === lastRoute ? '' : 'page-enter'}">${workspace.renderMessage}${pages[route]()}</div>`;
  if (focus && route !== lastRoute) {
    main.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  lastRoute = route;
}

document.addEventListener('click', async event => {
  const el = event.target.closest('[data-action]');
  if (!el) return;
  const act = el.dataset.action;
  if (act === 'toggle-practice') {
    await api(`/api/practices/${encodeURIComponent(el.dataset.id)}/toggle`, { method: 'POST' }).catch(err => announce(err.message));
    await refreshHome();
    render();
    return;
  }
  el.disabled = true;
  try {
    if (act === 'begin-assessment') {
      currentAssessment = await api('/api/assessments', { method: 'POST' });
      render();
    } else if (act === 'retry-assessment' && currentAssessment) {
      currentAssessment = await api(`/api/assessments/${encodeURIComponent(currentAssessment.assessment_id)}/retry`, { method: 'POST' });
      render();
    } else if (act === 'resume-assessment' && currentAssessment) {
      currentAssessment = await api(`/api/assessments/${encodeURIComponent(currentAssessment.assessment_id)}/resume`, { method: 'POST' });
      render();
    } else if (act === 'end-assessment' && currentAssessment) {
      currentAssessment = await api(`/api/assessments/${encodeURIComponent(currentAssessment.assessment_id)}/end`, { method: 'POST' });
      render();
    } else if (act === 'retry-session' && currentSession) {
      currentSession = await api(`/api/therapy/sessions/${encodeURIComponent(currentSession.session_id)}/retry`, { method: 'POST' });
      render();
    } else if (act === 'end-session' && currentSession) {
      currentSession = await api(`/api/therapy/sessions/${encodeURIComponent(currentSession.session_id)}/end`, { method: 'POST' });
      render();
    }
  } catch (err) {
    render();
    announce(err.message);
  } finally {
    el.disabled = false;
  }
});

main.addEventListener('submit', async event => {
  const kind = event.target.dataset.conversation;
  if (!kind) return;
  event.preventDefault();
  const value = String(new FormData(event.target).get('reply') ?? '').trim();
  if (!value) return;
  const btn = event.submitter;
  if (btn) btn.disabled = true;
  try {
    if (kind === 'assessment' && currentAssessment?.question) {
      currentAssessment = await api(`/api/assessments/${encodeURIComponent(currentAssessment.assessment_id)}/replies`, {
        method: 'POST',
        body: { question_id: currentAssessment.question.question_id, text: value, idempotency_key: uid() },
      });
      render();
    } else if (kind === 'session' && currentSession) {
      currentSession = await api(`/api/therapy/sessions/${encodeURIComponent(currentSession.session_id)}/replies`, {
        method: 'POST',
        body: { text: value, turn_id: uid() },
      });
      render();
    }
  } catch (err) {
    announce(err.message);
  } finally {
    if (btn) btn.disabled = false;
  }
});

window.addEventListener('hashchange', () => {
  stopPoll();
  if (location.hash !== '#content') render({ focus: true });
});

workspace.attach();
journey.attach();
handoff.attach();

(async function bootstrap() {
  try {
    const me = await api('/api/me');
    currentUser = me.user;
    if (currentUser.role === 'patient') {
      await Promise.all([refreshHome(), refreshAssessment()]);
    }
  } catch {
    currentUser = null;
  }
  render();
})();
