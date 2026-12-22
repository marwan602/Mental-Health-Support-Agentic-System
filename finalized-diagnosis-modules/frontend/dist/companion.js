import { api } from './api.js';

const POSES = ['idle', 'happy', 'tea', 'sleeping', 'play'];
const BREATH_CIRCUMFERENCE = 2 * Math.PI * 46; // radius = 46 in 100x100 SVG viewBox

const WHISPERS = {
  idle: companionName => `${companionName} is resting in the sunbeam — stroke gently to pet.`,
  sleeping: companionName => `${companionName} is curled up asleep. Take your time.`,
  happy: companionName => `${companionName} leans into the warmth with a quiet smile.`,
  tea: companionName => `${companionName} sits beside chamomile tea — tap the mug to warm it.`,
  play: companionName => `${companionName} is chasing falling leaves — click anywhere to drop another.`,
  breathe: companionName => `Breathing slowly together with ${companionName} (4s in · 4s hold · 4s out · 4s hold).`,
};

const TEA_BEATS = [
  companionName => `Steeping warm chamomile for ${companionName}…`,
  companionName => `${companionName} leans over the rising steam.`,
  companionName => `Warm mug ready — ${companionName} closes their eyes contentedly.`,
];

export function createCompanion(ui) {
  const { head, link, escapeText, render, announce, getUser } = ui;

  let data = null;
  let loading = false;
  let pose = 'idle';
  let editingName = false;
  let breathing = false;
  let playMode = false;
  let teaStep = 0;

  let poseTimer = null;
  let swapTimer = null;
  let animationFrameId = null;
  let breathStart = 0;

  // Fox movement state for falling-leaf toy
  let foxPositionX = 0.5;          // 0.24..0.76 of stage width
  let foxDirection = 1;            // 1 = right, -1 = left
  let trotPhase = 0;

  // Rub-to-pet pointer tracking
  let petting = false;
  let pettedByPointer = false;
  let petFromPill = false;
  let lastPointer = null;
  let rubDistance = 0;
  let lastPetLoggedAt = 0;

  // Canvas entities
  let particles = [];
  let leaves = [];
  let dust = [];
  let fireflies = [];
  let raindrops = [];

  function stopMotion() {
    if (animationFrameId) { cancelAnimationFrame(animationFrameId); animationFrameId = null; }
    if (poseTimer) { clearTimeout(poseTimer); poseTimer = null; }
    if (swapTimer) { clearTimeout(swapTimer); swapTimer = null; }
    breathing = false;
    playMode = false;
    petting = false;
    pettedByPointer = false;
    petFromPill = false;
    leaves = [];
    foxPositionX = 0.5;
    foxDirection = 1;
  }

  async function load(force = false) {
    if (getUser()?.role !== 'patient') return;
    if (loading || (data && !force)) return;
    loading = true;
    try {
      data = await api('/api/companion');
      if (data.last_interaction) {
        const hoursSinceLastInteraction = (Date.now() - Date.parse(data.last_interaction)) / 3600000;
        pose = hoursSinceLastInteraction > 6 ? 'sleeping' : 'idle';
      } else {
        pose = 'sleeping';
      }
    } catch (error) {
      announce(error.message);
    } finally {
      loading = false;
      render();
    }
  }

  function keepsakeVisible(keepsakeId) {
    return Boolean(data?.keepsakes?.some(keepsake => keepsake.id === keepsakeId && keepsake.visible));
  }

  function spawnSparkles(normalizedX, normalizedY, count = 4) {
    const colors = ['#C97A4B', '#6F8A7B', '#E3B46F', '#9A5B4E'];
    for (let index = 0; index < count; index++) {
      particles.push({
        kind: 'sparkle',
        x: normalizedX + (Math.random() - 0.5) * 0.05,
        y: normalizedY + (Math.random() - 0.5) * 0.04,
        velocityX: (Math.random() - 0.5) * 0.0009,
        velocityY: -(0.001 + Math.random() * 0.001),
        size: 3 + Math.random() * 3.2,
        alpha: 0.92,
        color: colors[index % colors.length],
        life: 0,
        maxLife: 56 + Math.random() * 26,
      });
    }
  }

  function spawnSteam(count = 1, burst = false) {
    for (let index = 0; index < count; index++) {
      particles.push({
        kind: 'steam',
        x: foxPositionX + 0.065 * foxDirection + (Math.random() - 0.5) * 0.018,
        y: 0.72 + (Math.random() - 0.5) * 0.015,
        velocityX: (Math.random() - 0.5) * 0.00035,
        velocityY: -(burst ? 0.0011 : 0.00065) - Math.random() * 0.0004,
        size: (burst ? 6.5 : 4.5) + Math.random() * 4,
        alpha: burst ? 0.48 : 0.34,
        life: 0,
        maxLife: burst ? 95 : 78,
      });
    }
  }

  function spawnLeaf(normalizedX = null, normalizedY = 0.08) {
    if (leaves.length >= 8) leaves.shift();
    leaves.push({
      x: normalizedX !== null ? Math.max(0.14, Math.min(0.86, normalizedX)) : 0.26 + Math.random() * 0.48,
      y: Math.max(0.06, Math.min(0.72, normalizedY)),
      velocityX: (Math.random() - 0.5) * 0.0012,
      velocityY: 0.0014 + Math.random() * 0.0008,
      swayPhase: Math.random() * Math.PI * 2,
      swaySpeed: 0.045 + Math.random() * 0.025,
      rotation: Math.random() * Math.PI * 2,
      rotationSpeed: (Math.random() - 0.5) * 0.055,
      size: 16 + Math.random() * 5,
      battedCooldown: 0,
      color: Math.random() > 0.35 ? '#6F9476' : '#C97A4B',
      outline: '#3D4F42',
    });
  }

  function spawnClickRipple(normalizedX, normalizedY) {
    particles.push({
      kind: 'ripple',
      x: normalizedX,
      y: normalizedY,
      velocityX: 0,
      velocityY: 0,
      size: 6,
      alpha: 0.65,
      color: '#6F8A7B',
      life: 0,
      maxLife: 28,
    });
  }

  function initializeAmbient() {
    dust = Array.from({ length: 16 }, () => ({
      x: 0.14 + Math.random() * 0.56,
      y: 0.18 + Math.random() * 0.68,
      radius: 1.2 + Math.random() * 1.5,
      velocityX: 0.00011 + Math.random() * 0.0001,
      velocityY: 0.00007 + Math.random() * 0.00009,
      phase: Math.random() * Math.PI * 2,
    }));
    // Position fireflies mostly over the darker sage hills inside the arched window so they glow clearly
    fireflies = Array.from({ length: 14 }, () => ({
      x: 0.32 + Math.random() * 0.36,
      y: 0.34 + Math.random() * 0.28,
      velocityX: (Math.random() - 0.5) * 0.00022,
      velocityY: (Math.random() - 0.5) * 0.00016,
      phase: Math.random() * Math.PI * 2,
      radius: 2.5 + Math.random() * 1.6,
    }));
    // 3-layer parallax raindrops across both the center arched window and the left window
    const makeDrops = (windowName, counts, minX, spanX, minY, spanY, scale) => {
      const tiers = [
        { layer: 0, velocityY: [0.0065, 0.0095], length: [7, 12], lineWidth: [0.65, 0.95], alpha: [0.16, 0.24], slant: 0.0025 },
        { layer: 1, velocityY: [0.0115, 0.0160], length: [13, 20], lineWidth: [0.95, 1.35], alpha: [0.28, 0.40], slant: 0.0045 },
        { layer: 2, velocityY: [0.0175, 0.0230], length: [20, 29], lineWidth: [1.30, 1.75], alpha: [0.38, 0.52], slant: 0.0065 },
      ];
      const result = [];
      for (let tierIndex = 0; tierIndex < tiers.length; tierIndex++) {
        const tier = tiers[tierIndex];
        const randomInRange = ([minimum, maximum]) => minimum + Math.random() * (maximum - minimum);
        for (let dropIndex = 0; dropIndex < counts[tierIndex]; dropIndex++) {
          result.push({
            windowName,
            layer: tier.layer,
            x: minX + Math.random() * spanX,
            y: minY + Math.random() * spanY,
            length: randomInRange(tier.length) * scale,
            velocityY: randomInRange(tier.velocityY) * (windowName === 'left' ? 0.92 : 1),
            lineWidth: randomInRange(tier.lineWidth) * scale,
            alpha: randomInRange(tier.alpha),
            slant: tier.slant * scale,
          });
        }
      }
      return result;
    };
    raindrops = [
      ...makeDrops('arch', [40, 30, 15], 0.30, 0.41, 0.14, 0.52, 1.0),
      ...makeDrops('left', [14, 12, 6], 0.04, 0.09, 0.13, 0.54, 0.84),
    ];
  }

  function clipArchWindow(context, canvasWidth, canvasHeight) {
    context.beginPath();
    context.moveTo(canvasWidth * 0.317, canvasHeight * 0.653);
    context.lineTo(canvasWidth * 0.317, canvasHeight * 0.405);
    context.ellipse(canvasWidth * 0.5005, canvasHeight * 0.405, canvasWidth * 0.1835, canvasHeight * 0.252, 0, Math.PI, 0, false);
    context.lineTo(canvasWidth * 0.684, canvasHeight * 0.653);
    context.closePath();
    context.clip();
  }

  function clipLeftWindowPanes(context, canvasWidth, canvasHeight) {
    const panes = [
      [[0.045, 0.142], [0.072, 0.168], [0.072, 0.396], [0.045, 0.393]], // top-left
      [[0.045, 0.417], [0.072, 0.420], [0.072, 0.646], [0.045, 0.663]], // bottom-left
      [[0.082, 0.177], [0.116, 0.203], [0.116, 0.402], [0.082, 0.398]], // top-right
      [[0.082, 0.421], [0.116, 0.424], [0.116, 0.628], [0.082, 0.639]], // bottom-right
    ];
    context.beginPath();
    for (const points of panes) {
      context.moveTo(canvasWidth * points[0][0], canvasHeight * points[0][1]);
      for (let pointIndex = 1; pointIndex < points.length; pointIndex++) {
        context.lineTo(canvasWidth * points[pointIndex][0], canvasHeight * points[pointIndex][1]);
      }
      context.closePath();
    }
    context.clip();
  }

  function drawWindowRain(backgroundContext, canvasWidth, canvasHeight, windowName, devicePixelRatio, reducedMotion) {
    const mist = backgroundContext.createLinearGradient(0, canvasHeight * 0.14, 0, canvasHeight * 0.66);
    mist.addColorStop(0, 'rgba(198, 214, 224, 0.14)');
    mist.addColorStop(1, 'rgba(198, 214, 224, 0.02)');
    backgroundContext.fillStyle = mist;
    backgroundContext.fillRect(0, 0, canvasWidth, canvasHeight);

    const drift = reducedMotion ? 0.15 : 1;
    const isLeft = windowName === 'left';
    backgroundContext.lineCap = 'round';
    for (const raindrop of raindrops) {
      if (raindrop.windowName !== windowName) continue;
      raindrop.y += raindrop.velocityY * drift;
      raindrop.x -= raindrop.velocityY * (isLeft ? 0.19 : 0.23) * drift;
      if (isLeft) {
        if (raindrop.y > 0.68 || raindrop.x < 0.035) {
          raindrop.y = 0.12 + Math.random() * 0.07;
          raindrop.x = 0.045 + Math.random() * 0.085;
        }
      } else if (raindrop.y > 0.67 || raindrop.x < 0.30) {
        raindrop.y = 0.13 + Math.random() * 0.08;
        raindrop.x = 0.31 + Math.random() * 0.41;
      }
      const startX = raindrop.x * canvasWidth;
      const startY = raindrop.y * canvasHeight;
      const endX = (raindrop.x - raindrop.slant) * canvasWidth;
      const endY = startY + raindrop.length * devicePixelRatio;
      const gradient = backgroundContext.createLinearGradient(startX, startY, endX, endY);
      gradient.addColorStop(0, 'rgba(110, 142, 165, 0)');
      gradient.addColorStop(0.65, `rgba(88, 122, 146, ${(raindrop.alpha * 0.92).toFixed(3)})`);
      gradient.addColorStop(1, `rgba(226, 240, 248, ${(raindrop.alpha * 1.15).toFixed(3)})`);
      backgroundContext.strokeStyle = gradient;
      backgroundContext.lineWidth = raindrop.lineWidth * devicePixelRatio;
      backgroundContext.beginPath();
      backgroundContext.moveTo(startX, startY);
      backgroundContext.lineTo(endX, endY);
      backgroundContext.stroke();
    }
  }

  function drawLeaf(context, x, y, size, rotation, color, outline) {
    context.save();
    context.translate(x, y);
    context.rotate(rotation);
    context.shadowColor = 'rgba(47, 58, 51, 0.24)';
    context.shadowBlur = 5;
    context.shadowOffsetY = 3;
    context.fillStyle = color;
    context.beginPath();
    context.moveTo(0, -size);
    context.quadraticCurveTo(size * 0.78, -size * 0.18, 0, size);
    context.quadraticCurveTo(-size * 0.78, -size * 0.18, 0, -size);
    context.fill();
    context.shadowColor = 'transparent';
    context.strokeStyle = outline || 'rgba(47, 58, 51, 0.45)';
    context.lineWidth = 1.2;
    context.stroke();
    context.strokeStyle = 'rgba(249, 248, 244, 0.75)';
    context.lineWidth = 1.4;
    context.beginPath();
    context.moveTo(0, -size * 0.78);
    context.lineTo(0, size * 0.85);
    context.stroke();
    context.restore();
  }

  function applyMoverTransform(hopOffsetY = 0) {
    const mover = document.querySelector('.sanctuary-fox-mover');
    const flip = document.querySelector('.sanctuary-fox-flip');
    if (mover) mover.style.left = `${(foxPositionX * 100).toFixed(2)}%`;
    if (flip) {
      flip.style.setProperty('--fox-dir', String(foxDirection));
      flip.style.setProperty('--hop-y', `${(-hopOffsetY).toFixed(1)}px`);
    }
  }

  function startCanvasLoop() {
    const foregroundCanvas = document.querySelector('.sanctuary-fx');
    const backgroundCanvas = document.querySelector('.sanctuary-fx-bg');
    if (!foregroundCanvas) return;
    if (!dust.length) initializeAmbient();
    const foregroundContext = foregroundCanvas.getContext('2d');
    const backgroundContext = backgroundCanvas ? backgroundCanvas.getContext('2d') : foregroundContext;
    const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    let frame = 0;
    function tick() {
      if (!foregroundCanvas.isConnected) { animationFrameId = null; return; }
      const canvasRect = foregroundCanvas.getBoundingClientRect();
      const devicePixelRatio = Math.min(window.devicePixelRatio || 1, 2);
      const canvasWidth = Math.max(1, Math.round(canvasRect.width * devicePixelRatio));
      const canvasHeight = Math.max(1, Math.round(canvasRect.height * devicePixelRatio));
      if (foregroundCanvas.width !== canvasWidth || foregroundCanvas.height !== canvasHeight) {
        foregroundCanvas.width = canvasWidth;
        foregroundCanvas.height = canvasHeight;
      }
      if (backgroundCanvas && (backgroundCanvas.width !== canvasWidth || backgroundCanvas.height !== canvasHeight)) {
        backgroundCanvas.width = canvasWidth;
        backgroundCanvas.height = canvasHeight;
      }
      foregroundContext.clearRect(0, 0, canvasWidth, canvasHeight);
      if (backgroundCanvas) backgroundContext.clearRect(0, 0, canvasWidth, canvasHeight);
      frame++;

      const ambiance = data?.ambiance || 'morning';
      const slowFactor = pose === 'sleeping' ? 0.45 : 1;

      // 1. Sunbeam dust motes (gentle, skipped in Rain mode or reduced motion)
      if (!reducedMotion && ambiance !== 'rain') {
        for (const mote of dust) {
          mote.x += mote.velocityX * slowFactor;
          mote.y += mote.velocityY * slowFactor;
          if (mote.x > 0.74 || mote.y > 0.88) {
            mote.x = 0.12 + Math.random() * 0.3;
            mote.y = 0.16 + Math.random() * 0.28;
          }
          const opacity = 0.22 + 0.18 * Math.sin(frame * 0.02 + mote.phase);
          foregroundContext.fillStyle = `rgba(255, 244, 214, ${opacity.toFixed(3)})`;
          foregroundContext.beginPath();
          foregroundContext.arc(mote.x * canvasWidth, mote.y * canvasHeight, mote.radius * devicePixelRatio, 0, Math.PI * 2);
          foregroundContext.fill();
        }
      }

      // 2. Layered parallax rain on background canvas, strictly clipped to window glass panes
      if (ambiance === 'rain') {
        backgroundContext.save();
        clipArchWindow(backgroundContext, canvasWidth, canvasHeight);
        drawWindowRain(backgroundContext, canvasWidth, canvasHeight, 'arch', devicePixelRatio, reducedMotion);
        backgroundContext.restore();

        backgroundContext.save();
        clipLeftWindowPanes(backgroundContext, canvasWidth, canvasHeight);
        drawWindowRain(backgroundContext, canvasWidth, canvasHeight, 'left', devicePixelRatio, reducedMotion);
        backgroundContext.restore();
      }

      // 3. Evening fireflies outdoors on background canvas, strictly clipped inside the arched window
      if (keepsakeVisible('fireflies')) {
        backgroundContext.save();
        clipArchWindow(backgroundContext, canvasWidth, canvasHeight);
        for (const firefly of fireflies) {
          firefly.x += firefly.velocityX;
          firefly.y += firefly.velocityY;
          if (firefly.x < 0.325 || firefly.x > 0.675) firefly.velocityX *= -1;
          if (firefly.y < 0.28 || firefly.y > 0.63) firefly.velocityY *= -1;
          const pulse = 0.48 + 0.52 * (0.5 + 0.5 * Math.sin(frame * 0.05 + firefly.phase));
          const glowX = firefly.x * canvasWidth;
          const glowY = firefly.y * canvasHeight;
          const glowRadius = firefly.radius * 5.4 * devicePixelRatio;
          const gradient = backgroundContext.createRadialGradient(glowX, glowY, 0, glowX, glowY, glowRadius);
          gradient.addColorStop(0, `rgba(255, 248, 200, ${(0.96 * pulse).toFixed(3)})`);
          gradient.addColorStop(0.35, `rgba(248, 194, 72, ${(0.72 * pulse).toFixed(3)})`);
          gradient.addColorStop(1, 'rgba(248, 194, 72, 0)');
          backgroundContext.fillStyle = gradient;
          backgroundContext.beginPath();
          backgroundContext.arc(glowX, glowY, glowRadius, 0, Math.PI * 2);
          backgroundContext.fill();
          backgroundContext.fillStyle = `rgba(255, 253, 232, ${(0.96 * pulse).toFixed(3)})`;
          backgroundContext.beginPath();
          backgroundContext.arc(glowX, glowY, firefly.radius * 0.9 * devicePixelRatio, 0, Math.PI * 2);
          backgroundContext.fill();
        }
        backgroundContext.restore();
      }

      // 4. Falling-Leaf Play physics + companion chasing & batting (ALWAYS runs when user enters Play mode!)
      if (playMode) {
        if (leaves.length === 0 && frame % 25 === 0) spawnLeaf();
        let targetLeaf = null;
        for (const leaf of leaves) {
          if (leaf.battedCooldown > 0) leaf.battedCooldown--;
          leaf.swayPhase += leaf.swaySpeed;
          leaf.velocityY = Math.min(0.0028, leaf.velocityY + 0.00006);
          leaf.x += leaf.velocityX + Math.sin(leaf.swayPhase) * 0.0015;
          leaf.y += leaf.velocityY;
          leaf.rotation += leaf.rotationSpeed;
          leaf.velocityX *= 0.985;
          if (leaf.x < 0.14) { leaf.x = 0.14; leaf.velocityX = Math.abs(leaf.velocityX); }
          if (leaf.x > 0.86) { leaf.x = 0.86; leaf.velocityX = -Math.abs(leaf.velocityX); }
          if (leaf.y > 0.86) {
            leaf.y = 0.86;
            leaf.velocityY = 0;
            leaf.rotationSpeed *= 0.9;
          }
          if (!targetLeaf || leaf.y > targetLeaf.y) targetLeaf = leaf;
        }

        if (targetLeaf) {
          const desiredX = Math.max(0.24, Math.min(0.76, targetLeaf.x));
          const deltaX = desiredX - foxPositionX;
          let hopOffsetY = 0;
          if (Math.abs(deltaX) > 0.012) {
            foxDirection = deltaX > 0 ? 1 : -1;
            foxPositionX += Math.sign(deltaX) * Math.min(Math.abs(deltaX), 0.0072);
            trotPhase += 0.25;
            hopOffsetY = Math.abs(Math.sin(trotPhase)) * 8.0;
          }
          applyMoverTransform(hopOffsetY);

          if (targetLeaf.battedCooldown === 0 && targetLeaf.y >= 0.60 && Math.abs(targetLeaf.x - foxPositionX) < 0.12) {
            targetLeaf.velocityY = -(0.0072 + Math.random() * 0.0022);
            targetLeaf.velocityX = (Math.random() - 0.5) * 0.0055;
            targetLeaf.rotationSpeed = (Math.random() - 0.5) * 0.14;
            targetLeaf.battedCooldown = 36;
            spawnSparkles(targetLeaf.x, targetLeaf.y, 4);
            playTransitionClass('tx-hop');
          }
        }

        for (const leaf of leaves) {
          drawLeaf(foregroundContext, leaf.x * canvasWidth, leaf.y * canvasHeight, leaf.size * devicePixelRatio, leaf.rotation, leaf.color, leaf.outline);
        }
      } else if (Math.abs(foxPositionX - 0.5) > 0.004 || foxDirection !== 1) {
        foxPositionX += (0.5 - foxPositionX) * 0.09;
        if (Math.abs(foxPositionX - 0.5) <= 0.004) { foxPositionX = 0.5; foxDirection = 1; }
        applyMoverTransform(0);
      }

      // 5. Gentle steam wisps in tea pose
      if (pose === 'tea' && frame % 14 === 0) spawnSteam(1, false);

      // 6. Particles (sparkles, steam, click ripples — ALWAYS render!)
      particles = particles.filter(particle => particle.life < particle.maxLife);
      for (const particle of particles) {
        particle.life++;
        particle.x += particle.velocityX;
        particle.y += particle.velocityY;
        const progress = Math.min(1, particle.life / particle.maxLife);
        const opacity = Math.max(0, particle.alpha * (1 - progress));
        if (opacity <= 0) continue;
        if (particle.kind === 'steam') {
          foregroundContext.fillStyle = `rgba(255, 250, 240, ${opacity.toFixed(3)})`;
          foregroundContext.beginPath();
          foregroundContext.arc(particle.x * canvasWidth, particle.y * canvasHeight, (particle.size + progress * 9) * devicePixelRatio, 0, Math.PI * 2);
          foregroundContext.fill();
        } else if (particle.kind === 'ripple') {
          foregroundContext.strokeStyle = `rgba(111, 138, 123, ${opacity.toFixed(3)})`;
          foregroundContext.lineWidth = 2 * devicePixelRatio;
          foregroundContext.beginPath();
          foregroundContext.arc(particle.x * canvasWidth, particle.y * canvasHeight, (particle.size + progress * 22) * devicePixelRatio, 0, Math.PI * 2);
          foregroundContext.stroke();
        } else {
          foregroundContext.save();
          foregroundContext.translate(particle.x * canvasWidth, particle.y * canvasHeight);
          foregroundContext.globalAlpha = opacity;
          foregroundContext.fillStyle = particle.color;
          const sparkleSize = particle.size * devicePixelRatio;
          foregroundContext.beginPath();
          foregroundContext.moveTo(0, -sparkleSize);
          foregroundContext.quadraticCurveTo(sparkleSize * 0.25, -sparkleSize * 0.25, sparkleSize, 0);
          foregroundContext.quadraticCurveTo(sparkleSize * 0.25, sparkleSize * 0.25, 0, sparkleSize);
          foregroundContext.quadraticCurveTo(-sparkleSize * 0.25, sparkleSize * 0.25, -sparkleSize, 0);
          foregroundContext.quadraticCurveTo(-sparkleSize * 0.25, -sparkleSize * 0.25, 0, -sparkleSize);
          foregroundContext.fill();
          foregroundContext.restore();
        }
      }

      // 7. Fixed 4-4-4-4 Box Breathing Guide (runs even with reduced-motion so countdown & arc ALWAYS work!)
      if (breathing) {
        const cycle = 16000;
        const elapsed = Math.max(0, performance.now() - breathStart) % cycle;
        let factor = 0;
        let arcFill = 0;
        let cue = 'Breathe in · 4';
        if (elapsed < 4000) {
          const phaseProgress = elapsed / 4000;
          factor = 0.5 - 0.5 * Math.cos(Math.PI * phaseProgress);
          arcFill = phaseProgress;
          cue = `Breathe in · ${Math.max(1, Math.ceil((4000 - elapsed) / 1000))}`;
        } else if (elapsed < 8000) {
          factor = 1;
          arcFill = 1;
          cue = `Hold · ${Math.max(1, Math.ceil((8000 - elapsed) / 1000))}`;
        } else if (elapsed < 12000) {
          const phaseProgress = (elapsed - 8000) / 4000;
          factor = 0.5 + 0.5 * Math.cos(Math.PI * phaseProgress);
          arcFill = 1 - phaseProgress;
          cue = `Breathe out · ${Math.max(1, Math.ceil((12000 - elapsed) / 1000))}`;
        } else {
          factor = 0;
          arcFill = 0;
          cue = `Hold · ${Math.max(1, Math.ceil((16000 - elapsed) / 1000))}`;
        }
        const ring = document.querySelector('.sanctuary-breath-ring');
        const arc = document.querySelector('.sanctuary-breath-arc');
        const foxButton = document.querySelector('.sanctuary-fox-btn');
        const cueElement = document.querySelector('.sanctuary-breath-cue');
        if (ring && !reducedMotion) {
          ring.style.transform = `translate(-50%, -50%) scale(${(0.72 + factor * 0.34).toFixed(3)})`;
        }
        if (arc) {
          arc.style.strokeDashoffset = (BREATH_CIRCUMFERENCE * (1 - arcFill)).toFixed(2);
        }
        if (foxButton && !reducedMotion) {
          foxButton.style.transform = `scale(${(1 - factor * 0.015).toFixed(4)}, ${(1 + factor * 0.042).toFixed(4)})`;
        }
        if (cueElement && cueElement.textContent !== cue) cueElement.textContent = cue;
      }

      animationFrameId = requestAnimationFrame(tick);
    }
    if (animationFrameId) cancelAnimationFrame(animationFrameId);
    animationFrameId = requestAnimationFrame(tick);
  }

  function playTransitionClass(className) {
    const foxButton = document.querySelector('.sanctuary-fox-btn');
    if (!foxButton || !className) return;
    foxButton.classList.remove('tx-happy', 'tx-hop', 'tx-tuck', 'tx-stretch', 'tx-lean');
    void foxButton.offsetWidth;
    foxButton.classList.add(className);
    setTimeout(() => foxButton.classList.remove(className), 500);
  }

  /**
   * Choreographed pose transition: launches physical anticipation motion first,
   * then swaps the sprite cleanly at peak motion (~110ms) so there is zero awkward ghosting.
   */
  function transitionToPose(nextPose, { whisperOverride = null, immediate = false } = {}) {
    if (swapTimer) { clearTimeout(swapTimer); swapTimer = null; }
    const previousPose = pose;
    let transitionClass = null;
    let swapDelay = immediate ? 0 : 110;

    if (nextPose !== previousPose) {
      if (nextPose === 'play') transitionClass = 'tx-hop';
      else if (nextPose === 'sleeping') transitionClass = 'tx-tuck';
      else if (previousPose === 'sleeping') transitionClass = 'tx-stretch';
      else if (nextPose === 'tea') transitionClass = 'tx-lean';
      else if (nextPose === 'happy') { transitionClass = 'tx-happy'; swapDelay = 40; }
    } else if (nextPose === 'happy') {
      transitionClass = 'tx-happy';
      swapDelay = 0;
    }

    if (transitionClass) playTransitionClass(transitionClass);

    const commit = () => {
      pose = nextPose;
      document.querySelectorAll('.sanctuary-fox-img').forEach(image => {
        image.classList.toggle('is-active', image.dataset.pose === pose);
      });
      const stage = document.querySelector('.sanctuary-stage');
      if (stage) {
        stage.classList.toggle('is-resting', pose === 'sleeping');
        stage.classList.toggle('is-play', playMode);
      }
      const mug = document.querySelector('.sanctuary-mug-hit');
      if (mug) mug.classList.toggle('is-active', pose === 'tea');

      const whisper = document.querySelector('.sanctuary-whisper');
      const companionName = data?.name || 'Pip';
      if (whisper) {
        whisper.textContent = whisperOverride || (breathing ? WHISPERS.breathe(companionName) : (WHISPERS[pose] || WHISPERS.idle)(companionName));
      }
      document.querySelectorAll('.sanctuary-pill[data-companion]').forEach(pill => {
        const action = pill.dataset.companion;
        const active =
          (action === 'breathe' && breathing) ||
          (action === 'play' && playMode) ||
          (action === 'rest' && !breathing && !playMode && pose === 'sleeping') ||
          (!breathing && !playMode && action === pose);
        pill.classList.toggle('is-active', active);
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
      const foxButton = document.querySelector('.sanctuary-fox-btn');
      if (foxButton) foxButton.style.transform = '';
    }
    if (playMode) {
      playMode = false;
      leaves = [];
    }
  }

  function beginPetHold() {
    if (poseTimer) { clearTimeout(poseTimer); poseTimer = null; }
    const wasHappy = pose === 'happy';
    exitModes();
    if (!wasHappy) spawnSparkles(foxPositionX, 0.62, 6);
    transitionToPose('happy');
    const now = Date.now();
    if (now - lastPetLoggedAt > 4000) {
      lastPetLoggedAt = now;
      recordPatch({ action: 'pet' });
    }
  }

  function schedulePetCooldown() {
    if (poseTimer) { clearTimeout(poseTimer); poseTimer = null; }
    poseTimer = setTimeout(() => {
      poseTimer = null;
      if (!petting && pose === 'happy') transitionToPose('idle');
    }, 3000);
  }

  function triggerAction(action) {
    if (action === 'breathe') {
      const nextBreathing = !breathing;
      exitModes();
      breathing = nextBreathing;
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

    if (action === 'play') {
      const nextPlayMode = !playMode;
      exitModes();
      playMode = nextPlayMode;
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
    if (action === 'pet') {
      spawnSparkles(foxPositionX, 0.62, 6);
      transitionToPose('happy');
      recordPatch({ action: 'pet' });
      schedulePetCooldown();
    } else if (action === 'tea') {
      teaStep = 0;
      transitionToPose('tea');
      spawnSteam(3, true);
      recordPatch({ action: 'tea' });
    } else if (action === 'rest') {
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
    const companionName = data.name || 'Pip';
    const keepsakes = data.keepsakes || [];
    const unlockedCount = data.unlocked_count || 0;
    const ambiance = data.ambiance || 'morning';
    const whisperText = breathing ? WHISPERS.breathe(companionName) : (WHISPERS[pose] || WHISPERS.idle)(companionName);

    setTimeout(() => startCanvasLoop(), 0);

    return head('Sanctuary', 'A quiet room with no bars, no timers, and nothing required of you.') +
      `<div class="sanctuary-grid">
        <section class="sanctuary-card" aria-label="Sanctuary room">
          <div class="sanctuary-stage${breathing ? ' is-breathing' : ''}${playMode ? ' is-play' : ''}${pose === 'sleeping' ? ' is-resting' : ''}" data-ambiance="${escapeText(ambiance)}">
            <img class="sanctuary-bg" src="./companion/sanctuary-room.webp" alt="A sunlit wooden sanctuary room overlooking rolling sage hills">
            <canvas class="sanctuary-fx-bg" aria-hidden="true"></canvas>
            <div class="sanctuary-sunbeam${keepsakeVisible('sunbeam') ? ' is-visible' : ''}" aria-hidden="true"></div>
            <div class="sanctuary-lantern-glow${keepsakeVisible('lantern') ? ' is-visible' : ''}" aria-hidden="true"></div>
            <img class="sanctuary-item sanctuary-item--fern${keepsakeVisible('fern') ? ' is-visible' : ''}" src="./companion/item-fern.webp" alt="Potted fern on the windowsill">
            <img class="sanctuary-item sanctuary-item--lantern${keepsakeVisible('lantern') ? ' is-visible' : ''}" src="./companion/item-lantern.webp" alt="Warm paper table lantern">
            <img class="sanctuary-item sanctuary-item--books${keepsakeVisible('books') ? ' is-visible' : ''}" src="./companion/item-books.webp" alt="Stack of books with a ceramic teapot">

            <div class="sanctuary-breath-ring" aria-hidden="true">
              <svg class="sanctuary-breath-svg" viewBox="0 0 100 100">
                <circle class="sanctuary-breath-track" cx="50" cy="50" r="46"></circle>
                <circle class="sanctuary-breath-arc" cx="50" cy="50" r="46" stroke-dasharray="${BREATH_CIRCUMFERENCE.toFixed(2)}" stroke-dashoffset="${BREATH_CIRCUMFERENCE.toFixed(2)}"></circle>
              </svg>
            </div>

            <div class="sanctuary-fox-mover">
              <div class="sanctuary-fox-shadow" aria-hidden="true"></div>
              <div class="sanctuary-fox-flip">
                <button type="button" class="sanctuary-fox-btn" data-companion="fox-touch" aria-label="Stroke or tap to pet ${escapeText(companionName)}">
                  ${POSES.map(poseName => `<img class="sanctuary-fox-img${pose === poseName ? ' is-active' : ''}" data-pose="${poseName}" src="./companion/fox-${poseName}.webp" alt="${escapeText(companionName)} the sleepy fox">`).join('')}
                </button>
                <button type="button" class="sanctuary-mug-hit${pose === 'tea' ? ' is-active' : ''}" data-companion="mug-sip" aria-label="Warm chamomile mug"></button>
              </div>
            </div>

            <canvas class="sanctuary-fx" aria-hidden="true"></canvas>
            <div class="sanctuary-breath-cue" aria-live="polite">Breathe in · 4</div>
            <div class="sanctuary-play-hint">Click anywhere to drop a leaf</div>

            <div class="sanctuary-ambiance" role="group" aria-label="Room lighting">
              ${[['morning', 'Morning'], ['sunset', 'Sunset'], ['rain', 'Rain']].map(([ambianceKey, ambianceLabel]) =>
                `<button type="button" class="sanctuary-amb-btn${ambiance === ambianceKey ? ' is-active' : ''}" data-ambiance-set="${ambianceKey}">${ambianceLabel}</button>`
              ).join('')}
            </div>
          </div>

          <div class="sanctuary-footer">
            <p class="sanctuary-whisper" aria-live="polite">${escapeText(whisperText)}</p>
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
                <h2 style="margin-top:0.2rem">${escapeText(companionName)}</h2>
              </div>
              ${editingName ? '' : '<button type="button" class="button secondary" data-companion="edit-name">Rename</button>'}
            </div>
            ${editingName ? `
              <form class="sanctuary-rename-form" data-companion-form="rename">
                <input name="name" type="text" maxlength="24" value="${escapeText(companionName)}" required aria-label="Companion name">
                <button type="submit" class="button">Save</button>
                <button type="button" class="button secondary" data-companion="cancel-name">Cancel</button>
              </form>` : `<p class="workspace-note">Drag across ${escapeText(companionName)} to pet, toss leaves in Play mode, or just leave the room open while you pause.</p>`}
          </section>

          <section class="surface stack">
            <div class="sanctuary-name-row">
              <h2>Room keepsakes</h2>
              <span class="badge">${unlockedCount} of ${keepsakes.length}</span>
            </div>
            <p class="workspace-note">Keepsakes are earned automatically as you use Haven. Once earned, toggle any item on or off in your room.</p>
            <ul class="keepsake-list">
              ${keepsakes.map(keepsake => `
                <li class="keepsake-row${keepsake.unlocked ? ' is-unlocked' : ''}">
                  <div class="keepsake-left">
                    <span class="keepsake-dot" aria-hidden="true">${keepsake.unlocked ? '✓' : '·'}</span>
                    <div class="keepsake-copy">
                      <strong>${escapeText(keepsake.title)}</strong>
                      <small>${escapeText(keepsake.hint)}</small>
                    </div>
                  </div>
                  ${keepsake.unlocked ? `<button type="button" class="keepsake-toggle" data-keepsake-toggle="${escapeText(keepsake.id)}" aria-pressed="${keepsake.visible ? 'true' : 'false'}">${keepsake.visible ? 'Shown' : 'Hidden'}</button>` : ''}
                </li>`).join('')}
            </ul>
          </section>
        </aside>
      </div>`;
  }

  function attach() {
    // 1. Click handlers (actions, mug ritual, ambiance, keepsake toggles, leaf drop)
    document.addEventListener('click', async event => {
      const ambianceButton = event.target.closest('[data-ambiance-set]');
      if (ambianceButton) {
        const nextAmbiance = ambianceButton.dataset.ambianceSet;
        if (data) data.ambiance = nextAmbiance;
        const stage = document.querySelector('.sanctuary-stage');
        if (stage) stage.dataset.ambiance = nextAmbiance;
        document.querySelectorAll('[data-ambiance-set]').forEach(button => {
          button.classList.toggle('is-active', button.dataset.ambianceSet === nextAmbiance);
        });
        recordPatch({ ambiance: nextAmbiance });
        return;
      }

      const toggleButton = event.target.closest('[data-keepsake-toggle]');
      if (toggleButton) {
        const keepsakeId = toggleButton.dataset.keepsakeToggle;
        toggleButton.disabled = true;
        try {
          data = await api('/api/companion', { method: 'PATCH', body: { toggle_keepsake: keepsakeId } });
          render();
        } catch (error) {
          announce(error.message);
        } finally {
          toggleButton.disabled = false;
        }
        return;
      }

      // In Play mode, clicking anywhere inside the stage (even over the fox box!) drops or bats a leaf
      const stageElement = event.target.closest('.sanctuary-stage');
      if (playMode && stageElement && !event.target.closest('.sanctuary-ambiance')) {
        const stageRect = stageElement.getBoundingClientRect();
        const normalizedX = (event.clientX - stageRect.left) / stageRect.width;
        const normalizedY = (event.clientY - stageRect.top) / stageRect.height;
        const hitLeaf = leaves.find(leaf => Math.hypot(leaf.x - normalizedX, leaf.y - normalizedY) < 0.09);
        if (hitLeaf) {
          hitLeaf.velocityY = -0.008;
          hitLeaf.velocityX = (Math.random() - 0.5) * 0.006;
          spawnSparkles(hitLeaf.x, hitLeaf.y, 4);
        } else {
          spawnLeaf(normalizedX, normalizedY);
          spawnClickRipple(normalizedX, normalizedY);
        }
        return;
      }

      const actionButton = event.target.closest('[data-companion]');
      if (actionButton) {
        const action = actionButton.dataset.companion;
        if (action === 'edit-name') {
          editingName = true;
          render();
          document.querySelector('[data-companion-form="rename"] input')?.focus();
        } else if (action === 'cancel-name') {
          editingName = false;
          render();
        } else if (action === 'mug-sip') {
          const companionName = data?.name || 'Pip';
          const beat = TEA_BEATS[teaStep % TEA_BEATS.length](companionName);
          teaStep++;
          actionButton.classList.add('is-warm');
          setTimeout(() => actionButton.classList.remove('is-warm'), 900);
          spawnSteam(5, true);
          playTransitionClass('tx-happy');
          const whisper = document.querySelector('.sanctuary-whisper');
          if (whisper) whisper.textContent = beat;
        } else if (action === 'fox-touch') {
          if (pettedByPointer) {
            pettedByPointer = false;
            rubDistance = 0;
            return;
          }
          if (rubDistance < 25) triggerAction('pet');
          rubDistance = 0;
        } else if (action === 'pet') {
          if (pettedByPointer) {
            pettedByPointer = false;
            rubDistance = 0;
            return;
          }
          triggerAction('pet');
        } else {
          triggerAction(action);
        }
        return;
      }
    });

    // 2. Direct Rub-to-Pet pointer drag on companion or hold on Pet button
    document.addEventListener('pointerdown', event => {
      const fox = event.target.closest('.sanctuary-fox-btn');
      const petPill = event.target.closest('.sanctuary-pill[data-companion="pet"]');
      if (!fox && !petPill) return;
      petting = true;
      petFromPill = Boolean(petPill);
      pettedByPointer = false;
      rubDistance = 0;
      lastPointer = { x: event.clientX, y: event.clientY };
      if (pose === 'happy' && poseTimer) {
        clearTimeout(poseTimer);
        poseTimer = null;
      }
      if (petPill || !playMode) {
        pettedByPointer = true;
        beginPetHold();
      }
    });

    document.addEventListener('pointermove', event => {
      if (!petting) return;
      const fox = document.querySelector('.sanctuary-fox-btn');
      const stage = document.querySelector('.sanctuary-stage');
      if (!fox || !stage) { petting = false; return; }
      const deltaX = event.clientX - lastPointer.x;
      const deltaY = event.clientY - lastPointer.y;
      lastPointer = { x: event.clientX, y: event.clientY };
      rubDistance += Math.hypot(deltaX, deltaY);

      if (poseTimer) {
        clearTimeout(poseTimer);
        poseTimer = null;
      }

      if (!petFromPill && (!playMode || rubDistance >= 110)) {
        const foxRect = fox.getBoundingClientRect();
        const relativeX = Math.max(-1, Math.min(1, ((event.clientX - foxRect.left) / foxRect.width - 0.5) * 2));
        fox.style.setProperty('--pet-tilt', `${(relativeX * 4.5).toFixed(2)}deg`);

        if (Math.random() < 0.35) {
          const stageRect = stage.getBoundingClientRect();
          spawnSparkles(
            (event.clientX - stageRect.left) / stageRect.width,
            (event.clientY - stageRect.top) / stageRect.height,
            1
          );
        }
      }

      if (rubDistance >= 110 && pose !== 'happy') {
        pettedByPointer = true;
        beginPetHold();
      }
    });

    const endPet = () => {
      if (!petting) return;
      petting = false;
      petFromPill = false;
      const fox = document.querySelector('.sanctuary-fox-btn');
      if (fox) fox.style.setProperty('--pet-tilt', '0deg');
      if (pettedByPointer || pose === 'happy') schedulePetCooldown();
    };
    document.addEventListener('pointerup', endPet);
    document.addEventListener('pointercancel', endPet);
    window.addEventListener('blur', endPet);

    // 3. Rename form
    document.addEventListener('submit', async event => {
      const form = event.target;
      if (form.dataset.companionForm !== 'rename') return;
      event.preventDefault();
      const newName = String(new FormData(form).get('name') ?? '').trim();
      if (!newName) return;
      try {
        data = await api('/api/companion', { method: 'PATCH', body: { name: newName } });
        editingName = false;
        announce(`Companion renamed to ${data.name}.`);
        render();
      } catch (error) {
        announce(error.message);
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
