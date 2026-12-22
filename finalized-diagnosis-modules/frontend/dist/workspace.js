import { api, formatDate } from './api.js';
import { renderAvatarPickerGrid } from './avatars.js';

const selfCareIcons = {
  mindfulness: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 20h10m-5 0v-8m0 1C6 13 4 10 4 5c5 0 8 2 8 8Zm0-2c0-5 3-7 8-7 0 5-3 7-8 7Z"/></svg>',
  grounding: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="18" rx="7" ry="2.5"/><ellipse cx="12" cy="13" rx="5" ry="2"/><ellipse cx="12" cy="8.5" rx="3" ry="1.5"/></svg>',
  cbt: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6m-6 4h6m-6 4h4"/></svg>',
  activation: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/></svg>',
  emotions: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M20.8 5.8a4.8 4.8 0 0 0-6.8 0L12 7.9l-2-2.1a4.8 4.8 0 0 0-6.8 6.8L12 21l8.8-8.4a4.8 4.8 0 0 0 0-6.8Z"/></svg>',
  interpersonal: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="6" r="2.5"/><circle cx="6" cy="17" r="2.5"/><circle cx="18" cy="17" r="2.5"/><path d="M10.6 8.2 7.4 14.8m6-6.6 3.2 6.6M8.5 17h7"/></svg>',
};

const selfCareCardClasses = {
  mindfulness: 'sc-mindfulness',
  grounding: 'sc-grounding',
  cbt: 'sc-cbt',
  activation: 'sc-activation',
  emotions: 'sc-emotions',
  interpersonal: 'sc-relationships',
};

const reflectionPrompts = [
  'What is taking up the most space in your mind today?',
  'What is one small thing that felt even slightly steadier this week?',
  'If a close friend felt how you feel right now, what would you say to them?',
];

export function createWorkspace(ui) {
  const { head, link, icon, escapeText, go, render, announce, getUser, onSignedOut } = ui;
  let categories = null;
  let activeCategory = null;
  let activeExerciseId = null;
  let loggedBanner = '';
  let journalEntries = null;
  let profileData = null;
  let crisisData = null;
  let loadingKey = null;

  const everydayGoals = [
    'Get a glass of water',
    'Step outside for 5 minutes',
    'Send a message to someone you appreciate',
    'Stretch for 2 minutes',
    'Open a window for fresh air',
    'Make a cup of tea or coffee',
    'Tidy up one small spot',
    'Write down one thing on your mind',
    'Listen to a favorite song',
    'Eat a proper meal or snack',
    'Take a short walk',
    'Put your phone away for 15 minutes',
    'Wash your face',
    'Read a few pages of a book',
    'Check in with a friend or family member',
    'Change into comfortable clothes',
    'Take 3 slow, deep breaths',
    'Write down one good thing that happened today',
    'Spend 5 minutes doing something you enjoy',
    'Put screens away 20 minutes before bed',
  ];

  // Interactive self-care widget state (single rAF loop for breathing)
  let breathingRunning = false;
  let breathingMode = '4-4-4-4';
  let breathingPhase = 'inhale';
  let breathingLabel = 'Inhale · 4s';
  let breathingElapsedMs = 0;
  let breathingLastTimestamp = null;
  let breathingAnimationFrameId = null;
  let breathingScale = 0.84;
  let breathingProgressPercent = 0;

  function getBreathingSequence() {
    return breathingMode === '4-7-8'
      ? [['inhale', 'Inhale', 4000], ['hold', 'Hold', 7000], ['exhale', 'Exhale', 8000]]
      : [['inhale', 'Inhale', 4000], ['hold', 'Hold', 4000], ['exhale', 'Exhale', 4000], ['hold-out', 'Hold', 4000]];
  }

  function computeBreathingState(elapsedMs) {
    const sequence = getBreathingSequence();
    const cycleDurationMs = sequence.reduce((sum, step) => sum + step[2], 0);
    const totalDurationMs = cycleDurationMs * 4;
    let positionInCycle = elapsedMs % cycleDurationMs;
    let phase = sequence[0][0], title = sequence[0][1], durationMs = sequence[0][2];
    for (const [stepPhase, stepTitle, stepDuration] of sequence) {
      if (positionInCycle < stepDuration) { phase = stepPhase; title = stepTitle; durationMs = stepDuration; break; }
      positionInCycle -= stepDuration;
    }
    const fraction = Math.max(0, Math.min(1, positionInCycle / durationMs));
    const easedProgress = 0.5 - 0.5 * Math.cos(Math.PI * fraction);
    const minScale = 0.84, maxScale = 1.22;
    const scale = phase === 'inhale'
      ? minScale + (maxScale - minScale) * easedProgress
      : phase === 'hold'
        ? maxScale
        : phase === 'hold-out'
          ? minScale
          : maxScale - (maxScale - minScale) * easedProgress;
    const remainingSeconds = Math.max(1, Math.ceil((durationMs - positionInCycle) / 1000));
    const progressPercent = Math.min(100, (elapsedMs / totalDurationMs) * 100);
    return { phase, label: `${title} · ${remainingSeconds}s`, scale, progressPercent };
  }

  function stopBreathing() {
    breathingRunning = false;
    breathingLastTimestamp = null;
    if (breathingAnimationFrameId) { cancelAnimationFrame(breathingAnimationFrameId); breathingAnimationFrameId = null; }
  }

  function resetBreathing() {
    stopBreathing();
    breathingElapsedMs = 0;
    breathingPhase = 'inhale';
    breathingLabel = 'Inhale · 4s';
    breathingScale = 0.84;
    breathingProgressPercent = 0;
  }

  function stepBreathing(timestamp) {
    if (!breathingRunning) return;
    if (breathingLastTimestamp !== null) {
      breathingElapsedMs += Math.min(100, timestamp - breathingLastTimestamp);
    }
    breathingLastTimestamp = timestamp;
    const state = computeBreathingState(breathingElapsedMs);
    breathingPhase = state.phase;
    breathingLabel = state.label;
    breathingScale = state.scale;
    breathingProgressPercent = state.progressPercent;

    const visualElement = document.querySelector('[data-breath-vis]');
    const innerRing = visualElement?.querySelector('.breath-ring-inner');
    const outerRing = visualElement?.querySelector('.breath-ring-outer');
    const labelElement = document.querySelector('[data-breath-lbl]');
    const progressBar = document.querySelector('[data-breath-bar]');
    if (visualElement && innerRing && labelElement) {
      innerRing.style.transition = 'none';
      innerRing.style.transform = `scale(${state.scale.toFixed(4)})`;
      if (outerRing) {
        outerRing.style.transition = 'none';
        outerRing.style.transform = `scale(${(0.92 + (state.scale - 0.84) * 0.45).toFixed(4)})`;
      }
      labelElement.textContent = state.label;
      if (progressBar) {
        progressBar.style.transition = 'none';
        progressBar.style.width = `${state.progressPercent.toFixed(2)}%`;
      }
      breathingAnimationFrameId = requestAnimationFrame(stepBreathing);
    } else {
      stopBreathing();
    }
  }

  let groundingStep = 0;
  let groundingInputs = ['', '', '', '', ''];
  let groundingDone = false;

  let cbtStep = 0;
  let cbtData = { thought: '', distortions: [], evidence: '', balanced: '' };
  let cbtSaved = false;

  let microTask = everydayGoals[0];
  let microTimerSeconds = 0;
  let microTimerIntervalId = null;
  let microDone = false;

  let selectedEmotions = [];
  let emotionIntensity = 3;
  let emotionNote = '';
  let emotionSaved = false;

  let scriptData = { describe: '', express: '', ask: '' };
  let scriptSaved = false;

  const badge = value => `<span class="badge">${escapeText(value)}</span>`;
  const section = (name, content, extra = '') => `<section class="surface stack ${extra}"><h2>${name}</h2>${content}</section>`;
  const input = (label, name, value = '', type = 'text', attributes = '') =>
    `<label class="field"><span>${label}</span><input name="${name}" type="${type}" value="${escapeText(value ?? '')}" ${attributes}></label>`;
  const textarea = (label, name, value = '', attributes = '') =>
    `<label class="field"><span>${label}</span><textarea name="${name}" ${attributes}>${escapeText(value ?? '')}</textarea></label>`;
  const submit = (value, extra = '') => `<button type="submit" class="button ${extra}">${value}</button>`;

  async function ensureLoaded(key, loadData) {
    if (loadingKey === key) return;
    loadingKey = key;
    try {
      await loadData();
    } catch (error) {
      announce(error.message);
    } finally {
      if (loadingKey === key) loadingKey = null;
      render();
    }
  }

  function activitiesPage() {
    if (!getUser()) return head('Self-Care', 'Sign in to explore guided self-care practices.') + link('Sign in', 'signin');
    if (!categories) {
      ensureLoaded('activities', async () => { categories = (await api('/api/activities')).categories || []; });
      return head('Self-Care', 'Loading your self-care hub…');
    }
    const promptText = reflectionPrompts[new Date().getDate() % reflectionPrompts.length];
    const lastEntryMeta = journalEntries && journalEntries.length
      ? `Last entry · ${formatDate(journalEntries[0].created_at)}`
      : 'Private to your account';

    return head('Self-Care', 'Find support for what you need today. Choose a practice or explore by category.') +
      `<div class="selfcare-strip">
        <section class="surface breath-card">
          <div class="stack">
            <p class="eyebrow-caps">Quick Reset · Guided Breathing</p>
            <h3>Quick Reset · Guided Breathing</h3>
            <p>4 min exercise · Calm your nervous system</p>
            <div class="button-row">
              <button type="button" class="button" data-sc="breath-toggle">${breathingRunning ? 'Pause' : 'Begin →'}</button>
              ${breathingRunning ? '<button type="button" class="button secondary" data-sc="breath-reset">Reset</button>' : ''}
            </div>
          </div>
          <div class="breath-visual ${breathingRunning ? breathingPhase : ''}" data-breath-vis>
            <div class="breath-ring-outer"></div>
            <div class="breath-ring-inner" data-breath-lbl>${breathingLabel}</div>
          </div>
        </section>
        <section class="journal-prompt-card">
          <div class="stack">
            <p class="eyebrow-caps">Daily Reflection · Your Journal</p>
            <h3>${escapeText(promptText)}</h3>
          </div>
          <div class="stack">
            ${link('Open journal →', 'journal', true)}
            <small style="color:var(--muted)">${escapeText(lastEntryMeta)}</small>
          </div>
        </section>
      </div>
      <h2>Explore by category</h2>
      <div class="selfcare-grid">${categories.map(category => {
        const catalogItems = categoryCatalog[category.key] || [];
        const count = catalogItems.length || category.count || 3;
        const cardClass = selfCareCardClasses[category.key] || 'sc-mindfulness';
        const categoryIcon = selfCareIcons[category.key] || selfCareIcons.mindfulness;
        const blurb = category.blurb || category.description || category.subtitle || '';
        return `<button type="button" class="sc-card ${cardClass}" data-work="activity" data-id="${escapeText(category.key)}">
          <div class="sc-card-top">
            <span class="sc-ico">${categoryIcon}</span>
            <span class="sc-count">${count} exercises</span>
          </div>
          <h3>${escapeText(category.title)}</h3>
          <p>${escapeText(blurb)}</p>
          <span class="sc-explore">Explore →</span>
        </button>`;
      }).join('')}</div>`;
  }

  function interactiveWidget(key) {
    if (key === 'mindfulness') {
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" data-breath-bar style="width:${breathingProgressPercent.toFixed(2)}%"></div></div>
        <p class="eyebrow-caps">Interactive Breathing</p>
        <h2>Guided Breathing Circle</h2>
        <div class="chip-row">
          <button type="button" class="chip-btn${breathingMode === '4-4-4-4' ? ' active' : ''}" data-sc="breath-mode" data-val="4-4-4-4">4-4-4-4 Box Breathing</button>
          <button type="button" class="chip-btn${breathingMode === '4-7-8' ? ' active' : ''}" data-sc="breath-mode" data-val="4-7-8">4-7-8 Calm</button>
        </div>
        <div style="display:flex;align-items:center;gap:2rem;flex-wrap:wrap;padding:.5rem 0">
          <div class="breath-visual" data-breath-vis>
            <div class="breath-ring-outer" style="transform:scale(${(0.92 + (breathingScale - 0.84) * 0.45).toFixed(4)})"></div>
            <div class="breath-ring-inner" data-breath-lbl style="transform:scale(${breathingScale.toFixed(4)})">${breathingLabel}</div>
          </div>
          <div class="button-row">
            <button type="button" class="button" data-sc="breath-toggle">${breathingRunning ? 'Pause' : 'Play'}</button>
            <button type="button" class="button secondary" data-sc="breath-reset">Reset</button>
          </div>
        </div>
      </section>`;
    }
    if (key === 'grounding') {
      const steps = [
        ['5 things you can see', 'Look around slowly and name five things in your view.'],
        ['4 things you can feel', 'Notice four physical sensations (chair, feet on floor, fabric).'],
        ['3 things you can hear', 'Listen gently for three sounds near or far.'],
        ['2 things you can smell', 'Notice two subtle scents around you, or a favorite calm scent.'],
        ['1 thing you can taste', 'Notice one taste, or take a slow sip of water.'],
      ];
      if (groundingDone) {
        return `<section class="interactive-card stack"><div class="done-banner"><h3>You completed 5-4-3-2-1 Grounding</h3><p>Take one slow breath and notice how steady your body feels right now.</p></div><button type="button" class="button secondary" data-sc="ground-reset">Start again</button></section>`;
      }
      const progressPercent = Math.round(((groundingStep + 1) / 5) * 100);
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" style="width:${progressPercent}%"></div></div>
        <p class="eyebrow-caps">Step ${groundingStep + 1} of 5 · 5-4-3-2-1 Grounding</p>
        <h2>${steps[groundingStep][0]}</h2>
        <p>${steps[groundingStep][1]}</p>
        <input type="text" data-sc-input="ground" value="${escapeText(groundingInputs[groundingStep])}" placeholder="Type what you notice (optional)…">
        <div class="button-row">
          ${groundingStep > 0 ? '<button type="button" class="button secondary" data-sc="ground-prev">Back</button>' : ''}
          <button type="button" class="button" data-sc="ground-next">${groundingStep === 4 ? 'Finish grounding' : 'Next step →'}</button>
        </div>
      </section>`;
    }
    if (key === 'cbt') {
      const distortions = ['Catastrophizing', 'All-or-nothing', 'Mind reading', 'Overgeneralizing', 'Self-blame'];
      if (cbtSaved) {
        return `<section class="interactive-card stack"><div class="done-banner"><h3>Thought Reframe saved to your Journal</h3><p>Balanced perspective: "${escapeText(cbtData.balanced)}"</p></div><button type="button" class="button secondary" data-sc="cbt-reset">Start a new reframe</button></section>`;
      }
      const progressPercent = Math.round(((cbtStep + 1) / 3) * 100);
      if (cbtStep === 0) {
        return `<section class="interactive-card stack">
          <div class="step-bar"><div class="step-bar-fill" style="width:${progressPercent}%"></div></div>
          <p class="eyebrow-caps">Step 1 of 3 · CBT Thought Reframe</p>
          <h2>The automatic thought</h2>
          <p>What thought popped into your head when things felt heavy?</p>
          <textarea data-sc-input="cbt-thought" placeholder="e.g., If I make one mistake, everyone will think I failed.">${escapeText(cbtData.thought)}</textarea>
          <div class="button-row"><button type="button" class="button" data-sc="cbt-next">Next: Check the evidence →</button></div>
        </section>`;
      }
      if (cbtStep === 1) {
        return `<section class="interactive-card stack">
          <div class="step-bar"><div class="step-bar-fill" style="width:${progressPercent}%"></div></div>
          <p class="eyebrow-caps">Step 2 of 3 · Check the Evidence</p>
          <h2>Notice any thinking patterns?</h2>
          <div class="chip-row">${distortions.map(distortion => `<button type="button" class="chip-btn${cbtData.distortions.includes(distortion) ? ' active' : ''}" data-sc="cbt-chip" data-val="${distortion}">${distortion}</button>`).join('')}</div>
          <textarea data-sc-input="cbt-evidence" placeholder="What facts support or contradict this thought?">${escapeText(cbtData.evidence)}</textarea>
          <div class="button-row">
            <button type="button" class="button secondary" data-sc="cbt-prev">Back</button>
            <button type="button" class="button" data-sc="cbt-next">Next: Balanced thought →</button>
          </div>
        </section>`;
      }
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" style="width:100%"></div></div>
        <p class="eyebrow-caps">Step 3 of 3 · A More Balanced Thought</p>
        <h2>Reframe with kindness and realism</h2>
        <textarea data-sc-input="cbt-balanced" placeholder="Write a steadier, more balanced way to view this situation…">${escapeText(cbtData.balanced)}</textarea>
        <div class="button-row">
          <button type="button" class="button secondary" data-sc="cbt-prev">Back</button>
          <button type="button" class="button" data-sc="cbt-save">Save to Journal</button>
        </div>
      </section>`;
    }
    if (key === 'activation') {
      const daySeed = Math.floor(Date.now() / 86400000);
      const dailyPicks = Array.from({ length: 6 }, (_, index) => everydayGoals[(daySeed * 3 + index) % everydayGoals.length]);
      if (!dailyPicks.includes(microTask)) microTask = dailyPicks[0];
      const minutes = Math.floor(microTimerSeconds / 60);
      const seconds = String(microTimerSeconds % 60).padStart(2, '0');
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" style="width:${microDone ? 100 : 50}%"></div></div>
        <p class="eyebrow-caps">Interactive Micro-Action Picker</p>
        <h2>Pick one small, doable step for today</h2>
        <div class="chip-row">${dailyPicks.map(pick => `<button type="button" class="chip-btn${microTask === pick ? ' active' : ''}" data-sc="micro-pick" data-val="${escapeText(pick)}">${escapeText(pick)}</button>`).join('')}</div>
        ${microDone
          ? `<div class="done-banner"><strong>Done:</strong> ${escapeText(microTask)} — even small steps count.</div><button type="button" class="button secondary" data-sc="micro-reset">Pick another</button>`
          : `<div class="button-row">
              <button type="button" class="button secondary" data-sc="micro-timer" data-val="300">${microTimerSeconds > 0 ? `Timer · ${minutes}:${seconds}` : 'Start 5 min timer'}</button>
              <button type="button" class="button" data-sc="micro-done">Mark complete ✓</button>
            </div>`}
      </section>`;
    }
    if (key === 'emotions') {
      const moods = ['Calm', 'Heavy', 'Anxious', 'Tired', 'Frustrated', 'Hopeful', 'Numb', 'Overwhelmed'];
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" style="width:${emotionSaved ? 100 : 50}%"></div></div>
        <p class="eyebrow-caps">Interactive Emotion Check-In</p>
        <h2>What feels present right now?</h2>
        <div class="chip-row">${moods.map(mood => `<button type="button" class="chip-btn${selectedEmotions.includes(mood) ? ' active' : ''}" data-sc="emo-chip" data-val="${mood}">${mood}</button>`).join('')}</div>
        <label class="field"><span>Intensity: <strong>${emotionIntensity} / 5</strong></span><input type="range" min="1" max="5" value="${emotionIntensity}" data-sc-input="emo-range"></label>
        <textarea data-sc-input="emo-note" placeholder="Optional reflection…">${escapeText(emotionNote)}</textarea>
        ${emotionSaved
          ? '<div class="done-banner">Saved to your Journal. Thank you for checking in with yourself.</div>'
          : '<div class="button-row"><button type="button" class="button" data-sc="emo-save">Save check-in to Journal</button></div>'}
      </section>`;
    }
    if (key === 'interpersonal') {
      const preview = (scriptData.describe || scriptData.express || scriptData.ask)
        ? `"When ${scriptData.describe || '...'}, I feel ${scriptData.express || '...'}. Would you be willing to ${scriptData.ask || '...'}?"`
        : '';
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" style="width:${preview ? 100 : 35}%"></div></div>
        <p class="eyebrow-caps">Interactive Boundary Script Builder (DEAR MAN)</p>
        <h2>Practice a calm, clear request</h2>
        <label class="field"><span>1. Describe the situation (facts only)</span><input type="text" data-sc-input="sc-desc" value="${escapeText(scriptData.describe)}" placeholder="e.g., plans change at the last minute"></label>
        <label class="field"><span>2. Express how you feel</span><input type="text" data-sc-input="sc-expr" value="${escapeText(scriptData.express)}" placeholder="e.g., overwhelmed and drained"></label>
        <label class="field"><span>3. Ask clearly for what you need</span><input type="text" data-sc-input="sc-ask" value="${escapeText(scriptData.ask)}" placeholder="e.g., give me a heads-up earlier in the day"></label>
        ${preview ? `<div class="done-banner"><strong>Your phrasing:</strong><p>${escapeText(preview)}</p></div>` : ''}
        <div class="button-row">
          ${preview ? '<button type="button" class="button" data-sc="script-save">Save to Journal</button>' : ''}
          ${scriptSaved ? badge('Saved to Journal') : ''}
        </div>
      </section>`;
    }
    return '';
  }

  const psychoeducationGuides = {
    mindfulness: [
      ['Why slow breathing works', 'Lengthening your exhale activates the parasympathetic nervous system, signaling to your body that the immediate threat has passed.'],
      ['Noticing without judging', 'Mindfulness is not about clearing your mind—it is simply noticing a thought or sensation and gently returning to the present moment.'],
    ],
    grounding: [
      ['How grounding interrupts overwhelm', 'When emotions or dissociation feel intense, shifting attention to concrete physical senses (sight, touch, sound) anchors your brain back in the room.'],
      ['How muscle release eases stress', 'Stress often hides in clenched shoulders, jaw, and hands. Gently tensing and releasing key muscle groups signals safety back to your nervous system.'],
    ],
    cbt: [
      ['Thoughts are not always facts', 'Under stress or low mood, our minds automatically generate harsh or worst-case interpretations. Writing them down creates space to examine the evidence.'],
      ['Common thinking traps', 'Patterns like catastrophizing or all-or-nothing thinking feel convincing in the moment, yet softening them by even 10% can noticeably ease distress.'],
    ],
    activation: [
      ['Action often comes before motivation', 'When depression drains energy, waiting to "feel ready" can keep you stuck. One tiny, low-pressure action can gently rebuild momentum.'],
      ['Right-sizing your steps', 'A 5-minute step you actually complete is far more helpful than an ambitious plan that feels too heavy to start.'],
    ],
    emotions: [
      ['Naming a feeling reduces its intensity', 'Research shows that putting a clear label on what you feel ("heavy", "anxious", "drained") helps calm the brain’s alarm center.'],
      ['All emotions carry information', 'Difficult emotions are not signs of failure—they are signals pointing to exhaustion, unmet needs, or boundaries that matter to you.'],
    ],
    interpersonal: [
      ['Clear boundaries protect connection', 'Stating what you need calmly and directly prevents resentment and helps trusted people know how to actually support you.'],
      ['The DEAR MAN approach', 'Describe the facts, Express your feeling, Assert one clear request, and stay Mindful—keeping the conversation grounded and respectful.'],
    ],
  };

  const categoryCatalog = {
    mindfulness: [
      { id: 'w-box', backendId: 'mindful-breathing', title: 'Box Breathing (4-4-4-4)', description: 'Steady four-count inhale, hold, exhale, and hold to settle your nervous system.', duration: '3 mins', mode: 'widget', breathPreset: '4-4-4-4' },
      { id: 'w-478', backendId: 'mindful-breathing', title: '4-7-8 Wind-Down Breath', description: 'A slower, lengthening exhale designed to ease tension and quiet racing thoughts.', duration: '4 mins', mode: 'widget', breathPreset: '4-7-8' },
      { id: 'p-body-scan', backendId: 'body-scan', title: '3-Minute Body Scan', description: 'Gently move your attention from your feet to your head without trying to fix anything.', duration: '3 mins', mode: 'steps' },
      { id: 'p-sound-anchor', backendId: 'mindful-breathing', title: 'Sound Anchoring', description: 'Rest your attention on ambient sounds near and far to return to the present.', duration: '3 mins', mode: 'steps', steps: ['Sit comfortably and soften your gaze or close your eyes.', 'Notice the farthest sound you can hear without labeling it good or bad.', 'Shift gently to the closest sound in the room, then your own breathing.', 'Whenever thoughts pull you away, return softly to one sound.'] },
    ],
    grounding: [
      { id: 'w-ground', backendId: 'grounding-54321', title: '5-4-3-2-1 Sensory Grounding', description: 'Anchor in your senses one calm step at a time.', duration: '3 mins', mode: 'widget' },
      { id: 'p-pmr', backendId: 'two-minute-arrival', title: 'Progressive Muscle Release', description: 'Gently tense and release key muscle groups to shed physical tension.', duration: '5 mins', mode: 'steps', steps: ['Start with your shoulders: lift them gently toward your ears for 5 seconds, then let them drop.', 'Clench your hands softly for 5 seconds, then open your fingers and notice the warmth.', 'Press your feet firmly into the floor for 5 seconds, then relax completely.', 'Finish with two slow exhales and notice any small shift in tension.'] },
      { id: 'p-safe-place', backendId: 'two-minute-arrival', title: 'Safe Place Visualization', description: 'Build a quiet mental refuge you can return to anytime.', duration: '4 mins', mode: 'steps', steps: ['Picture a real or imagined place where you feel completely unhurried and safe.', 'Notice three details you can see there—light, colors, or textures.', 'Imagine the temperature of the air and one comforting sound in that space.', 'Stay there for three slow breaths, knowing you can revisit it anytime.'] },
      { id: 'p-two-minute-arrival', backendId: 'two-minute-arrival', title: 'Two-Minute Arrival', description: 'Feel your feet on the ground and lengthen three steady exhales.', duration: '2 mins', mode: 'steps' },
    ],
    cbt: [
      { id: 'w-cbt', backendId: 'catch-a-thought', title: 'CBT Thought Reframe', description: 'Examine an automatic thought, check thinking patterns, and write a steadier view.', duration: '5 mins', mode: 'widget' },
      { id: 'p-evidence-check', backendId: 'catch-a-thought', title: 'Quick Evidence Check', description: 'Pause and separate observable facts from harsh assumptions.', duration: '4 mins', mode: 'steps', steps: ['Write down the situation in one neutral sentence.', 'List two facts that support the worry and two facts that do not.', 'Ask: what would I tell a close friend in this exact spot?', 'Choose one small next step that feels manageable.'] },
      { id: 'p-compassionate-view', backendId: 'catch-a-thought', title: 'Compassionate Perspective', description: 'Soften harsh self-talk by testing a kinder, realistic alternative.', duration: '4 mins', mode: 'steps', steps: ['Notice the exact self-critical sentence running in your mind.', 'Ask: would I speak this way to someone I care about?', 'Rewrite the thought so it stays honest without being cruel.', 'Read the new version aloud once and take a slow breath.'] },
    ],
    activation: [
      { id: 'w-micro', backendId: 'small-step', title: 'Pick One Small Step', description: 'Choose one doable everyday action and optionally start a 5-minute timer.', duration: '5 mins', mode: 'widget' },
      { id: 'p-short-walk', backendId: 'short-walk', title: 'A Short Walk', description: 'Step outside for ten minutes and notice one thing you see or hear.', duration: '10 mins', mode: 'steps' },
      { id: 'p-five-min', backendId: 'small-step', title: '5-Minute Momentum Rule', description: 'Commit to just five minutes of a task with full permission to stop after.', duration: '5 mins', mode: 'steps', steps: ['Pick one task you have been putting off and shrink it to a 5-minute version.', 'Set a gentle 5-minute timer and begin without aiming for perfection.', 'When the timer ends, decide freely whether to stop or keep going.', 'Acknowledge yourself for starting—starting is the hardest part.'] },
    ],
    emotions: [
      { id: 'w-emo', backendId: 'name-the-feeling', title: 'Emotion Check-In', description: 'Name what feels present right now, rate its intensity, and reflect gently.', duration: '3 mins', mode: 'widget' },
      { id: 'p-self-compassion', backendId: 'name-the-feeling', title: 'A Kinder Pause', description: 'Respond to a heavy feeling with steadiness instead of self-criticism.', duration: '3 mins', mode: 'steps', steps: ['Acknowledge: "This moment feels genuinely hard."', 'Place a hand over your chest or rest your hands comfortably.', 'Remind yourself that difficult feelings are part of being human.', 'Ask: what is one small kindness I can offer myself right now?'] },
      { id: 'p-body-map', backendId: 'name-the-feeling', title: 'Body-Emotion Map', description: 'Locate where a feeling shows up physically to create space around it.', duration: '4 mins', mode: 'steps', steps: ['Notice the strongest emotion present right now without pushing it away.', 'Scan your jaw, chest, stomach, and shoulders—where does it sit?', 'Describe the physical sensation (tight, heavy, warm, restless).', 'Breathe gently toward that area for three slow breaths.'] },
    ],
    interpersonal: [
      { id: 'w-script', backendId: 'reach-out', title: 'Boundary Script Builder', description: 'Draft a calm, clear request using the DEAR MAN structure.', duration: '5 mins', mode: 'widget' },
      { id: 'p-reach-out', backendId: 'reach-out', title: 'Reach Out', description: 'Send a small, low-pressure message to someone who feels safe.', duration: '5 mins', mode: 'steps' },
      { id: 'p-gentle-no', backendId: 'reach-out', title: 'Practicing a Gentle "No"', description: 'Protect your energy with a clear, warm boundary without over-explaining.', duration: '4 mins', mode: 'steps', steps: ['Identify one request that feels too heavy right now.', 'Keep your response brief and kind: "I can’t take this on today."', 'Avoid over-apologizing—your capacity matters.', 'Notice the relief of honoring your own limit.'] },
    ],
  };

  function activityPage() {
    if (!getUser()) return head('Self-Care', 'Sign in to continue.') + link('Sign in', 'signin');
    const key = new URLSearchParams(location.hash.split('?')[1] ?? '').get('key') || activeCategory?.key;
    if (!key) return activitiesPage();
    if (!activeCategory || activeCategory.key !== key) {
      activeExerciseId = null;
      loggedBanner = '';
      ensureLoaded('activity:' + key, async () => { activeCategory = await api(`/api/activities/${encodeURIComponent(key)}`); });
      return head('Self-Care', 'Loading exercises…');
    }
    const practices = activeCategory.practices || [];
    const practicesById = Object.fromEntries(practices.map(practice => [practice.id, practice]));
    const catalog = categoryCatalog[key] || categoryCatalog.mindfulness;
    const psychoeducationItems = psychoeducationGuides[key] || psychoeducationGuides.mindfulness;
    const categoryIcon = selfCareIcons[key] || selfCareIcons.mindfulness;

    if (activeExerciseId) {
      const exercise = catalog.find(item => item.id === activeExerciseId);
      if (exercise) {
        const backendPractice = practicesById[exercise.backendId];
        const steps = exercise.steps || backendPractice?.steps || [];
        const bodyHtml = exercise.mode === 'widget'
          ? interactiveWidget(key)
          : `<section class="interactive-card stack">
              <p class="eyebrow-caps">${escapeText(exercise.duration)} · Guided Practice</p>
              <h2>${escapeText(exercise.title)}</h2>
              <p>${escapeText(exercise.description)}</p>
              ${steps.length ? `<ol class="exercise-steps">${steps.map(step => `<li>${escapeText(step)}</li>`).join('')}</ol>` : ''}
            </section>`;
        return `<a class="sc-breadcrumb" href="#activity?key=${escapeText(key)}" data-sc="close-ex">← Back to ${escapeText(activeCategory.title || 'Category')}</a>` +
          head(escapeText(exercise.title), escapeText(activeCategory.title || 'Self-Care')) +
          `<div class="stack">
            ${bodyHtml}
            <section class="surface stack">
              ${loggedBanner
                ? `<div class="done-banner"><strong>✓ ${escapeText(loggedBanner)}</strong></div>`
                : `<p style="font-size:.9rem">Finished this practice? Mark it complete to update your weekly rhythm.</p>`}
              <div class="button-row">
                <button type="button" class="button" data-sc="log-activity" data-val="${escapeText(exercise.backendId)}">Complete</button>
              </div>
            </section>
          </div>`;
      }
    }

    return `<a class="sc-breadcrumb" href="#activities">← Back to Self-Care</a>` +
      head(escapeText(activeCategory.title || 'Self-Care'), escapeText(activeCategory.blurb || activeCategory.description || '')) +
      `<div class="stack">
        <h2>Interactive Activities</h2>
        <div class="sc-act-grid">${catalog.map(exercise => {
          return `<article class="sc-act-card">
            <div class="sc-act-head">
              <span class="sc-act-ico">${categoryIcon}</span>
              <div class="sc-act-body">
                <div class="sc-act-top">
                  <h3>${escapeText(exercise.title)}</h3>
                  <span class="pill-min">${escapeText(exercise.duration)}</span>
                </div>
                <p>${escapeText(exercise.description)}</p>
              </div>
            </div>
            <div class="sc-act-foot">
              <button type="button" class="button" data-sc="open-ex" data-val="${escapeText(exercise.id)}">Start →</button>
            </div>
          </article>`;
        }).join('')}</div>
        <h2 style="margin-top:1.25rem">Psychoeducation</h2>
        <div class="psycho-grid">${psychoeducationItems.map(([guideTitle, guideBody]) => `<article class="psycho-card"><h3>${escapeText(guideTitle)}</h3><p>${escapeText(guideBody)}</p></article>`).join('')}</div>
      </div>`;
  }

  function journalPage() {
    if (!getUser()) return head('Journal', 'Sign in to view your journal.') + link('Sign in', 'signin');
    if (!journalEntries) {
      ensureLoaded('journal', async () => { journalEntries = (await api('/api/journal')).entries || []; });
      return head('Journal', 'Loading entries…');
    }
    const cards = journalEntries.length
      ? journalEntries.map((item, index) =>
          `<article class="surface journal-card ${index === 0 ? 'journal-feature' : ''}">
            <p class="entry-date">${formatDate(item.created_at)}</p>
            <h3>${escapeText(item.title || 'Untitled entry')}</h3>
            <p class="entry-preview">${escapeText(item.body)}</p>
            ${item.tag ? badge(item.tag) : ''}
            <button type="button" class="button secondary" data-work="delete-entry" data-id="${escapeText(item.id)}">Delete</button>
          </article>`).join('')
      : '<p>No entries yet. Write your first entry below.</p>';
    return head('Journal', 'A private space saved to your account.') +
      `<div class="workspace-grid">
        <div class="stack">
          ${section('Write an entry',
            `<form class="stack" data-work-form="journal">
              ${input('Title', 'title', '', 'text', 'maxlength="120" placeholder="Optional title"')}
              ${textarea('Entry', 'body', '', 'required maxlength="8000" placeholder="What’s on your mind?"')}
              ${input('Tag', 'tag', '', 'text', 'maxlength="40" placeholder="Optional tag"')}
              <p data-work-error role="alert" hidden></p>
              ${submit('Save entry')}
            </form>`)}
        </div>
        <div class="stack"><h2>Previous entries</h2><div class="journal-grid">${cards}</div></div>
      </div>`;
  }

  function profilePage() {
    const user = getUser();
    if (!user) return head('Profile', 'Sign in to manage your account.') + link('Sign in', 'signin');
    if (!profileData) {
      ensureLoaded('profile', async () => { profileData = await api('/api/profile'); });
      return head('Profile', 'Loading your profile…');
    }
    const trustedContact = profileData.trusted_contact;
    const roleLabel = user.role ? user.role[0].toUpperCase() + user.role.slice(1) : '';
    return head('Profile', `${escapeText(user.name)} · ${escapeText(user.email)}`) +
      `<div class="workspace-grid">
        <div class="stack">
          ${section('Account',
            `<p><strong>Role:</strong> ${escapeText(roleLabel)}${user.age ? ` · <strong>Age:</strong> ${user.age}` : ''}</p>
            <div class="button-row">
              ${user.role === 'patient' ? '<button type="button" class="button secondary" data-work="export">Export my data (JSON)</button>' : ''}
              <button type="button" class="button secondary" data-journey="signout">Sign out</button>
            </div>`)}
          ${user.role === 'patient' ? section('Trusted contact',
            `<form class="stack" data-work-form="contact">
              ${input('Name', 'name', trustedContact?.name || '', 'text', 'required maxlength="100"')}
              ${input('Phone', 'phone', trustedContact?.phone || '', 'tel', 'maxlength="30"')}
              ${input('Note', 'note', trustedContact?.note || '', 'text', 'maxlength="200"')}
              <p data-work-error role="alert" hidden></p>
              <div class="button-row">${submit('Save contact')}${trustedContact ? '<button type="button" class="button secondary" data-work="clear-contact">Remove</button>' : ''}</div>
            </form>`) : ''}
        </div>
        <div class="stack">
          ${user.role === 'patient' ? section('Delete account',
            `<p>Permanently removes your account and all saved clinical records.</p>
            <form class="stack" data-work-form="delete-account">
              ${input('Confirm password', 'password', '', 'password', 'required')}
              <p data-work-error role="alert" hidden></p>
              ${submit('Delete my account', 'secondary')}
            </form>`) : ''}
          ${user.role === 'patient' ? section('Your therapist',
            `<p>Pick whoever feels most comfortable to talk with — you can switch anytime.</p>${renderAvatarPickerGrid(user)}`) : ''}
        </div>
      </div>`;
  }

  function crisisPage() {
    if (!crisisData) {
      ensureLoaded('crisis', async () => { crisisData = await api('/api/crisis'); });
      return head('Crisis Help', 'Loading support numbers…');
    }
    const emergency = crisisData.emergency || {};
    const hotline = crisisData.hotline || {};
    const trustedContact = crisisData.trusted_contact;
    const hotlineNumber = hotline.number || '16328';
    const emergencyNumber = emergency.number || '123';

    return head('Crisis Help', 'You do not have to face a difficult moment alone. Reach out to immediate support or take a grounding pause.') +
      `<div class="crisis-grid">
        <div class="stack">
          <section class="surface crisis-emergency-card stack">
            <h2>Immediate Emergency Support</h2>
            <div class="crisis-row">
              <div><strong>Egypt Mental Health Hotline — ${escapeText(hotlineNumber)}</strong><small>24/7 · Free, confidential, and government-supported</small></div>
              <a class="button btn-terracotta" href="tel:${escapeText(hotlineNumber)}">Call ${escapeText(hotlineNumber)}</a>
            </div>
            <div class="crisis-row">
              <div><strong>Emergency Ambulance — ${escapeText(emergencyNumber)}</strong><small>24/7 urgent medical response across Egypt</small></div>
              <a class="button btn-terracotta" href="tel:${escapeText(emergencyNumber)}">Call ${escapeText(emergencyNumber)}</a>
            </div>
          </section>
          <section class="surface stack">
            <h2>Your Trusted Contact</h2>
            ${trustedContact
              ? `<div class="crisis-row">
                  <div>
                    <strong>${escapeText(trustedContact.name)}</strong>
                    ${trustedContact.phone ? `<small>${escapeText(trustedContact.phone)}</small>` : ''}
                    ${trustedContact.note ? `<p style="font-size:.86rem;margin-top:.25rem">"${escapeText(trustedContact.note)}"</p>` : ''}
                  </div>
                  ${trustedContact.phone ? `<a class="button" href="tel:${escapeText(trustedContact.phone)}">Call now</a>` : ''}
                </div>
                <a class="text-link" href="#profile">Manage in Profile →</a>`
              : `<p>You haven’t added a trusted contact yet. Saving someone you trust makes it easier to reach out when things feel heavy.</p>
                <a class="text-link" href="#profile">Add a trusted contact in Profile →</a>`}
          </section>
        </div>
        <div class="stack">
          <section class="sage-tint-card stack">
            <h2>Need a moment right now?</h2>
            <p>Take a gentle pause to ground your nervous system before taking your next step.</p>
            <a class="crisis-quick-btn" href="#activity?key=mindfulness"><span>60-Second Guided Breathing</span><span>Begin exercise →</span></a>
            <a class="crisis-quick-btn" href="#activity?key=grounding"><span>5-4-3-2-1 Grounding</span><span>Start grounding →</span></a>
          </section>
          <section class="surface stack">
            <h2>What to expect when you call</h2>
            <ul class="expect-list">
              <li>A trained, compassionate counselor will listen without judgment.</li>
              <li>The call is entirely free, confidential, and private.</li>
              <li>You can share as much or as little as you feel comfortable with.</li>
            </ul>
          </section>
        </div>
      </div>`;
  }

  function attach() {
    document.addEventListener('click', async event => {
      const selfCareButton = event.target.closest('[data-sc]');
      if (selfCareButton) {
        const action = selfCareButton.dataset.sc;
        const value = selfCareButton.dataset.val;
        if (action === 'open-ex') {
          activeExerciseId = value;
          loggedBanner = '';
          const categoryExercises = categoryCatalog[activeCategory?.key] || [];
          const selectedExercise = categoryExercises.find(item => item.id === value);
          if (selectedExercise?.breathPreset) {
            stopBreathing();
            breathingMode = selectedExercise.breathPreset;
            breathingPhase = 'inhale';
            breathingLabel = 'Inhale · 4s';
          }
          render();
        } else if (action === 'close-ex') {
          event.preventDefault();
          stopBreathing();
          activeExerciseId = null;
          loggedBanner = '';
          render();
        } else if (action === 'log-activity') {
          selfCareButton.disabled = true;
          try {
            await api(`/api/activities/${encodeURIComponent(value)}/complete`, { method: 'POST' });
            if (activeCategory) activeCategory = await api(`/api/activities/${encodeURIComponent(activeCategory.key)}`);
            loggedBanner = 'Logged to your weekly rhythm and Self-Care Moments.';
            window.dispatchEvent(new CustomEvent('haven:data-changed'));
            announce('Activity logged.');
            render();
          } catch (error) {
            announce(error.message);
          } finally {
            selfCareButton.disabled = false;
          }
        } else if (action === 'breath-toggle') {
          if (breathingRunning) { stopBreathing(); render(); }
          else {
            breathingRunning = true;
            breathingLastTimestamp = null;
            render();
            breathingAnimationFrameId = requestAnimationFrame(stepBreathing);
          }
        } else if (action === 'breath-reset') {
          resetBreathing(); render();
        } else if (action === 'breath-mode') {
          breathingMode = value; resetBreathing(); render();
        } else if (action === 'ground-next') {
          if (groundingStep < 4) groundingStep++; else groundingDone = true;
          render();
        } else if (action === 'ground-prev') {
          groundingStep = Math.max(0, groundingStep - 1); render();
        } else if (action === 'ground-reset') {
          groundingStep = 0; groundingInputs = ['', '', '', '', '']; groundingDone = false; render();
        } else if (action === 'cbt-next') {
          cbtStep = Math.min(2, cbtStep + 1); render();
        } else if (action === 'cbt-prev') {
          cbtStep = Math.max(0, cbtStep - 1); render();
        } else if (action === 'cbt-chip') {
          cbtData.distortions = cbtData.distortions.includes(value)
            ? cbtData.distortions.filter(item => item !== value)
            : [...cbtData.distortions, value];
          render();
        } else if (action === 'cbt-save') {
          const body = `Automatic thought: ${cbtData.thought || '—'}\nPatterns: ${cbtData.distortions.join(', ') || 'None'}\nEvidence: ${cbtData.evidence || '—'}\nBalanced thought: ${cbtData.balanced || '—'}`;
          await api('/api/journal', { method: 'POST', body: { title: 'CBT Thought Reframe', body, tag: 'cbt' } }).catch(error => announce(error.message));
          journalEntries = null; cbtSaved = true; render();
        } else if (action === 'cbt-reset') {
          cbtStep = 0; cbtData = { thought: '', distortions: [], evidence: '', balanced: '' }; cbtSaved = false; render();
        } else if (action === 'micro-pick') {
          microTask = value; microDone = false; render();
        } else if (action === 'micro-done') {
          if (microTimerIntervalId) { clearInterval(microTimerIntervalId); microTimerIntervalId = null; }
          microTimerSeconds = 0; microDone = true; render();
        } else if (action === 'micro-reset') {
          microDone = false; microTimerSeconds = 0; render();
        } else if (action === 'micro-timer') {
          if (microTimerIntervalId) { clearInterval(microTimerIntervalId); microTimerIntervalId = null; microTimerSeconds = 0; render(); }
          else {
            microTimerSeconds = Number(value) || 300; render();
            microTimerIntervalId = setInterval(() => {
              microTimerSeconds = Math.max(0, microTimerSeconds - 1);
              if (microTimerSeconds === 0) { clearInterval(microTimerIntervalId); microTimerIntervalId = null; }
              render();
            }, 1000);
          }
        } else if (action === 'emo-chip') {
          selectedEmotions = selectedEmotions.includes(value) ? selectedEmotions.filter(item => item !== value) : [...selectedEmotions, value];
          emotionSaved = false; render();
        } else if (action === 'emo-save') {
          const body = `Feelings: ${selectedEmotions.join(', ') || 'Unspecified'}\nIntensity: ${emotionIntensity}/5\nReflection: ${emotionNote || '—'}`;
          await api('/api/journal', { method: 'POST', body: { title: 'Emotion Check-In', body, tag: 'emotions' } }).catch(error => announce(error.message));
          journalEntries = null; emotionSaved = true; render();
        } else if (action === 'script-save') {
          const body = `When ${scriptData.describe || '...'}, I feel ${scriptData.express || '...'}. Would you be willing to ${scriptData.ask || '...'}?`;
          await api('/api/journal', { method: 'POST', body: { title: 'Boundary Script (DEAR MAN)', body, tag: 'interpersonal' } }).catch(error => announce(error.message));
          journalEntries = null; scriptSaved = true; render();
        }
        return;
      }
      const button = event.target.closest('[data-work]');
      if (!button) return;
      const kind = button.dataset.work;
      if (kind === 'activity') {
        activeCategory = null;
        go('activity?key=' + encodeURIComponent(button.dataset.id));
      } else if (kind === 'complete-activity') {
        button.disabled = true;
        try {
          await api(`/api/activities/${encodeURIComponent(button.dataset.id)}/complete`, { method: 'POST' });
          if (activeCategory) activeCategory = await api(`/api/activities/${encodeURIComponent(activeCategory.key)}`);
          announce('Activity marked complete.');
          render();
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      } else if (kind === 'delete-entry') {
        button.disabled = true;
        try {
          await api(`/api/journal/${encodeURIComponent(button.dataset.id)}`, { method: 'DELETE' });
          journalEntries = (await api('/api/journal')).entries || [];
          announce('Journal entry deleted.');
          render();
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      } else if (kind === 'clear-contact') {
        button.disabled = true;
        try {
          await api('/api/trusted-contact', { method: 'DELETE' });
          profileData = await api('/api/profile');
          crisisData = null;
          announce('Trusted contact removed.');
          render();
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      } else if (kind === 'export') {
        button.disabled = true;
        try {
          const data = await api('/api/me/export', { method: 'POST' });
          const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
          const downloadLink = document.createElement('a');
          downloadLink.href = URL.createObjectURL(blob);
          downloadLink.download = 'haven-export.json';
          downloadLink.click();
          URL.revokeObjectURL(downloadLink.href);
        } catch (error) {
          announce(error.message);
        } finally {
          button.disabled = false;
        }
      }
    });

    document.addEventListener('input', event => {
      const inputElement = event.target.closest('[data-sc-input]');
      if (!inputElement) return;
      const inputKey = inputElement.dataset.scInput;
      if (inputKey === 'ground') groundingInputs[groundingStep] = inputElement.value;
      else if (inputKey === 'cbt-thought') cbtData.thought = inputElement.value;
      else if (inputKey === 'cbt-evidence') cbtData.evidence = inputElement.value;
      else if (inputKey === 'cbt-balanced') cbtData.balanced = inputElement.value;
      else if (inputKey === 'emo-range') { emotionIntensity = Number(inputElement.value); render(); }
      else if (inputKey === 'emo-note') emotionNote = inputElement.value;
      else if (inputKey === 'sc-desc') scriptData.describe = inputElement.value;
      else if (inputKey === 'sc-expr') scriptData.express = inputElement.value;
      else if (inputKey === 'sc-ask') scriptData.ask = inputElement.value;
    });

    document.addEventListener('submit', async event => {
      const form = event.target;
      const kind = form.dataset.workForm;
      if (!kind) return;
      event.preventDefault();
      const formData = new FormData(form);
      const getFieldValue = fieldName => String(formData.get(fieldName) ?? '').trim();
      const errorBox = form.querySelector('[data-work-error]');
      if (errorBox) errorBox.hidden = true;
      const submitButton = event.submitter;
      if (submitButton) submitButton.disabled = true;
      try {
        if (kind === 'journal') {
          await api('/api/journal', { method: 'POST', body: { title: getFieldValue('title'), body: getFieldValue('body'), tag: getFieldValue('tag') || null } });
          journalEntries = (await api('/api/journal')).entries || [];
          form.reset();
          announce('Journal entry saved.');
          render();
        } else if (kind === 'contact') {
          await api('/api/trusted-contact', { method: 'PUT', body: { name: getFieldValue('name'), phone: getFieldValue('phone'), note: getFieldValue('note') } });
          profileData = await api('/api/profile');
          crisisData = null;
          announce('Trusted contact saved.');
          render();
        } else if (kind === 'delete-account') {
          await api('/api/me/delete', { method: 'POST', body: { password: getFieldValue('password') } });
          onSignedOut();
        }
      } catch (error) {
        if (errorBox) { errorBox.textContent = error.message; errorBox.hidden = false; }
      } finally {
        if (submitButton) submitButton.disabled = false;
      }
    });
  }

  return {
    attach,
    renderMessage: '<p id="workspace-message" class="note" tabindex="-1" hidden></p>',
    reset() { categories = null; activeCategory = null; journalEntries = null; profileData = null; crisisData = null; },
    pages: {
      activities: activitiesPage,
      activity: activityPage,
      journal: journalPage,
      profile: profilePage,
      'clinician-profile': profilePage,
      crisis: crisisPage,
    },
  };
}
