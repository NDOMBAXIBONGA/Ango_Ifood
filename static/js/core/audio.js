/**
 * Sintetizador de Alertas Sonoros via Web Audio API (Campainha KDS RN-120 + Oferta 30s Estafeta)
 */
window.AudioAlert = (() => {
  let ctx = null;
  let kdsInterval = null;
  let muted = false;

  function ensureContext() {
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) ctx = new AC();
    }
    if (ctx && ctx.state === 'suspended') {
      ctx.resume().catch(() => null);
    }
    return ctx;
  }

  function beep(freq = 880, duration = 0.16, delay = 0) {
    if (muted) return;
    const ac = ensureContext();
    if (!ac) return;
    try {
      const osc = ac.createOscillator();
      const gain = ac.createGain();
      osc.type = 'sine';
      osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.18, ac.currentTime + delay);
      gain.gain.exponentialRampToValueAtTime(0.001, ac.currentTime + delay + duration);
      osc.connect(gain);
      gain.connect(ac.destination);
      osc.start(ac.currentTime + delay);
      osc.stop(ac.currentTime + delay + duration);
    } catch {}
  }

  function playKdsChime() {
    beep(880, 0.14, 0);
    beep(1174, 0.20, 0.16);
  }

  function startKdsLoop() {
    if (kdsInterval) return;
    playKdsChime();
    kdsInterval = setInterval(playKdsChime, 2400);
  }

  function stopKdsLoop() {
    if (kdsInterval) {
      clearInterval(kdsInterval);
      kdsInterval = null;
    }
  }

  function playOfferAlert() {
    beep(660, 0.12, 0);
    beep(880, 0.12, 0.14);
    beep(1320, 0.22, 0.28);
  }

  function setMuted(val) {
    muted = Boolean(val);
    if (muted) stopKdsLoop();
  }

  function isMuted() {
    return muted;
  }

  return { ensureContext, playKdsChime, startKdsLoop, stopKdsLoop, playOfferAlert, setMuted, isMuted };
})();
