/**
 * Wrapper Leaflet.js + OpenStreetMap + OSRM (/api/v1/logistics/calcular-frete/)
 */
window.MapHelper = (() => {
  function isAvailable() {
    return typeof window.L !== 'undefined';
  }

  function createMap(containerId, lat = -8.8368, lng = 13.2343, zoom = 14) {
    const el = document.getElementById(containerId);
    if (!el) return null;
    if (!isAvailable()) {
      el.innerHTML = `<div class="empty-state" style="height:100%;display:flex;flex-direction:column;justify-content:center;">
        <div class="empty-state-icon">🗺️</div>
        <div class="font-bold">Mapa (${lat.toFixed(4)}, ${lng.toFixed(4)})</div>
        <div class="text-xs text-muted">Modo offline/sem Leaflet CDN — coordenadas ativas.</div>
      </div>`;
      return null;
    }

    const map = L.map(el).setView([lat, lng], zoom);
    L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png', {
      subdomains: 'abcd',
      maxZoom: 20,
      attribution: '&copy; OpenStreetMap &copy; CARTO',
    }).addTo(map);
    setTimeout(() => map.invalidateSize(), 200);
    return map;
  }

  /**
   * Cria um mapa interativo Mobile-First com pino arrastável (draggable: true)
   * e clique no mapa para capturar coordenadas exatas (latitude, longitude).
   */
  function createDraggablePinMap(containerId, options = {}) {
    const lat = Number.isFinite(Number(options.lat)) ? Number(options.lat) : -8.8368;
    const lng = Number.isFinite(Number(options.lng)) ? Number(options.lng) : 13.2343;
    const zoom = options.zoom || 15;
    const onMove = typeof options.onMove === 'function' ? options.onMove : () => {};

    const map = createMap(containerId, lat, lng, zoom);
    if (!map) return null;

    const marker = L.marker([lat, lng], {
      draggable: true,
      autoPan: true,
    }).addTo(map);

    const emitPosition = (latLng) => {
      const roundedLat = Number(latLng.lat.toFixed(6));
      const roundedLng = Number(latLng.lng.toFixed(6));
      onMove(roundedLat, roundedLng);
    };

    marker.on('dragend', () => {
      emitPosition(marker.getLatLng());
    });

    map.on('click', (e) => {
      marker.setLatLng(e.latlng);
      emitPosition(e.latlng);
    });

    const setPosition = (newLat, newLng, newZoom) => {
      const latNum = Number(newLat);
      const lngNum = Number(newLng);
      if (!Number.isFinite(latNum) || !Number.isFinite(lngNum)) return;
      marker.setLatLng([latNum, lngNum]);
      map.setView([latNum, lngNum], newZoom || Math.max(map.getZoom(), 16), { animate: true });
      emitPosition({ lat: latNum, lng: lngNum });
    };

    // Emite posição inicial para sincronizar inputs ocultos
    emitPosition({ lat, lng });

    return { map, marker, setPosition };
  }

  function divIcon(emoji, bg = '#EA1D2C', size = 36) {
    return L.divIcon({
      className: 'custom-map-pin',
      html: `<div style="width:${size}px;height:${size}px;border-radius:50%;background:${bg};color:#fff;display:flex;align-items:center;justify-content:center;font-size:${Math.round(size * 0.5)}px;border:3px solid #fff;box-shadow:0 4px 12px rgba(0,0,0,0.35);">${emoji}</div>`,
      iconSize: [size, size],
      iconAnchor: [size / 2, size / 2],
    });
  }

  async function fetchOsrmRoute(origLat, origLng, destLat, destLng) {
    try {
      const data = await window.API.post('/api/v1/logistics/calcular-frete/', {
        lat_origem: origLat,
        lon_origem: origLng,
        lat_destino: destLat,
        lon_destino: destLng,
      }, { skipAuth: true });
      return data;
    } catch {
      return null;
    }
  }

  function decodeRoutePoints(routeResp, fallbackPoints) {
    // Suporta coordenadas GeoJSON [lng, lat] em geometria_rota.coordinates ou geometria[][]
    const coords =
      routeResp?.geometria_rota?.coordinates
      || (Array.isArray(routeResp?.geometria) ? routeResp.geometria : null)
      || routeResp?.geometria?.coordinates
      || routeResp?.rota_coordenadas;
    if (Array.isArray(coords) && coords.length > 1) {
      return coords.map((pt) => (Array.isArray(pt) ? [pt[1], pt[0]] : [pt.lat, pt.lng]));
    }
    return fallbackPoints;
  }

  return { isAvailable, createMap, createDraggablePinMap, divIcon, fetchOsrmRoute, decodeRoutePoints };
})();
