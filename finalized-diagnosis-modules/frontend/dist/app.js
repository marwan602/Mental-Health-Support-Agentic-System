import { api, uid } from './api.js';
import { createWorkspace } from './workspace.js';
import { createJourney } from './journey.js';
import { createHandoff } from './handoff.js';
import { createCompanion } from './companion.js';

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
  progress: '<path d="M3 17l6-6 4 4 8-8"/><path d="M17 7h4v4"/>',
  compass: '<circle cx="12" cy="12" r="9"/><polygon points="16.2 7.8 14.1 14.1 7.8 16.2 9.9 9.9 16.2 7.8"/>',
  clipboard: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2h6v2M9 12l2 2 4-4"/>',
  sanctuary: '<path d="M12 3l1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6L12 3Z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z"/>',
};

const patientTabs = [
  ['home', 'Home', 'home'],
  ['assessment', 'Assessment', 'clipboard'],
  ['sessions', 'Therapy', 'sessions'],
  ['activities', 'Self-Care', 'activities'],
  ['sanctuary', 'Sanctuary', 'sanctuary'],
  ['results', 'Progress', 'progress'],
];
const clinicianTabs = [
  ['clinician', 'Review queue', 'home'],
  ['clinician-patients', 'Assigned patients', 'profile'],
  ['clinician-monitoring', 'Model monitoring', 'progress'],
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
    const prevState = currentSession?.state;
    await refreshSession(sid);
    if (prevState !== 'complete' && currentSession?.state === 'complete') {
      window.dispatchEvent(new CustomEvent('haven:data-changed'));
    }
    render();
  }, 1200);
}

function heroArt() {
  return `<div class="hero-geo" aria-hidden="true">
    <svg viewBox="0 0 420 300" preserveAspectRatio="xMidYMid slice" xmlns="http://www.w3.org/2000/svg">
      <rect width="420" height="300" fill="#F9F8F4"/>
      <circle cx="308" cy="58" r="24" fill="#D47E5E"/>
      <path d="M0 132 Q80 112 165 148 T340 120 Q385 102 420 96 L420 300 L0 300 Z" fill="#DCE6DF"/>
      <path d="M0 198 Q95 162 195 178 Q285 192 420 132 L420 300 L0 300 Z" fill="#8CA396"/>
      <path d="M0 218 Q78 182 155 186 Q215 189 235 235 L420 185 L420 300 L0 300 Z" fill="#6F8A7B"/>
      <path d="M188 158 C205 182, 195 212, 138 245 C105 264, 92 284, 84 300 L310 300 C292 268, 260 240, 268 205 C274 178, 250 162, 232 156 Z" fill="#E3ECE5"/>
    </svg>
  </div>`;
}

function homePage() {
  if (!currentUser) {
    return `<section class="hero">
      <div class="hero-copy">
        <p class="eyebrow">Your space to begin</p>
        <h1>Make yourself at home.</h1>
        <p>Start with a gentle assessment conversation, receive a personal plan, and work through guided therapy sessions at your pace.</p>
        <div class="button-row">${link('Sign in', 'signin')}${link('Create an account', 'signup', true)}</div>
      </div>
      ${heroArt()}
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
  const nextSess = homeData.next_session || {};
  const totalSessions = homeData.total_sessions || 0;
  const completedSessions = homeData.completed_sessions || 0;
  const hasAssessment = homeData.assessment?.state === 'complete';
  const hasActivePlan = (homeData.stage === 'plan_ready' || homeData.stage === 'plan_approved') && totalSessions > 0;
  const nextNum = nextSess.number || 1;
  const activeSid = homeData.active_session_id;

  let ctaLabel = 'Start assessment';
  let ctaRoute = 'assessment';
  let copy = 'Start your assessment whenever you’re ready.';

  if (homeData.stage === 'assessment_not_started') {
    copy = 'Start your assessment whenever you’re ready.';
    ctaLabel = 'Start assessment';
    ctaRoute = 'assessment';
  } else if (homeData.stage === 'assessment_in_progress') {
    copy = 'Pick up your assessment right where you left off.';
    ctaLabel = 'Continue assessment';
    ctaRoute = 'assessment';
  } else if (homeData.stage === 'assessment_done_no_plan' || homeData.stage === 'plan_generating') {
    copy = 'Your summary is saved — we’re preparing your plan.';
    ctaLabel = 'View summary';
    ctaRoute = 'outcome';
  } else if (homeData.stage === 'plan_returned') {
    copy = 'Your clinician is updating your plan.';
    ctaLabel = 'View My Plan';
    ctaRoute = 'plan';
  } else if (activeSid) {
    copy = `Session ${nextNum} is in progress — continue whenever you’re ready.`;
    ctaLabel = `Resume Session ${nextNum}`;
    ctaRoute = `session?sid=${encodeURIComponent(activeSid)}`;
  } else if (completedSessions >= totalSessions && totalSessions > 0) {
    copy = `You’ve completed all ${totalSessions} sessions in your plan.`;
    ctaLabel = 'View progress';
    ctaRoute = 'results';
  } else {
    copy = `Your plan is active — next up is Session ${nextNum}.`;
    ctaLabel = 'Open therapy hub';
    ctaRoute = 'sessions';
  }

  const practices = homeData.practices || [];
  const doneDaily = new Set(homeData.daily_goals_done || []);

  // Daily-seeded shuffle so recommendations & everyday goals rotate fresh each morning
  const daySeed = Math.floor(Date.now() / 86400000);
  const pickDaily = (arr, count) => {
    const copyArr = [...arr];
    const out = [];
    let s = daySeed;
    while (out.length < count && copyArr.length) {
      s = (s * 9301 + 49297) % 233280;
      out.push(copyArr.splice(s % copyArr.length, 1)[0]);
    }
    return out;
  };
  const allTodayRecs = [
    ['cbt', 'plan', 'Name what is here', 'A short thought reframe for today', '2 mins'],
    ['mindfulness', 'activities', 'Return to the breath', 'A guided breathing exercise', '4 mins'],
    ['activation', 'clock', 'Pick one small step', 'Choose an easy everyday action', '5 mins'],
    ['grounding', 'compass', '5-4-3-2-1 Grounding', 'Anchor gently in your senses', '3 mins'],
    ['emotions', 'heart', 'Check in with how you feel', 'Name your mood without judgment', '2 mins'],
  ];
  const todayRecs = pickDaily(allTodayRecs, 3);
  const allHabits = [
    ['water', 'Get a glass of water'],
    ['outside', 'Step outside for 5 minutes'],
    ['message', 'Send a message to someone you appreciate'],
    ['stretch', 'Stretch for 2 minutes'],
    ['window', 'Open a window for fresh air'],
    ['tea', 'Make a cup of tea or coffee'],
    ['tidy', 'Tidy up one small spot'],
    ['write_mind', 'Write down one thing on your mind'],
    ['song', 'Listen to a favorite song'],
    ['meal', 'Eat a proper meal or snack'],
    ['walk', 'Take a short walk'],
    ['phone_away', 'Put your phone away for 15 minutes'],
    ['wash_face', 'Wash your face'],
    ['read', 'Read a few pages of a book'],
    ['checkin_friend', 'Check in with a friend or family member'],
    ['clothes', 'Change into comfortable clothes'],
    ['breaths', 'Take 3 slow, deep breaths'],
    ['good_thing', 'Write down one good thing that happened today'],
    ['enjoy', 'Spend 5 minutes doing something you enjoy'],
    ['screens_bed', 'Put screens away 20 minutes before bed'],
  ];
  const dailyHabits = pickDaily(allHabits, 4);

  const rawRhythm = Array.isArray(homeData.weekly_rhythm) && homeData.weekly_rhythm.length === 7 ? homeData.weekly_rhythm : [0, 0, 0, 0, 0, 0, 0];
  const maxR = Math.max(1, ...rawRhythm);
  const days = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];
  const dayNames = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
  const totalMoments = homeData.weekly_total || rawRhythm.reduce((a, b) => a + b, 0);
  const peakIdx = rawRhythm.indexOf(Math.max(...rawRhythm));
  const rhythmMsg = totalMoments > 0
    ? `${totalMoments} moment${totalMoments === 1 ? '' : 's'} of care this week. ${dayNames[peakIdx]} held the most space.`
    : 'No moments logged yet this week — one small step is enough to begin.';

  const latestSession = practices.reduce((m, p) => Math.max(m, p.from_session || 0), 0);
  const homework = practices.filter(p => (p.from_session || 0) === latestSession);
  const homeworkStrip = homework.length
    ? `<div class="homework-strip">
        <p class="eyebrow-caps" style="margin-bottom:.4rem">Homework · from Session ${escapeText(latestSession)}</p>
        ${homework.map(p => `<label class="habit-item${p.done ? ' done' : ''}"><input type="checkbox" data-action="toggle-practice" data-id="${escapeText(p.id)}" ${p.done ? 'checked' : ''}><span>${escapeText(p.text)}</span></label>`).join('')}
      </div>`
    : '';
  const habitRows = [
    ...dailyHabits.map(([id, label]) =>
      `<label class="habit-item${doneDaily.has(id) ? ' done' : ''}"><input type="checkbox" data-action="toggle-habit" data-id="${id}" ${doneDaily.has(id) ? 'checked' : ''}><span>${label}</span></label>`),
  ].join('');

  return `<section class="hero">
    <div class="hero-copy">
      <p class="eyebrow">Your space to begin</p>
      <h1>Welcome, ${escapeText(currentUser.name.split(' ')[0])}.</h1>
      <p>${copy}</p>
      ${link(ctaLabel + ' →', ctaRoute)}
    </div>
    ${heroArt()}
  </section>
  <div class="home-grid">
    <section class="surface home-card">
      <div class="home-card-head">
        <h2>For today</h2>
        <a href="#activities">Browse library</a>
      </div>
      <div class="today-list">
        ${todayRecs.map(([key, ic, title, sub, mins]) => `
        <a class="today-row" href="#activity?key=${key}">
          <span class="today-ico">${icon(ic)}</span>
          <span class="today-meta"><strong>${title}</strong><small>${sub}</small></span>
          <span class="pill-min">${mins}</span>
        </a>`).join('')}
      </div>
      ${homeworkStrip}
      ${hasActivePlan
        ? `<a class="next-session-strip" href="#sessions">
            <div>
              <p class="eyebrow-caps" style="margin-bottom:.2rem">Next session · Session ${escapeText(nextNum)} of ${escapeText(totalSessions)}</p>
              <strong>${escapeText(nextSess.focus || `Session ${nextNum}`)}</strong>
            </div>
            <span style="font-size:.86rem;font-weight:600;color:var(--green);white-space:nowrap">${nextSess.can_start ? 'Resume →' : 'View →'}</span>
          </a>`
        : hasAssessment
          ? `<a class="next-session-strip" href="#outcome">
              <div>
                <p class="eyebrow-caps" style="margin-bottom:.2rem">Plan in progress</p>
                <strong>Your personal plan is being prepared</strong>
              </div>
              <span style="font-size:.86rem;font-weight:600;color:var(--green);white-space:nowrap">View summary →</span>
            </a>`
          : `<a class="next-session-strip" href="#assessment">
              <div>
                <p class="eyebrow-caps" style="margin-bottom:.2rem">Getting started</p>
                <strong>Complete your assessment to unlock sessions</strong>
              </div>
              <span style="font-size:.86rem;font-weight:600;color:var(--green);white-space:nowrap">Start →</span>
            </a>`}
    </section>
    <section class="surface home-card">
      <div class="home-card-head">
        <h2>Your quiet rhythm</h2>
        <span>This week</span>
      </div>
      <div class="rhythm-bars" aria-label="Weekly consistency">
        ${days.map((d, i) => {
          const val = rawRhythm[i];
          const h = val > 0 ? Math.max(18, Math.round((val / maxR) * 54)) : 10;
          return `<div class="rhythm-col" title="${dayNames[i]}: ${val}"><span class="rhythm-bar${val === 0 ? ' low' : ''}" style="height:${h}px"></span><span>${d}</span></div>`;
        }).join('')}
      </div>
      <p class="rhythm-note">${rhythmMsg}</p>
      <div class="habit-list">${habitRows}</div>
    </section>
  </div>`;
}

function assessmentSubTabs(active) {
  return `<div class="sub-tabs" role="tablist" aria-label="Assessment sections">
    <a class="sub-tab${active === 'interview' ? ' active' : ''}" href="#assessment">Overview</a>
    <a class="sub-tab${active === 'results' ? ' active' : ''}" href="#outcome">Summary &amp; Insights</a>
  </div>`;
}

function assessmentPage() {
  if (!currentUser) {
    return head('Assessment', 'Sign in or create an account to begin your assessment.') + link('Sign in / Sign up', 'welcome');
  }
  if (currentAssessment === undefined) return head('Assessment', 'Loading…');
  if (!currentAssessment) {
    return head('Assessment', 'A quiet starting point to understand how you have been feeling.') +
      assessmentSubTabs('interview') +
      panel('Ready when you are', 'Your responses are saved automatically after every turn so you can pause or recover if your connection drops.',
        action('Begin assessment', 'begin-assessment'));
  }
  const a = currentAssessment;
  if (a.state === 'complete') {
    const nextNum = homeData?.next_session?.number || 1;
    const totalSess = homeData?.total_sessions || 0;
    const planReady = (homeData?.stage === 'plan_ready' || homeData?.stage === 'plan_approved') && totalSess > 0;
    return head('Assessment', 'A quiet starting point to understand how you have been feeling.') +
      assessmentSubTabs('interview') +
      `<div class="therapy-grid assess-grid">
        <section class="surface stack" style="padding:2rem;justify-content:center">
          <h2 style="font-size:1.65rem">Your Assessment is complete</h2>
          <div><span class="assess-pill">✓ Completed · Saved to your account</span></div>
          <p>Thank you for sharing openly. Your personal summary and care plan are ready whenever you want to look through them.</p>
          <div class="button-row" style="padding-top:.5rem">
            ${link('View Summary & Insights →', 'outcome')}
            ${link('Go to My Plan', 'plan', true)}
          </div>
        </section>
        <section class="sage-tint-card stack">
          <h2>What happens next</h2>
          <ul class="disc-check-list connected">
            <li class="disc-step done"><span>✓</span><div><strong>1. Summary saved</strong><small>Available anytime in Summary &amp; Insights</small></div></li>
            <li class="disc-step ${planReady ? 'done' : ''}"><span>${planReady ? '✓' : ''}</span><div><strong>2. ${planReady ? 'Your plan is ready' : 'Preparing your plan'}</strong><small>${planReady ? `${totalSess} planned sessions waiting in Therapy` : 'Your personal roadmap is being prepared'}</small></div></li>
            <li class="disc-step"><span></span><div><strong>3. Start Session ${escapeText(nextNum)}</strong><small>Begin whenever you feel ready</small></div></li>
          </ul>
        </section>
      </div>`;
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

function softenSummaryTitle(raw) {
  const t = String(raw || '').trim();
  if (!t || /^assessment complete$/i.test(t)) return 'What came through in your reflection';
  return t;
}

function extractThemes(text) {
  const s = String(text || '').toLowerCase();
  const candidates = [
    [/guilt|shame|worthless|self[- ]crit|blame|burden|ugly|fail/, 'Heavy self-criticism'],
    [/sleep|insomnia|waking|tired|exhaust|fatigue/, 'Interrupted sleep'],
    [/interest|pleasure|enjoy|anhedonia|numb|empty|flat/, 'Lower enjoyment'],
    [/anxio|worry|tense|panic|overwhelm|racing/, 'Feeling stretched thin'],
    [/alone|isolat|withdraw|friend|people|connect/, 'Pulling back from others'],
    [/concentrat|focus|fog|decision|work|study/, 'Difficulty focusing'],
  ];
  return candidates.filter(([re]) => re.test(s)).map(([, label]) => label).slice(0, 4);
}

function softenReflectionCopy(raw) {
  const text = String(raw || '').trim();
  if (!text) return 'Thank you for sharing how things have been feeling. We have captured the main patterns you described so your plan can meet you gently where you are.';
  // Remove harsh verbatim quotes or diagnostic phrasing if present
  const cleaned = text
    .replace(/\b(?:DSM-?5|ICD-?1[01]|PHQ-?[89]|GAD-?7)\b[^.]*\.?/gi, '')
    .replace(/depression-related symptoms/gi, 'ongoing low mood and heaviness')
    .replace(/major depressive disorder|persistent depressive disorder/gi, 'ongoing low mood')
    .replace(/["“][^"”]{3,60}["”]/g, 'difficult thoughts')
    .replace(/\s{2,}/g, ' ')
    .trim();
  return cleaned || text;
}

function outcomePage() {
  if (!currentUser) return head('Assessment', 'Sign in first.') + link('Sign in', 'signin');
  if (!currentAssessment || currentAssessment.state !== 'complete') {
    return head('Assessment', 'Complete your assessment to see your summary.') + assessmentSubTabs('results') + link('Open assessment', 'assessment');
  }
  const r = currentAssessment.result || {};
  const rawSummary = r.summary || currentAssessment.closing_text || '';
  const gentleTitle = softenSummaryTitle(r.title);
  const gentleCopy = softenReflectionCopy(rawSummary);
  const patientWords = (currentAssessment.messages || []).filter(m => m.speaker === 'patient').map(m => m.text).join(' ');
  const themes = extractThemes(`${rawSummary} ${patientWords}`);
  const totalSess = homeData?.total_sessions || 12;
  const planStatus = homeData?.plan?.status || (r.plan_available ? 'ready' : 'none');
  const planReady = planStatus === 'ready' || planStatus === 'approved';
  const nextStepCopy = planReady
    ? 'Your personal plan is ready to explore.'
    : planStatus === 'generating'
      ? 'Your personal plan is being prepared.'
      : 'A clinician will review your assessment before your plan is ready.';

  return head('Assessment', 'A gentle reflection of what you shared.') +
    assessmentSubTabs('results') +
    `<div class="therapy-grid assess-grid">
      <section class="surface stack" style="padding:2rem">
        <p class="eyebrow-caps">Initial Reflection</p>
        <h2 style="font-size:1.75rem">${escapeText(gentleTitle)}</h2>
        <p style="line-height:1.65">${escapeText(gentleCopy)}</p>
        <hr class="soft-divider">
        ${themes.length ? `<p class="eyebrow-caps">Themes we noticed</p>
        <div class="theme-chip-row">${themes.map(t => `<span class="theme-chip">${escapeText(t)}</span>`).join('')}</div>` : ''}
        <p class="quiet-footnote">This reflection is not a clinical diagnosis.</p>
      </section>
      <section class="sage-tint-card stack" style="justify-content:space-between">
        <div class="stack">
          <h2>Next step</h2>
          <p>${escapeText(nextStepCopy)}</p>
          ${planReady ? `<div class="plan-strip-pill">${icon('sessions')}<span>${escapeText(totalSess)} planned sessions · Start at your own pace</span></div>` : ''}
        </div>
        <div class="stack" style="gap:.65rem;margin-top:1rem">
          ${r.plan_available ? `<a class="button btn-wide" href="#plan">Open My Plan →</a>` : ''}
          <a class="button secondary btn-wide" href="#home">Back to Home</a>
        </div>
      </section>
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
        <h2>Session focus</h2>
        <p>${escapeText(s.agenda?.goal || 'Working through your session at your own pace.')}</p>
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
  companion.reset();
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
  companion.reset();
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
const companion = createCompanion({
  head, link, escapeText, render, announce,
  getUser: () => currentUser,
});

const pages = {
  home: homePage,
  assessment: assessmentPage,
  outcome: outcomePage,
  session: sessionPage,
  ...workspace.pages,
  ...journey.pages,
  ...handoff.pages,
  ...companion.pages,
};

function render({ focus = false } = {}) {
  const requested = location.hash.slice(1).split('?')[0];
  const route = Object.hasOwn(pages, requested) ? requested : (currentUser?.role === 'clinician' ? 'clinician' : 'home');
  const isClinician = currentUser?.role === 'clinician';
  const navigation = isClinician ? clinicianTabs : patientTabs;

  accountAccess.hidden = false;
  accountAccess.href = currentUser ? (isClinician ? '#clinician-profile' : '#profile') : '#welcome';
  accountAccess.textContent = currentUser ? currentUser.name.split(' ')[0] : 'Sign in / Sign up';

  const crisisNav = document.querySelector('#crisis-nav');
  if (crisisNav) crisisNav.hidden = isClinician;
  const clinBadge = document.querySelector('#clinician-badge');
  if (clinBadge) clinBadge.hidden = !isClinician;

  document.querySelector('.site-header').classList.toggle('patient-nav', !isClinician);
  const brand = document.querySelector('.brand');
  brand.href = isClinician ? '#clinician' : '#home';
  main.classList.toggle('layout-home', route === 'home');

  const activeTabFor = r => {
    if (r === 'plan' || r === 'session') return 'sessions';
    if (r === 'outcome') return 'assessment';
    if (r === 'core10') return 'results';
    if (r === 'activity' || r === 'journal') return 'activities';
    return r;
  };
  const currentTab = activeTabFor(route);
  nav.innerHTML = navigation.map(([path, label, name]) =>
    `<a href="#${path}"${currentTab === path ? ' aria-current="page"' : ''}>${icon(name)}${label}</a>`).join('');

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
  if (act === 'toggle-habit') {
    await api(`/api/daily-goals/${encodeURIComponent(el.dataset.id)}/toggle`, { method: 'POST' }).catch(err => announce(err.message));
    await refreshHome();
    window.dispatchEvent(new CustomEvent('haven:data-changed'));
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
      window.dispatchEvent(new CustomEvent('haven:data-changed'));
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

window.addEventListener('haven:data-changed', () => {
  if (currentUser?.role === 'patient') refreshHome();
});

workspace.attach();
journey.attach();
handoff.attach();
companion.attach();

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
