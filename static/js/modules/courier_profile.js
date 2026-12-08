/**
 * Perfil, Veículo, Documentos Legais (Angola) e Navegação GPS do Estafeta
 */
(() => {
  function setDocPreview(id, url) {
    const el = document.getElementById(id);
    if (!el) return;
    if (url) {
      el.innerHTML = `<span class="text-success font-bold">✓ Enviado:</span> <a href="${window.UI.escapeHtml(url)}" target="_blank">Ver documento</a>`;
    } else {
      el.textContent = 'Ainda não enviado.';
    }
  }

  function syncVehicleSection() {
    const tipo = (document.getElementById('cp-veiculo')?.value || 'MOTA').toUpperCase();
    const sec = document.getElementById('cp-motorized-section');
    if (sec) sec.classList.toggle('hidden', tipo === 'BICICLETA');
  }

  async function uploadCourierDoc(inputId, previewId, destino) {
    const file = document.getElementById(inputId)?.files?.[0];
    if (!file) return;
    const prev = document.getElementById(previewId);
    if (prev) prev.textContent = 'A comprimir e enviar...';
    try {
      const processed = file.type.startsWith('image/') ? await window.API.compressImageFile(file) : file;
      const fd = new FormData();
      fd.append('arquivo', processed);
      fd.append('destino', destino);
      const res = await window.API.post('/api/v1/logistics/couriers/documents/upload/', fd, { isMultipart: true });
      setDocPreview(previewId, res.url || '');
      if (res?.conformidade_perfil && window.Compliance?.renderProfileCard) {
        window.Compliance.renderProfileCard('courier-compliance-slot', res.conformidade_perfil);
      }
      window.Compliance?.refresh(true);
      window.UI.toast('Documento enviado com sucesso!', 'success');
    } catch (err) {
      if (prev) prev.textContent = `Erro: ${err.message}`;
      window.UI.toast(err.message, 'error');
    }
  }

  async function loadCourierProfile() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const me = await window.API.get('/api/v1/logistics/couriers/me/');
      const setVal = (id, val) => { const el = document.getElementById(id); if (el) el.value = val ?? ''; };

      document.getElementById('cp-status').textContent = me.status_verificacao || me.status_onboarding || 'INCOMPLETO';
      document.getElementById('cp-score').textContent = `${me.score_reputacao || '5.0'} ★`;
      document.getElementById('cp-total-trips').textContent = me.total_entregas_concluidas ?? 0;

      setVal('cp-nome', me.nome || '');
      setVal('cp-tel', me.telemovel || '');
      setVal('cp-bi', me.numero_bi || '');
      setVal('cp-nif', me.nif || '');
      setVal('cp-provincia', me.provincia || '');
      setVal('cp-municipio', me.municipio || '');
      setVal('cp-morada', me.morada_residencia || '');
      if (me.tipo_veiculo) setVal('cp-veiculo', me.tipo_veiculo);
      setVal('cp-modelo', me.marca_modelo_veiculo || '');
      setVal('cp-matricula', me.matricula_veiculo || '');
      setVal('cp-carta', me.carta_conducao || '');
      setVal('cp-carta-val', me.carta_conducao_validade || '');
      setVal('cp-seguradora', me.seguro_seguradora || '');
      setVal('cp-apolice', me.seguro_apolice || '');
      setVal('cp-seguro-val', me.seguro_validade || '');
      setVal('cp-nav', me.navegador_padrao || 'OSRM_INTEGRADO');
      setVal('cp-banco', me.banco_nome || '');
      setVal('cp-titular', me.titular_conta || '');
      setVal('cp-conta', me.numero_conta || '');
      setVal('cp-iban', me.iban || '');

      const contEl = document.getElementById('cp-contrato');
      if (contEl) contEl.checked = Boolean(me.contrato_aceite_em);

      setDocPreview('prev-bi-frente', me.bi_frente_url);
      setDocPreview('prev-bi-verso', me.bi_verso_url);
      setDocPreview('prev-selfie', me.selfie_verificacao_url);
      setDocPreview('prev-carta', me.carta_conducao_url);
      setDocPreview('prev-livrete', me.livrete_url);
      setDocPreview('prev-seguro', me.seguro_url);

      syncVehicleSection();
      if (me.conformidade_perfil && window.Compliance?.renderProfileCard) {
        window.Compliance.renderProfileCard('courier-compliance-slot', me.conformidade_perfil);
      }
    } catch (err) {
      window.UI.toast(err.message, 'warning');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadCourierProfile();

    document.getElementById('cp-veiculo')?.addEventListener('change', syncVehicleSection);
    document.getElementById('btn-copy-bi-nif')?.addEventListener('click', () => {
      const bi = document.getElementById('cp-bi')?.value.trim();
      if (bi) {
        document.getElementById('cp-nif').value = bi;
        window.UI.toast('BI copiado para o campo NIF.', 'info');
      }
    });

    document.getElementById('cp-doc-bi-frente')?.addEventListener('change', () => uploadCourierDoc('cp-doc-bi-frente', 'prev-bi-frente', 'bi_frente'));
    document.getElementById('cp-doc-bi-verso')?.addEventListener('change', () => uploadCourierDoc('cp-doc-bi-verso', 'prev-bi-verso', 'bi_verso'));
    document.getElementById('cp-doc-selfie')?.addEventListener('change', () => uploadCourierDoc('cp-doc-selfie', 'prev-selfie', 'selfie_verificacao'));
    document.getElementById('cp-doc-carta')?.addEventListener('change', () => uploadCourierDoc('cp-doc-carta', 'prev-carta', 'carta_conducao'));
    document.getElementById('cp-doc-livrete')?.addEventListener('change', () => uploadCourierDoc('cp-doc-livrete', 'prev-livrete', 'livrete'));
    document.getElementById('cp-doc-seguro')?.addEventListener('change', () => uploadCourierDoc('cp-doc-seguro', 'prev-seguro', 'seguro'));

    document.getElementById('courier-profile-form').onsubmit = async (e) => {
      e.preventDefault();
      const val = (id) => document.getElementById(id)?.value.trim() || '';
      try {
        const saved = await window.API.patch('/api/v1/logistics/couriers/me/', {
          nome: val('cp-nome'),
          numero_bi: val('cp-bi'),
          nif: val('cp-nif'),
          provincia: val('cp-provincia'),
          municipio: val('cp-municipio'),
          morada_residencia: val('cp-morada'),
          tipo_veiculo: document.getElementById('cp-veiculo').value,
          marca_modelo_veiculo: val('cp-modelo'),
          matricula_veiculo: val('cp-matricula'),
          carta_conducao: val('cp-carta'),
          carta_conducao_validade: val('cp-carta-val'),
          seguro_seguradora: val('cp-seguradora'),
          seguro_apolice: val('cp-apolice'),
          seguro_validade: val('cp-seguro-val'),
          navegador_padrao: document.getElementById('cp-nav').value,
          banco_nome: val('cp-banco'),
          titular_conta: val('cp-titular'),
          numero_conta: val('cp-conta'),
          iban: val('cp-iban'),
          aceitar_contrato: Boolean(document.getElementById('cp-contrato')?.checked),
        });
        if (saved?.conformidade_perfil && window.Compliance?.renderProfileCard) {
          window.Compliance.renderProfileCard('courier-compliance-slot', saved.conformidade_perfil);
        }
        window.Compliance?.refresh(true);
        window.UI.toast('Perfil legal de estafeta atualizado!', 'success');
        window.CourierGPS?.loadProfile?.();
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    };

    document.getElementById('btn-courier-reset-pw-link')?.addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await window.API.post('/api/v1/auth/password-reset/send-link/', {});
        window.UI.toast(res?.mensagem || 'E-mail de redefinição enviado!', 'success', 6000);
      } catch (err) {
        window.UI.toast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById('btn-courier-logout').onclick = () => window.Auth.logout('/');
  });
})();
