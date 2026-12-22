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
    talkSrc: './avatars/caitlyn_talk.png',
  },
  barry: {
    id: 'barry',
    name: 'Barry',
    idleSrc: './avatars/barry_idle.png',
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
  for (const src of [avatar.idleSrc, avatar.talkSrc]) {
    if (!src || preloaded.has(src)) continue;
    preloaded.add(src);
    const img = new Image();
    img.src = src;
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

// ------------------------------------------------------------------ Talking controller ---

let talkIntervalId = null;
let talkEndTimerId = null;
let talkFrameOpen = false;
let activeSpeakingContext = null;
let activeAvatar = null;
const seenMessageByContext = new Map();

function applyPortraitVisuals(isSpeaking, isThinking = false) {
  const img = document.querySelector('[data-avatar-portrait]');
  const frame = document.querySelector('[data-avatar-frame]');
  const statusEl = document.querySelector('[data-avatar-status]');
  if (!img || !activeAvatar) return;

  if (isSpeaking) {
    const nextSrc = talkFrameOpen ? activeAvatar.talkSrc : activeAvatar.idleSrc;
    if (img.getAttribute('src') !== nextSrc) img.setAttribute('src', nextSrc);
    if (frame) frame.classList.add('is-speaking');
    if (statusEl) {
      statusEl.textContent = 'Speaking';
      statusEl.dataset.state = 'speaking';
    }
  } else {
    if (img.getAttribute('src') !== activeAvatar.idleSrc) img.setAttribute('src', activeAvatar.idleSrc);
    if (frame) frame.classList.remove('is-speaking');
    if (statusEl) {
      statusEl.textContent = isThinking ? 'Thinking…' : 'Listening';
      statusEl.dataset.state = isThinking ? 'thinking' : 'listening';
    }
  }
}

export function stopTalkingAnimation({ isThinking = false } = {}) {
  if (talkIntervalId) {
    clearInterval(talkIntervalId);
    talkIntervalId = null;
  }
  if (talkEndTimerId) {
    clearTimeout(talkEndTimerId);
    talkEndTimerId = null;
  }
  talkFrameOpen = false;
  activeSpeakingContext = null;
  applyPortraitVisuals(false, isThinking);
}

export function isCurrentlySpeaking(contextKey) {
  return Boolean(talkIntervalId && activeSpeakingContext === contextKey);
}

/**
 * Sync the talking animation after a render.
 * - First time a contextKey is observed, records the latest therapist message without animating old history.
 * - When a genuinely new therapist message arrives, runs a 2.2s–3.5s idle<->talk swap (170ms) + gentle bob.
 * - Polling re-renders while speaking keep the existing animation running smoothly without flicker/restart.
 */
export function syncTalkingAnimation({ contextKey, messageKey, messageText = '', isThinking = false, user }) {
  activeAvatar = getSelectedAvatar(user);

  if (isThinking) {
    stopTalkingAnimation({ isThinking: true });
    return;
  }

  if (!messageKey) {
    if (!isCurrentlySpeaking(contextKey)) applyPortraitVisuals(false, false);
    return;
  }

  const prevKey = seenMessageByContext.get(contextKey);
  if (prevKey === undefined) {
    seenMessageByContext.set(contextKey, messageKey);
    if (!isCurrentlySpeaking(contextKey)) applyPortraitVisuals(false, false);
    return;
  }

  if (prevKey === messageKey) {
    // Re-render (e.g. poll) while already speaking: immediately re-apply current frame so DOM stays in sync
    applyPortraitVisuals(isCurrentlySpeaking(contextKey), false);
    return;
  }

  // Brand-new therapist reply arrived!
  seenMessageByContext.set(contextKey, messageKey);
  stopTalkingAnimation({ isThinking: false });
  activeSpeakingContext = contextKey;
  talkFrameOpen = true;
  applyPortraitVisuals(true, false);

  const durationMs = Math.max(2200, Math.min(3500, 1900 + String(messageText || '').length * 9));
  talkIntervalId = setInterval(() => {
    talkFrameOpen = !talkFrameOpen;
    applyPortraitVisuals(true, false);
  }, 170);

  talkEndTimerId = setTimeout(() => {
    stopTalkingAnimation({ isThinking: false });
  }, durationMs);
}

export function primeConversationContext(contextKey, messageKey) {
  if (contextKey && messageKey !== undefined) {
    seenMessageByContext.set(contextKey, messageKey);
  }
}

export function renderSessionPortraitCard(user, { contextKey = '', isThinking = false, switcherOpen = false } = {}) {
  const avatar = getSelectedAvatar(user);
  activeAvatar = avatar;
  const speaking = isCurrentlySpeaking(contextKey);
  const src = speaking && talkFrameOpen ? avatar.talkSrc : avatar.idleSrc;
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
