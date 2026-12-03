/**
 * Horários de Funcionamento de 7 Dias + Turnos Noturnos (RN-012)
 */
(() => {
  const DAYS = [
    'Segunda-feira', 'Terça-feira', 'Quarta-feira', 'Quinta-feira',
    'Sexta-feira', 'Sábado', 'Domingo',
  ];

  let schedule = DAYS.map((_, idx) => ({
    dia_semana: idx,
    aberto: idx < 6,
    hora_abertura: '09:00',
    hora_fecho: '22:00',
  }));

  async function loadHours() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const data = await window.API.get('/api/v1/partner/store/hours/');
      const list = Array.isArray(data) ? data : (data?.horarios || []);
      if (list.length > 0) {
        const byDay = new Map(list.map((h) => [Number(h.dia_semana), h]));
        schedule = DAYS.map((_, idx) => {
          const item = byDay.get(idx);
          if (!item) {
            return { dia_semana: idx, aberto: false, hora_abertura: '09:00', hora_fecho: '22:00' };
          }
          return {
            dia_semana: idx,
            aberto: item.fechado ? false : true,
            hora_abertura: String(item.hora_abertura || '09:00').slice(0, 5),
            hora_fecho: String(item.hora_fecho || '22:00').slice(0, 5),
          };
        });
      }
      renderMatrix();
    } catch (err) {
      renderMatrix();
      window.UI.toast(err.message, 'warning');
    }
  }

  function isOvernight(openStr, closeStr) {
    return Boolean(openStr && closeStr && closeStr < openStr);
  }

  function renderMatrix() {
    const host = document.getElementById('hours-matrix');
    if (!host) return;
    host.innerHTML = schedule.map((row) => {
      const overnight = row.aberto && isOvernight(row.hora_abertura, row.hora_fecho);
      return `
        <div class="card flex justify-between items-center gap-3" style="flex-wrap:wrap;padding:14px 16px;">
          <div style="min-width:155px;">
            <label class="flex items-center gap-2 font-bold" style="cursor:pointer;">
              <input type="checkbox" data-day-open="${row.dia_semana}" ${row.aberto ? 'checked' : ''} style="width:18px;height:18px;" />
              <span>${DAYS[row.dia_semana]}</span>
            </label>
          </div>
          <div class="flex items-center gap-2 ${row.aberto ? '' : 'hidden'}" data-day-times="${row.dia_semana}">
            <input type="time" class="form-control" style="width:130px;" data-open-time="${row.dia_semana}" value="${row.hora_abertura}" />
            <span class="text-xs text-muted">às</span>
            <input type="time" class="form-control" style="width:130px;" data-close-time="${row.dia_semana}" value="${row.hora_fecho}" />
            ${overnight ? '<span class="badge badge-primary">🌙 Turno Noturno (+1 dia)</span>' : ''}
          </div>
          ${row.aberto ? '' : '<span class="badge badge-neutral">Encerrado</span>'}
        </div>
      `;
    }).join('');

    host.querySelectorAll('[data-day-open]').forEach((cb) => {
      cb.onchange = () => {
        const d = Number(cb.getAttribute('data-day-open'));
        schedule[d].aberto = cb.checked;
        renderMatrix();
      };
    });
    host.querySelectorAll('[data-open-time]').forEach((inp) => {
      inp.onchange = () => {
        const d = Number(inp.getAttribute('data-open-time'));
        schedule[d].hora_abertura = inp.value;
        renderMatrix();
      };
    });
    host.querySelectorAll('[data-close-time]').forEach((inp) => {
      inp.onchange = () => {
        const d = Number(inp.getAttribute('data-close-time'));
        schedule[d].hora_fecho = inp.value;
        renderMatrix();
      };
    });
  }

  async function saveHours() {
    const abertos = schedule.filter((r) => r.aberto);
    const invalidSameTime = abertos.find((r) => !r.hora_abertura || !r.hora_fecho || r.hora_abertura === r.hora_fecho);
    if (invalidSameTime) {
      window.UI.toast(`Defina horários distintos de abertura e fecho para ${DAYS[invalidSameTime.dia_semana]}.`, 'error');
      return;
    }
    const horarios = abertos.map((r) => ({
      dia_semana: r.dia_semana,
      hora_abertura: r.hora_abertura,
      hora_fecho: r.hora_fecho,
    }));
    try {
      await window.API.put('/api/v1/partner/store/hours/', { horarios });
      window.UI.toast('Horários guardados com sucesso!', 'success');
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadHours();
    document.getElementById('btn-copy-weekdays').onclick = () => {
      const mon = schedule[0];
      for (let i = 1; i <= 4; i++) {
        schedule[i].aberto = mon.aberto;
        schedule[i].hora_abertura = mon.hora_abertura;
        schedule[i].hora_fecho = mon.hora_fecho;
      }
      renderMatrix();
      window.UI.toast('Horário de Segunda aplicado até Sexta.', 'info');
    };
    document.getElementById('btn-save-hours').onclick = saveHours;
  });
})();
