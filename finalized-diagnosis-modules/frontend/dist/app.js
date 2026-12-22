import { api, uid } from './api.js';
import {
  getSelectedAvatar,
  setSelectedAvatarId,
  renderSessionPortraitCard,
  syncTalkingAnimation,
  stopTalkingAnimation,
  hasSeenContext,
  isMessageRevealed,
} from './avatars.js';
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

const mainElement = document.querySelector('main');
const navigationElement = document.querySelector('#navigation');
const dialogElement = document.querySelector('#dialog');
const accountAccess = document.querySelector('#account-access');
const statusElement = document.querySelector('#status');

let currentUser = null;
let homeData = null;
let currentAssessment = null;
let currentSession = null;
let activeSessionId = null;
let pollTimer = null;
let lastRoute = '';
let lastAssessmentSnapshot = '';
let lastSessionSnapshot = '';

const icon = name => `<svg class="ico" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${icons[name] || ''}</svg>`;
const link = (text, route, secondary = false) => `<a class="button${secondary ? ' secondary' : ''}" href="#${route}">${text}</a>`;
const action = (text, name, secondary = false) => `<button class="button${secondary ? ' secondary' : ''}" type="button" data-action="${name}">${text}</button>`;
const head = (name, copy) => `<header class="page-head"><h1>${name}</h1>${copy ? `<p>${copy}</p>` : ''}</header>`;
const escapeText = text => String(text ?? '').replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));
const panel = (title, copy, controls) => `<section class="surface stack"><h2>${title}</h2><p>${copy}</p>${controls}</section>`;
const announce = copy => {
  statusElement.textContent = copy;
  const messageBox = document.querySelector('#workspace-message');
  if (messageBox && copy) {
    messageBox.textContent = copy;
    messageBox.hidden = false;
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

async function refreshAssessment(assessmentId = null) {
  if (currentUser?.role !== 'patient') return;
  try {
    currentAssessment = await api(assessmentId ? `/api/assessments/${encodeURIComponent(assessmentId)}` : '/api/assessments/current');
  } catch (error) {
    if (error.code === 'NONE') currentAssessment = null;
    else announce(error.message);
  }
}

async function refreshSession(sessionId) {
  if (!sessionId || currentUser?.role !== 'patient') return;
  try {
    currentSession = await api(`/api/therapy/sessions/${encodeURIComponent(sessionId)}`);
  } catch (error) {
    announce(error.message);
  }
}

function getConversationSnapshot(record) {
  if (!record) return '';
  return JSON.stringify([
    record.state,
    (record.messages || []).length,
    Boolean(record.clinician_intervening),
    record.intervening_clinician_name || '',
    Boolean(record.reconnecting),
    Boolean(record.safety_triggered),
  ]);
}

function renderWithPreservedReply(conversationKind) {
  const activeElement = document.activeElement;
  let replyDraft = null;
  if (activeElement && activeElement.name === 'reply' && activeElement.closest(`[data-conversation="${conversationKind}"]`)) {
    replyDraft = {
      value: activeElement.value,
      selectionStart: activeElement.selectionStart,
      selectionEnd: activeElement.selectionEnd,
    };
  }
  render();
  if (replyDraft) {
    const restoredInput = document.querySelector(`[data-conversation="${conversationKind}"] input[name="reply"]`);
    if (restoredInput) {
      restoredInput.value = replyDraft.value;
      restoredInput.focus({ preventScroll: true });
      if (typeof replyDraft.selectionStart === 'number' && typeof replyDraft.selectionEnd === 'number') {
        restoredInput.setSelectionRange(replyDraft.selectionStart, replyDraft.selectionEnd);
      }
    }
  }
}

function scheduleAssessmentPoll(assessmentId) {
  stopPoll();
  const isFastPoll = currentAssessment?.state === 'processing';
  pollTimer = setTimeout(async () => {
    if (!location.hash.startsWith('#assessment') || currentUser?.role !== 'patient') return;
    await refreshAssessment(assessmentId);
    const nextSnapshot = getConversationSnapshot(currentAssessment);
    if (isFastPoll || nextSnapshot !== lastAssessmentSnapshot) {
      lastAssessmentSnapshot = nextSnapshot;
      renderWithPreservedReply('assessment');
    } else if (currentAssessment && currentAssessment.state !== 'complete') {
      scheduleAssessmentPoll(assessmentId);
    }
  }, isFastPoll ? 600 : 2500);
}

function scheduleSessionPoll(sessionId) {
  stopPoll();
  const isFastPoll = currentSession?.state === 'preparing' || currentSession?.state === 'processing';
  pollTimer = setTimeout(async () => {
    if (!location.hash.startsWith('#session') || currentUser?.role !== 'patient') return;
    const previousState = currentSession?.state;
    await refreshSession(sessionId);
    if (previousState !== 'complete' && currentSession?.state === 'complete') {
      window.dispatchEvent(new CustomEvent('haven:data-changed'));
    }
    const nextSnapshot = getConversationSnapshot(currentSession);
    if (isFastPoll || nextSnapshot !== lastSessionSnapshot) {
      lastSessionSnapshot = nextSnapshot;
      renderWithPreservedReply('session');
    } else if (currentSession && currentSession.state !== 'complete') {
      scheduleSessionPoll(sessionId);
    }
  }, isFastPoll ? 600 : 2500);
}

function heroArt() {
  return `<div class="hero-geo" aria-hidden="true">
    <img src="./haven-landscape.png" alt="" class="hero-hills-img">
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
  const nextSession = homeData.next_session || {};
  const totalSessions = homeData.total_sessions || 0;
  const completedSessions = homeData.completed_sessions || 0;
  const hasAssessment = homeData.assessment?.state === 'complete';
  const hasActivePlan = (homeData.stage === 'plan_ready' || homeData.stage === 'plan_approved') && totalSessions > 0;
  const nextSessionNumber = nextSession.number || 1;
  const activeSessionIdValue = homeData.active_session_id;

  let callToActionLabel = 'Start assessment';
  let callToActionRoute = 'assessment';
  let copy = 'Start your assessment whenever you’re ready.';

  if (homeData.stage === 'assessment_not_started') {
    copy = 'Start your assessment whenever you’re ready.';
    callToActionLabel = 'Start assessment';
    callToActionRoute = 'assessment';
  } else if (homeData.stage === 'assessment_in_progress') {
    copy = 'Pick up your assessment right where you left off.';
    callToActionLabel = 'Continue assessment';
    callToActionRoute = 'assessment';
  } else if (homeData.stage === 'assessment_done_no_plan' || homeData.stage === 'plan_generating') {
    copy = 'Your summary is saved — we’re preparing your plan.';
    callToActionLabel = 'View summary';
    callToActionRoute = 'outcome';
  } else if (homeData.stage === 'plan_returned') {
    copy = 'Your clinician is updating your plan.';
    callToActionLabel = 'View My Plan';
    callToActionRoute = 'plan';
  } else if (activeSessionIdValue) {
    copy = `Session ${nextSessionNumber} is in progress — continue whenever you’re ready.`;
    callToActionLabel = `Resume Session ${nextSessionNumber}`;
    callToActionRoute = `session?sid=${encodeURIComponent(activeSessionIdValue)}`;
  } else if (completedSessions >= totalSessions && totalSessions > 0) {
    copy = `You’ve completed all ${totalSessions} sessions in your plan.`;
    callToActionLabel = 'View progress';
    callToActionRoute = 'results';
  } else {
    copy = `Your plan is active — next up is Session ${nextSessionNumber}.`;
    callToActionLabel = 'Open therapy hub';
    callToActionRoute = 'sessions';
  }

  const practices = homeData.practices || [];
  const doneDaily = new Set(homeData.daily_goals_done || []);

  // Daily-seeded shuffle so recommendations & everyday goals rotate fresh each morning
  const daySeed = Math.floor(Date.now() / 86400000);
  const pickDaily = (items, count) => {
    const remainingItems = [...items];
    const selectedItems = [];
    let seed = daySeed;
    while (selectedItems.length < count && remainingItems.length) {
      seed = (seed * 9301 + 49297) % 233280;
      selectedItems.push(remainingItems.splice(seed % remainingItems.length, 1)[0]);
    }
    return selectedItems;
  };
  const allTodayRecommendations = [
    ['cbt', 'plan', 'Name what is here', 'A short thought reframe for today', '2 mins'],
    ['mindfulness', 'activities', 'Return to the breath', 'A guided breathing exercise', '4 mins'],
    ['activation', 'clock', 'Pick one small step', 'Choose an easy everyday action', '5 mins'],
    ['grounding', 'compass', '5-4-3-2-1 Grounding', 'Anchor gently in your senses', '3 mins'],
    ['emotions', 'heart', 'Check in with how you feel', 'Name your mood without judgment', '2 mins'],
  ];
  const todayRecommendations = pickDaily(allTodayRecommendations, 3);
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

  const weeklyRhythm = Array.isArray(homeData.weekly_rhythm) && homeData.weekly_rhythm.length === 7 ? homeData.weekly_rhythm : [0, 0, 0, 0, 0, 0, 0];
  const maxDailyMoments = Math.max(1, ...weeklyRhythm);
  const dayAbbreviations = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];
  const dayNames = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
  const totalMoments = homeData.weekly_total || weeklyRhythm.reduce((sum, count) => sum + count, 0);
  const peakDayIndex = weeklyRhythm.indexOf(Math.max(...weeklyRhythm));
  const rhythmMessage = totalMoments > 0
    ? `${totalMoments} moment${totalMoments === 1 ? '' : 's'} of care this week. ${dayNames[peakDayIndex]} held the most space.`
    : 'No moments logged yet this week — one small step is enough to begin.';

  const latestSession = practices.reduce((maxSession, practice) => Math.max(maxSession, practice.from_session || 0), 0);
  const homework = practices.filter(practice => (practice.from_session || 0) === latestSession);
  const homeworkStrip = homework.length
    ? `<div class="homework-strip">
        <p class="eyebrow-caps" style="margin-bottom:.4rem">Homework · from Session ${escapeText(latestSession)}</p>
        ${homework.map(practice => `<label class="habit-item${practice.done ? ' done' : ''}"><input type="checkbox" data-action="toggle-practice" data-id="${escapeText(practice.id)}" ${practice.done ? 'checked' : ''}><span>${escapeText(practice.text)}</span></label>`).join('')}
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
      ${link(callToActionLabel + ' →', callToActionRoute)}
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
        ${todayRecommendations.map(([key, iconName, title, subtitle, durationLabel]) => `
        <a class="today-row" href="#activity?key=${key}">
          <span class="today-ico">${icon(iconName)}</span>
          <span class="today-meta"><strong>${title}</strong><small>${subtitle}</small></span>
          <span class="pill-min">${durationLabel}</span>
        </a>`).join('')}
      </div>
      ${homeworkStrip}
      ${hasActivePlan
        ? `<a class="next-session-strip" href="#sessions">
            <div>
              <p class="eyebrow-caps" style="margin-bottom:.2rem">Next session · Session ${escapeText(nextSessionNumber)} of ${escapeText(totalSessions)}</p>
              <strong>${escapeText(nextSession.focus || `Session ${nextSessionNumber}`)}</strong>
            </div>
            <span style="font-size:.86rem;font-weight:600;color:var(--green);white-space:nowrap">${nextSession.can_start ? 'Resume →' : 'View →'}</span>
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
        ${dayAbbreviations.map((dayLabel, dayIndex) => {
          const momentCount = weeklyRhythm[dayIndex];
          const barHeight = momentCount > 0 ? Math.max(18, Math.round((momentCount / maxDailyMoments) * 54)) : 10;
          return `<div class="rhythm-col" title="${dayNames[dayIndex]}: ${momentCount}"><span class="rhythm-bar${momentCount === 0 ? ' low' : ''}" style="height:${barHeight}px"></span><span>${dayLabel}</span></div>`;
        }).join('')}
      </div>
      <p class="rhythm-note">${rhythmMessage}</p>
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
  const assessment = currentAssessment;
  if (assessment.state === 'complete') {
    const nextSessionNumber = homeData?.next_session?.number || 1;
    const totalSessions = homeData?.total_sessions || 0;
    const planReady = (homeData?.stage === 'plan_ready' || homeData?.stage === 'plan_approved') && totalSessions > 0;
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
            <li class="disc-step ${planReady ? 'done' : ''}"><span>${planReady ? '✓' : ''}</span><div><strong>2. ${planReady ? 'Your plan is ready' : 'Preparing your plan'}</strong><small>${planReady ? `${totalSessions} planned sessions waiting in Therapy` : 'Your personal roadmap is being prepared'}</small></div></li>
            <li class="disc-step"><span></span><div><strong>3. Start Session ${escapeText(nextSessionNumber)}</strong><small>Begin whenever you feel ready</small></div></li>
          </ul>
        </section>
      </div>`;
  }
  lastAssessmentSnapshot = getConversationSnapshot(assessment);
  if (assessment.state === 'processing' || assessment.state === 'awaiting_reply' || assessment.clinician_intervening) {
    scheduleAssessmentPoll(assessment.assessment_id);
  }

  const exchange = (assessment.messages || []).map(message => {
    if (message.speaker === 'clinician') {
      return `<div class="bubble clinician">
        <strong>${escapeText(message.clinician_name || 'Your Clinician')} · Clinician</strong>
        <p>${escapeText(message.text)}</p>
      </div>`;
    }
    return `<div class="bubble ${message.speaker === 'patient' ? 'user' : ''}">
      <strong>${message.speaker === 'patient' ? 'You' : 'Haven'}</strong>
      <p>${escapeText(message.text)}</p>
    </div>`;
  }).join('');

  const clinicianBanner = assessment.clinician_intervening
    ? `<p class="note mon-clinician-banner">Your clinician (${escapeText(assessment.intervening_clinician_name || 'Clinician')}) has joined this conversation directly.</p>`
    : '';

  let controls = '';
  if (assessment.clinician_intervening) {
    controls = `<form class="composer" data-conversation="assessment">
      <label><span>Your reply to your clinician</span><input name="reply" type="text" maxlength="4000" placeholder="Type your reply…" autocomplete="off" required></label>
      <button class="button" type="submit">Send reply</button>
    </form>`;
  } else if (assessment.state === 'processing') {
    controls = `<p class="note">${assessment.reconnecting ? 'Reconnecting to the AI provider… your reply is saved.' : 'Thinking…'}</p>`;
  } else if (assessment.state === 'failed') {
    controls = `<div class="stack">
      <p class="note" role="alert">${escapeText(assessment.error || 'Something went wrong while processing your reply.')}</p>
      <div class="button-row">
        ${assessment.can_retry ? action('Retry saved reply', 'retry-assessment') : link('Return Home', 'home', true)}
      </div>
    </div>`;
  } else if (assessment.state === 'paused') {
    controls = `<div class="stack">
      <p class="note">Assessment paused.</p>
      ${action('Resume assessment', 'resume-assessment')}
    </div>`;
  } else if (assessment.question) {
    controls = `<form class="composer" data-conversation="assessment">
      <label><span>Your reply</span><input name="reply" type="text" maxlength="4000" placeholder="Type your reply…" autocomplete="off" required></label>
      <button class="button" type="submit">Send reply</button>
    </form>`;
  }

  return head('Your assessment conversation', 'Take a moment to read each question before you reply.') +
    `<div class="columns">
      <section class="surface">${clinicianBanner}<div class="chat-history" aria-label="Assessment conversation">${exchange}</div>${controls}</section>
      <aside class="surface stack">
        <h2>At your pace</h2>
        <p>Replies recorded: ${assessment.accepted_replies || 0}</p>
        ${assessment.state === 'awaiting_reply' ? action('End assessment early', 'end-assessment', true) : ''}
        ${link('Crisis Help', 'crisis', true)}
      </aside>
    </div>`;
}

function softenSummaryTitle(rawTitle) {
  const trimmedTitle = String(rawTitle || '').trim();
  if (!trimmedTitle || /^assessment complete$/i.test(trimmedTitle)) return 'What came through in your reflection';
  return trimmedTitle;
}

function extractThemes(text) {
  const lowercaseText = String(text || '').toLowerCase();
  const candidates = [
    [/guilt|shame|worthless|self[- ]crit|blame|burden|ugly|fail/, 'Heavy self-criticism'],
    [/sleep|insomnia|waking|tired|exhaust|fatigue/, 'Interrupted sleep'],
    [/interest|pleasure|enjoy|anhedonia|numb|empty|flat/, 'Lower enjoyment'],
    [/anxio|worry|tense|panic|overwhelm|racing/, 'Feeling stretched thin'],
    [/alone|isolat|withdraw|friend|people|connect/, 'Pulling back from others'],
    [/concentrat|focus|fog|decision|work|study/, 'Difficulty focusing'],
  ];
  return candidates.filter(([pattern]) => pattern.test(lowercaseText)).map(([, label]) => label).slice(0, 4);
}

function softenReflectionCopy(rawText) {
  const text = String(rawText || '').trim();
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
  const result = currentAssessment.result || {};
  const rawSummary = result.summary || currentAssessment.closing_text || '';
  const gentleTitle = softenSummaryTitle(result.title);
  const gentleCopy = softenReflectionCopy(rawSummary);
  const patientWords = (currentAssessment.messages || []).filter(message => message.speaker === 'patient').map(message => message.text).join(' ');
  const themes = extractThemes(`${rawSummary} ${patientWords}`);
  const totalSessions = homeData?.total_sessions || 0;
  const planStatus = homeData?.plan?.status || (result.plan_available ? 'ready' : 'none');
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
        <div class="theme-chip-row">${themes.map(theme => `<span class="theme-chip">${escapeText(theme)}</span>`).join('')}</div>` : ''}
        <p class="quiet-footnote">This reflection is not a clinical diagnosis.</p>
      </section>
      <section class="sage-tint-card stack" style="justify-content:space-between">
        <div class="stack">
          <h2>Next step</h2>
          <p>${escapeText(nextStepCopy)}</p>
          ${planReady && totalSessions > 0 ? `<div class="plan-strip-pill">${icon('sessions')}<span>${escapeText(totalSessions)} planned sessions · Start at your own pace</span></div>` : ''}
        </div>
        <div class="stack" style="gap:.65rem;margin-top:1rem">
          ${result.plan_available ? `<a class="button btn-wide" href="#plan">Open My Plan →</a>` : ''}
          <a class="button secondary btn-wide" href="#home">Back to Home</a>
        </div>
      </section>
    </div>`;
}

function sessionPage() {
  if (!currentUser) return head('Therapy session', 'Sign in first.') + link('Sign in', 'signin');
  const sessionId = activeSessionId || new URLSearchParams(location.hash.split('?')[1] ?? '').get('sid');
  if (!sessionId) return journey.pages.sessions();
  if (!currentSession || currentSession.session_id !== sessionId) {
    refreshSession(sessionId).then(() => render());
    return head('Therapy session', 'Loading session…');
  }
  const session = currentSession;
  const avatar = getSelectedAvatar(currentUser);
  lastSessionSnapshot = getConversationSnapshot(session);
  if (session.state === 'preparing' || session.state === 'processing' || session.state === 'awaiting_reply' || session.clinician_intervening) {
    scheduleSessionPoll(sessionId);
  }

  const ctxKey = `session:${sessionId}`;
  const seenBefore = hasSeenContext(ctxKey);
  let tIdx = 0;
  const exchange = (session.messages || []).map(message => {
    if (message.speaker === 'clinician') {
      return `<div class="bubble clinician">
        <strong>${escapeText(message.clinician_name || 'Your Clinician')} · Clinician</strong>
        <p>${escapeText(message.text)}</p>
      </div>`;
    }
    if (message.speaker === 'therapist') {
      tIdx += 1;
      const msgKey = `${sessionId}:t:${tIdx}:${String(message.text || '').slice(0, 32)}`;
      const hideInitially = seenBefore && !isMessageRevealed(msgKey);
      return `<div class="bubble">
        <strong>${escapeText(avatar.name)}</strong>
        <p data-reveal-key="${escapeText(msgKey)}">${hideInitially ? '' : escapeText(message.text)}</p>
      </div>`;
    }
    return `<div class="bubble user">
      <strong>You</strong>
      <p>${escapeText(message.text)}</p>
    </div>`;
  }).join('');

  const clinicianBanner = session.clinician_intervening
    ? `<p class="note mon-clinician-banner">Your clinician (${escapeText(session.intervening_clinician_name || 'Clinician')}) has joined this conversation directly.</p>`
    : '';

  let controls = '';
  if (session.state === 'preparing' || session.state === 'processing') {
    controls = `<p class="note">${session.reconnecting ? 'Reconnecting to the AI provider… your reply is saved.' : session.state === 'preparing' ? 'Preparing your session agenda…' : 'Thinking…'}</p>`;
  } else if (session.state === 'failed') {
    controls = `<div class="stack">
      <p class="note" role="alert">${escapeText(session.error || 'The therapist turn failed.')}</p>
      <div class="button-row">${action('Retry last turn', 'retry-session')}</div>
    </div>`;
  } else if (session.state === 'complete') {
    const summary = session.summary || {};
    controls = `<div class="stack">
      <p class="note"><strong>Session complete.</strong>${summary.note ? ' ' + escapeText(summary.note) : ''}</p>
      ${Array.isArray(summary.homework) && summary.homework.length ? `<p><strong>Practice:</strong> ${escapeText(summary.homework.join('; '))}</p>` : ''}
      <div class="button-row">
        <button type="button" class="button" data-journey="open-feedback" data-id="${escapeText(sessionId)}">Leave session feedback</button>
        ${link('Back to Therapy', 'sessions', true)}
      </div>
    </div>`;
  } else {
    controls = `<form class="composer" data-conversation="session">
      <label><span>${session.clinician_intervening ? 'Your reply to your clinician' : 'Your reply'}</span><input name="reply" type="text" maxlength="4000" placeholder="Type your reply…" autocomplete="off" required></label>
      <button class="button" type="submit">Send reply</button>
    </form>`;
  }

  return head(`Session ${session.number}`, session.agenda?.patient_summary ? escapeText(session.agenda.patient_summary) : '') +
    `<div class="columns">
      <section class="surface">${clinicianBanner}<div class="chat-history" aria-label="Therapy conversation">${exchange}</div>${controls}</section>
      <aside class="stack">
        ${renderSessionPortraitCard(currentUser, {
          contextKey: `session:${sessionId}`,
          isThinking: session.state === 'preparing' || session.state === 'processing',
          switcherOpen: Boolean(window.__havenAvatarSwitcherOpen),
        })}
        <section class="surface stack">
          ${session.safety_triggered ? `<p class="note">Crisis support is available at any time. ${link('Crisis Help', 'crisis', true)}</p>` : ''}
          ${session.agenda?.patient_quote ? `<p style="font-style:italic;color:var(--muted);font-size:.92rem;margin:0">“${escapeText(session.agenda.patient_quote)}”</p>` : ''}
          ${session.state === 'awaiting_reply' ? action('End session', 'end-session', true) : ''}
          ${link('Back to Therapy', 'sessions', true)}
        </section>
      </aside>
    </div>`;
}

function openSession(sessionId) {
  activeSessionId = sessionId;
  currentSession = null;
  go('session?sid=' + encodeURIComponent(sessionId));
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
  const clinicianBadge = document.querySelector('#clinician-badge');
  if (clinicianBadge) clinicianBadge.hidden = !isClinician;

  document.querySelector('.site-header').classList.toggle('patient-nav', !isClinician);
  const brand = document.querySelector('.brand');
  brand.href = isClinician ? '#clinician' : '#home';
  mainElement.classList.toggle('layout-home', route === 'home');

  const activeTabFor = routeName => {
    if (routeName === 'plan' || routeName === 'session') return 'sessions';
    if (routeName === 'outcome') return 'assessment';
    if (routeName === 'core10') return 'results';
    if (routeName === 'activity' || routeName === 'journal') return 'activities';
    return routeName;
  };
  const currentTab = activeTabFor(route);
  navigationElement.innerHTML = navigation.map(([path, label, name]) =>
    `<a href="#${path}"${currentTab === path ? ' aria-current="page"' : ''}>${icon(name)}${label}</a>`).join('');

  const prevChat = route === lastRoute ? mainElement.querySelector('.chat-history') : null;
  const prevChatState = prevChat
    ? {
        scrollTop: prevChat.scrollTop,
        wasNearBottom: (prevChat.scrollHeight - prevChat.scrollTop - prevChat.clientHeight) < 48,
        bubbleCount: prevChat.querySelectorAll('.bubble').length,
      }
    : null;

  mainElement.innerHTML = `<div class="${route === lastRoute ? '' : 'page-enter'}">${workspace.renderMessage}${pages[route]()}</div>`;

  const nextChat = mainElement.querySelector('.chat-history');
  if (nextChat) {
    const nextBubbleCount = nextChat.querySelectorAll('.bubble').length;
    if (!prevChatState || prevChatState.wasNearBottom || nextBubbleCount > prevChatState.bubbleCount) {
      nextChat.scrollTop = nextChat.scrollHeight;
    } else {
      nextChat.scrollTop = prevChatState.scrollTop;
    }
  }
  if (route === 'session' && currentSession) {
    const tMsgs = (currentSession.messages || []).filter(m => m.speaker === 'therapist');
    const allKeys = tMsgs.map((m, i) => `${currentSession.session_id}:t:${i + 1}:${String(m.text || '').slice(0, 32)}`);
    const lastT = tMsgs[tMsgs.length - 1];
    syncTalkingAnimation({
      contextKey: `session:${currentSession.session_id}`,
      allTherapistKeys: allKeys,
      messageKey: allKeys.length ? allKeys[allKeys.length - 1] : '',
      messageText: lastT?.text || '',
      isThinking: currentSession.state === 'preparing' || currentSession.state === 'processing',
      user: currentUser,
    });
  } else if (route !== 'between') {
    stopTalkingAnimation();
    if (route !== lastRoute) window.__havenAvatarSwitcherOpen = false;
  }
  if (focus && route !== lastRoute) {
    mainElement.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  lastRoute = route;
}

document.addEventListener('click', event => {
  const pickBtn = event.target.closest('[data-avatar-pick]');
  if (pickBtn) {
    const nextAvatar = setSelectedAvatarId(currentUser, pickBtn.dataset.avatarPick);
    window.__havenAvatarSwitcherOpen = false;
    announce(`Therapist avatar set to ${nextAvatar.name}.`);
    render();
    return;
  }
  const toggleSwitchBtn = event.target.closest('[data-avatar-toggle-switch]');
  if (toggleSwitchBtn) {
    window.__havenAvatarSwitcherOpen = !window.__havenAvatarSwitcherOpen;
    render();
  }
});

mainElement.addEventListener('input', event => {
  if (event.target.matches('[data-conversation="session"] input[name="reply"], [data-journey-form="talk"] input[name="text"]')) {
    stopTalkingAnimation();
  }
});

document.addEventListener('click', async event => {
  const actionElement = event.target.closest('[data-action]');
  if (!actionElement) return;
  const actionName = actionElement.dataset.action;
  if (actionName === 'toggle-practice') {
    await api(`/api/practices/${encodeURIComponent(actionElement.dataset.id)}/toggle`, { method: 'POST' }).catch(error => announce(error.message));
    await refreshHome();
    render();
    return;
  }
  if (actionName === 'toggle-habit') {
    await api(`/api/daily-goals/${encodeURIComponent(actionElement.dataset.id)}/toggle`, { method: 'POST' }).catch(error => announce(error.message));
    await refreshHome();
    window.dispatchEvent(new CustomEvent('haven:data-changed'));
    render();
    return;
  }
  actionElement.disabled = true;
  try {
    if (actionName === 'begin-assessment') {
      currentAssessment = await api('/api/assessments', { method: 'POST' });
      render();
    } else if (actionName === 'retry-assessment' && currentAssessment) {
      currentAssessment = await api(`/api/assessments/${encodeURIComponent(currentAssessment.assessment_id)}/retry`, { method: 'POST' });
      render();
    } else if (actionName === 'resume-assessment' && currentAssessment) {
      currentAssessment = await api(`/api/assessments/${encodeURIComponent(currentAssessment.assessment_id)}/resume`, { method: 'POST' });
      render();
    } else if (actionName === 'end-assessment' && currentAssessment) {
      currentAssessment = await api(`/api/assessments/${encodeURIComponent(currentAssessment.assessment_id)}/end`, { method: 'POST' });
      render();
    } else if (actionName === 'retry-session' && currentSession) {
      currentSession = await api(`/api/therapy/sessions/${encodeURIComponent(currentSession.session_id)}/retry`, { method: 'POST' });
      render();
    } else if (actionName === 'end-session' && currentSession) {
      currentSession = await api(`/api/therapy/sessions/${encodeURIComponent(currentSession.session_id)}/end`, { method: 'POST' });
      window.dispatchEvent(new CustomEvent('haven:data-changed'));
      render();
    }
  } catch (error) {
    render();
    announce(error.message);
  } finally {
    actionElement.disabled = false;
  }
});

mainElement.addEventListener('submit', async event => {
  const kind = event.target.dataset.conversation;
  if (!kind) return;
  event.preventDefault();
  const value = String(new FormData(event.target).get('reply') ?? '').trim();
  if (!value) return;
  const submitButton = event.submitter;
  if (submitButton) submitButton.disabled = true;

  if (kind === 'assessment' && currentAssessment && (currentAssessment.question || currentAssessment.clinician_intervening)) {
    const previousAssessment = {
      ...currentAssessment,
      messages: [...(currentAssessment.messages || [])],
    };
    const questionId = currentAssessment.question?.question_id || 'clinician_chat';
    const isIntervening = Boolean(currentAssessment.clinician_intervening);
    stopPoll();
    currentAssessment = {
      ...currentAssessment,
      state: isIntervening ? currentAssessment.state : 'processing',
      question: isIntervening ? currentAssessment.question : null,
      messages: [...(currentAssessment.messages || []), { speaker: 'patient', text: value, question_id: questionId }],
    };
    render();
    stopPoll();
    try {
      currentAssessment = await api(`/api/assessments/${encodeURIComponent(previousAssessment.assessment_id)}/replies`, {
        method: 'POST',
        body: {
          question_id: questionId,
          text: value,
          idempotency_key: uid(),
        },
      });
      render();
    } catch (error) {
      currentAssessment = previousAssessment;
      render();
      const restoredInput = document.querySelector('[data-conversation="assessment"] input[name="reply"]');
      if (restoredInput) {
        restoredInput.value = value;
        restoredInput.focus({ preventScroll: true });
      }
      announce(error.message);
    } finally {
      if (submitButton) submitButton.disabled = false;
    }
    return;
  }

  if (kind === 'session' && currentSession) {
    const previousSession = {
      ...currentSession,
      messages: [...(currentSession.messages || [])],
    };
    const isIntervening = Boolean(currentSession.clinician_intervening);
    if (!isIntervening) stopTalkingAnimation({ isThinking: true, flush: true });
    stopPoll();
    currentSession = {
      ...currentSession,
      state: isIntervening ? currentSession.state : 'processing',
      messages: [...(currentSession.messages || []), { speaker: 'patient', text: value }],
    };
    render();
    try {
      currentSession = await api(`/api/therapy/sessions/${encodeURIComponent(previousSession.session_id)}/replies`, {
        method: 'POST',
        body: { text: value, turn_id: uid() },
      });
      render();
    } catch (error) {
      currentSession = previousSession;
      render();
      const restoredInput = document.querySelector('[data-conversation="session"] input[name="reply"]');
      if (restoredInput) {
        restoredInput.value = value;
        restoredInput.focus({ preventScroll: true });
      }
      announce(error.message);
    } finally {
      if (submitButton) submitButton.disabled = false;
    }
    return;
  }

  if (submitButton) submitButton.disabled = false;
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
    const currentUserResponse = await api('/api/me');
    currentUser = currentUserResponse.user;
    if (currentUser.role === 'patient') {
      await Promise.all([refreshHome(), refreshAssessment()]);
    }
  } catch {
    currentUser = null;
  }
  render();
})();
