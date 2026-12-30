const $ = (id) => document.getElementById(id);
const game = $('game'), mode = $('mode'), player = $('player'), white = $('white'), black = $('black');
const seed = $('seed'), boardWrap = $('board-wrap'), boardSize = $('board-size');
const runButton = $('run'), rerunButton = $('rerun'), status = $('status');
let activeRun = null;
let lastFrame = -1;
let pollTimer = null;
let lastCompletedConfig = null;
let activeConfig = null;

async function loadModels() {
  const data = await fetch('/api/models').then((r) => r.json());
  for (const select of [player, white, black]) {
    select.replaceChildren(...data.models.map((name) => {
      const option = document.createElement('option');
      option.value = String(name ?? '');
      option.textContent = String(label(name) ?? '');
      return option;
    }));
  }
  player.value = 'jev'; white.value = 'jev'; black.value = 'microsoft';
}

function label(name) {
  return {
    jev: 'Jev', microsoft: 'Microsoft Decision 1.1', google: 'Google Decision 1',
    'clef-flash': 'Clef Flash', 'clef-large': 'Clef Large', thx: 'THX-02',
    qwen: 'Qwen local', heuristic: 'Heuristic control',
  }[name] || name;
}

function setSelectorEnabled(wrap, select, enabled) {
  wrap.hidden = false;
  wrap.classList.toggle('is-disabled', !enabled);
  select.disabled = !enabled;
}

function sameConfig(a, b) {
  return JSON.stringify(a) === JSON.stringify(b);
}

function updateActionButtons() {
  const running = Boolean(activeRun);
  const unchanged = lastCompletedConfig && sameConfig(config(), lastCompletedConfig);
  runButton.disabled = running || Boolean(unchanged);
  rerunButton.disabled = running || !unchanged;
  rerunButton.classList.toggle('rerun-ready', Boolean(unchanged && !running));
}

function syncControls() {
  const adversarial = game.value === 'chess' || game.value === 'go';
  setSelectorEnabled($('player-wrap'), player, !adversarial);
  setSelectorEnabled($('white-wrap'), white, adversarial);
  setSelectorEnabled($('black-wrap'), black, adversarial);
  boardWrap.hidden = game.value !== 'go';
  $('random').disabled = game.value === 'chess' || game.value === 'go';
  $('game-title').textContent = game.selectedOptions[0].textContent;
  updateActionButtons();
}

function config() {
  const base = { game: game.value, mode: mode.value, seed: Number(seed.value) || 1 };
  if (game.value === 'go') return { ...base, white: white.value, black: black.value, board_size: Number(boardSize.value) };
  if (game.value === 'chess') return { ...base, white: white.value, black: black.value };
  return { ...base, player: player.value };
}

function gameOverCause(final) {
  if (!final) return '';
  if (final.death_cause === 'self') return 'Hit its own body — red X marks the fatal cell';
  if (final.death_cause === 'wall') return 'Hit the wall — red X marks the edge it tried to cross';
  if (final.death_cause === 'mine') return 'Revealed a mine';
  if (final.death_cause === 'step_limit') return 'Reached the step limit';
  if (final.death_cause === 'loop_detected') return 'Loop detected — same board state repeated';
  if (final.death_cause === 'no_progress') return 'No progress — too many steps without food';
  if (final.death_cause === 'won') return 'Filled the board — you win';
  if (final.death_cause === 'shot_while_firing') return 'Shot while firing — chose to fire instead of dodge';
  if (final.death_cause === 'shot_while_moving') return 'Shot while moving — moved too late or into the bullet';
  if (final.death_cause === 'shot_while_staying') return 'Shot while staying still under a falling bullet';
  if (final.death_cause === 'aliens_landed') return 'The aliens reached the bottom row';
  if (final.death_cause === 'tick_limit') return 'Survived to the tick limit';
  if (final.death_cause === 'provider_error') return 'Provider error — no decision was returned';
  if (final.death_cause === 'timeout') return 'Decision timed out — over the hard time budget';
  if (final.termination) return String(final.termination).replaceAll('_', ' ');
  return '';
}

async function startRun() {
  activeConfig = config();
  activeRun = 'starting';
  updateActionButtons();
  $('game-over').hidden = true;
  $('game-over-cause').textContent = '';
  status.textContent = 'Starting…';
  lastFrame = -1;
  const response = await fetch('/api/runs', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(activeConfig),
  });
  const data = await response.json();
  if (!response.ok) {
    status.textContent = data.error || 'Run failed to start';
    activeRun = null;
    activeConfig = null;
    updateActionButtons();
    return;
  }
  activeRun = data.id;
  poll();
}

async function poll() {
  if (!activeRun) return;
  const data = await fetch(`/api/runs/${activeRun}`).then((r) => r.json());
  status.textContent = data.status === 'done' ? 'Complete' : data.status === 'error' ? 'Error' : 'Live run running';
  if (data.frame_url && data.frame_index !== lastFrame) {
    lastFrame = data.frame_index;
    $('board').src = `${data.frame_url}?frame=${lastFrame}`;
  }
  const latest = data.steps[data.steps.length - 1];
  $('move-label').textContent = data.steps.length ? `Decision ${data.steps.length}` : '';
  $('decision').textContent = latest
    ? `Action: ${latest.action || '(none)'} · confidence ${Number(latest.confidence).toFixed(3)} · latency ${Number(latest.latency_s).toFixed(3)}s${latest.error ? ' · ' + latest.error : ''}`
    : 'Waiting for the first decision…';
  $('current').textContent = data.final ? `Final: ${JSON.stringify(data.final)}` : `${data.steps.length} decisions captured.`;
  if (data.status === 'done' || data.status === 'error') {
    if (data.status === 'done') {
      lastCompletedConfig = activeConfig;
      $('game-over-cause').textContent = gameOverCause(data.final);
      $('game-over').hidden = false;
    }
    activeRun = null;
    activeConfig = null;
    updateActionButtons();
    if (data.replay_url) { const a = document.createElement('a'); a.href = data.replay_url; a.textContent = 'Open replay'; $('decision').append(' ', a); }
    await loadScorecard();
    return;
  }
  pollTimer = setTimeout(poll, 450);
}

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function loadScorecard() {
  const data = await fetch('/api/scorecard').then((r) => r.json());
  $('score-rows').innerHTML = data.rows.slice().reverse().map((row) => `
    <tr><td>${esc(row.game)}</td><td>${esc(row.players)}</td><td>${esc(row.mode)}</td>
    <td class="outcome">${esc(row.outcome)}${row.replay ? `<br><a href="/${esc(row.replay)}">Replay</a>` : ''}</td>
    <td>${esc(row.median_latency_s ?? '—')}</td></tr>`).join('');
}

game.addEventListener('change', syncControls);
for (const control of [game, mode, player, white, black, seed, boardSize]) {
  control.addEventListener('change', updateActionButtons);
  control.addEventListener('input', updateActionButtons);
}
$('random').addEventListener('click', () => { seed.value = Math.floor(Math.random() * 900000) + 1; updateActionButtons(); });
runButton.addEventListener('click', startRun);
rerunButton.addEventListener('click', () => {
  if (game.value === 'snake' || game.value === 'minesweeper' || game.value === 'invaders') seed.value = Math.floor(Math.random() * 900000) + 1;
  startRun();
});
$('refresh').addEventListener('click', loadScorecard);
loadModels().then(() => { syncControls(); loadScorecard(); });
