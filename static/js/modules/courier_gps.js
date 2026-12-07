/**
 * Gestor Global de GPS, Wake Lock e Disponibilidade do Estafeta
 */
window.CourierGPS = (() => {
  let profile = null;
  let coords = { lat: -8.8368, lng: 13.2343 };
  let watchId = null;
  let wakeLock = null;
  let lastHeartbeatAt = 0;
  let activeOrderSockets = new Map();

  async function loadProfile() {
    if (!window.Auth.isAuthenticated()) return null;
    try {
      const data = await window.API.get('/api/v1/logistics/couriers/me/');
      profile = data;
      if (data.ultima_posicao && data.ultima_posicao.latitude != null && data.ultima_posicao.longitude != null) {
        const lat = Number(data.ultima_posicao.latitude);
        const lng = Number(data.ultima_posicao.longitude);
        if (!Number.isNaN(lat) && !Number.isNaN(lng)) {
          coords = { lat, lng };
        }
      }
      updateHeaderBadge();
      window.dispatchEvent(new CustomEvent('courier:profile', { detail: data }));
      if (data.is_online) {
        startTracking();
      }
      return data;
    } catch (err) {
      const lbl = document.getElementById('courier-status-label');
      if (lbl) lbl.textContent = 'Sem Perfil Estafeta';
      return null;
    }
  }

  function updateHeaderBadge() {
    if (!profile) return;
    const nameEl = document.getElementById('courier-header-name');
    const dotEl = document.getElementById('courier-status-dot');
    const lblEl = document.getElementById('courier-status-label');
    if (nameEl) nameEl.textContent = (profile.nome || 'Estafeta').split(' ')[0];
    if (dotEl) dotEl.className = `status-dot ${profile.is_online ? 'online' : 'offline'}`;
    if (lblEl) lblEl.textContent = profile.is_online ? 'Online • GPS' : 'Offline';
  }

  async function requestWakeLock() {
    try {
      if ('wakeLock' in navigator && !wakeLock) {
        wakeLock = await navigator.wakeLock.request('screen');
        wakeLock.addEventListener('release', () => { wakeLock = null; });
      }
    } catch {}
  }

  function releaseWakeLock() {
    if (wakeLock) {
      wakeLock.release().catch(() => null);
      wakeLock = null;
    }
  }

  async function pushHeartbeat(force = false) {
    if (!profile || !profile.is_online) return;
    const now = Date.now();
    if (!force && now - lastHeartbeatAt < 8000) return;
    lastHeartbeatAt = now;
    try {
      await window.API.post('/api/v1/logistics/couriers/availability/', {
        is_online: true,
        latitude: coords.lat,
        longitude: coords.lng,
      });
    } catch {}
    activeOrderSockets.forEach((sock) => {
      sock.send({ action: 'location_update', latitude: coords.lat, longitude: coords.lng });
    });
  }

  function startTracking() {
    requestWakeLock();
    if (!navigator.geolocation) {
      pushHeartbeat(true);
      return;
    }
    if (watchId !== null) return;
    watchId = navigator.geolocation.watchPosition(
      (pos) => {
        coords = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        window.dispatchEvent(new CustomEvent('courier:coords', { detail: coords }));
        pushHeartbeat(false);
      },
      () => {
        pushHeartbeat(false);
      },
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 10000 }
    );
  }

  function stopTracking() {
    if (watchId !== null && navigator.geolocation) {
      navigator.geolocation.clearWatch(watchId);
      watchId = null;
    }
    releaseWakeLock();
  }

  async function setAvailability(isOnline) {
    try {
      await window.API.post('/api/v1/logistics/couriers/availability/', {
        is_online: Boolean(isOnline),
        latitude: coords.lat,
        longitude: coords.lng,
      });
      if (profile) profile.is_online = Boolean(isOnline);
      updateHeaderBadge();
      if (isOnline) startTracking();
      else stopTracking();
      window.dispatchEvent(new CustomEvent('courier:profile', { detail: profile }));
      return true;
    } catch (err) {
      window.UI.toast(err.message, 'error');
      return false;
    }
  }

  function attachOrderIds(pedidoIds) {
    const desired = new Set((pedidoIds || []).map(String));
    for (const [pid, sock] of activeOrderSockets.entries()) {
      if (!desired.has(pid)) {
        sock.stop();
        activeOrderSockets.delete(pid);
      }
    }
    desired.forEach((pid) => {
      if (!activeOrderSockets.has(pid)) {
        try {
          const sock = new window.RealtimeSocket(`/ws/v1/orders/tracking/${pid}/`);
          sock.start();
          activeOrderSockets.set(pid, sock);
        } catch (_) {}
      }
    });
  }

  function getPosition() {
    return { ...coords };
  }

  function getProfile() {
    return profile;
  }

  document.addEventListener('DOMContentLoaded', () => {
    if (!window.Auth.requireAuth({
      allowedRoles: ['ESTAFETA', 'ADMIN', 'OPERACOES'],
      reason: 'Autentique-se como Estafeta para aceder ao radar e entregas.',
    })) return;
    loadProfile();
  });

  window.addEventListener('beforeunload', () => {
    stopTracking();
    activeOrderSockets.forEach((sock) => sock.stop());
    activeOrderSockets.clear();
  });

  return { loadProfile, setAvailability, startTracking, stopTracking, attachOrderIds, getPosition, getProfile };
})();
