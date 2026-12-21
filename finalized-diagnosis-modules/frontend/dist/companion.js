import { api } from './api.js';

const POSES = ['idle', 'happy', 'tea', 'sleeping', 'play'];
const BREATH_CIRC = 2 * Math.PI * 46; // r=46 in 100x100 SVG viewBox

const WHISPERS = {
  idle: n => `${n} is resting in the sunbeam — stroke gently to pet.`,
  sleeping: n => `${n} is curled up asleep. Take your time.`,
  happy: n => `${n} leans into the warmth with a quiet smile.`,
  tea: n => `${n} sits beside chamomile tea — tap the mug to warm it.`,
  play: n => `${n} is chasing falling leaves — click anywhere to drop another.`,
  breathe: n => `Breathing slowly together with ${n} (4s in · 4s hold · 6s out).`,
};

const TEA_BEATS = [
  n => `Steeping warm chamomile for ${n}…`,
  n => `${n} leans over the rising steam.`,
  n => `Warm mug ready — ${n} closes their eyes contentedly.`,
];

export function createCompanion(ui) {
  const { head, link, escapeText: e, render, announce, getUser } = ui;

  let data = null;
  let loading = false;
  let pose = 'idle';
  let editingName = false;
  let breathing = false;
  let playMode = false;
  let teaStep = 0;

  let poseTimer = null;
  let swapTimer = null;
  let rafId = null;
  let breathStart = 0;

  // Fox movement state for falling-leaf toy
  let foxX = 0.5;          // 0.24..0.76 of stage width
  let foxDir = 1;          // 1 = right, -1 = left
  let trotPhase = 0;

  // Rub-to-pet pointer tracking
  let petting = false;
  let lastPtr = null;
  let rubDist = 0;
  let lastPetLog = 0;

  // Canvas entities
  let particles = [];
  let leaves = [];
  let dust = [];
  let fireflies = [];
  let raindrops = [];

  function stopMotion() {
    if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
    if (poseTimer) { clearTimeout(poseTimer); poseTimer = null; }
    if (swapTimer) { clearTimeout(swapTimer); swapTimer = null; }
    breathing = false;
    playMode = false;
    leaves = [];
    foxX = 0.5;
    foxDir = 1;
  }

  async function load(force = false) {
    if (getUser()?.role !== 'patient') return;
    if (loading || (data && !force)) return;
    loading = true;
    try {
      data = await api('/api/companion');
      if (data.last_interaction) {
        const hrs = (Date.now() - Date.parse(data.last_interaction)) / 3600000;
        pose = hrs > 6 ? 'sleeping' : 'idle';
      } else {
        pose = 'sleeping';
      }
    } catch (err) {
      announce(err.message);
    } finally {
      loading = false;
      render();
    }
  }

  function keepsakeVisible(id) {
    return Boolean(data?.keepsakes?.some(k => k.id === id && k.visible));
  }

  function spawnSparkles(nx, ny, count = 4) {
    const colors = ['#C97A4B', '#6F8A7B', '#E3B46F', '#9A5B4E'];
    for (let i = 0; i < count; i++) {
      particles.push({
        kind: 'sparkle',
        x: nx + (Math.random() - 0.5) * 0.05,
        y: ny + (Math.random() - 0.5) * 0.04,
        vx: (Math.random() - 0.5) * 0.0009,
        vy: -(0.001 + Math.random() * 0.001),
        size: 3 + Math.random() * 3.2,
        alpha: 0.92,
        color: colors[i % colors.length],
        life: 0,
        maxLife: 56 + Math.random() * 26,
      });
    }
  }

  function spawnSteam(count = 1, burst = false) {
    for (let i = 0; i < count; i++) {
      particles.push({
        kind: 'steam',
        x: foxX + 0.065 * foxDir + (Math.random() - 0.5) * 0.018,
        y: 0.72 + (Math.random() - 0.5) * 0.015,
        vx: (Math.random() - 0.5) * 0.00035,
        vy: -(burst ? 0.0011 : 0.00065) - Math.random() * 0.0004,
        size: (burst ? 6.5 : 4.5) + Math.random() * 4,
        alpha: burst ? 0.48 : 0.34,
        life: 0,
        maxLife: burst ? 95 : 78,
      });
    }
  }

  function spawnLeaf(nx = null, ny = 0.08) {
    if (leaves.length >= 8) leaves.shift();
    leaves.push({
      x: nx !== null ? Math.max(0.14, Math.min(0.86, nx)) : 0.26 + Math.random() * 0.48,
      y: Math.max(0.06, Math.min(0.72, ny)),
      vx: (Math.random() - 0.5) * 0.0012,
      vy: 0.0014 + Math.random() * 0.0008,
      swayPhase: Math.random() * Math.PI * 2,
      swaySpeed: 0.045 + Math.random() * 0.025,
      rot: Math.random() * Math.PI * 2,
      vrot: (Math.random() - 0.5) * 0.055,
      size: 16 + Math.random() * 5,
      battedCooldown: 0,
      color: Math.random() > 0.35 ? '#6F9476' : '#C97A4B',
      outline: '#3D4F42',
    });
  }

  function spawnClickRipple(nx, ny) {
    particles.push({
      kind: 'ripple',
      x: nx,
      y: ny,
      vx: 0,
      vy: 0,
      size: 6,
      alpha: 0.65,
      color: '#6F8A7B',
      life: 0,
      maxLife: 28,
    });
  }

  function initAmbient() {
    dust = Array.from({ length: 16 }, () => ({
      x: 0.14 + Math.random() * 0.56,
      y: 0.18 + Math.random() * 0.68,
      r: 1.2 + Math.random() * 1.5,
      vx: 0.00011 + Math.random() * 0.0001,
      vy: 0.00007 + Math.random() * 0.00009,
      phase: Math.random() * Math.PI * 2,
    }));
    // Position fireflies mostly over the darker sage hills inside the arched window so they glow clearly
    fireflies = Array.from({ length: 14 }, () => ({
      x: 0.32 + Math.random() * 0.36,
      y: 0.34 + Math.random() * 0.28,
      vx: (Math.random() - 0.5) * 0.00022,
      vy: (Math.random() - 0.5) * 0.00016,
      phase: Math.random() * Math.PI * 2,
      r: 2.5 + Math.random() * 1.6,
    }));
    // Raindrops across both the center arched window and the left window
    raindrops = [
      ...Array.from({ length: 50 }, () => ({
        win: 'arch',
        x: 0.29 + Math.random() * 0.42,
        y: 0.14 + Math.random() * 0.52,
        len: 16 + Math.random() * 14,
        vy: 0.014 + Math.random() * 0.008,
        w: 1.5 + Math.random() * 0.9,
      })),
      ...Array.from({ length: 18 }, () => ({
        win: 'left',
        x: 0.04 + Math.random() * 0.10,
        y: 0.14 + Math.random() * 0.52,
        len: 14 + Math.random() * 12,
        vy: 0.013 + Math.random() * 0.007,
        w: 1.3 + Math.random() * 0.7,
      })),
    ];
  }

  function drawLeaf(ctx, x, y, size, rot, color, outline) {
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(rot);
    ctx.shadowColor = 'rgba(47, 58, 51, 0.24)';
    ctx.shadowBlur = 5;
    ctx.shadowOffsetY = 3;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.moveTo(0, -size);
    ctx.quadraticCurveTo(size * 0.78, -size * 0.18, 0, size);
    ctx.quadraticCurveTo(-size * 0.78, -size * 0.18, 0, -size);
    ctx.fill();
    ctx.shadowColor = 'transparent';
    ctx.strokeStyle = outline || 'rgba(47, 58, 51, 0.45)';
    ctx.lineWidth = 1.2;
    ctx.stroke();
    ctx.strokeStyle = 'rgba(249, 248, 244, 0.75)';
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(0, -size * 0.78);
    ctx.lineTo(0, size * 0.85);
    ctx.stroke();
    ctx.restore();
  }

  function applyMoverTransform(hopY = 0) {
    const mover = document.querySelector('.sanctuary-fox-mover');
    const flip = document.querySelector('.sanctuary-fox-flip');
    if (mover) mover.style.left = `${(foxX * 100).toFixed(2)}%`;
    if (flip) {
      flip.style.setProperty('--fox-dir', String(foxDir));
      flip.style.setProperty('--hop-y', `${(-hopY).toFixed(1)}px`);
    }
  }

  function startCanvasLoop() {
    const canvas = document.querySelector('.sanctuary-fx');
    if (!canvas) return;
    if (!dust.length) initAmbient();
    const ctx = canvas.getContext('2d');
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    let frame = 0;
    function tick() {
      if (!canvas.isConnected) { rafId = null; return; }
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const cw = Math.max(1, Math.round(rect.width * dpr));
      const ch = Math.max(1, Math.round(rect.height * dpr));
      if (canvas.width !== cw || canvas.height !== ch) {
        canvas.width = cw;
        canvas.height = ch;
      }
      ctx.clearRect(0, 0, cw, ch);
      frame++;

      const amb = data?.ambiance || 'morning';
      const slowFactor = pose === 'sleeping' ? 0.45 : 1;

      // 1. Sunbeam dust motes (gentle, skipped in Rain mode or reduced motion)
      if (!reduced && amb !== 'rain') {
        for (const d of dust) {
          d.x += d.vx * slowFactor;
          d.y += d.vy * slowFactor;
          if (d.x > 0.74 || d.y > 0.88) {
            d.x = 0.12 + Math.random() * 0.3;
            d.y = 0.16 + Math.random() * 0.28;
          }
          const a = 0.22 + 0.18 * Math.sin(frame * 0.02 + d.phase);
          ctx.fillStyle = `rgba(255, 244, 214, ${a.toFixed(3)})`;
          ctx.beginPath();
          ctx.arc(d.x * cw, d.y * ch, d.r * dpr, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // 2. Crisp Rain streaks across both arched window and left window (ALWAYS renders in Rain mode!)
      if (amb === 'rain') {
        ctx.save();
        ctx.beginPath();
        ctx.ellipse(cw * 0.50, ch * 0.655, cw * 0.195, ch * 0.50, 0, Math.PI, Math.PI * 2);
        ctx.closePath();
        ctx.clip();
        for (const r of raindrops) {
          if (r.win !== 'arch') continue;
          r.y += r.vy;
          r.x -= r.vy * 0.24;
          if (r.y > 0.67 || r.x < 0.29) {
            r.y = 0.13 + Math.random() * 0.08;
            r.x = 0.31 + Math.random() * 0.42;
          }
          ctx.strokeStyle = 'rgba(65, 95, 118, 0.56)';
          ctx.lineWidth = r.w * dpr;
          ctx.beginPath();
          ctx.moveTo(r.x * cw, r.y * ch);
          ctx.lineTo((r.x - 0.0065) * cw, r.y * ch + r.len * dpr);
          ctx.stroke();
          ctx.strokeStyle = 'rgba(244, 250, 255, 0.66)';
          ctx.lineWidth = (r.w * 0.55) * dpr;
          ctx.beginPath();
          ctx.moveTo((r.x + 0.0012) * cw, r.y * ch);
          ctx.lineTo((r.x - 0.0053) * cw, r.y * ch + r.len * dpr);
          ctx.stroke();
        }
        ctx.restore();

        ctx.save();
        ctx.beginPath();
        ctx.moveTo(cw * 0.042, ch * 0.12);
        ctx.lineTo(cw * 0.132, ch * 0.18);
        ctx.lineTo(cw * 0.132, ch * 0.65);
        ctx.lineTo(cw * 0.042, ch * 0.70);
        ctx.closePath();
        ctx.clip();
        for (const r of raindrops) {
          if (r.win !== 'left') continue;
          r.y += r.vy;
          r.x -= r.vy * 0.20;
          if (r.y > 0.70 || r.x < 0.03) {
            r.y = 0.12 + Math.random() * 0.06;
            r.x = 0.05 + Math.random() * 0.09;
          }
          ctx.strokeStyle = 'rgba(65, 95, 118, 0.52)';
          ctx.lineWidth = r.w * dpr;
          ctx.beginPath();
          ctx.moveTo(r.x * cw, r.y * ch);
          ctx.lineTo((r.x - 0.005) * cw, r.y * ch + r.len * dpr);
          ctx.stroke();
        }
        ctx.restore();
      }

      // 3. Evening fireflies over the sage hills inside the arched window (ALWAYS renders when earned & visible!)
      if (keepsakeVisible('fireflies')) {
        ctx.save();
        ctx.beginPath();
        ctx.ellipse(cw * 0.50, ch * 0.655, cw * 0.195, ch * 0.50, 0, Math.PI, Math.PI * 2);
        ctx.closePath();
        ctx.clip();
        for (const f of fireflies) {
          f.x += f.vx;
          f.y += f.vy;
          if (f.x < 0.31 || f.x > 0.69) f.vx *= -1;
          if (f.y < 0.28 || f.y > 0.63) f.vy *= -1;
          const pulse = 0.48 + 0.52 * (0.5 + 0.5 * Math.sin(frame * 0.05 + f.phase));
          const gx = f.x * cw, gy = f.y * ch, gr = f.r * 5.4 * dpr;
          const grad = ctx.createRadialGradient(gx, gy, 0, gx, gy, gr);
          grad.addColorStop(0, `rgba(255, 248, 200, ${(0.96 * pulse).toFixed(3)})`);
          grad.addColorStop(0.35, `rgba(248, 194, 72, ${(0.72 * pulse).toFixed(3)})`);
          grad.addColorStop(1, 'rgba(248, 194, 72, 0)');
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(gx, gy, gr, 0, Math.PI * 2);
          ctx.fill();
          ctx.fillStyle = `rgba(255, 253, 232, ${(0.96 * pulse).toFixed(3)})`;
          ctx.beginPath();
          ctx.arc(gx, gy, f.r * 0.9 * dpr, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      // 4. Falling-Leaf Play physics + Pip chasing & batting (ALWAYS runs when user enters Play mode!)
      if (playMode) {
        if (leaves.length === 0 && frame % 25 === 0) spawnLeaf();
        let targetLeaf = null;
        for (const lf of leaves) {
          if (lf.battedCooldown > 0) lf.battedCooldown--;
          lf.swayPhase += lf.swaySpeed;
          lf.vy = Math.min(0.0028, lf.vy + 0.00006);
          lf.x += lf.vx + Math.sin(lf.swayPhase) * 0.0015;
          lf.y += lf.vy;
          lf.rot += lf.vrot;
          lf.vx *= 0.985;
          if (lf.x < 0.14) { lf.x = 0.14; lf.vx = Math.abs(lf.vx); }
          if (lf.x > 0.86) { lf.x = 0.86; lf.vx = -Math.abs(lf.vx); }
          if (lf.y > 0.86) {
            lf.y = 0.86;
            lf.vy = 0;
            lf.vrot *= 0.9;
          }
          if (!targetLeaf || lf.y > targetLeaf.y) targetLeaf = lf;
        }

        if (targetLeaf) {
          const desiredX = Math.max(0.24, Math.min(0.76, targetLeaf.x));
          const dx = desiredX - foxX;
          let hopY = 0;
          if (Math.abs(dx) > 0.012) {
            foxDir = dx > 0 ? 1 : -1;
            foxX += Math.sign(dx) * Math.min(Math.abs(dx), 0.0072);
            trotPhase += 0.25;
            hopY = Math.abs(Math.sin(trotPhase)) * 8.0;
          }
          applyMoverTransform(hopY);

          if (targetLeaf.battedCooldown === 0 && targetLeaf.y >= 0.60 && Math.abs(targetLeaf.x - foxX) < 0.12) {
            targetLeaf.vy = -(0.0072 + Math.random() * 0.0022);
            targetLeaf.vx = (Math.random() - 0.5) * 0.0055;
            targetLeaf.vrot = (Math.random() - 0.5) * 0.14;
            targetLeaf.battedCooldown = 36;
            spawnSparkles(targetLeaf.x, targetLeaf.y, 4);
            playTransitionClass('tx-hop');
          }
        }

        for (const lf of leaves) {
          drawLeaf(ctx, lf.x * cw, lf.y * ch, lf.size * dpr, lf.rot, lf.color, lf.outline);
        }
      } else if (Math.abs(foxX - 0.5) > 0.004 || foxDir !== 1) {
        foxX += (0.5 - foxX) * 0.09;
        if (Math.abs(foxX - 0.5) <= 0.004) { foxX = 0.5; foxDir = 1; }
        applyMoverTransform(0);
      }

      // 5. Gentle steam wisps in tea pose
      if (pose === 'tea' && frame % 14 === 0) spawnSteam(1, false);

      // 6. Particles (sparkles, steam, click ripples — ALWAYS render!)
      particles = particles.filter(p => p.life < p.maxLife);
      for (const p of particles) {
        p.life++;
        p.x += p.vx;
        p.y += p.vy;
        const t = p.life / p.maxLife;
        const a = p.alpha * (1 - t);
        if (p.kind === 'steam') {
          ctx.fillStyle = `rgba(255, 250, 240, ${a.toFixed(3)})`;
          ctx.beginPath();
          ctx.arc(p.x * cw, p.y * ch, (p.size + t * 9) * dpr, 0, Math.PI * 2);
          ctx.fill();
        } else if (p.kind === 'ripple') {
          ctx.strokeStyle = `rgba(111, 138, 123, ${a.toFixed(3)})`;
          ctx.lineWidth = 2 * dpr;
          ctx.beginPath();
          ctx.arc(p.x * cw, p.y * ch, (p.size + t * 22) * dpr, 0, Math.PI * 2);
          ctx.stroke();
        } else {
          ctx.save();
          ctx.translate(p.x * cw, p.y * ch);
          ctx.globalAlpha = a;
          ctx.fillStyle = p.color;
          const s = p.size * dpr;
          ctx.beginPath();
          ctx.moveTo(0, -s);
          ctx.quadraticCurveTo(s * 0.25, -s * 0.25, s, 0);
          ctx.quadraticCurveTo(s * 0.25, s * 0.25, 0, s);
          ctx.quadraticCurveTo(-s * 0.25, s * 0.25, -s, 0);
          ctx.quadraticCurveTo(-s * 0.25, -s * 0.25, 0, -s);
          ctx.fill();
          ctx.restore();
        }
      }

      // 7. Fixed 4-4-6 Breathing Guide (runs even with reduced-motion so countdown & arc ALWAYS work!)
      if (breathing) {
        const cycle = 14000;
        const elapsed = Math.max(0, performance.now() - breathStart) % cycle;
        let factor = 0;
        let arcFill = 0;
        let cue = 'Breathe in · 4';
        if (elapsed < 4000) {
          const p = elapsed / 4000;
          factor = 0.5 - 0.5 * Math.cos(Math.PI * p);
          arcFill = p;
          cue = `Breathe in · ${Math.max(1, Math.ceil((4000 - elapsed) / 1000))}`;
        } else if (elapsed < 8000) {
          factor = 1;
          arcFill = 1;
          cue = `Hold · ${Math.max(1, Math.ceil((8000 - elapsed) / 1000))}`;
        } else {
          const p = (elapsed - 8000) / 6000;
          factor = 0.5 + 0.5 * Math.cos(Math.PI * p);
          arcFill = 1 - p;
          cue = `Breathe out · ${Math.max(1, Math.ceil((14000 - elapsed) / 1000))}`;
        }
        const ring = document.querySelector('.sanctuary-breath-ring');
        const arc = document.querySelector('.sanctuary-breath-arc');
        const foxBtn = document.querySelector('.sanctuary-fox-btn');
        const cueEl = document.querySelector('.sanctuary-breath-cue');
        if (ring && !reduced) {
          ring.style.transform = `translate(-50%, -50%) scale(${(0.72 + factor * 0.34).toFixed(3)})`;
        }
        if (arc) {
          arc.style.strokeDashoffset = (BREATH_CIRC * (1 - arcFill)).toFixed(2);
        }
        if (foxBtn && !reduced) {
          foxBtn.style.transform = `scale(${(1 - factor * 0.015).toFixed(4)}, ${(1 + factor * 0.042).toFixed(4)})`;
        }
        if (cueEl && cueEl.textContent !== cue) cueEl.textContent = cue;
      }

      rafId = requestAnimationFrame(tick);
    }
    if (rafId) cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(tick);
  }

  function playTransitionClass(cls) {
    const btn = document.querySelector('.sanctuary-fox-btn');
    if (!btn || !cls) return;
    btn.classList.remove('tx-happy', 'tx-hop', 'tx-tuck', 'tx-stretch', 'tx-lean');
    void btn.offsetWidth;
    btn.classList.add(cls);
    setTimeout(() => btn.classList.remove(cls), 500);
  }

  /**
   * Choreographed pose transition: launches physical anticipation motion first,
   * then swaps the sprite cleanly at peak motion (~110ms) so there is zero awkward ghosting.
   */
  function transitionToPose(nextPose, { whisperOverride = null, immediate = false } = {}) {
    if (swapTimer) { clearTimeout(swapTimer); swapTimer = null; }
    const prev = pose;
    let txClass = null;
    let swapDelay = immediate ? 0 : 110;

    if (nextPose !== prev) {
      if (nextPose === 'play') txClass = 'tx-hop';
      else if (nextPose === 'sleeping') txClass = 'tx-tuck';
      else if (prev === 'sleeping') txClass = 'tx-stretch';
      else if (nextPose === 'tea') txClass = 'tx-lean';
      else if (nextPose === 'happy') { txClass = 'tx-happy'; swapDelay = 40; }
    } else if (nextPose === 'happy') {
      txClass = 'tx-happy';
      swapDelay = 0;
    }

    if (txClass) playTransitionClass(txClass);

    const commit = () => {
      pose = nextPose;
      document.querySelectorAll('.sanctuary-fox-img').forEach(img => {
        img.classList.toggle('is-active', img.dataset.pose === pose);
      });
      const stage = document.querySelector('.sanctuary-stage');
      if (stage) {
        stage.classList.toggle('is-resting', pose === 'sleeping');
        stage.classList.toggle('is-play', playMode);
      }
      const mug = document.querySelector('.sanctuary-mug-hit');
      if (mug) mug.classList.toggle('is-active', pose === 'tea');

      const whisper = document.querySelector('.sanctuary-whisper');
      const name = data?.name || 'Pip';
      if (whisper) {
        whisper.textContent = whisperOverride || (breathing ? WHISPERS.breathe(name) : (WHISPERS[pose] || WHISPERS.idle)(name));
      }
      document.querySelectorAll('.sanctuary-pill[data-companion]').forEach(p => {
        const act = p.dataset.companion;
        const active =
          (act === 'breathe' && breathing) ||
          (act === 'play' && playMode) ||
          (act === 'rest' && !breathing && !playMode && pose === 'sleeping') ||
          (!breathing && !playMode && act === pose);
        p.classList.toggle('is-active', active);
      });
    };

    if (swapDelay > 0) swapTimer = setTimeout(commit, swapDelay);
    else commit();
  }

  async function recordPatch(body) {
    try {
      data = await api('/api/companion', { method: 'PATCH', body });
    } catch {
      // Keep interaction smooth even on transient hiccup
    }
  }

  function exitModes() {
    if (poseTimer) { clearTimeout(poseTimer); poseTimer = null; }
    if (breathing) {
      breathing = false;
      const stage = document.querySelector('.sanctuary-stage');
      if (stage) stage.classList.remove('is-breathing');
      const foxBtn = document.querySelector('.sanctuary-fox-btn');
      if (foxBtn) foxBtn.style.transform = '';
    }
    if (playMode) {
      playMode = false;
      leaves = [];
    }
  }

  function triggerAction(act) {
    if (act === 'breathe') {
      const next = !breathing;
      exitModes();
      breathing = next;
      const stage = document.querySelector('.sanctuary-stage');
      if (stage) stage.classList.toggle('is-breathing', breathing);
      if (breathing) {
        breathStart = performance.now();
        transitionToPose('idle');
        recordPatch({ action: 'breathe' });
      } else {
        transitionToPose('idle');
      }
      return;
    }

    if (act === 'play') {
      const next = !playMode;
      exitModes();
      playMode = next;
      if (playMode) {
        spawnLeaf(0.36 + Math.random() * 0.28, 0.06);
        transitionToPose('play');
        recordPatch({ action: 'play' });
      } else {
        transitionToPose('idle');
      }
      return;
    }

    exitModes();
    if (act === 'pet') {
      spawnSparkles(foxX, 0.62, 6);
      transitionToPose('happy');
      recordPatch({ action: 'pet' });
      poseTimer = setTimeout(() => transitionToPose('idle'), 3000);
    } else if (act === 'tea') {
      teaStep = 0;
      transitionToPose('tea');
      spawnSteam(3, true);
      recordPatch({ action: 'tea' });
    } else if (act === 'rest') {
      transitionToPose('sleeping');
      recordPatch({ action: 'rest' });
    }
  }

  function page() {
    if (!getUser()) {
      return head('Sanctuary', 'Sign in to visit your quiet companion space.') + link('Sign in', 'signin');
    }
    if (!data) {
      load();
      return head('Sanctuary', 'Opening your quiet space…');
    }
    const name = data.name || 'Pip';
    const keepsakes = data.keepsakes || [];
    const unlocked = data.unlocked_count || 0;
    const amb = data.ambiance || 'morning';
    const whisperText = breathing ? WHISPERS.breathe(name) : (WHISPERS[pose] || WHISPERS.idle)(name);

    setTimeout(() => startCanvasLoop(), 0);

    return head('Sanctuary', 'A quiet room with no bars, no timers, and nothing required of you.') +
      `<div class="sanctuary-grid">
        <section class="sanctuary-card" aria-label="Sanctuary room">
          <div class="sanctuary-stage${breathing ? ' is-breathing' : ''}${playMode ? ' is-play' : ''}${pose === 'sleeping' ? ' is-resting' : ''}" data-ambiance="${e(amb)}">
            <img class="sanctuary-bg" src="./companion/sanctuary-room.webp" alt="A sunlit wooden sanctuary room overlooking rolling sage hills">
            <div class="sanctuary-sunbeam${keepsakeVisible('sunbeam') ? ' is-visible' : ''}" aria-hidden="true"></div>
            <div class="sanctuary-lantern-glow${keepsakeVisible('lantern') ? ' is-visible' : ''}" aria-hidden="true"></div>
            <img class="sanctuary-item sanctuary-item--fern${keepsakeVisible('fern') ? ' is-visible' : ''}" src="./companion/item-fern.webp" alt="Potted fern on the windowsill">
            <img class="sanctuary-item sanctuary-item--lantern${keepsakeVisible('lantern') ? ' is-visible' : ''}" src="./companion/item-lantern.webp" alt="Warm paper table lantern">
            <img class="sanctuary-item sanctuary-item--books${keepsakeVisible('books') ? ' is-visible' : ''}" src="./companion/item-books.webp" alt="Stack of books with a ceramic teapot">

            <div class="sanctuary-breath-ring" aria-hidden="true">
              <svg class="sanctuary-breath-svg" viewBox="0 0 100 100">
                <circle class="sanctuary-breath-track" cx="50" cy="50" r="46"></circle>
                <circle class="sanctuary-breath-arc" cx="50" cy="50" r="46" stroke-dasharray="${BREATH_CIRC.toFixed(2)}" stroke-dashoffset="${BREATH_CIRC.toFixed(2)}"></circle>
              </svg>
            </div>

            <div class="sanctuary-fox-mover">
              <div class="sanctuary-fox-shadow" aria-hidden="true"></div>
              <div class="sanctuary-fox-flip">
                <button type="button" class="sanctuary-fox-btn" data-companion="fox-touch" aria-label="Stroke or tap to pet ${e(name)}">
                  ${POSES.map(p => `<img class="sanctuary-fox-img${pose === p ? ' is-active' : ''}" data-pose="${p}" src="./companion/fox-${p}.webp" alt="${e(name)} the sleepy fox">`).join('')}
                </button>
                <button type="button" class="sanctuary-mug-hit${pose === 'tea' ? ' is-active' : ''}" data-companion="mug-sip" aria-label="Warm chamomile mug"></button>
              </div>
            </div>

            <canvas class="sanctuary-fx" aria-hidden="true"></canvas>
            <div class="sanctuary-breath-cue" aria-live="polite">Breathe in · 4</div>
            <div class="sanctuary-play-hint">Click anywhere to drop a leaf</div>

            <div class="sanctuary-ambiance" role="group" aria-label="Room lighting">
              ${[['morning', 'Morning'], ['sunset', 'Sunset'], ['rain', 'Rain']].map(([k, lbl]) =>
                `<button type="button" class="sanctuary-amb-btn${amb === k ? ' is-active' : ''}" data-ambiance-set="${k}">${lbl}</button>`
              ).join('')}
            </div>
          </div>

          <div class="sanctuary-footer">
            <p class="sanctuary-whisper" aria-live="polite">${e(whisperText)}</p>
            <div class="sanctuary-actions">
              <button type="button" class="sanctuary-pill" data-companion="pet">Pet</button>
              <button type="button" class="sanctuary-pill${pose === 'tea' ? ' is-active' : ''}" data-companion="tea">Offer tea</button>
              <button type="button" class="sanctuary-pill${playMode ? ' is-active' : ''}" data-companion="play">Play</button>
              <button type="button" class="sanctuary-pill${pose === 'sleeping' && !breathing && !playMode ? ' is-active' : ''}" data-companion="rest">Rest</button>
              <button type="button" class="sanctuary-pill${breathing ? ' is-active' : ''}" data-companion="breathe">Breathe together</button>
            </div>
          </div>
        </section>

        <aside class="sanctuary-side">
          <section class="surface stack">
            <div class="sanctuary-name-row">
              <div>
                <p class="eyebrow">Your companion</p>
                <h2 style="margin-top:0.2rem">${e(name)}</h2>
              </div>
              ${editingName ? '' : '<button type="button" class="button secondary" data-companion="edit-name">Rename</button>'}
            </div>
            ${editingName ? `
              <form class="sanctuary-rename-form" data-companion-form="rename">
                <input name="name" type="text" maxlength="24" value="${e(name)}" required aria-label="Companion name">
                <button type="submit" class="button">Save</button>
                <button type="button" class="button secondary" data-companion="cancel-name">Cancel</button>
              </form>` : '<p class="workspace-note">Drag across Pip to pet, toss leaves in Play mode, or just leave the room open while you pause.</p>'}
          </section>

          <section class="surface stack">
            <div class="sanctuary-name-row">
              <h2>Room keepsakes</h2>
              <span class="badge">${unlocked} of ${keepsakes.length}</span>
            </div>
            <p class="workspace-note">Keepsakes are earned automatically as you use Haven. Once earned, toggle any item on or off in your room.</p>
            <ul class="keepsake-list">
              ${keepsakes.map(k => `
                <li class="keepsake-row${k.unlocked ? ' is-unlocked' : ''}">
                  <div class="keepsake-left">
                    <span class="keepsake-dot" aria-hidden="true">${k.unlocked ? '✓' : '·'}</span>
                    <div class="keepsake-copy">
                      <strong>${e(k.title)}</strong>
                      <small>${e(k.hint)}</small>
                    </div>
                  </div>
                  ${k.unlocked ? `<button type="button" class="keepsake-toggle" data-keepsake-toggle="${e(k.id)}" aria-pressed="${k.visible ? 'true' : 'false'}">${k.visible ? 'Shown' : 'Hidden'}</button>` : ''}
                </li>`).join('')}
            </ul>
          </section>
        </aside>
      </div>`;
  }

  function attach() {
    // 1. Click handlers (actions, mug ritual, ambiance, keepsake toggles, leaf drop)
    document.addEventListener('click', async event => {
      const ambBtn = event.target.closest('[data-ambiance-set]');
      if (ambBtn) {
        const nextAmb = ambBtn.dataset.ambianceSet;
        if (data) data.ambiance = nextAmb;
        const stage = document.querySelector('.sanctuary-stage');
        if (stage) stage.dataset.ambiance = nextAmb;
        document.querySelectorAll('[data-ambiance-set]').forEach(b => b.classList.toggle('is-active', b.dataset.ambianceSet === nextAmb));
        recordPatch({ ambiance: nextAmb });
        return;
      }

      const toggleBtn = event.target.closest('[data-keepsake-toggle]');
      if (toggleBtn) {
        const kid = toggleBtn.dataset.keepsakeToggle;
        toggleBtn.disabled = true;
        try {
          data = await api('/api/companion', { method: 'PATCH', body: { toggle_keepsake: kid } });
          render();
        } catch (err) {
          announce(err.message);
        } finally {
          toggleBtn.disabled = false;
        }
        return;
      }

      // In Play mode, clicking anywhere inside the stage (even over the fox box!) drops or bats a leaf
      const stageEl = event.target.closest('.sanctuary-stage');
      if (playMode && stageEl && !event.target.closest('.sanctuary-ambiance')) {
        const rect = stageEl.getBoundingClientRect();
        const nx = (event.clientX - rect.left) / rect.width;
        const ny = (event.clientY - rect.top) / rect.height;
        const hit = leaves.find(lf => Math.hypot(lf.x - nx, lf.y - ny) < 0.09);
        if (hit) {
          hit.vy = -0.008;
          hit.vx = (Math.random() - 0.5) * 0.006;
          spawnSparkles(hit.x, hit.y, 4);
        } else {
          spawnLeaf(nx, ny);
          spawnClickRipple(nx, ny);
        }
        return;
      }

      const btn = event.target.closest('[data-companion]');
      if (btn) {
        const act = btn.dataset.companion;
        if (act === 'edit-name') {
          editingName = true;
          render();
          document.querySelector('[data-companion-form="rename"] input')?.focus();
        } else if (act === 'cancel-name') {
          editingName = false;
          render();
        } else if (act === 'mug-sip') {
          const name = data?.name || 'Pip';
          const beat = TEA_BEATS[teaStep % TEA_BEATS.length](name);
          teaStep++;
          btn.classList.add('is-warm');
          setTimeout(() => btn.classList.remove('is-warm'), 900);
          spawnSteam(5, true);
          playTransitionClass('tx-happy');
          const whisper = document.querySelector('.sanctuary-whisper');
          if (whisper) whisper.textContent = beat;
        } else if (act === 'fox-touch') {
          if (rubDist < 25) triggerAction('pet');
          rubDist = 0;
        } else {
          triggerAction(act);
        }
        return;
      }
    });

    // 2. Direct Rub-to-Pet pointer drag on Pip
    document.addEventListener('pointerdown', event => {
      const fox = event.target.closest('.sanctuary-fox-btn');
      if (!fox) return;
      petting = true;
      rubDist = 0;
      lastPtr = { x: event.clientX, y: event.clientY };
    });

    document.addEventListener('pointermove', event => {
      if (!petting) return;
      const fox = document.querySelector('.sanctuary-fox-btn');
      const stage = document.querySelector('.sanctuary-stage');
      if (!fox || !stage) { petting = false; return; }
      const dx = event.clientX - lastPtr.x;
      const dy = event.clientY - lastPtr.y;
      lastPtr = { x: event.clientX, y: event.clientY };
      rubDist += Math.hypot(dx, dy);

      const fRect = fox.getBoundingClientRect();
      const relX = Math.max(-1, Math.min(1, ((event.clientX - fRect.left) / fRect.width - 0.5) * 2));
      fox.style.setProperty('--pet-tilt', `${(relX * 4.5).toFixed(2)}deg`);

      if (Math.random() < 0.35) {
        const sRect = stage.getBoundingClientRect();
        spawnSparkles(
          (event.clientX - sRect.left) / sRect.width,
          (event.clientY - sRect.top) / sRect.height,
          1
        );
      }

      if (rubDist >= 110 && pose !== 'happy') {
        exitModes();
        transitionToPose('happy');
        const now = Date.now();
        if (now - lastPetLog > 4000) {
          lastPetLog = now;
          recordPatch({ action: 'pet' });
        }
        poseTimer = setTimeout(() => transitionToPose('idle'), 3200);
      }
    });

    const endPet = () => {
      if (!petting) return;
      petting = false;
      const fox = document.querySelector('.sanctuary-fox-btn');
      if (fox) fox.style.setProperty('--pet-tilt', '0deg');
    };
    document.addEventListener('pointerup', endPet);
    document.addEventListener('pointercancel', endPet);

    // 3. Rename form
    document.addEventListener('submit', async event => {
      const form = event.target;
      if (form.dataset.companionForm !== 'rename') return;
      event.preventDefault();
      const val = String(new FormData(form).get('name') ?? '').trim();
      if (!val) return;
      try {
        data = await api('/api/companion', { method: 'PATCH', body: { name: val } });
        editingName = false;
        announce(`Companion renamed to ${data.name}.`);
        render();
      } catch (err) {
        announce(err.message);
      }
    });

    window.addEventListener('haven:data-changed', () => {
      data = null;
    });
    window.addEventListener('hashchange', () => {
      if (!location.hash.startsWith('#sanctuary')) stopMotion();
    });
  }

  return {
    attach,
    reset() { stopMotion(); data = null; editingName = false; pose = 'idle'; },
    pages: { sanctuary: page },
  };
}
