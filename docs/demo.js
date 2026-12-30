'use strict';

const board = document.getElementById('workbench');
const field = name => board.querySelector(`[data-el="${name}"]`);
const action = name => board.querySelector(`[data-action="${name}"]`);
const tabs = [...board.querySelectorAll('[data-tab]')];
const reviewActions = board.querySelector('.decision-actions');
const next = action('next');

// Reviewing a proposal changes the decision, not the last session's response.
let decision;
let session;
let queriedAfterReview;

function show(view) {
  board.dataset.view = view;
  for (const tab of tabs) {
    const selected = tab.dataset.tab === view;
    tab.setAttribute('aria-selected', String(selected));
    tab.tabIndex = selected ? 0 : -1;
    document.getElementById(tab.getAttribute('aria-controls')).hidden = !selected;
  }
  const history = view === 'history';
  reviewActions.hidden = history || decision !== 'pending';
  next.hidden = !reviewActions.hidden;
  next.textContent = history ? '返回提议' : queriedAfterReview ? '查看版本历史' : '开新会话查询';
}

function query() {
  const version = decision === 'approved' ? '20' : '19';
  queriedAfterReview = decision !== 'pending';
  board.dataset.needsRequery = 'false';
  board.dataset.queryVersion = version;
  field('session-label').textContent = `会话 #${++session}`;
  field('query-id').textContent = '#' + version;
  field('query-badge').textContent = '现行方案';
  field('query-note').textContent = {
    pending: session === 1 ? '提议还在待审，当前使用 #19。' : `会话 #${session} 仍查到 #19，提议尚未生效。`,
    approved: '已查到 #20，发布前先检查地图瓦片。',
    rejected: '提议已拒绝，发布流程仍是 #19。'
  }[decision];
  show('review');
}

function review(result) {
  if (decision !== 'pending') return;
  decision = result;
  const approved = result === 'approved';
  const label = approved ? '已通过' : '已拒绝';
  board.dataset.reviewState = result;
  field('review-status').textContent = label;
  field('mcp-proposal-status').textContent = label;
  field('review-feedback').textContent = approved ? '#20 已生效，#19 已归入历史。' : '#20 未生效，继续使用 #19。';
  field('query-note').textContent = approved ? '这是审核前的结果。开新会话查一下新版。' : '提议已拒绝，现行方案没有变化。';
  if (approved) {
    board.dataset.needsRequery = 'true';
    field('query-badge').textContent = '上次查询';
    field('history-count').textContent = '2 个版本';
    field('history-status-19').textContent = '已替代';
    board.querySelector('[data-history-item="20"]').hidden = false;
  }
  show('review');
  next.focus({preventScroll: true});
}

function reset() {
  decision = 'pending';
  session = 0;
  board.dataset.reviewState = decision;
  field('review-status').textContent = '待审核';
  field('mcp-proposal-status').textContent = '待网页审核';
  field('review-feedback').textContent = '';
  field('history-count').textContent = '1 个版本';
  field('history-status-19').textContent = '现行';
  board.querySelector('[data-history-item="20"]').hidden = true;
  query();
}

function openTab(tab) {
  show(tab.dataset.tab);
  tab.focus({preventScroll: true});
  board.querySelector('.pane-web').scrollIntoView({block: 'nearest'});
}

for (const tab of tabs) {
  tab.onclick = () => show(tab.dataset.tab);
  tab.onkeydown = event => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const other = tabs.find(item => item !== tab);
    openTab(event.key === 'Home' ? tabs[0] : event.key === 'End' ? tabs[1] : other);
  };
}

action('approve').onclick = () => review('approved');
action('reject').onclick = () => review('rejected');
action('history').onclick = () => openTab(tabs[1]);
action('requery').onclick = query;
action('reset').onclick = reset;
next.onclick = () => {
  if (board.dataset.view === 'history') openTab(tabs[0]);
  else if (queriedAfterReview) openTab(tabs[1]);
  else {
    query();
    action('requery').focus({preventScroll: true});
    board.querySelector('.pane-mcp').scrollIntoView({block: 'nearest'});
  }
};
reset();
