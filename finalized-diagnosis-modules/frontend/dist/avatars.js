/**
 * Shared pixel-art therapist avatar registry, localStorage persistence,
 * picker/portrait markup helpers, and zero-flicker talking animation controller.
 */

export const DEFAULT_AVATAR_ID = 'caitlyn';

export const AVATARS = {
  caitlyn: {
    id: 'caitlyn',
    name: 'Caitlyn',
    idleSrc: './avatars/caitlyn_idle.png',
    thinkSrc: './avatars/caitlyn_think.png',
    talkSrc: './avatars/caitlyn_talk.png',
  },
  barry: {
    id: 'barry',
    name: 'Barry',
    idleSrc: './avatars/barry_idle.png',
    thinkSrc: './avatars/barry_think.png',
    talkSrc: './avatars/barry_talk.png',
  },
};

export const AVATAR_LIST = [AVATARS.caitlyn, AVATARS.barry];

const preloaded = new Set();

function storageKey(user) {
  return `haven_therapist_avatar:${user?.id || 'guest'}`;
}

export function getSelectedAvatarId(user) {
  try {
    const saved = localStorage.getItem(storageKey(user));
    if (saved && AVATARS[saved]) return saved;
  } catch {
    // Ignore storage errors in restricted contexts
  }
  return DEFAULT_AVATAR_ID;
}

export function getSelectedAvatar(user) {
  const avatar = AVATARS[getSelectedAvatarId(user)] || AVATARS[DEFAULT_AVATAR_ID];
  preloadAvatar(avatar);
  return avatar;
}

export function setSelectedAvatarId(user, avatarId) {
  if (!AVATARS[avatarId]) return getSelectedAvatar(user);
  try {
    localStorage.setItem(storageKey(user), avatarId);
  } catch {
    // Ignore storage errors
  }
  const avatar = AVATARS[avatarId];
  preloadAvatar(avatar);
  return avatar;
}

export function preloadAvatar(avatar) {
  if (!avatar) return;
  for (const src of [avatar.idleSrc, avatar.thinkSrc || avatar.idleSrc, avatar.talkSrc]) {
    if (!src || preloaded.has(src)) continue;
    preloaded.add(src);
    const img = new Image();
    img.src = src;
    img.decode?.().catch(() => {});
  }
}

function escapeHtml(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export function renderAvatarPickerGrid(user, { compact = false } = {}) {
  const selectedId = getSelectedAvatarId(user);
  return `<div class="avatar-picker-grid${compact ? ' is-compact' : ''}" role="radiogroup" aria-label="Choose your therapist avatar">
    ${AVATAR_LIST.map(avatar => {
      const isSelected = avatar.id === selectedId;
      return `<button type="button" class="avatar-tile${isSelected ? ' is-selected' : ''}" data-avatar-pick="${avatar.id}" role="radio" aria-checked="${isSelected ? 'true' : 'false'}">
        <span class="avatar-tile-frame">
          <img class="avatar-tile-img" src="${avatar.idleSrc}" alt="${escapeHtml(avatar.name)}">
          ${isSelected ? '<span class="avatar-tile-check" aria-hidden="true">✓</span>' : ''}
        </span>
        <span class="avatar-tile-name">${escapeHtml(avatar.name)}</span>
        ${isSelected ? '<span class="avatar-tile-badge">Selected</span>' : ''}
      </button>`;
    }).join('')}
  </div>`;
}

// ------------------------------------------------------------------ 3-state portrait + word-by-word reveal controller ---

let revealTimerId = null;
let activeSpeakingContext = null;
let activeReveal = null;
let activeAvatar = null;
const seenContexts = new Set();
const revealedMessages = new Set();

function prefersReducedMotion() {
  try {
    return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
  } catch {
    return false;
  }
}

function findRevealEl(key) {
  if (!key) return null;
  const els = document.querySelectorAll('[data-reveal-key]');
  for (const el of els) {
    if (el.getAttribute('data-reveal-key') === key) return el;
  }
  return null;
}

function scrollChatIfNearBottom(el) {
  const chat = el?.closest?.('.chat-history');
  if (!chat) return;
  const dist = chat.scrollHeight - chat.scrollTop - chat.clientHeight;
  if (dist < 140) chat.scrollTop = chat.scrollHeight;
}

export function isMessageRevealed(key) {
  return !key || revealedMessages.has(key);
}

export function hasSeenContext(contextKey) {
  return seenContexts.has(contextKey);
}

function applyPortraitVisuals(state, overrideSrc = null) {
  const img = document.querySelector('[data-avatar-portrait]');
  const frame = document.querySelector('[data-avatar-frame]');
  const statusEl = document.querySelector('[data-avatar-status]');
  if (!img || !activeAvatar) return;

  const thinkSrc = activeAvatar.thinkSrc || activeAvatar.idleSrc;
  const defaultSrc = state === 'speaking' ? activeAvatar.talkSrc : state === 'thinking' ? thinkSrc : activeAvatar.idleSrc;
  const nextSrc = overrideSrc || defaultSrc;
  const statusText = state === 'speaking' ? 'Speaking' : state === 'thinking' ? 'Thinking…' : 'Listening';

  if (img.getAttribute('src') !== nextSrc) img.setAttribute('src', nextSrc);
  if (frame) frame.classList.toggle('is-speaking', state === 'speaking');
  if (statusEl) {
    statusEl.textContent = statusText;
    statusEl.dataset.state = state;
  }
}

export function stopTalkingAnimation({ isThinking = false, flush = true } = {}) {
  if (revealTimerId) {
    clearTimeout(revealTimerId);
    revealTimerId = null;
  }
  if (activeReveal) {
    if (flush) {
      const el = findRevealEl(activeReveal.fullKey);
      if (el) {
        el.textContent = activeReveal.fullText;
        scrollChatIfNearBottom(el);
      }
    }
    revealedMessages.add(activeReveal.fullKey);
    activeReveal = null;
  }
  activeSpeakingContext = null;
  applyPortraitVisuals(isThinking ? 'thinking' : 'listening');
}

export function isCurrentlySpeaking(contextKey) {
  return Boolean(activeReveal && activeSpeakingContext === contextKey);
}

function tickReveal() {
  if (!activeReveal) return;
  const r = activeReveal;
  const el = findRevealEl(r.fullKey);

  if (r.index >= r.tokens.length) {
    // Final word finished: immediately return to idleSrc / Listening
    if (el) {
      el.textContent = r.fullText;
      scrollChatIfNearBottom(el);
    }
    revealedMessages.add(r.fullKey);
    revealTimerId = null;
    activeReveal = null;
    activeSpeakingContext = null;
    applyPortraitVisuals('listening', activeAvatar?.idleSrc);
    return;
  }

  const tok = r.tokens[r.index++];
  r.shown += tok;
  if (el) {
    el.textContent = r.shown;
    scrollChatIfNearBottom(el);
  }

  const isPunctPause = /[.?!]\s*$|\n/.test(tok);
  const isWord = /\S/.test(tok);
  if (isWord) r.wordsShown += 1;

  if (isPunctPause) {
    // Hold idleSrc briefly on natural sentence punctuation pauses
    applyPortraitVisuals('speaking', activeAvatar?.idleSrc);
    revealTimerId = setTimeout(tickReveal, 160);
  } else {
    // Swap cleanly between talkSrc and idleSrc every 2 words
    if (isWord && r.wordsShown % 2 === 1) r.mouthOpen = !r.mouthOpen;
    const frameSrc = r.mouthOpen ? activeAvatar?.talkSrc : activeAvatar?.idleSrc;
    applyPortraitVisuals('speaking', frameSrc);
    revealTimerId = setTimeout(tickReveal, 45);
  }
}

/**
 * Sync the 3 steady single-image avatar states + word-by-word reveal for newly arrived therapist replies:
 * - First time a contextKey loads: mark all existing messages revealed (never re-type history).
 * - While backend is preparing/processing: thinkSrc / Thinking…
 * - When a genuinely new therapist reply arrives: reveal word-by-word while syncing talkSrc/idleSrc every 2 words.
 * - Exact millisecond reveal finishes (or skipped/user types): idleSrc / Listening.
 */
export function syncTalkingAnimation({ contextKey, allTherapistKeys = [], messageKey, messageText = '', isThinking = false, user }) {
  activeAvatar = getSelectedAvatar(user);

  if (!seenContexts.has(contextKey)) {
    seenContexts.add(contextKey);
    for (const k of allTherapistKeys) {
      if (k) revealedMessages.add(k);
    }
    if (messageKey) revealedMessages.add(messageKey);
    applyPortraitVisuals(isThinking ? 'thinking' : 'listening');
    return;
  }

  if (isThinking) {
    stopTalkingAnimation({ isThinking: true, flush: true });
    return;
  }

  if (!messageKey) {
    if (!isCurrentlySpeaking(contextKey)) applyPortraitVisuals('listening');
    return;
  }

  if (activeReveal && activeReveal.fullKey === messageKey) {
    const el = findRevealEl(messageKey);
    if (el) el.textContent = activeReveal.shown;
    const frameSrc = activeReveal.mouthOpen ? activeAvatar.talkSrc : activeAvatar.idleSrc;
    applyPortraitVisuals('speaking', frameSrc);
    return;
  }

  if (revealedMessages.has(messageKey)) {
    if (!isCurrentlySpeaking(contextKey)) applyPortraitVisuals('listening');
    return;
  }

  // Brand-new therapist reply arrived!
  if (prefersReducedMotion()) {
    revealedMessages.add(messageKey);
    const el = findRevealEl(messageKey);
    if (el) el.textContent = messageText;
    applyPortraitVisuals('listening');
    return;
  }

  stopTalkingAnimation({ isThinking: false, flush: true });
  const tokens = String(messageText || '').match(/\S+\s*|\s+/g) || [];
  if (!tokens.length) {
    revealedMessages.add(messageKey);
    applyPortraitVisuals('listening');
    return;
  }

  activeSpeakingContext = contextKey;
  activeReveal = {
    contextKey,
    fullKey: messageKey,
    fullText: String(messageText || ''),
    tokens,
    index: 0,
    shown: '',
    wordsShown: 0,
    mouthOpen: true,
  };
  const el = findRevealEl(messageKey);
  if (el) el.textContent = '';
  applyPortraitVisuals('speaking', activeAvatar.talkSrc);
  revealTimerId = setTimeout(tickReveal, 40);
}

// Immediately finish reveal + return to Listening when the user starts typing
document.addEventListener('input', event => {
  if (!activeReveal) return;
  if (event.target?.matches?.('input[name="reply"], textarea[name="reply"], input[name="text"], textarea[name="text"]')) {
    stopTalkingAnimation({ isThinking: false, flush: true });
  }
});

// Immediately finish reveal when the user clicks the revealing message bubble
document.addEventListener('click', event => {
  if (!activeReveal) return;
  const bubble = event.target?.closest?.('.bubble');
  if (bubble?.querySelector?.('[data-reveal-key]')) {
    stopTalkingAnimation({ isThinking: false, flush: true });
  }
});

export function primeConversationContext(contextKey, messageKey) {
  if (contextKey) seenContexts.add(contextKey);
  if (messageKey) revealedMessages.add(messageKey);
}

export function renderSessionPortraitCard(user, { contextKey = '', isThinking = false, switcherOpen = false } = {}) {
  const avatar = getSelectedAvatar(user);
  activeAvatar = avatar;
  const speaking = !isThinking && isCurrentlySpeaking(contextKey);
  const thinkSrc = avatar.thinkSrc || avatar.idleSrc;
  const src = speaking ? (activeReveal?.mouthOpen ? avatar.talkSrc : avatar.idleSrc) : isThinking ? thinkSrc : avatar.idleSrc;
  const statusText = speaking ? 'Speaking' : isThinking ? 'Thinking…' : 'Listening';
  const statusState = speaking ? 'speaking' : isThinking ? 'thinking' : 'listening';

  return `<section class="surface avatar-portrait-card">
    <div class="avatar-portrait-frame${speaking ? ' is-speaking' : ''}" data-avatar-frame>
      <img class="avatar-portrait-img" data-avatar-portrait src="${src}" alt="${escapeHtml(avatar.name)}">
    </div>
    <div class="avatar-portrait-bar">
      <div class="avatar-portrait-meta">
        <strong class="avatar-portrait-name">${escapeHtml(avatar.name)}</strong>
        <span class="avatar-status-pill" data-avatar-status data-state="${statusState}">${statusText}</span>
      </div>
      <button type="button" class="button secondary avatar-switch-btn" data-avatar-toggle-switch aria-expanded="${switcherOpen ? 'true' : 'false'}">${switcherOpen ? 'Done' : 'Switch'}</button>
    </div>
    ${switcherOpen ? `<div class="avatar-inline-chooser">${renderAvatarPickerGrid(user, { compact: true })}</div>` : ''}
  </section>`;
}
