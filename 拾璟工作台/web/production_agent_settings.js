(() => {
  const open = document.getElementById('open-agent-settings');
  const dialog = document.getElementById('agent-settings-dialog');
  const form = dialog.querySelector('form');
  const status = dialog.querySelector('[role=status]');
  const save = form.querySelector('button[type=submit]');
  const fields = [...form.querySelectorAll('[data-agent-route]')];
  let revision = null;

  async function request(body) {
    const options = body ? {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
    } : {};
    const response = await fetch('/api/agent-settings', options);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || 'Agent 设置读取失败');
    return payload;
  }

  function display(result) {
    revision = result.revision;
    for (const field of fields) {
      const key=field.dataset.agentRoute;
      const route = key==='image_generation'?result.image_generation:result.routes[key];
      field.querySelector('[name=backend]').value = route?.backend || '';
      field.querySelector('[name=model]').value = route?.model || '';
      field.querySelector('[name=reasoning_effort]').value = route?.reasoning_effort || '';
    }
  }

  async function openSettings() {
    dialog.showModal();
    save.disabled = true;
    revision = null;
    status.textContent = '正在读取';
    try {
      display(await request());
      status.textContent = '';
      save.disabled = false;
    } catch (error) {
      status.textContent = error.message;
    }
  }
  open.addEventListener('click', openSettings);
  document.addEventListener('click', event => {
    if (event.target.closest('[data-open-agent-settings]')) return openSettings();
  });
  form.querySelector('[data-close-agent-settings]').addEventListener('click', () => dialog.close());

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (revision === null || save.disabled) return;
    const routes = {};
    let image_generation = null;
    for (const field of fields) {
      const backend = field.querySelector('[name=backend]').value;
      const model = field.querySelector('[name=model]').value.trim();
      const reasoning_effort = field.querySelector('[name=reasoning_effort]').value;
      if (backend && (!model || !reasoning_effort)) {
        status.textContent = '请为已选后端填写准确型号并选择推理强度。';
        return;
      }
      const selection = backend ? {backend, model, reasoning_effort} : null;
      if(field.dataset.agentRoute==='image_generation')image_generation=selection;
      else routes[field.dataset.agentRoute]=selection;
    }
    save.disabled = true;
    try {
      const saved=await request({routes, image_generation, expected_revision: revision});
      display(saved);
      if (typeof state !== 'undefined' && state) {
        state.agent_settings = saved;
        render();
      }
      status.textContent = '已保存。后续 Agent 调用使用新配置。';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      save.disabled = false;
    }
  });
})();
