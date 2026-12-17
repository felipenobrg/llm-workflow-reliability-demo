const list = document.querySelector('#scenarios');
const status = document.querySelector('#run-status');
const trace = document.querySelector('#trace');
let definitions = [];

function text(tag, value, className) {
  const element = document.createElement(tag);
  element.textContent = value;
  if (className) element.className = className;
  return element;
}

async function run(definition) {
  document.querySelector('#scenario-title').textContent = definition.name;
  document.querySelector('#scenario-description').textContent = definition.description;
  document.querySelector('#error').hidden = true;
  document.querySelector('#outcome').hidden = true;
  trace.replaceChildren(text('li', 'Executing the isolated fixture…', 'empty'));
  status.textContent = 'Running';
  for (const button of list.querySelectorAll('button')) {
    button.disabled = true;
    button.setAttribute('aria-pressed', String(button.dataset.id === definition.id));
  }
  try {
    const response = await fetch(`/api/scenarios/${encodeURIComponent(definition.id)}/run`, {method: 'POST'});
    if (!response.ok) throw new Error('The scenario could not run. Please try again.');
    const result = await response.json();
    trace.replaceChildren();
    result.steps.forEach((step, index) => {
      const li = text('li', '', 'step');
      li.append(text('span', String(index + 1).padStart(2, '0'), 'step-index'));
      const detail = text('div', '');
      detail.append(text('p', step.title, 'step-title'));
      const action = step.proposal.tool || 'trusted_confirmation';
      const output = step.response.error || step.response.status || 'confirmation_recorded';
      detail.append(text('p', `${step.identity} → ${action} → ${output}${step.response.replayed ? ' · replayed' : ''}`, 'step-detail'));
      li.append(detail, text('span', String(step.http_status), step.http_status >= 400 || step.http_status === 202 ? 'http blocked' : 'http'));
      trace.append(li);
    });
    document.querySelector('#orders').textContent = result.state.orders.length;
    document.querySelector('#attempts').textContent = result.state.simulated_gateway_attempts;
    document.querySelector('#handoffs').textContent = result.state.handoffs.length;
    document.querySelector('#cart-status').textContent = result.state.cart.status;
    const passed = result.checks.filter(c => c.passed).length;
    document.querySelector('#checks').textContent = `${passed}/${result.checks.length} deterministic checks passed · ${result.live_model_calls} live model calls`;
    document.querySelector('#outcome').hidden = false;
    status.textContent = result.passed ? 'Checks passed' : 'Check failed';
    trace.scrollTop = 0;
  } catch (error) {
    trace.replaceChildren(text('li', 'No result was recorded.', 'empty'));
    document.querySelector('#error').textContent = error.message;
    document.querySelector('#error').hidden = false;
    status.textContent = 'Could not run';
  } finally {
    for (const button of list.querySelectorAll('button')) button.disabled = false;
  }
}

async function start() {
  try {
    const response = await fetch('/api/scenarios');
    if (!response.ok) throw new Error();
    definitions = await response.json();
    for (const definition of definitions) {
      const button = text('button', definition.name, 'scenario');
      button.type = 'button';
      button.dataset.id = definition.id;
      button.setAttribute('aria-pressed', 'false');
      button.addEventListener('click', () => run(definition));
      list.append(button);
    }
  } catch {
    list.append(text('p', 'Scenarios could not load. Reload this page to try again.'));
  }
}
start();
