/**
 * Wizard de Onboarding & Configuração da Loja Parceira (RN-010)
 */
(() => {
  let coords = { lat: -8.8368, lng: 13.2343 };
  let map = null;
  let marker = null;
  let uploadedDocs = { logo: '', banner: '', alvara: '' };
  let currentStorefront = null;

  function goToStep(step) {
    [1, 2, 3].forEach((n) => {
      document.getElementById(`onb-pane-${n}`)?.classList.toggle('hidden', n !== step);
      const badge = document.getElementById(`onb-step-${n}-badge`);
      if (badge) {
        badge.className = `badge ${n <= step ? 'badge-primary' : 'badge-neutral'}`;
      }
    });
    if (step === 1 && map) {
      setTimeout(() => map.invalidateSize(), 120);
    }
  }

  function updateCoordsDisplay() {
    const lbl = document.getElementById('onb-coords-label');
    if (lbl) lbl.textContent = `Lat: ${coords.lat.toFixed(5)} | Lng: ${coords.lng.toFixed(5)}`;
  }

  function initMap() {
    map = window.MapHelper.createMap('onb-map', coords.lat, coords.lng, 15);
    if (!map) return;
    marker = L.marker([coords.lat, coords.lng], {
      draggable: true,
      icon: window.MapHelper.divIcon('🏪', '#EA1D2C', 36),
    }).addTo(map);
    marker.on('dragend', () => {
      const p = marker.getLatLng();
      coords = { lat: p.lat, lng: p.lng };
      updateCoordsDisplay();
    });
    map.on('click', (e) => {
      coords = { lat: e.latlng.lat, lng: e.latlng.lng };
      marker.setLatLng([coords.lat, coords.lng]);
      updateCoordsDisplay();
    });
  }

  async function uploadDoc(inputId, previewId, targetKey) {
    const file = document.getElementById(inputId)?.files?.[0];
    if (!file) return;
    const preview = document.getElementById(previewId);
    if (preview) preview.textContent = 'A comprimir e enviar...';
    try {
      const compressed = await window.API.compressImageFile(file);
      const fd = new FormData();
      fd.append('arquivo', compressed);
      fd.append('destino', targetKey);
      const res = await window.API.post('/api/v1/partner/store/upload/', fd, { isMultipart: true });
      uploadedDocs[targetKey] = res.url || '';
      if (preview) preview.innerHTML = `<span class="text-success font-bold">✓ Carregado:</span> ${window.UI.escapeHtml(res.url)}`;
      window.UI.toast('Ficheiro enviado com sucesso.', 'success');
    } catch (err) {
      if (preview) preview.textContent = `Erro: ${err.message}`;
      window.UI.toast(err.message, 'error');
    }
  }

  async function hydrateInitialData() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const [sf, settings] = await Promise.allSettled([
        window.API.get('/api/v1/partner/store/storefront/'),
        window.API.get('/api/v1/partner/store/settings/'),
      ]);

      if (sf.status === 'fulfilled' && sf.value) {
        currentStorefront = sf.value;
        const v = sf.value.vitrine || {};
        const home = v.identidade_home || {};
        const loc = v.localizacao_contacto || {};

        document.getElementById('onb-nome-loja').value = sf.value.nome_loja || '';
        document.getElementById('onb-slogan').value = home.slogan || '';
        document.getElementById('onb-telemovel').value = loc.telefone_principal || loc.telemovel || loc.contacto || '';
        document.getElementById('onb-whatsapp').value = loc.whatsapp || '';
        document.getElementById('onb-morada').value = loc.morada_completa || loc.morada || '';
        uploadedDocs.logo = home.logo_url || '';
        uploadedDocs.banner = home.hero_imagem_url || home.banner_url || '';
        if (loc.latitude && loc.longitude) {
          coords = { lat: Number(loc.latitude), lng: Number(loc.longitude) };
          updateCoordsDisplay();
          if (map && marker) {
            marker.setLatLng([coords.lat, coords.lng]);
            map.setView([coords.lat, coords.lng], 15);
          }
        }
      } else {
        const alertEl = document.getElementById('partner-onb-alert');
        if (alertEl) {
          alertEl.className = 'card mb-4';
          alertEl.style.background = 'var(--warning-bg)';
          alertEl.innerHTML = '<strong>Nota:</strong> Caso a sua conta ainda não tenha uma loja associada pela operação, contacte o suporte ou solicite vinculação no Backoffice após preencher os seus dados.';
        }
      }

      if (settings.status === 'fulfilled' && settings.value) {
        const st = settings.value;
        document.getElementById('onb-nif').value = st.nif || '';
        if (st.alvara_url) {
          uploadedDocs.alvara = st.alvara_url;
          const alvPrev = document.getElementById('onb-alvara-preview');
          if (alvPrev) alvPrev.innerHTML = `<span class="text-success font-bold">✓ Guardado:</span> ${window.UI.escapeHtml(st.alvara_url)}`;
        }
        document.getElementById('onb-tempo-preparo').value = st.tempo_preparacao_padrao_minutos || 25;
        document.getElementById('onb-raio-km').value = st.raio_entrega_km || 8;
        const db = st.dados_bancarios || {};
        document.getElementById('onb-banco').value = db.banco_nome || '';
        document.getElementById('onb-titular').value = db.titular_conta || '';
        document.getElementById('onb-iban').value = db.iban || '';
      }
    } catch {}
  }

  function validateStep1() {
    const nome = document.getElementById('onb-nome-loja').value.trim();
    const tel = document.getElementById('onb-telemovel').value.trim();
    const morada = document.getElementById('onb-morada').value.trim();
    if (!nome || !tel || !morada) {
      window.UI.toast('Preencha Nome Comercial, Telemóvel e Morada Completa.', 'error');
      return false;
    }
    return true;
  }

  async function saveStorefrontStep() {
    const vitrine = { ...(currentStorefront?.vitrine || {}) };
    const bannerFinal = uploadedDocs.banner || vitrine.identidade_home?.hero_imagem_url || vitrine.identidade_home?.banner_url || '';
    const moradaTxt = document.getElementById('onb-morada').value.trim();
    const telTxt = document.getElementById('onb-telemovel').value.trim();
    vitrine.identidade_home = {
      ...(vitrine.identidade_home || {}),
      slogan: document.getElementById('onb-slogan').value.trim(),
      logo_url: uploadedDocs.logo || vitrine.identidade_home?.logo_url || '',
      hero_imagem_url: bannerFinal,
      banner_url: bannerFinal,
    };
    vitrine.localizacao_contacto = {
      ...(vitrine.localizacao_contacto || {}),
      morada_completa: moradaTxt,
      morada: moradaTxt,
      telefone_principal: telTxt,
      telemovel: telTxt,
      whatsapp: document.getElementById('onb-whatsapp').value.trim(),
      latitude: coords.lat,
      longitude: coords.lng,
    };
    const res = await window.API.put('/api/v1/partner/store/storefront/', {
      nome_loja: document.getElementById('onb-nome-loja').value.trim(),
      vitrine,
    });
    currentStorefront = res;
  }

  async function saveLegalDocsStep() {
    const nifVal = document.getElementById('onb-nif').value.trim();
    const payload = {};
    if (nifVal) payload.nif = nifVal;
    if (uploadedDocs.alvara) payload.alvara_url = uploadedDocs.alvara;
    if (Object.keys(payload).length > 0) {
      await window.API.patch('/api/v1/partner/store/settings/', payload);
    }
  }

  async function finishOnboarding() {
    if (!validateStep1()) {
      goToStep(1);
      return;
    }
    const banco = document.getElementById('onb-banco').value.trim();
    const titular = document.getElementById('onb-titular').value.trim();
    const iban = document.getElementById('onb-iban').value.trim();
    if (!banco || !titular || !iban) {
      window.UI.toast('Preencha Banco, Titular e IBAN para liquidações.', 'error');
      return;
    }

    const btn = document.getElementById('btn-onb-finish');
    btn.disabled = true;
    btn.textContent = 'A guardar...';
    try {
      await saveStorefrontStep();
      const nifVal = document.getElementById('onb-nif').value.trim();
      const settingsPayload = {
        tempo_preparacao_padrao_minutos: Number(document.getElementById('onb-tempo-preparo').value || 25),
        raio_entrega_km: Number(document.getElementById('onb-raio-km').value || 8),
        dados_bancarios: {
          banco_nome: banco,
          titular_conta: titular,
          iban,
        },
      };
      if (nifVal) settingsPayload.nif = nifVal;
      if (uploadedDocs.alvara) settingsPayload.alvara_url = uploadedDocs.alvara;
      await window.API.patch('/api/v1/partner/store/settings/', settingsPayload);
      window.UI.toast('Loja configurada com sucesso!', 'success');
      setTimeout(() => {
        window.location.href = '/parceiro/terminal/';
      }, 650);
    } catch (err) {
      window.UI.toast(err.message, 'error');
      btn.disabled = false;
      btn.textContent = '✓ Concluir Configuração e Abrir KDS';
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    initMap();
    hydrateInitialData();

    document.getElementById('btn-onb-geolocate').onclick = () => {
      if (!navigator.geolocation) return;
      navigator.geolocation.getCurrentPosition((pos) => {
        coords = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        updateCoordsDisplay();
        if (map && marker) {
          marker.setLatLng([coords.lat, coords.lng]);
          map.setView([coords.lat, coords.lng], 16);
        }
      }, () => window.UI.toast('Não foi possível obter o GPS.', 'warning'));
    };

    document.getElementById('onb-file-logo').onchange = () => uploadDoc('onb-file-logo', 'onb-logo-preview', 'logo');
    document.getElementById('onb-file-banner').onchange = () => uploadDoc('onb-file-banner', 'onb-banner-preview', 'banner');
    document.getElementById('onb-file-alvara').onchange = () => uploadDoc('onb-file-alvara', 'onb-alvara-preview', 'alvara');

    document.getElementById('btn-onb-next-1').onclick = async () => {
      if (!validateStep1()) return;
      try {
        await saveStorefrontStep();
        goToStep(2);
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    };
    document.getElementById('btn-onb-prev-2').onclick = () => goToStep(1);
    document.getElementById('btn-onb-next-2').onclick = async () => {
      try {
        await saveStorefrontStep();
        await saveLegalDocsStep();
        goToStep(3);
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    };
    document.getElementById('btn-onb-prev-3').onclick = () => goToStep(2);
    document.getElementById('btn-onb-finish').onclick = finishOnboarding;
  });
})();
