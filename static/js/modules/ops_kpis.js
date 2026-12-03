/**
 * Painel Executivo de KPIs & SLAs (GET /api/v1/admin/dashboard/kpis/?data_inicio=...&data_fim=...)
 */
(() => {
  function isoDate(d) {
    return d.toISOString().slice(0, 10);
  }

  function applyPreset(preset) {
    const end = new Date();
    const start = new Date();
    if (preset === '7d') start.setDate(end.getDate() - 6);
    else if (preset === '30d') start.setDate(end.getDate() - 29);

    document.getElementById('kpi-date-start').value = isoDate(start);
    document.getElementById('kpi-date-end').value = isoDate(end);
  }

  function pickNumber(val, keys = ['valor_centimos', 'total_centimos', 'valor', 'total', 'centimos']) {
    if (typeof val === 'number') return val;
    if (val && typeof val === 'object') {
      for (const k of keys) {
        if (val[k] !== undefined && val[k] !== null) return Number(val[k]);
      }
    }
    return 0;
  }

  function formatMetricValue(key, val) {
    if (key.includes('centimos') || key.endsWith('_cents')) {
      return window.UI.formatKwanza(val);
    }
    if (key.includes('_pct') || key.includes('percentagem')) {
      return `${val}%`;
    }
    if (val && typeof val === 'object') {
      return Object.entries(val)
        .filter(([sk]) => !sk.endsWith('_kz') && sk !== 'descricao')
        .map(([sk, sv]) => {
          const sLabel = sk.replace(/_/g, ' ');
          const sVal = (sk.includes('centimos') || sk.endsWith('_cents')) ? window.UI.formatKwanza(sv) : sv;
          return `${sLabel}: ${sVal}`;
        })
        .join(' • ');
    }
    return String(val ?? '—');
  }

  function renderKeyValueList(containerId, obj) {
    const host = document.getElementById(containerId);
    if (!host) return;
    if (!obj || typeof obj !== 'object') {
      host.innerHTML = '<div class="text-xs text-muted">Sem dados disponíveis para o período.</div>';
      return;
    }
    host.innerHTML = Object.entries(obj)
      .filter(([k]) => !k.endsWith('_kz'))
      .map(([k, v]) => {
        const label = k.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
        const formatted = formatMetricValue(k, v);
        return `
          <div class="flex justify-between items-center text-sm" style="padding:8px 0;border-bottom:1px solid var(--border);gap:12px;">
            <span class="text-muted">${window.UI.escapeHtml(label)}</span>
            <strong style="text-align:right;">${window.UI.escapeHtml(formatted)}</strong>
          </div>
        `;
      }).join('');
  }

  async function loadKpis() {
    if (!window.Auth.isAuthenticated()) return;
    const di = document.getElementById('kpi-date-start').value;
    const df = document.getElementById('kpi-date-end').value;
    if (!di || !df) return;

    try {
      const data = await window.API.get(`/api/v1/admin/dashboard/kpis/?data_inicio=${encodeURIComponent(di)}&data_fim=${encodeURIComponent(df)}`);
      const fin = data.kpis_financeiros_seccao_10 || {};
      const metas = data.metas_operacionais_seccao_8_1 || {};
      const funil = data.funil_volume_pedidos || {};

      const gmvCent = pickNumber(fin.gmv, ['gmv_centimos', 'valor_centimos', 'total_centimos', 'gmv', 'valor']);
      const aovCent = pickNumber(fin.aov, ['aov_centimos', 'valor_centimos', 'aov', 'valor']);
      const marginCent = pickNumber(fin.rentabilidade_e_contribuicao, [
        'margem_contribuicao_total_cents',
        'margem_contribuicao_centimos',
        'receita_plataforma_centimos',
        'comissao_liquida_centimos',
        'valor_centimos',
      ]);

      document.getElementById('kpi-gmv').textContent = window.UI.formatKwanza(gmvCent);
      document.getElementById('kpi-aov').textContent = window.UI.formatKwanza(aovCent);
      document.getElementById('kpi-margin').textContent = window.UI.formatKwanza(marginCent);
      const marginPct = fin.rentabilidade_e_contribuicao?.margem_contribuicao_percentagem;
      const marginPctEl = document.getElementById('kpi-margin-pct');
      if (marginPctEl) {
        marginPctEl.textContent = marginPct !== undefined ? `${marginPct}% sobre faturado` : 'Receita líquida estimada';
      }

      const slaPct = metas.pontualidade_sla_entrega?.taxa_pontualidade_pct ?? metas.pontualidade_sla_entrega?.percentagem ?? metas.pontualidade_sla_entrega?.taxa_percentagem ?? '—';
      const rejPct = metas.taxa_rejeicao_parceiros?.taxa_rejeicao_pct ?? metas.taxa_rejeicao_parceiros?.percentagem ?? metas.taxa_rejeicao_parceiros?.taxa_percentagem ?? '—';
      document.getElementById('kpi-sla').textContent = typeof slaPct === 'number' ? `${slaPct}%` : String(slaPct);
      document.getElementById('kpi-rej').textContent = `Rejeição parceiros: ${typeof rejPct === 'number' ? `${rejPct}%` : String(rejPct)}`;

      renderKeyValueList('kpi-funnel-list', funil);
      renderKeyValueList('kpi-metas-list', { ...fin.rentabilidade_e_contribuicao, ...metas });
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    applyPreset('7d');
    loadKpis();

    document.getElementById('kpi-range-preset').onchange = (e) => {
      if (e.target.value !== 'custom') {
        applyPreset(e.target.value);
        loadKpis();
      }
    };
    document.getElementById('kpi-date-start').onchange = () => {
      document.getElementById('kpi-range-preset').value = 'custom';
    };
    document.getElementById('kpi-date-end').onchange = () => {
      document.getElementById('kpi-range-preset').value = 'custom';
    };
    document.getElementById('btn-kpi-load').onclick = loadKpis;
  });
})();
