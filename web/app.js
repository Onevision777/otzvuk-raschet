/* Отзвук · Расчёт: общение с Python через pywebview js_api и рендер интерфейса. */

const $ = (id) => document.getElementById(id);

let snapshot = null;
let booted = false;
let renderedPriceKey = null;
let minutesTimer = null;
let minutesSeq = 0;
let toastTimer = null;

function api() {
  return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
}

function errorText(error) {
  if (error && error.message) return error.message;
  return String(error || 'Неизвестная ошибка');
}

async function callApi(name, ...args) {
  const bridge = api();
  if (!bridge) {
    showToast('Мост Python пока не готов', 'error');
    return null;
  }
  try {
    const result = await bridge[name](...args);
    if (!result || result.ok === false) {
      showToast(result && result.error ? result.error : 'Ошибка запроса к Python', 'error');
      return null;
    }
    return result;
  } catch (error) {
    showToast(errorText(error), 'error');
    return null;
  }
}

function applySnapshot(data) {
  if (!data) return;
  snapshot = data;
  render();
}

function create(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function priceKey(price) {
  return price ? `${price.source}|${price.loadedAt}` : 'none';
}

function durationHint(minutes) {
  if (minutes <= 14) return 'Короткий ролик';
  if (minutes <= 45) return 'Стандартный ролик';
  if (minutes <= 90) return 'Длинный формат';
  return 'Марафон';
}

function sliderProgress(minutes) {
  return `${((minutes - 1) / 179) * 100}%`;
}

/* --- Рендер -------------------------------------------------------------- */

function render() {
  if (!snapshot) return;
  const { price, calculation, state } = snapshot;

  renderBadge(price, state);
  renderDataPanel(price, state);
  renderBase(price, state);
  renderDuration(state);
  renderTheme(price, state);
  renderOptions(price, state);
  renderUrgency(price, state);
  renderSummary(calculation, state);

  $('footerStatus').textContent = state.statusText || '—';
}

function renderBadge(price, state) {
  const badge = $('priceBadge');
  const label = $('priceBadgeText');
  let kind = 'muted';
  let text = 'Прайс не загружен';

  if (state.statusKind === 'err' || state.statusKind === 'warn') {
    kind = state.statusKind;
    text = state.statusText;
  } else if (price) {
    kind = 'ok';
    text = `Прайс загружен · ${price.count} позиций`;
  }

  badge.className = `badge badge--${kind}`;
  label.textContent = text;
}

function renderDataPanel(price, state) {
  $('priceSource').textContent = price
    ? `Источник: ${price.source}${price.isTemp ? ' (временный файл)' : ''}`
    : 'Источник: —';
  $('priceTime').textContent = price ? `Обновлено: ${price.loadedAt}` : 'Обновлено: —';

  const linkInput = $('yandexLink');
  if (document.activeElement !== linkInput && state.yandexLink && linkInput.value !== state.yandexLink) {
    linkInput.value = state.yandexLink;
  }
}

function renderBase(price, state) {
  const grid = $('baseOptions');
  const key = priceKey(price);

  if (renderedPriceKey !== key) {
    grid.textContent = '';
    (price ? price.base : []).forEach((item) => {
      const card = create('button', 'tariff-card');
      card.type = 'button';
      card.dataset.baseId = item.id;
      card.setAttribute('role', 'radio');
      card.setAttribute('aria-checked', 'false');
      card.appendChild(create('span', 'tariff-radio'));
      card.appendChild(create('div', 'tariff-name', item.name));
      card.appendChild(create('div', 'tariff-desc', item.description));
      const priceNode = create('div', 'tariff-price tabular', item.priceLabel);
      priceNode.appendChild(create('small', '', '/мин'));
      card.appendChild(priceNode);
      grid.appendChild(card);
    });

    if (!price || !price.base.length) {
      grid.appendChild(create('div', 'field-help', 'В прайсе нет базовых тарифов.'));
    }
  }

  grid.querySelectorAll('[data-base-id]').forEach((card) => {
    const active = card.dataset.baseId === state.baseId;
    card.classList.toggle('is-active', active);
    card.setAttribute('aria-checked', active ? 'true' : 'false');
  });
}

function renderDuration(state) {
  const minutes = Math.max(1, Math.min(180, Number(state.minutes) || 30));
  const slider = $('minutesSlider');
  const input = $('minutesInput');

  slider.value = String(minutes);
  slider.style.setProperty('--progress', sliderProgress(minutes));
  if (document.activeElement !== input) input.value = String(minutes);
  $('durationHint').textContent = durationHint(minutes);

  document.querySelectorAll('#presetChips [data-minutes]').forEach((chip) => {
    chip.classList.toggle('is-active', Number(chip.dataset.minutes) === minutes);
  });
}

function renderTheme(price, state) {
  const select = $('themeSelect');
  const menu = $('themeMenu');
  const key = priceKey(price);

  if (renderedPriceKey !== key) {
    menu.textContent = '';
    (price ? price.themes : []).forEach((item) => {
      const option = create('div', 'select-option');
      option.dataset.themeId = item.id;
      option.setAttribute('role', 'option');
      option.appendChild(create('span', '', item.name));
      option.appendChild(create('span', 'select-option-factor', item.factorLabel));
      menu.appendChild(option);
    });
    if (!price || !price.themes.length) {
      menu.appendChild(create('div', 'field-help', 'Тематики не найдены'));
    }
  }

  const themes = price ? price.themes : [];
  const selected = themes.find((item) => item.id === state.themeId);
  $('themeValue').textContent = selected ? selected.name : '—';
  $('themeDescription').textContent = selected && selected.description ? selected.description : '';

  menu.querySelectorAll('[data-theme-id]').forEach((option) => {
    option.classList.toggle('is-selected', option.dataset.themeId === state.themeId);
    option.setAttribute('aria-selected', option.dataset.themeId === state.themeId ? 'true' : 'false');
  });
}

function renderOptions(price, state) {
  const list = $('optionList');
  const key = priceKey(price);

  if (renderedPriceKey !== key) {
    list.textContent = '';
    (price ? price.options : []).forEach((item) => {
      const row = create('div', 'option-row');
      const copy = create('div', 'option-copy');
      copy.appendChild(create('div', 'option-name', item.name));
      copy.appendChild(create('div', 'option-desc', item.description));
      row.appendChild(copy);
      row.appendChild(create('div', 'option-price tabular', item.priceLabel));
      const toggle = create('button', 'switch');
      toggle.type = 'button';
      toggle.setAttribute('role', 'switch');
      toggle.setAttribute('aria-checked', 'false');
      toggle.dataset.optionId = item.id;
      toggle.appendChild(create('span', 'switch-knob'));
      row.appendChild(toggle);
      list.appendChild(row);
    });

    if (!price || !price.options.length) {
      list.appendChild(create('div', 'field-help', 'В прайсе нет дополнительных опций.'));
    }
  }

  list.querySelectorAll('[data-option-id]').forEach((toggle) => {
    const checked = Boolean(state.options && state.options[toggle.dataset.optionId]);
    toggle.setAttribute('aria-checked', checked ? 'true' : 'false');
  });
}

function renderUrgency(price, state) {
  const row = $('urgencyRow');
  const key = priceKey(price);

  if (renderedPriceKey !== key) {
    row.textContent = '';
    const copy = create('div', 'option-copy');
    copy.appendChild(create('div', 'option-name', 'Срочное выполнение'));
    copy.appendChild(create('div', 'option-desc',
      price ? price.urgency.description : 'Приоритетная обработка заказа'));
    row.appendChild(copy);
    row.appendChild(create('span', 'urgent-badge tabular', price ? price.urgency.label : '+30%'));
    const toggle = create('button', 'switch');
    toggle.type = 'button';
    toggle.setAttribute('role', 'switch');
    toggle.setAttribute('aria-checked', 'false');
    toggle.dataset.urgency = 'true';
    toggle.appendChild(create('span', 'switch-knob'));
    row.appendChild(toggle);
  }

  const toggle = row.querySelector('[data-urgency]');
  if (toggle) toggle.setAttribute('aria-checked', state.urgency ? 'true' : 'false');
}

function renderSummary(calculation, state) {
  if (!calculation) {
    $('totalValue').textContent = '—';
    $('avgValue').textContent = '—';
    $('breakdown').textContent = '';
    $('formulaText').textContent = 'Загрузите прайс, чтобы увидеть расчёт.';
    return;
  }

  $('totalValue').textContent = calculation.total;
  $('avgValue').textContent = calculation.avg;
  $('formulaText').textContent = calculation.formula;

  const breakdown = $('breakdown');
  breakdown.textContent = '';
  calculation.breakdown.forEach((row, index) => {
    const line = create('div', 'breakdown-row');
    if (index === 0) line.classList.add('is-positive');
    if (index === 3 && state.urgency) line.classList.add('is-positive');
    if (index === 3 && !state.urgency) line.classList.add('is-muted');
    if (index === 4) line.classList.add('is-muted');

    const copy = create('div');
    copy.appendChild(create('div', 'breakdown-label', row.label));
    copy.appendChild(create('div', 'breakdown-hint', row.hint));
    line.appendChild(copy);
    line.appendChild(create('div', 'breakdown-value tabular', row.value));
    breakdown.appendChild(line);
  });

  renderedPriceKey = priceKey(snapshot.price);
}

/* --- Взаимодействие ------------------------------------------------------ */

function closeThemeMenu() {
  $('themeSelect').classList.remove('is-open');
  $('themeSelect').setAttribute('aria-expanded', 'false');
}

function toggleDataPanel() {
  const panel = $('dataPanel');
  const button = $('toggleDataPanel');
  const open = panel.hasAttribute('hidden');
  if (open) {
    panel.removeAttribute('hidden');
    panel.setAttribute('aria-hidden', 'false');
  } else {
    panel.setAttribute('hidden', '');
    panel.setAttribute('aria-hidden', 'true');
  }
  button.setAttribute('aria-expanded', open ? 'true' : 'false');
}

function requestMinutes(raw, debounce) {
  const minutes = Math.max(1, Math.min(180, Math.round(Number(String(raw).replace(',', '.')) || 30)));
  const slider = $('minutesSlider');
  slider.value = String(minutes);
  slider.style.setProperty('--progress', sliderProgress(minutes));
  $('durationHint').textContent = durationHint(minutes);
  if (document.activeElement !== $('minutesInput')) $('minutesInput').value = String(minutes);
  document.querySelectorAll('#presetChips [data-minutes]').forEach((chip) => {
    chip.classList.toggle('is-active', Number(chip.dataset.minutes) === minutes);
  });

  const seq = ++minutesSeq;
  const run = async () => {
    if (seq !== minutesSeq) return;
    const result = await callApi('set_minutes', minutes);
    if (seq === minutesSeq && result) applySnapshot(result.data);
  };

  clearTimeout(minutesTimer);
  if (debounce) minutesTimer = setTimeout(run, 45);
  else run();
}

async function applyCall(promise, successText) {
  const result = await promise;
  if (result) {
    applySnapshot(result.data);
    if (successText) showToast(successText, 'success');
  }
}

async function onPickFile() {
  const result = await callApi('open_price_dialog');
  if (result) applySnapshot(result.data);
}

async function onLoadLocal() {
  const raw = $('localPath').value.trim() || 'price_dubbing_public.xlsx';
  await applyCall(callApi('load_price_path', raw), 'Прайс загружен');
}

async function onUpdatePrice() {
  const link = $('yandexLink').value.trim();
  if (!link) {
    showToast('Вставьте публичную ссылку на Яндекс.Диск', 'error');
    $('yandexLink').focus();
    return;
  }
  const button = $('updatePrice');
  const original = button.textContent;
  button.disabled = true;
  button.textContent = 'Обновляем…';
  await applyCall(callApi('update_price', link), 'Прайс обновлён с Яндекс.Диска');
  button.disabled = false;
  button.textContent = original;
}

async function onExport() {
  const result = await callApi('export_estimate');
  if (result && result.path) showToast('Расчёт сохранён', 'success', result.path);
}

function showToast(title, kind, path) {
  const toast = $('toast');
  toast.textContent = '';
  toast.className = 'toast';
  toast.classList.add('is-visible');
  if (kind === 'error') toast.classList.add('is-error');
  if (kind === 'success') toast.classList.add('is-success');
  toast.appendChild(create('div', 'toast-title', title));
  if (path) toast.appendChild(create('div', 'toast-path', path));

  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove('is-visible'), 5000);
}

function bindEvents() {
  $('toggleDataPanel').addEventListener('click', toggleDataPanel);
  $('pickFile').addEventListener('click', onPickFile);
  $('loadLocal').addEventListener('click', onLoadLocal);
  $('updatePrice').addEventListener('click', onUpdatePrice);

  $('localPath').addEventListener('keydown', (event) => {
    if (event.key === 'Enter') onLoadLocal();
  });
  $('yandexLink').addEventListener('keydown', (event) => {
    if (event.key === 'Enter') onUpdatePrice();
  });

  $('baseOptions').addEventListener('click', (event) => {
    const card = event.target.closest('[data-base-id]');
    if (card) applyCall(callApi('set_base', card.dataset.baseId));
  });

  $('minutesSlider').addEventListener('input', (event) => requestMinutes(event.target.value, true));
  $('minutesSlider').addEventListener('change', (event) => requestMinutes(event.target.value, false));
  $('minutesInput').addEventListener('input', (event) => {
    if (event.target.value !== '') requestMinutes(event.target.value, true);
  });
  $('minutesInput').addEventListener('change', (event) => requestMinutes(event.target.value, false));

  $('presetChips').addEventListener('click', (event) => {
    const chip = event.target.closest('[data-minutes]');
    if (chip) requestMinutes(chip.dataset.minutes, false);
  });

  $('themeSelect').addEventListener('click', (event) => {
    const option = event.target.closest('[data-theme-id]');
    if (option) {
      closeThemeMenu();
      applyCall(callApi('set_theme', option.dataset.themeId));
      return;
    }
    const open = !$('themeSelect').classList.contains('is-open');
    $('themeSelect').classList.toggle('is-open', open);
    $('themeSelect').setAttribute('aria-expanded', open ? 'true' : 'false');
  });

  $('themeSelect').addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeThemeMenu();
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      const open = !$('themeSelect').classList.contains('is-open');
      $('themeSelect').classList.toggle('is-open', open);
      $('themeSelect').setAttribute('aria-expanded', open ? 'true' : 'false');
    }
  });

  document.addEventListener('click', (event) => {
    if (!$('themeSelect').contains(event.target)) closeThemeMenu();
  });

  $('optionList').addEventListener('click', (event) => {
    const toggle = event.target.closest('[data-option-id]');
    if (!toggle) return;
    const enabled = toggle.getAttribute('aria-checked') !== 'true';
    applyCall(callApi('set_option', toggle.dataset.optionId, enabled));
  });

  $('urgencyRow').addEventListener('click', (event) => {
    const toggle = event.target.closest('[data-urgency]');
    if (!toggle) return;
    const enabled = toggle.getAttribute('aria-checked') !== 'true';
    applyCall(callApi('set_urgency', enabled));
  });

  $('resetBtn').addEventListener('click', async () => {
    await applyCall(callApi('reset_params'), 'Параметры заказа сброшены');
  });

  $('exportBtn').addEventListener('click', onExport);
}

async function boot() {
  if (booted) return;
  booted = true;
  const result = await callApi('bootstrap');
  if (result) applySnapshot(result.data);
}

function waitForBridge(attempts) {
  if (api()) {
    boot();
    return;
  }
  if (attempts > 0) setTimeout(() => waitForBridge(attempts - 1), 100);
  else showToast('Мост Python не готов. Запустите приложение через запуск.bat', 'error');
}

bindEvents();
window.addEventListener('pywebviewready', boot);
waitForBridge(100);
