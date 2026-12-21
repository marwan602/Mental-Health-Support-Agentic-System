import { api, formatDate } from './api.js';

const scIcons = {
  mindfulness: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 20h10m-5 0v-8m0 1C6 13 4 10 4 5c5 0 8 2 8 8Zm0-2c0-5 3-7 8-7 0 5-3 7-8 7Z"/></svg>',
  grounding: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="18" rx="7" ry="2.5"/><ellipse cx="12" cy="13" rx="5" ry="2"/><ellipse cx="12" cy="8.5" rx="3" ry="1.5"/></svg>',
  cbt: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6m-6 4h6m-6 4h4"/></svg>',
  activation: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/></svg>',
  emotions: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M20.8 5.8a4.8 4.8 0 0 0-6.8 0L12 7.9l-2-2.1a4.8 4.8 0 0 0-6.8 6.8L12 21l8.8-8.4a4.8 4.8 0 0 0 0-6.8Z"/></svg>',
  interpersonal: '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="6" r="2.5"/><circle cx="6" cy="17" r="2.5"/><circle cx="18" cy="17" r="2.5"/><path d="M10.6 8.2 7.4 14.8m6-6.6 3.2 6.6M8.5 17h7"/></svg>',
};

const scClass = {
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
  const { head, link, icon, escapeText: e, go, render, announce, getUser, onSignedOut } = ui;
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
  let breathRunning = false;
  let breathMode = '4-4-4';
  let breathPhase = 'inhale';
  let breathLabel = 'Inhale · 4s';
  let breathElapsedMs = 0;
  let breathLastTs = null;
  let breathRaf = null;
  let breathScale = 0.84;
  let breathProgressPct = 0;

  function breathSeq() {
    return breathMode === '4-7-8'
      ? [['inhale', 'Inhale', 4000], ['hold', 'Hold', 7000], ['exhale', 'Exhale', 8000]]
      : [['inhale', 'Inhale', 4000], ['hold', 'Hold', 4000], ['exhale', 'Exhale', 4000]];
  }

  function computeBreathState(elapsedMs) {
    const seq = breathSeq();
    const cycleMs = seq.reduce((s, x) => s + x[2], 0);
    const totalMs = cycleMs * 4;
    let pos = elapsedMs % cycleMs;
    let phase = seq[0][0], title = seq[0][1], dur = seq[0][2];
    for (const [p, t, d] of seq) {
      if (pos < d) { phase = p; title = t; dur = d; break; }
      pos -= d;
    }
    const frac = Math.max(0, Math.min(1, pos / dur));
    const ease = 0.5 - 0.5 * Math.cos(Math.PI * frac);
    const minS = 0.84, maxS = 1.22;
    const scale = phase === 'inhale'
      ? minS + (maxS - minS) * ease
      : phase === 'hold'
        ? maxS
        : maxS - (maxS - minS) * ease;
    const remSec = Math.max(1, Math.ceil((dur - pos) / 1000));
    const pct = Math.min(100, (elapsedMs / totalMs) * 100);
    return { phase, label: `${title} · ${remSec}s`, scale, pct };
  }

  function stopBreath() {
    breathRunning = false;
    breathLastTs = null;
    if (breathRaf) { cancelAnimationFrame(breathRaf); breathRaf = null; }
  }

  function resetBreath() {
    stopBreath();
    breathElapsedMs = 0;
    breathPhase = 'inhale';
    breathLabel = 'Inhale · 4s';
    breathScale = 0.84;
    breathProgressPct = 0;
  }

  function stepBreath(ts) {
    if (!breathRunning) return;
    if (breathLastTs !== null) {
      breathElapsedMs += Math.min(100, ts - breathLastTs);
    }
    breathLastTs = ts;
    const st = computeBreathState(breathElapsedMs);
    breathPhase = st.phase;
    breathLabel = st.label;
    breathScale = st.scale;
    breathProgressPct = st.pct;

    const vis = document.querySelector('[data-breath-vis]');
    const inner = vis?.querySelector('.breath-ring-inner');
    const outer = vis?.querySelector('.breath-ring-outer');
    const lbl = document.querySelector('[data-breath-lbl]');
    const bar = document.querySelector('[data-breath-bar]');
    if (vis && inner && lbl) {
      inner.style.transition = 'none';
      inner.style.transform = `scale(${st.scale.toFixed(4)})`;
      if (outer) {
        outer.style.transition = 'none';
        outer.style.transform = `scale(${(0.92 + (st.scale - 0.84) * 0.45).toFixed(4)})`;
      }
      lbl.textContent = st.label;
      if (bar) {
        bar.style.transition = 'none';
        bar.style.width = `${st.pct.toFixed(2)}%`;
      }
      breathRaf = requestAnimationFrame(stepBreath);
    } else {
      stopBreath();
    }
  }

  let groundStep = 0;
  let groundInputs = ['', '', '', '', ''];
  let groundDone = false;

  let cbtStep = 0;
  let cbtData = { thought: '', distortions: [], evidence: '', balanced: '' };
  let cbtSaved = false;

  let microTask = everydayGoals[0];
  let microTimerSec = 0;
  let microTimerRef = null;
  let microDone = false;

  let emoSelected = [];
  let emoIntensity = 3;
  let emoNote = '';
  let emoSaved = false;

  let scriptData = { describe: '', express: '', ask: '' };
  let scriptSaved = false;

  const badge = value => `<span class="badge">${e(value)}</span>`;
  const section = (name, content, extra = '') => `<section class="surface stack ${extra}"><h2>${name}</h2>${content}</section>`;
  const input = (label, name, value = '', type = 'text', attrs = '') =>
    `<label class="field"><span>${label}</span><input name="${name}" type="${type}" value="${e(value ?? '')}" ${attrs}></label>`;
  const textarea = (label, name, value = '', attrs = '') =>
    `<label class="field"><span>${label}</span><textarea name="${name}" ${attrs}>${e(value ?? '')}</textarea></label>`;
  const submit = (value, extra = '') => `<button type="submit" class="button ${extra}">${value}</button>`;

  async function ensureLoaded(key, fn) {
    if (loadingKey === key) return;
    loadingKey = key;
    try {
      await fn();
    } catch (err) {
      announce(err.message);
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
              <button type="button" class="button" data-sc="breath-toggle">${breathRunning ? 'Pause' : 'Begin →'}</button>
              ${breathRunning ? '<button type="button" class="button secondary" data-sc="breath-reset">Reset</button>' : ''}
            </div>
          </div>
          <div class="breath-visual ${breathRunning ? breathPhase : ''}" data-breath-vis>
            <div class="breath-ring-outer"></div>
            <div class="breath-ring-inner" data-breath-lbl>${breathLabel}</div>
          </div>
        </section>
        <section class="journal-prompt-card">
          <div class="stack">
            <p class="eyebrow-caps">Daily Reflection · Your Journal</p>
            <h3>${e(promptText)}</h3>
          </div>
          <div class="stack">
            ${link('Open journal →', 'journal', true)}
            <small style="color:var(--muted)">${e(lastEntryMeta)}</small>
          </div>
        </section>
      </div>
      <h2>Explore by category</h2>
      <div class="selfcare-grid">${categories.map(c => {
        const list = categoryCatalog[c.key] || [];
        const count = list.length || c.count || 3;
        const cls = scClass[c.key] || 'sc-mindfulness';
        const ico = scIcons[c.key] || scIcons.mindfulness;
        const blurb = c.blurb || c.description || c.subtitle || '';
        return `<button type="button" class="sc-card ${cls}" data-work="activity" data-id="${e(c.key)}">
          <div class="sc-card-top">
            <span class="sc-ico">${ico}</span>
            <span class="sc-count">${count} exercises</span>
          </div>
          <h3>${e(c.title)}</h3>
          <p>${e(blurb)}</p>
          <span class="sc-explore">Explore →</span>
        </button>`;
      }).join('')}</div>`;
  }

  function interactiveWidget(key) {
    if (key === 'mindfulness') {
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" data-breath-bar style="width:${breathProgressPct.toFixed(2)}%"></div></div>
        <p class="eyebrow-caps">Interactive Breathing</p>
        <h2>Guided Breathing Circle</h2>
        <div class="chip-row">
          <button type="button" class="chip-btn${breathMode === '4-4-4' ? ' active' : ''}" data-sc="breath-mode" data-val="4-4-4">4-4-4 Box Breathing</button>
          <button type="button" class="chip-btn${breathMode === '4-7-8' ? ' active' : ''}" data-sc="breath-mode" data-val="4-7-8">4-7-8 Calm</button>
        </div>
        <div style="display:flex;align-items:center;gap:2rem;flex-wrap:wrap;padding:.5rem 0">
          <div class="breath-visual" data-breath-vis>
            <div class="breath-ring-outer" style="transform:scale(${(0.92 + (breathScale - 0.84) * 0.45).toFixed(4)})"></div>
            <div class="breath-ring-inner" data-breath-lbl style="transform:scale(${breathScale.toFixed(4)})">${breathLabel}</div>
          </div>
          <div class="button-row">
            <button type="button" class="button" data-sc="breath-toggle">${breathRunning ? 'Pause' : 'Play'}</button>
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
      if (groundDone) {
        return `<section class="interactive-card stack"><div class="done-banner"><h3>You completed 5-4-3-2-1 Grounding</h3><p>Take one slow breath and notice how steady your body feels right now.</p></div><button type="button" class="button secondary" data-sc="ground-reset">Start again</button></section>`;
      }
      const pct = Math.round(((groundStep + 1) / 5) * 100);
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" style="width:${pct}%"></div></div>
        <p class="eyebrow-caps">Step ${groundStep + 1} of 5 · 5-4-3-2-1 Grounding</p>
        <h2>${steps[groundStep][0]}</h2>
        <p>${steps[groundStep][1]}</p>
        <input type="text" data-sc-input="ground" value="${e(groundInputs[groundStep])}" placeholder="Type what you notice (optional)…">
        <div class="button-row">
          ${groundStep > 0 ? '<button type="button" class="button secondary" data-sc="ground-prev">Back</button>' : ''}
          <button type="button" class="button" data-sc="ground-next">${groundStep === 4 ? 'Finish grounding' : 'Next step →'}</button>
        </div>
      </section>`;
    }
    if (key === 'cbt') {
      const distortions = ['Catastrophizing', 'All-or-nothing', 'Mind reading', 'Overgeneralizing', 'Self-blame'];
      if (cbtSaved) {
        return `<section class="interactive-card stack"><div class="done-banner"><h3>Thought Reframe saved to your Journal</h3><p>Balanced perspective: "${e(cbtData.balanced)}"</p></div><button type="button" class="button secondary" data-sc="cbt-reset">Start a new reframe</button></section>`;
      }
      const pct = Math.round(((cbtStep + 1) / 3) * 100);
      if (cbtStep === 0) {
        return `<section class="interactive-card stack">
          <div class="step-bar"><div class="step-bar-fill" style="width:${pct}%"></div></div>
          <p class="eyebrow-caps">Step 1 of 3 · CBT Thought Reframe</p>
          <h2>The automatic thought</h2>
          <p>What thought popped into your head when things felt heavy?</p>
          <textarea data-sc-input="cbt-thought" placeholder="e.g., If I make one mistake, everyone will think I failed.">${e(cbtData.thought)}</textarea>
          <div class="button-row"><button type="button" class="button" data-sc="cbt-next">Next: Check the evidence →</button></div>
        </section>`;
      }
      if (cbtStep === 1) {
        return `<section class="interactive-card stack">
          <div class="step-bar"><div class="step-bar-fill" style="width:${pct}%"></div></div>
          <p class="eyebrow-caps">Step 2 of 3 · Check the Evidence</p>
          <h2>Notice any thinking patterns?</h2>
          <div class="chip-row">${distortions.map(d => `<button type="button" class="chip-btn${cbtData.distortions.includes(d) ? ' active' : ''}" data-sc="cbt-chip" data-val="${d}">${d}</button>`).join('')}</div>
          <textarea data-sc-input="cbt-evidence" placeholder="What facts support or contradict this thought?">${e(cbtData.evidence)}</textarea>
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
        <textarea data-sc-input="cbt-balanced" placeholder="Write a steadier, more balanced way to view this situation…">${e(cbtData.balanced)}</textarea>
        <div class="button-row">
          <button type="button" class="button secondary" data-sc="cbt-prev">Back</button>
          <button type="button" class="button" data-sc="cbt-save">Save to Journal</button>
        </div>
      </section>`;
    }
    if (key === 'activation') {
      const daySeed = Math.floor(Date.now() / 86400000);
      const picks = Array.from({ length: 6 }, (_, i) => everydayGoals[(daySeed * 3 + i) % everydayGoals.length]);
      if (!picks.includes(microTask)) microTask = picks[0];
      const mins = Math.floor(microTimerSec / 60);
      const secs = String(microTimerSec % 60).padStart(2, '0');
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" style="width:${microDone ? 100 : 50}%"></div></div>
        <p class="eyebrow-caps">Interactive Micro-Action Picker</p>
        <h2>Pick one small, doable step for today</h2>
        <div class="chip-row">${picks.map(p => `<button type="button" class="chip-btn${microTask === p ? ' active' : ''}" data-sc="micro-pick" data-val="${e(p)}">${e(p)}</button>`).join('')}</div>
        ${microDone
          ? `<div class="done-banner"><strong>Done:</strong> ${e(microTask)} — even small steps count.</div><button type="button" class="button secondary" data-sc="micro-reset">Pick another</button>`
          : `<div class="button-row">
              <button type="button" class="button secondary" data-sc="micro-timer" data-val="300">${microTimerSec > 0 ? `Timer · ${mins}:${secs}` : 'Start 5 min timer'}</button>
              <button type="button" class="button" data-sc="micro-done">Mark complete ✓</button>
            </div>`}
      </section>`;
    }
    if (key === 'emotions') {
      const moods = ['Calm', 'Heavy', 'Anxious', 'Tired', 'Frustrated', 'Hopeful', 'Numb', 'Overwhelmed'];
      return `<section class="interactive-card stack">
        <div class="step-bar"><div class="step-bar-fill" style="width:${emoSaved ? 100 : 50}%"></div></div>
        <p class="eyebrow-caps">Interactive Emotion Check-In</p>
        <h2>What feels present right now?</h2>
        <div class="chip-row">${moods.map(m => `<button type="button" class="chip-btn${emoSelected.includes(m) ? ' active' : ''}" data-sc="emo-chip" data-val="${m}">${m}</button>`).join('')}</div>
        <label class="field"><span>Intensity: <strong>${emoIntensity} / 5</strong></span><input type="range" min="1" max="5" value="${emoIntensity}" data-sc-input="emo-range"></label>
        <textarea data-sc-input="emo-note" placeholder="Optional reflection…">${e(emoNote)}</textarea>
        ${emoSaved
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
        <label class="field"><span>1. Describe the situation (facts only)</span><input type="text" data-sc-input="sc-desc" value="${e(scriptData.describe)}" placeholder="e.g., plans change at the last minute"></label>
        <label class="field"><span>2. Express how you feel</span><input type="text" data-sc-input="sc-expr" value="${e(scriptData.express)}" placeholder="e.g., overwhelmed and drained"></label>
        <label class="field"><span>3. Ask clearly for what you need</span><input type="text" data-sc-input="sc-ask" value="${e(scriptData.ask)}" placeholder="e.g., give me a heads-up earlier in the day"></label>
        ${preview ? `<div class="done-banner"><strong>Your phrasing:</strong><p>${e(preview)}</p></div>` : ''}
        <div class="button-row">
          ${preview ? '<button type="button" class="button" data-sc="script-save">Save to Journal</button>' : ''}
          ${scriptSaved ? badge('Saved to Journal') : ''}
        </div>
      </section>`;
    }
    return '';
  }

  const psychoGuides = {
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
      { id: 'w-box', backendId: 'mindful-breathing', title: 'Box Breathing (4-4-4)', desc: 'Steady four-count inhale, hold, and exhale to settle your nervous system.', duration: '3 mins', mode: 'widget', breathPreset: '4-4-4' },
      { id: 'w-478', backendId: 'mindful-breathing', title: '4-7-8 Wind-Down Breath', desc: 'A slower, lengthening exhale designed to ease tension and quiet racing thoughts.', duration: '4 mins', mode: 'widget', breathPreset: '4-7-8' },
      { id: 'p-body-scan', backendId: 'body-scan', title: '3-Minute Body Scan', desc: 'Gently move your attention from your feet to your head without trying to fix anything.', duration: '3 mins', mode: 'steps' },
      { id: 'p-sound-anchor', backendId: 'mindful-breathing', title: 'Sound Anchoring', desc: 'Rest your attention on ambient sounds near and far to return to the present.', duration: '3 mins', mode: 'steps', steps: ['Sit comfortably and soften your gaze or close your eyes.', 'Notice the farthest sound you can hear without labeling it good or bad.', 'Shift gently to the closest sound in the room, then your own breathing.', 'Whenever thoughts pull you away, return softly to one sound.'] },
    ],
    grounding: [
      { id: 'w-ground', backendId: 'grounding-54321', title: '5-4-3-2-1 Sensory Grounding', desc: 'Anchor in your senses one calm step at a time.', duration: '3 mins', mode: 'widget' },
      { id: 'p-pmr', backendId: 'two-minute-arrival', title: 'Progressive Muscle Release', desc: 'Gently tense and release key muscle groups to shed physical tension.', duration: '5 mins', mode: 'steps', steps: ['Start with your shoulders: lift them gently toward your ears for 5 seconds, then let them drop.', 'Clench your hands softly for 5 seconds, then open your fingers and notice the warmth.', 'Press your feet firmly into the floor for 5 seconds, then relax completely.', 'Finish with two slow exhales and notice any small shift in tension.'] },
      { id: 'p-safe-place', backendId: 'two-minute-arrival', title: 'Safe Place Visualization', desc: 'Build a quiet mental refuge you can return to anytime.', duration: '4 mins', mode: 'steps', steps: ['Picture a real or imagined place where you feel completely unhurried and safe.', 'Notice three details you can see there—light, colors, or textures.', 'Imagine the temperature of the air and one comforting sound in that space.', 'Stay there for three slow breaths, knowing you can revisit it anytime.'] },
      { id: 'p-two-minute-arrival', backendId: 'two-minute-arrival', title: 'Two-Minute Arrival', desc: 'Feel your feet on the ground and lengthen three steady exhales.', duration: '2 mins', mode: 'steps' },
    ],
    cbt: [
      { id: 'w-cbt', backendId: 'catch-a-thought', title: 'CBT Thought Reframe', desc: 'Examine an automatic thought, check thinking patterns, and write a steadier view.', duration: '5 mins', mode: 'widget' },
      { id: 'p-evidence-check', backendId: 'catch-a-thought', title: 'Quick Evidence Check', desc: 'Pause and separate observable facts from harsh assumptions.', duration: '4 mins', mode: 'steps', steps: ['Write down the situation in one neutral sentence.', 'List two facts that support the worry and two facts that do not.', 'Ask: what would I tell a close friend in this exact spot?', 'Choose one small next step that feels manageable.'] },
      { id: 'p-compassionate-view', backendId: 'catch-a-thought', title: 'Compassionate Perspective', desc: 'Soften harsh self-talk by testing a kinder, realistic alternative.', duration: '4 mins', mode: 'steps', steps: ['Notice the exact self-critical sentence running in your mind.', 'Ask: would I speak this way to someone I care about?', 'Rewrite the thought so it stays honest without being cruel.', 'Read the new version aloud once and take a slow breath.'] },
    ],
    activation: [
      { id: 'w-micro', backendId: 'small-step', title: 'Pick One Small Step', desc: 'Choose one doable everyday action and optionally start a 5-minute timer.', duration: '5 mins', mode: 'widget' },
      { id: 'p-short-walk', backendId: 'short-walk', title: 'A Short Walk', desc: 'Step outside for ten minutes and notice one thing you see or hear.', duration: '10 mins', mode: 'steps' },
      { id: 'p-five-min', backendId: 'small-step', title: '5-Minute Momentum Rule', desc: 'Commit to just five minutes of a task with full permission to stop after.', duration: '5 mins', mode: 'steps', steps: ['Pick one task you have been putting off and shrink it to a 5-minute version.', 'Set a gentle 5-minute timer and begin without aiming for perfection.', 'When the timer ends, decide freely whether to stop or keep going.', 'Acknowledge yourself for starting—starting is the hardest part.'] },
    ],
    emotions: [
      { id: 'w-emo', backendId: 'name-the-feeling', title: 'Emotion Check-In', desc: 'Name what feels present right now, rate its intensity, and reflect gently.', duration: '3 mins', mode: 'widget' },
      { id: 'p-self-compassion', backendId: 'name-the-feeling', title: 'A Kinder Pause', desc: 'Respond to a heavy feeling with steadiness instead of self-criticism.', duration: '3 mins', mode: 'steps', steps: ['Acknowledge: "This moment feels genuinely hard."', 'Place a hand over your chest or rest your hands comfortably.', 'Remind yourself that difficult feelings are part of being human.', 'Ask: what is one small kindness I can offer myself right now?'] },
      { id: 'p-body-map', backendId: 'name-the-feeling', title: 'Body-Emotion Map', desc: 'Locate where a feeling shows up physically to create space around it.', duration: '4 mins', mode: 'steps', steps: ['Notice the strongest emotion present right now without pushing it away.', 'Scan your jaw, chest, stomach, and shoulders—where does it sit?', 'Describe the physical sensation (tight, heavy, warm, restless).', 'Breathe gently toward that area for three slow breaths.'] },
    ],
    interpersonal: [
      { id: 'w-script', backendId: 'reach-out', title: 'Boundary Script Builder', desc: 'Draft a calm, clear request using the DEAR MAN structure.', duration: '5 mins', mode: 'widget' },
      { id: 'p-reach-out', backendId: 'reach-out', title: 'Reach Out', desc: 'Send a small, low-pressure message to someone who feels safe.', duration: '5 mins', mode: 'steps' },
      { id: 'p-gentle-no', backendId: 'reach-out', title: 'Practicing a Gentle "No"', desc: 'Protect your energy with a clear, warm boundary without over-explaining.', duration: '4 mins', mode: 'steps', steps: ['Identify one request that feels too heavy right now.', 'Keep your response brief and kind: "I can’t take this on today."', 'Avoid over-apologizing—your capacity matters.', 'Notice the relief of honoring your own limit.'] },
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
    const byId = Object.fromEntries(practices.map(p => [p.id, p]));
    const catalog = categoryCatalog[key] || categoryCatalog.mindfulness;
    const guides = psychoGuides[key] || psychoGuides.mindfulness;
    const catIco = scIcons[key] || scIcons.mindfulness;

    if (activeExerciseId) {
      const ex = catalog.find(x => x.id === activeExerciseId);
      if (ex) {
        const bp = byId[ex.backendId];
        const steps = ex.steps || bp?.steps || [];
        const bodyHtml = ex.mode === 'widget'
          ? interactiveWidget(key)
          : `<section class="interactive-card stack">
              <p class="eyebrow-caps">${e(ex.duration)} · Guided Practice</p>
              <h2>${e(ex.title)}</h2>
              <p>${e(ex.desc)}</p>
              ${steps.length ? `<ol class="exercise-steps">${steps.map(s => `<li>${e(s)}</li>`).join('')}</ol>` : ''}
            </section>`;
        return `<a class="sc-breadcrumb" href="#activity?key=${e(key)}" data-sc="close-ex">← Back to ${e(activeCategory.title || 'Category')}</a>` +
          head(e(ex.title), e(activeCategory.title || 'Self-Care')) +
          `<div class="stack">
            ${bodyHtml}
            <section class="surface stack">
              ${loggedBanner
                ? `<div class="done-banner"><strong>✓ ${e(loggedBanner)}</strong></div>`
                : `<p style="font-size:.9rem">Finished this practice? Mark it complete to update your weekly rhythm.</p>`}
              <div class="button-row">
                <button type="button" class="button" data-sc="log-activity" data-val="${e(ex.backendId)}">Complete</button>
              </div>
            </section>
          </div>`;
      }
    }

    return `<a class="sc-breadcrumb" href="#activities">← Back to Self-Care</a>` +
      head(e(activeCategory.title || 'Self-Care'), e(activeCategory.blurb || activeCategory.description || '')) +
      `<div class="stack">
        <h2>Interactive Activities</h2>
        <div class="sc-act-grid">${catalog.map(ex => {
          return `<article class="sc-act-card">
            <div class="sc-act-head">
              <span class="sc-act-ico">${catIco}</span>
              <div class="sc-act-body">
                <div class="sc-act-top">
                  <h3>${e(ex.title)}</h3>
                  <span class="pill-min">${e(ex.duration)}</span>
                </div>
                <p>${e(ex.desc)}</p>
              </div>
            </div>
            <div class="sc-act-foot">
              <button type="button" class="button" data-sc="open-ex" data-val="${e(ex.id)}">Start →</button>
            </div>
          </article>`;
        }).join('')}</div>
        <h2 style="margin-top:1.25rem">Psychoeducation</h2>
        <div class="psycho-grid">${guides.map(([t, body]) => `<article class="psycho-card"><h3>${e(t)}</h3><p>${e(body)}</p></article>`).join('')}</div>
      </div>`;
  }

  function journalPage() {
    if (!getUser()) return head('Journal', 'Sign in to view your journal.') + link('Sign in', 'signin');
    if (!journalEntries) {
      ensureLoaded('journal', async () => { journalEntries = (await api('/api/journal')).entries || []; });
      return head('Journal', 'Loading entries…');
    }
    const cards = journalEntries.length
      ? journalEntries.map((item, idx) =>
          `<article class="surface journal-card ${idx === 0 ? 'journal-feature' : ''}">
            <p class="entry-date">${formatDate(item.created_at)}</p>
            <h3>${e(item.title || 'Untitled entry')}</h3>
            <p class="entry-preview">${e(item.body)}</p>
            ${item.tag ? badge(item.tag) : ''}
            <button type="button" class="button secondary" data-work="delete-entry" data-id="${e(item.id)}">Delete</button>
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
    const tc = profileData.trusted_contact;
    return head('Profile', `${e(user.name)} · ${e(user.email)}`) +
      `<div class="workspace-grid">
        <div class="stack">
          ${section('Account',
            `<p><strong>Role:</strong> ${e(user.role)}${user.age ? ` · <strong>Age:</strong> ${user.age}` : ''}</p>
            <div class="button-row">
              ${user.role === 'patient' ? '<button type="button" class="button secondary" data-work="export">Export my data (JSON)</button>' : ''}
              <button type="button" class="button secondary" data-journey="signout">Sign out</button>
            </div>`)}
          ${user.role === 'patient' ? section('Trusted contact',
            `<form class="stack" data-work-form="contact">
              ${input('Name', 'name', tc?.name || '', 'text', 'required maxlength="100"')}
              ${input('Phone', 'phone', tc?.phone || '', 'tel', 'maxlength="30"')}
              ${input('Note', 'note', tc?.note || '', 'text', 'maxlength="200"')}
              <p data-work-error role="alert" hidden></p>
              <div class="button-row">${submit('Save contact')}${tc ? '<button type="button" class="button secondary" data-work="clear-contact">Remove</button>' : ''}</div>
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
        </div>
      </div>`;
  }

  function crisisPage() {
    if (!crisisData) {
      ensureLoaded('crisis', async () => { crisisData = await api('/api/crisis'); });
      return head('Crisis Help', 'Loading support numbers…');
    }
    const em = crisisData.emergency || {};
    const hl = crisisData.hotline || {};
    const tc = crisisData.trusted_contact;
    const hlNum = hl.number || '16328';
    const emNum = em.number || '123';

    return head('Crisis Help', 'You do not have to face a difficult moment alone. Reach out to immediate support or take a grounding pause.') +
      `<div class="crisis-grid">
        <div class="stack">
          <section class="surface crisis-emergency-card stack">
            <h2>Immediate Emergency Support</h2>
            <div class="crisis-row">
              <div><strong>Egypt Mental Health Hotline — ${e(hlNum)}</strong><small>24/7 · Free, confidential, and government-supported</small></div>
              <a class="button btn-terracotta" href="tel:${e(hlNum)}">Call ${e(hlNum)}</a>
            </div>
            <div class="crisis-row">
              <div><strong>Emergency Ambulance — ${e(emNum)}</strong><small>24/7 urgent medical response across Egypt</small></div>
              <a class="button btn-terracotta" href="tel:${e(emNum)}">Call ${e(emNum)}</a>
            </div>
          </section>
          <section class="surface stack">
            <h2>Your Trusted Contact</h2>
            ${tc
              ? `<div class="crisis-row">
                  <div>
                    <strong>${e(tc.name)}</strong>
                    ${tc.phone ? `<small>${e(tc.phone)}</small>` : ''}
                    ${tc.note ? `<p style="font-size:.86rem;margin-top:.25rem">"${e(tc.note)}"</p>` : ''}
                  </div>
                  ${tc.phone ? `<a class="button" href="tel:${e(tc.phone)}">Call now</a>` : ''}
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
      const sc = event.target.closest('[data-sc]');
      if (sc) {
        const act = sc.dataset.sc;
        const val = sc.dataset.val;
        if (act === 'open-ex') {
          activeExerciseId = val;
          loggedBanner = '';
          const catList = categoryCatalog[activeCategory?.key] || [];
          const picked = catList.find(x => x.id === val);
          if (picked?.breathPreset) {
            stopBreath();
            breathMode = picked.breathPreset;
            breathPhase = 'inhale';
            breathLabel = 'Inhale · 4s';
          }
          render();
        } else if (act === 'close-ex') {
          event.preventDefault();
          stopBreath();
          activeExerciseId = null;
          loggedBanner = '';
          render();
        } else if (act === 'log-activity') {
          sc.disabled = true;
          try {
            await api(`/api/activities/${encodeURIComponent(val)}/complete`, { method: 'POST' });
            if (activeCategory) activeCategory = await api(`/api/activities/${encodeURIComponent(activeCategory.key)}`);
            loggedBanner = 'Logged to your weekly rhythm and Self-Care Moments.';
            window.dispatchEvent(new CustomEvent('haven:data-changed'));
            announce('Activity logged.');
            render();
          } catch (err) {
            announce(err.message);
          } finally {
            sc.disabled = false;
          }
        } else if (act === 'breath-toggle') {
          if (breathRunning) { stopBreath(); render(); }
          else {
            breathRunning = true;
            breathLastTs = null;
            render();
            breathRaf = requestAnimationFrame(stepBreath);
          }
        } else if (act === 'breath-reset') {
          resetBreath(); render();
        } else if (act === 'breath-mode') {
          breathMode = val; resetBreath(); render();
        } else if (act === 'ground-next') {
          if (groundStep < 4) groundStep++; else groundDone = true;
          render();
        } else if (act === 'ground-prev') {
          groundStep = Math.max(0, groundStep - 1); render();
        } else if (act === 'ground-reset') {
          groundStep = 0; groundInputs = ['', '', '', '', '']; groundDone = false; render();
        } else if (act === 'cbt-next') {
          cbtStep = Math.min(2, cbtStep + 1); render();
        } else if (act === 'cbt-prev') {
          cbtStep = Math.max(0, cbtStep - 1); render();
        } else if (act === 'cbt-chip') {
          cbtData.distortions = cbtData.distortions.includes(val)
            ? cbtData.distortions.filter(x => x !== val)
            : [...cbtData.distortions, val];
          render();
        } else if (act === 'cbt-save') {
          const body = `Automatic thought: ${cbtData.thought || '—'}\nPatterns: ${cbtData.distortions.join(', ') || 'None'}\nEvidence: ${cbtData.evidence || '—'}\nBalanced thought: ${cbtData.balanced || '—'}`;
          await api('/api/journal', { method: 'POST', body: { title: 'CBT Thought Reframe', body, tag: 'cbt' } }).catch(err => announce(err.message));
          journalEntries = null; cbtSaved = true; render();
        } else if (act === 'cbt-reset') {
          cbtStep = 0; cbtData = { thought: '', distortions: [], evidence: '', balanced: '' }; cbtSaved = false; render();
        } else if (act === 'micro-pick') {
          microTask = val; microDone = false; render();
        } else if (act === 'micro-done') {
          if (microTimerRef) { clearInterval(microTimerRef); microTimerRef = null; }
          microTimerSec = 0; microDone = true; render();
        } else if (act === 'micro-reset') {
          microDone = false; microTimerSec = 0; render();
        } else if (act === 'micro-timer') {
          if (microTimerRef) { clearInterval(microTimerRef); microTimerRef = null; microTimerSec = 0; render(); }
          else {
            microTimerSec = Number(val) || 300; render();
            microTimerRef = setInterval(() => {
              microTimerSec = Math.max(0, microTimerSec - 1);
              if (microTimerSec === 0) { clearInterval(microTimerRef); microTimerRef = null; }
              render();
            }, 1000);
          }
        } else if (act === 'emo-chip') {
          emoSelected = emoSelected.includes(val) ? emoSelected.filter(x => x !== val) : [...emoSelected, val];
          emoSaved = false; render();
        } else if (act === 'emo-save') {
          const body = `Feelings: ${emoSelected.join(', ') || 'Unspecified'}\nIntensity: ${emoIntensity}/5\nReflection: ${emoNote || '—'}`;
          await api('/api/journal', { method: 'POST', body: { title: 'Emotion Check-In', body, tag: 'emotions' } }).catch(err => announce(err.message));
          journalEntries = null; emoSaved = true; render();
        } else if (act === 'script-save') {
          const body = `When ${scriptData.describe || '...'}, I feel ${scriptData.express || '...'}. Would you be willing to ${scriptData.ask || '...'}?`;
          await api('/api/journal', { method: 'POST', body: { title: 'Boundary Script (DEAR MAN)', body, tag: 'interpersonal' } }).catch(err => announce(err.message));
          journalEntries = null; scriptSaved = true; render();
        }
        return;
      }
      const btn = event.target.closest('[data-work]');
      if (!btn) return;
      const kind = btn.dataset.work;
      if (kind === 'activity') {
        activeCategory = null;
        go('activity?key=' + encodeURIComponent(btn.dataset.id));
      } else if (kind === 'complete-activity') {
        btn.disabled = true;
        try {
          await api(`/api/activities/${encodeURIComponent(btn.dataset.id)}/complete`, { method: 'POST' });
          if (activeCategory) activeCategory = await api(`/api/activities/${encodeURIComponent(activeCategory.key)}`);
          announce('Activity marked complete.');
          render();
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      } else if (kind === 'delete-entry') {
        btn.disabled = true;
        try {
          await api(`/api/journal/${encodeURIComponent(btn.dataset.id)}`, { method: 'DELETE' });
          journalEntries = (await api('/api/journal')).entries || [];
          announce('Journal entry deleted.');
          render();
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      } else if (kind === 'clear-contact') {
        btn.disabled = true;
        try {
          await api('/api/trusted-contact', { method: 'DELETE' });
          profileData = await api('/api/profile');
          crisisData = null;
          announce('Trusted contact removed.');
          render();
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      } else if (kind === 'export') {
        btn.disabled = true;
        try {
          const data = await api('/api/me/export', { method: 'POST' });
          const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = 'haven-export.json';
          a.click();
          URL.revokeObjectURL(a.href);
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      }
    });

    document.addEventListener('input', event => {
      const el = event.target.closest('[data-sc-input]');
      if (!el) return;
      const k = el.dataset.scInput;
      if (k === 'ground') groundInputs[groundStep] = el.value;
      else if (k === 'cbt-thought') cbtData.thought = el.value;
      else if (k === 'cbt-evidence') cbtData.evidence = el.value;
      else if (k === 'cbt-balanced') cbtData.balanced = el.value;
      else if (k === 'emo-range') { emoIntensity = Number(el.value); render(); }
      else if (k === 'emo-note') emoNote = el.value;
      else if (k === 'sc-desc') scriptData.describe = el.value;
      else if (k === 'sc-expr') scriptData.express = el.value;
      else if (k === 'sc-ask') scriptData.ask = el.value;
    });

    document.addEventListener('submit', async event => {
      const form = event.target;
      const kind = form.dataset.workForm;
      if (!kind) return;
      event.preventDefault();
      const fd = new FormData(form);
      const val = k => String(fd.get(k) ?? '').trim();
      const errBox = form.querySelector('[data-work-error]');
      if (errBox) errBox.hidden = true;
      const btn = event.submitter;
      if (btn) btn.disabled = true;
      try {
        if (kind === 'journal') {
          await api('/api/journal', { method: 'POST', body: { title: val('title'), body: val('body'), tag: val('tag') || null } });
          journalEntries = (await api('/api/journal')).entries || [];
          form.reset();
          announce('Journal entry saved.');
          render();
        } else if (kind === 'contact') {
          await api('/api/trusted-contact', { method: 'PUT', body: { name: val('name'), phone: val('phone'), note: val('note') } });
          profileData = await api('/api/profile');
          crisisData = null;
          announce('Trusted contact saved.');
          render();
        } else if (kind === 'delete-account') {
          await api('/api/me/delete', { method: 'POST', body: { password: val('password') } });
          onSignedOut();
        }
      } catch (err) {
        if (errBox) { errBox.textContent = err.message; errBox.hidden = false; }
      } finally {
        if (btn) btn.disabled = false;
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
