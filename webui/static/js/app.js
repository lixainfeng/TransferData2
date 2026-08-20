/**
 * TransferData2 Web UI — Frontend Logic
 *
 * Manages 4 tab editors, Handsontable for schedules, preview modal, SSE log streaming.
 */

// ============================================================
// Global State
// ============================================================
const STATE = {
  publicInfo: {},
  dataSources: [],
  taskSchedules: [],
  taskScripts: [],
  editingDsIdx: -1,
  editingScriptIdx: -1,
};

// ============================================================
// Type Registries — 从后端 API 加载，支持前端面板管理
// ============================================================

/** 运行时注册表缓存（由 initTypeRegistries() 异步加载） */
let DS_TYPES = {};
let SCRIPT_FORMATS = {};

/** Tab 4: 任务格式 → content JSON 构建器（前端专用，不可序列化）
 *  新增格式时在此加一个同名函数
 */
const __SCRIPT_BUILDERS = {
  data_sync(entry) {
    return { mappings: entry.mappings || entry.fields || [] };
  },
  sql(entry) {
    return { sqlText: entry.sqlText || '', taskParams: entry.taskParams || '' };
  },
  virtual_node() {
    return {};
  },
};


// ---- 辅助函数 ----
function dsTypeLabel(type) {
  const t = DS_TYPES[String(type)];
  return t ? t.label : `Type-${type}`;
}

function dsTypeOptionsHTML() {
  return Object.entries(DS_TYPES)
    .map(([id, t]) => `<option value="${id}">${t.label}</option>`)
    .join('');
}

function dsTypeButtonsHTML() {
  return Object.entries(DS_TYPES)
    .map(([id, t]) => `<button class="btn btn-outline btn-xs" onclick="applyDsTemplate(${id})">${t.label} 模板</button>`)
    .join('');
}

function scriptFormatOptionsHTML() {
  return Object.entries(SCRIPT_FORMATS)
    .map(([v, f]) => `<option value="${v}">${f.label}</option>`)
    .join('');
}

function scriptFormatLabel(fmt) {
  const f = SCRIPT_FORMATS[fmt];
  return f ? f.label : fmt;
}

let hotInstance = null;         // Handsontable instance
let previewMode = null;         // 'generate' | 'run' — what to do after preview confirm

// ============================================================
// Init Type Registries
// ============================================================
async function initTypeRegistries() {
  try {
    const res = await fetch('/api/registry');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const registry = await res.json();
    DS_TYPES = registry.ds_types || {};
    SCRIPT_FORMATS = registry.script_formats || {};
  } catch (e) {
    console.warn('加载类型注册表失败，使用默认值:', e);
    // 使用内联默认值作为后备
    DS_TYPES = {
      '1':  { label: 'MySQL',      template: { dataSourceName: '', dataSourceType: 1,  sourceIds: 1, dtCenterSourceId: 1, jdbc: 'jdbc:mysql://HOST:3306/DB', username: 'root', password: '' }},
      '2':  { label: 'Oracle',     template: { dataSourceName: '', dataSourceType: 2,  sourceIds: 1, dtCenterSourceId: 1, jdbc: 'jdbc:oracle:thin:@//HOST:1521/SERVICE', username: 'system', password: '' }},
      '3':  { label: 'SQLServer',  template: { dataSourceName: '', dataSourceType: 3,  sourceIds: 1, dtCenterSourceId: 1, jdbc: 'jdbc:sqlserver://HOST:1433;DatabaseName=DB', username: 'sa', password: '' }},
      '4':  { label: 'PostgreSQL', template: { dataSourceName: '', dataSourceType: 4,  sourceIds: 1, dtCenterSourceId: 1, jdbc: 'jdbc:postgresql://HOST:5432/DB', username: 'postgres', password: '' }},
      '21': { label: 'GaussDB',    template: { dataSourceName: '', dataSourceType: 21, sourceIds: 1, dtCenterSourceId: 1, jdbc: 'jdbc:postgresql://HOST:PORT/postgres', username: 'postgres', password: '' }},
      '25': { label: 'ClickHouse', template: { dataSourceName: '', dataSourceType: 25, sourceIds: 1, dtCenterSourceId: 1, jdbc: 'jdbc:clickhouse://HOST:8123/DB', username: 'default', password: '' }},
      '45': { label: 'HDFS / Hive',template: { dataSourceName: '', dataSourceType: 45, sourceIds: 1, dtCenterSourceId: 1, jdbc: 'jdbc:hive2://HOST:10000/DB', defaultFS: 'hdfs://ns1', hadoopConfig: '{}', path: '/user/hive/warehouse', fileType: 'orc' }},
      '118':{ label: 'StarRocks',  template: { dataSourceName: '', dataSourceType: 118, sourceIds: 1, dtCenterSourceId: 1, jdbc: 'jdbc:mysql:loadbalance://HOST:PORT', username: 'root', password: '', feNodes: ['HOST:PORT'], database: 'DB', url: '' }},
      '119':{ label: 'Doris',      template: { dataSourceName: '', dataSourceType: 119, sourceIds: 1, dtCenterSourceId: 1, jdbc: 'jdbc:mysql://HOST:PORT', username: 'root', password: '', feNodes: ['HOST:PORT'], database: 'DB' }},
    };
    SCRIPT_FORMATS = {
      data_sync:    { label: '数据同步', sections: ['script-datasync-section'] },
      virtual_node: { label: '虚节点',   sections: ['script-virtual-section'] },
      sql:          { label: 'SQL 任务', sections: ['script-sql-section'] },
      SparkSql:     { label: 'SparkSql', sections: ['script-sql-section'] },
      HiveSql:      { label: 'HiveSql',  sections: ['script-sql-section'] },
      Python:       { label: 'Python',   sections: ['script-sql-section'] },
      Shell:        { label: 'Shell',    sections: ['script-sql-section'] },
      FlinkSql:     { label: 'FlinkSql', sections: ['script-sql-section'] },
      MySQL:        { label: 'MySQL',    sections: ['script-sql-section'] },
    };
  }

  // 刷新所有 UI 元素
  refreshDsTypeUI();
  refreshScriptFormatUI();
  renderDsTypeRegistry();
  renderScriptFormatRegistry();
}

function refreshDsTypeUI() {
  const dsTypeSelect = document.getElementById('ds-type');
  if (dsTypeSelect) dsTypeSelect.innerHTML = dsTypeOptionsHTML();

  const dsBtns = document.getElementById('ds-template-btns');
  if (dsBtns) {
    dsBtns.innerHTML = dsTypeButtonsHTML() + '<button class="btn btn-outline btn-xs" onclick="autoFetchDsContent()" id="btn-auto-fetch-ds">获取 JSON</button>';
  }
}

function refreshScriptFormatUI() {
  const fmtSelect = document.getElementById('script-format');
  if (fmtSelect) fmtSelect.innerHTML = scriptFormatOptionsHTML();
}

// ============================================================
// Registry Panel Renderers
// ============================================================

function renderDsTypeRegistry() {
  const container = document.getElementById('ds-type-registry-table');
  if (!container) return;

  const entries = Object.entries(DS_TYPES);
  if (!entries.length) {
    container.innerHTML = '<tr><td colspan="4" style="color:#64748b;text-align:center;padding:20px">暂无数据源类型，请添加</td></tr>';
    return;
  }

  container.innerHTML = entries.map(([id, t]) => {
    const tplPreview = JSON.stringify(t.template || {}, null, 0).substring(0, 60);
    return `<tr>
      <td><code>${escHtml(id)}</code></td>
      <td>${escHtml(t.label)}</td>
      <td><span class="reg-tpl-preview" title="${escHtml(JSON.stringify(t.template || {}, null, 2))}">${escHtml(tplPreview)}...</span></td>
      <td class="reg-actions">
        <button class="btn btn-outline btn-xs" onclick="editDsType('${escHtml(id)}')">编辑</button>
        <button class="btn btn-outline btn-xs btn-danger" onclick="deleteDsType('${escHtml(id)}')">删除</button>
      </td>
    </tr>`;
  }).join('');

  // 更新计数
  const badge = document.getElementById('ds-reg-count');
  if (badge) badge.textContent = `${entries.length} 种类型`;
}

function renderScriptFormatRegistry() {
  const container = document.getElementById('script-format-registry-table');
  if (!container) return;

  const entries = Object.entries(SCRIPT_FORMATS);
  if (!entries.length) {
    container.innerHTML = '<tr><td colspan="4" style="color:#64748b;text-align:center;padding:20px">暂无任务格式，请添加</td></tr>';
    return;
  }

  container.innerHTML = entries.map(([id, f]) => {
    const secs = (f.sections || []).join(', ');
    return `<tr>
      <td><code>${escHtml(id)}</code></td>
      <td>${escHtml(f.label)}</td>
      <td><code>${escHtml(secs || '(无)')}</code></td>
      <td class="reg-actions">
        <button class="btn btn-outline btn-xs" onclick="editScriptFormat('${escHtml(id)}')">编辑</button>
        <button class="btn btn-outline btn-xs btn-danger" onclick="deleteScriptFormat('${escHtml(id)}')">删除</button>
      </td>
    </tr>`;
  }).join('');

  // 更新计数
  const badge = document.getElementById('fmt-reg-count');
  if (badge) badge.textContent = `${entries.length} 种格式`;
}

// ============================================================
// Registry CRUD Actions
// ============================================================

let editingDsId = null;   // 正在编辑的数据源类型 ID（null = 新增模式）
let editingFmtId = null;  // 正在编辑的任务格式 ID

async function addDsType() {
  const idEl = document.getElementById('reg-ds-id');
  const labelEl = document.getElementById('reg-ds-label');
  const tplEl = document.getElementById('reg-ds-template');

  const id = idEl.value.trim();
  const label = labelEl.value.trim();
  let template = {};

  if (!label) { showToast('名称不能为空', 'error'); return; }

  try { template = tplEl.value.trim() ? JSON.parse(tplEl.value) : {}; }
  catch (e) { showToast('模板 JSON 格式错误: ' + e.message, 'error'); return; }

  try {
    let res, data;
    if (editingDsId !== null) {
      // 编辑模式：PUT
      res = await fetch(`/api/registry/ds-types/${encodeURIComponent(editingDsId)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label, template }),
      });
      data = await res.json();
      if (!res.ok) { showToast(data.error || '更新失败', 'error'); return; }
      showToast(`已更新数据源类型: ${label}`, 'success');
    } else {
      // 新增模式：POST
      if (!id) { showToast('类型 ID 不能为空', 'error'); return; }
      if (isNaN(parseInt(id))) { showToast('类型 ID 必须是数字', 'error'); return; }
      res = await fetch('/api/registry/ds-types', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: parseInt(id), label, template }),
      });
      data = await res.json();
      if (!res.ok) { showToast(data.error || '添加失败', 'error'); return; }
      showToast(`已添加数据源类型: ${label}`, 'success');
    }

    resetDsForm();
    await initTypeRegistries();
  } catch (e) {
    showToast('操作失败: ' + e.message, 'error');
  }
}

function editDsType(typeId) {
  const dt = DS_TYPES[String(typeId)];
  if (!dt) return;

  editingDsId = typeId;
  document.getElementById('reg-ds-id').value = typeId;
  document.getElementById('reg-ds-id').disabled = true; // 编辑时 ID 不可改
  document.getElementById('reg-ds-label').value = dt.label;
  document.getElementById('reg-ds-template').value = JSON.stringify(dt.template || {}, null, 2);

  updateDsFormButton();
}

function resetDsForm() {
  editingDsId = null;
  document.getElementById('reg-ds-id').value = '';
  document.getElementById('reg-ds-id').disabled = false;
  document.getElementById('reg-ds-label').value = '';
  document.getElementById('reg-ds-template').value = '';
  updateDsFormButton();
}

function updateDsFormButton() {
  const btn = document.querySelector('#ds-registry-panel .reg-add-row .btn');
  const cancelEl = document.getElementById('reg-ds-cancel');
  if (editingDsId !== null) {
    if (btn) btn.textContent = '更新';
    if (cancelEl) cancelEl.style.display = 'inline-block';
  } else {
    if (btn) btn.textContent = '添加';
    if (cancelEl) cancelEl.style.display = 'none';
  }
}

async function deleteDsType(typeId) {
  if (!confirm(`确定要删除数据源类型 ${typeId} (${DS_TYPES[String(typeId)]?.label || ''})？\n\n此操作将同时从注册表中移除该类型，已在使用的数据源不受影响。`)) return;

  try {
    const res = await fetch(`/api/registry/ds-types/${encodeURIComponent(typeId)}`, { method: 'DELETE' });
    const data = await res.json();
    if (!res.ok) { showToast(data.error || '删除失败', 'error'); return; }

    if (editingDsId === typeId) resetDsForm();
    await initTypeRegistries();
    showToast(data.message, 'success');
  } catch (e) {
    showToast('删除失败: ' + e.message, 'error');
  }
}

async function addScriptFormat() {
  const idEl = document.getElementById('reg-fmt-id');
  const labelEl = document.getElementById('reg-fmt-label');
  const secsEl = document.getElementById('reg-fmt-sections');

  const id = idEl.value.trim();
  const label = labelEl.value.trim();
  const sections = secsEl.value.split(',').map(s => s.trim()).filter(Boolean);

  if (!label) { showToast('名称不能为空', 'error'); return; }

  try {
    let res, data;
    if (editingFmtId !== null) {
      // 编辑模式：PUT
      res = await fetch(`/api/registry/script-formats/${encodeURIComponent(editingFmtId)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label, sections }),
      });
      data = await res.json();
      if (!res.ok) { showToast(data.error || '更新失败', 'error'); return; }
      showToast(`已更新任务格式: ${label}`, 'success');
    } else {
      // 新增模式：POST
      if (!id) { showToast('格式 ID 不能为空', 'error'); return; }
      if (!sections.length) { showToast('至少需要一个分区 ID（逗号分隔）', 'error'); return; }
      res = await fetch('/api/registry/script-formats', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id, label, sections }),
      });
      data = await res.json();
      if (!res.ok) { showToast(data.error || '添加失败', 'error'); return; }
      showToast(`已添加任务格式: ${label}`, 'success');
    }

    resetFmtForm();
    await initTypeRegistries();
  } catch (e) {
    showToast('操作失败: ' + e.message, 'error');
  }
}

function editScriptFormat(fmtId) {
  const fmt = SCRIPT_FORMATS[fmtId];
  if (!fmt) return;

  editingFmtId = fmtId;
  document.getElementById('reg-fmt-id').value = fmtId;
  document.getElementById('reg-fmt-id').disabled = true;
  document.getElementById('reg-fmt-label').value = fmt.label;
  document.getElementById('reg-fmt-sections').value = (fmt.sections || []).join(', ');

  updateFmtFormButton();
}

function resetFmtForm() {
  editingFmtId = null;
  document.getElementById('reg-fmt-id').value = '';
  document.getElementById('reg-fmt-id').disabled = false;
  document.getElementById('reg-fmt-label').value = '';
  document.getElementById('reg-fmt-sections').value = '';
  updateFmtFormButton();
}

function updateFmtFormButton() {
  const btn = document.querySelector('#script-format-registry-panel .reg-add-row .btn');
  const cancelEl = document.getElementById('reg-fmt-cancel');
  if (editingFmtId !== null) {
    if (btn) btn.textContent = '更新';
    if (cancelEl) cancelEl.style.display = 'inline-block';
  } else {
    if (btn) btn.textContent = '添加';
    if (cancelEl) cancelEl.style.display = 'none';
  }
}

async function deleteScriptFormat(fmtId) {
  if (!confirm(`确定要删除任务格式 ${fmtId} (${SCRIPT_FORMATS[fmtId]?.label || ''})？\n\n删除后前端下拉框和表单分区将不再显示此格式。已在使用的任务不受影响。`)) return;

  try {
    const res = await fetch(`/api/registry/script-formats/${encodeURIComponent(fmtId)}`, { method: 'DELETE' });
    const data = await res.json();
    if (!res.ok) { showToast(data.error || '删除失败', 'error'); return; }

    if (editingFmtId === fmtId) resetFmtForm();
    await initTypeRegistries();
    showToast(data.message, 'success');
  } catch (e) {
    showToast('删除失败: ' + e.message, 'error');
  }
}

function toggleRegistryPanel(panelId) {
  const panel = document.getElementById(panelId);
  if (!panel) return;
  const body = panel.querySelector('.reg-panel-body');
  const icon = panel.querySelector('.reg-toggle-icon');
  if (body) {
    const isHidden = body.style.display === 'none';
    body.style.display = isHidden ? 'block' : 'none';
    if (icon) icon.textContent = isHidden ? '▼' : '▶';
  }
}

function escHtml(s) {
  const div = document.createElement('div');
  div.textContent = s;
  return div.innerHTML;
}

// ============================================================
// Init
// ============================================================
document.addEventListener('DOMContentLoaded', () => {
  initTypeRegistries();
  initTabs();
  renderAll();
  updateBadges();

  if (!STATE.dataSources.length && !STATE.taskSchedules.length) {
    // 优先从输入文件自动加载
    loadDefaultXlsx();
  }

  // 自动加载租户/项目下拉列表
  initQuickSelect();
  // Tab2 数据源从数据库获取的下拉框
  initDsFetchDropdowns();
});

// ============================================================
// Tab Switching
// ============================================================
function initTabs() {
  document.querySelectorAll('.tab').forEach(tab => {
    tab.addEventListener('click', () => {
      const idx = parseInt(tab.dataset.tab);
      switchTab(idx);
    });
  });
}

function switchTab(idx) {
  document.querySelectorAll('.tab').forEach((t, i) => t.classList.toggle('active', i === idx));
  document.querySelectorAll('.panel').forEach((p, i) => p.classList.toggle('active', i === idx));
  // Handsontable 需要在可见时 refresh
  if (idx === 2 && hotInstance) {
    setTimeout(() => hotInstance.render(), 100);
  }
}

// ============================================================
// File Upload
// ============================================================
// 页面初始化时自动加载输入文件
async function loadDefaultXlsx() {
  try {
    const res = await fetch('/api/load/default');
    if (!res.ok) return loadDefaults();
    const data = await res.json();
    if (data.error) return loadDefaults();
    
    STATE.publicInfo = data.public_info || {};
    if (Object.keys(STATE.publicInfo).length === 0) {
      // 数栈初始化默认参数框架（Sheet1 为空时显示，yarnResourceName 默认 default）
      STATE.publicInfo = { tenantId: '', projectId: '', nodePid: '', yarnResourceName: 'default' };
    }
    STATE.dataSources = (data.data_sources || []).map(ds => ({
      name: ds.name || '', type: ds.type || 1, raw: ds.raw || {},
    }));
    STATE.taskSchedules = (data.task_schedules || []).map(s => ({
      task_name: s.task_name || '',
      task_type: s.task_type || '数据同步',
      dependency: s.dependency || '无',
      schedule_time: s.schedule_time || '00:00',
      schedule_type: s.schedule_type || '天',
    }));
    STATE.taskScripts = (data.task_scripts || []).map(s => {
      const entry = { task_name: s.task_name || '', target_project: s.target_project || '', format: s.format || 'empty' };
      if (s.format === 'sql' || SCRIPT_FORMATS[s.format]?.sections?.includes('script-sql-section')) { entry.sqlText = s.sqlText || ''; entry.taskParams = s.taskParams || ''; }
      else if (s.format === 'data_sync') { entry.mappings = s.mappings || s.fields || []; entry.is_new_format = s.is_new_format || !!(s.mappings && s.mappings.length); }
      return entry;
    });
    // 恢复已选项目名，并为空目标项目的任务脚本自动填充
    restoreProjectNameFromCache();
    if (STATE.publicInfo.projectName) {
      STATE.taskScripts.forEach(s => { if (!s.target_project) s.target_project = STATE.publicInfo.projectName; });
    }
    showToast(`已加载: ${STATE.taskSchedules.length} tasks, ${STATE.dataSources.length} sources`, 'success');
    renderAll();
    updateBadges();
    initQuickSelect();
  } catch (e) {
    loadDefaults();
  }
}

// 从项目缓存/下拉框恢复已选项目名（publicInfo 被后端数据整体替换后使用）
function restoreProjectNameFromCache() {
  const pid = STATE.publicInfo.projectId;
  if (!pid) { STATE.publicInfo.projectName = ''; return; }
  const found = (_ssCache.project || []).find(p => p.projectId === pid);
  if (found) {
    STATE.publicInfo.projectName = found.projectName;
  } else {
    const sel = document.getElementById('select-project');
    if (sel && sel.value === pid) {
      STATE.publicInfo.projectName = document.getElementById('ss-project-input').value || '';
    }
  }
}

function initFileUpload() {
  const input = document.getElementById('file-input');
  input.addEventListener('change', async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    await loadXlsx(file);
    input.value = '';
  });
}

async function loadXlsx(file) {
  const formData = new FormData();
  formData.append('file', file);
  showToast('Loading...', 'info');

  try {
    const res = await fetch('/api/load', { method: 'POST', body: formData });
    const data = await res.json();
    if (data.error) { showToast(data.error, 'error'); return; }

    STATE.publicInfo = data.public_info || {};
    if (Object.keys(STATE.publicInfo).length === 0) {
      // 数栈初始化默认参数框架（Sheet1 为空时显示，yarnResourceName 默认 default）
      STATE.publicInfo = { tenantId: '', projectId: '', nodePid: '', yarnResourceName: 'default' };
    }
    STATE.dataSources = (data.data_sources || []).map(ds => ({
      name: ds.name || '', type: ds.type || 1, raw: ds.raw || {},
    }));
    STATE.taskSchedules = (data.task_schedules || []).map(s => ({
      task_name: s.task_name || '',
      task_type: s.task_type || '数据同步',
      dependency: s.dependency || '无',
      schedule_time: s.schedule_time || '00:00',
      schedule_type: s.schedule_type || '天',
    }));
    STATE.taskScripts = (data.task_scripts || []).map(s => {
      const entry = {
        task_name: s.task_name || '',
        target_project: s.target_project || '',
        format: s.format || 'empty',
      };
      if (s.format === 'sql' || SCRIPT_FORMATS[s.format]?.sections?.includes('script-sql-section')) {
        entry.sqlText = s.sqlText || '';
        entry.taskParams = s.taskParams || '';
      } else if (s.format === 'data_sync') {
        entry.mappings = s.mappings || s.fields || [];
        entry.is_new_format = s.is_new_format || !!(s.mappings && s.mappings.length);
      }
      return entry;
    });
    // 恢复已选项目名，并为空目标项目的任务脚本自动填充
    restoreProjectNameFromCache();
    if (STATE.publicInfo.projectName) {
      STATE.taskScripts.forEach(s => { if (!s.target_project) s.target_project = STATE.publicInfo.projectName; });
    }

    showToast(`Loaded: ${STATE.taskSchedules.length} tasks, ${STATE.dataSources.length} data sources`, 'success');
    renderAll();
    updateBadges();
  } catch (e) {
    showToast('Failed to load: ' + e.message, 'error');
  }
}

// ============================================================
// Render All
// ============================================================
function renderAll() {
  renderPublicInfo();
  renderDsList();
  renderScheduleHot();
  renderScriptList();
}

function updateBadges() {
  const counts = [
    Object.keys(STATE.publicInfo).length,
    STATE.dataSources.length,
    STATE.taskSchedules.length,
    STATE.taskScripts.length,
  ];
  counts.forEach((c, i) => {
    const badge = document.getElementById('badge-' + i);
    if (c > 0) {
      badge.textContent = c;
      badge.classList.add('visible');
    } else {
      badge.classList.remove('visible');
    }
  });
}

// ============================================================
// Tab 1: Public Info (Key-Value)
// ============================================================
function renderPublicInfo() {
  const container = document.getElementById('public-info-table');
  const keys = Object.keys(STATE.publicInfo);

  // 同步下拉框值
  syncDropdownFromState();

  if (keys.length === 0) {
    container.innerHTML = '<p style="color:var(--text-muted);padding:12px 0">暂无参数。请从上方下拉框选择租户和项目，或点击「+ 添加参数」手动添加</p>';
    return;
  }

  // 所有参数均可手动编辑，同时 tenantId/projectId 也可通过下拉框选择
  let html = '<table class="kv-table"><thead><tr><th style="width:35%">Key</th><th style="width:65%">Value</th></tr></thead><tbody>';
  keys.forEach(key => {
    const val = STATE.publicInfo[key] || '';
    html += `<tr>
      <td class="kv-key">${escHtml(key)}</td>
      <td><input value="${escHtml(val)}" onchange="updatePublicInfoValue('${escHtml(key)}', this.value)" placeholder="请输入"></td>
    </tr>`;
  });
  html += '</tbody></table>';
  container.innerHTML = html;
}

function syncDropdownFromState() {
  const selTenant = document.getElementById('select-tenant');
  const selProject = document.getElementById('select-project');
  if (STATE.publicInfo.tenantId && selTenant) {
    selTenant.value = STATE.publicInfo.tenantId;
  }
  if (STATE.publicInfo.projectId && selProject) {
    selProject.value = STATE.publicInfo.projectId;
  }
}

// ---- 搜索下拉缓存 ----
let _ssCache = { tenant: [], project: [] };

// ---- 租户/项目下拉选择 ----
async function fetchTenants(forceRefresh = false) {
  const status = document.getElementById('fetch-status');
  status.textContent = forceRefresh ? '远程刷新租户列表...' : '加载租户列表中...';
  status.style.color = 'var(--text-muted)';
  try {
    const url = '/api/fetch/tenants' + (forceRefresh ? '?refresh=1' : '');
    const resp = await fetch(url);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const tenants = await resp.json();
    _ssCache.tenant = tenants;
    const sel = document.getElementById('select-tenant');
    sel.innerHTML = '<option value="">-- 请选择租户 --</option>';
    tenants.forEach(t => {
      sel.innerHTML += `<option value="${t.tenantId}">${escHtml(t.tenantName)}</option>`;
    });
    if (STATE.publicInfo.tenantId) {
      sel.value = STATE.publicInfo.tenantId;
      syncInputFromSelect('tenant');
    }
    renderSearchable('tenant', tenants);
    status.textContent = `已加载 ${tenants.length} 个租户`;
    status.style.color = 'var(--success)';
  } catch (err) {
    status.textContent = '加载失败: ' + err.message;
    status.style.color = 'var(--danger)';
  }
}

async function fetchProjects(tenantId = null) {
  const status = document.getElementById('fetch-status');
  status.textContent = '加载项目列表中...';
  status.style.color = 'var(--text-muted)';
  try {
    let url = '/api/fetch/projects';
    const params = [];
    if (tenantId) params.push('tenantId=' + encodeURIComponent(tenantId));
    if (STATE._tenantTokens && STATE._tenantTokens[tenantId]) {
      params.push('token=' + encodeURIComponent(STATE._tenantTokens[tenantId]));
    }
    if (params.length) url += '?' + params.join('&');
    const resp = await fetch(url);
    if (!resp.ok) {
      let errMsg = `HTTP ${resp.status}`;
      try { const errData = await resp.json(); if (errData.error) errMsg = errData.error; } catch (_) {}
      throw new Error(errMsg);
    }
    const projects = await resp.json();
    _ssCache.project = projects;
    const sel = document.getElementById('select-project');
    sel.innerHTML = '<option value="">-- 请选择项目 --</option>';
    projects.forEach(p => {
      sel.innerHTML += `<option value="${p.projectId}">${escHtml(p.projectName)}</option>`;
    });
    if (STATE.publicInfo.projectId) {
      const match = projects.find(p => p.projectId === STATE.publicInfo.projectId);
      if (match) {
        sel.value = STATE.publicInfo.projectId;
        syncInputFromSelect('project');
        STATE.publicInfo.projectName = match.projectName;
      } else {
        STATE.publicInfo.projectId = '';
        STATE.publicInfo.projectName = '';
        document.getElementById('ss-project-input').value = '';
        sel.value = '';
      }
    } else {
      document.getElementById('ss-project-input').value = '';
    }
    renderSearchable('project', projects);
    const hasTenant = tenantId ? `（租户 ${tenantId}）` : '';
    status.textContent = `已加载 ${projects.length} 个项目${hasTenant}`;
    status.style.color = 'var(--success)';
    renderPublicInfo();
    updateBadges();
  } catch (err) {
    status.textContent = '加载失败: ' + err.message;
    status.style.color = 'var(--danger)';
  }
}

function syncInputFromSelect(type) {
  const sel = document.getElementById('select-' + type);
  const input = document.getElementById('ss-' + type + '-input');
  if (sel && sel.selectedIndex >= 0) {
    input.value = sel.options[sel.selectedIndex].textContent;
  }
}

function renderSearchable(type, items) {
  const dropdown = document.getElementById('ss-' + type + '-dropdown');
  let html = '';
  items.forEach(item => {
    const id = type === 'tenant' ? item.tenantId : item.projectId;
    const name = type === 'tenant' ? item.tenantName : item.projectName;
    html += `<div class="ss-item" data-id="${id}" onmousedown="selectSearchable('${type}', this);event.preventDefault()">${escHtml(name)}</div>`;
  });
  dropdown.innerHTML = html;
}

function openSearchable(type) {
  document.getElementById('ss-' + type + '-dropdown').classList.add('open');
  filterSearchable(type);
}

function closeSearchable(type) {
  document.getElementById('ss-' + type + '-dropdown').classList.remove('open');
}

// 点击页面其他区域时关闭所有搜索下拉
document.addEventListener('click', function (e) {
  if (!e.target.closest('.searchable-select')) {
    closeSearchable('tenant');
    closeSearchable('project');
  }
});

function filterSearchable(type) {
  const input = document.getElementById('ss-' + type + '-input');
  const keyword = input.value.toLowerCase();
  const dropdown = document.getElementById('ss-' + type + '-dropdown');
  const items = dropdown.querySelectorAll('.ss-item');
  let hasVisible = false;
  items.forEach(item => {
    const name = item.textContent.toLowerCase();
    if (!keyword || name.includes(keyword)) {
      item.style.display = '';
      hasVisible = true;
    } else {
      item.style.display = 'none';
    }
  });
  if (!hasVisible && keyword) {
    // 如果没有匹配项，显示提示
    if (!dropdown.querySelector('.ss-empty')) {
      dropdown.innerHTML += '<div class="ss-empty">无匹配结果</div>';
    }
  } else {
    const empty = dropdown.querySelector('.ss-empty');
    if (empty) empty.remove();
  }
  dropdown.classList.add('open');
}

function selectSearchable(type, el) {
  const id = el.dataset.id;
  const name = el.textContent;
  document.getElementById('select-' + type).value = id;
  document.getElementById('ss-' + type + '-input').value = name;
  closeSearchable(type);
  if (type === 'tenant') {
    STATE.publicInfo.tenantId = id;
    STATE.publicInfo.projectId = '';
    STATE.publicInfo.projectName = '';
    document.getElementById('ss-project-input').value = '';
    fetchProjects(id);
    // 清空任务目录
    document.getElementById('select-catalogue').innerHTML = '<option value="">请先选择项目</option>';
    document.getElementById('select-catalogue').value = '';
    STATE.publicInfo.nodePid = '';
  } else {
    STATE.publicInfo.projectId = id;
    STATE.publicInfo.projectName = name;
    // 项目变动 → 联动加载任务目录
    fetchCatalogue(STATE.publicInfo.tenantId, id);
    // 项目选定后自动填充任务脚本的目标项目，无需手动输入
    fillTargetProjectForAllScripts(name);
  }
  renderPublicInfo();
  updateBadges();
}

// 将当前选定的项目名自动填充到所有任务脚本的"目标项目"字段
function fillTargetProjectForAllScripts(projectName) {
  if (!projectName) return;
  STATE.taskScripts.forEach(s => { s.target_project = projectName; });
  // 正在编辑的脚本也同步
  if (STATE.editingScriptIdx >= 0) {
    document.getElementById('script-project').value = projectName;
  }
  renderScriptList();
  updateBadges();
  showToast(`已自动填充 ${STATE.taskScripts.length} 个任务脚本的目标项目: ${projectName}`, 'info');
}

function onTenantSelect() {
  // 由 selectSearchable 处理
}

// ---- Token 管理（已移除 UI） ----
function onProjectSelect() {
  // 由 selectSearchable 处理
}

// 页面初始化时自动加载
function initQuickSelect() {
  fetchTenants();
  if (STATE.publicInfo.tenantId) {
    fetchProjects(STATE.publicInfo.tenantId);
    if (STATE.publicInfo.projectId) {
      fetchCatalogue(STATE.publicInfo.tenantId, STATE.publicInfo.projectId);
    }
  }
}

async function fetchCatalogue(tenantId, projectId) {
  const sel = document.getElementById('select-catalogue');
  sel.innerHTML = '<option value="">加载中...</option>';
  try {
    const resp = await fetch(`/api/fetch/catalogue?tenantId=${tenantId}&projectId=${projectId}`);
    const data = await resp.json();
    if (data.error) { sel.innerHTML = `<option value="">${data.error}</option>`; return; }
    sel.innerHTML = '<option value="">请选择任务目录</option>';
    data.forEach(c => {
      sel.innerHTML += `<option value="${c.id}">${c.nodeName}</option>`;
    });
    if (STATE.publicInfo.nodePid) {
      sel.value = STATE.publicInfo.nodePid;
    }
  } catch (e) {
    sel.innerHTML = '<option value="">加载失败</option>';
  }
}

function onCatalogueSelect() {
  const val = document.getElementById('select-catalogue').value;
  STATE.publicInfo.nodePid = val;
  renderPublicInfo();
  updateBadges();
}

function addPublicInfoRow() {
  const key = prompt('Parameter key:');
  if (!key || key.trim() === '') return;
  if (STATE.publicInfo[key]) {
    if (!confirm(`Key "${key}" already exists. Overwrite?`)) return;
  }
  STATE.publicInfo[key] = '';
  renderPublicInfo();
  updateBadges();
}

function updatePublicInfoKey(oldKey, newKey) {
  newKey = newKey.trim();
  if (!newKey || newKey === oldKey) return;
  if (STATE.publicInfo[newKey] !== undefined && newKey !== oldKey) {
    showToast(`Key "${newKey}" already exists`, 'error');
    renderPublicInfo();
    return;
  }
  const val = STATE.publicInfo[oldKey];
  delete STATE.publicInfo[oldKey];
  STATE.publicInfo[newKey] = val;
  updateBadges();
}

function updatePublicInfoValue(key, value) {
  STATE.publicInfo[key] = value;
}

function removePublicInfo(key) {
  delete STATE.publicInfo[key];
  renderPublicInfo();
  updateBadges();
}

function showDeleteKeyDialog() {
  document.getElementById('delete-key-input').value = '';
  document.getElementById('delete-key-error').style.display = 'none';
  document.getElementById('delete-key-overlay').style.display = 'flex';
  document.getElementById('delete-key-input').focus();
}

function hideDeleteKeyDialog() {
  document.getElementById('delete-key-overlay').style.display = 'none';
}

function confirmDeleteKey() {
  const input = document.getElementById('delete-key-input');
  const key = input.value.trim();
  const err = document.getElementById('delete-key-error');
  if (!key) {
    err.textContent = '请输入要删除的 Key';
    err.style.display = 'block';
    return;
  }
  if (!(key in STATE.publicInfo)) {
    err.textContent = `Key "${key}" 不存在`;
    err.style.display = 'block';
    return;
  }
  delete STATE.publicInfo[key];
  renderPublicInfo();
  updateBadges();
  hideDeleteKeyDialog();
  showToast('已删除: ' + key, 'success');
}

// ---- 通用确认删除弹窗 ----
let _confirmDeleteCallback = null;

function showConfirmDelete(msg, callback) {
  _confirmDeleteCallback = callback;
  document.getElementById('confirm-delete-msg').textContent = msg;
  document.getElementById('confirm-delete-overlay').style.display = 'flex';
  document.getElementById('confirm-delete-btn').onclick = function () {
    hideConfirmDelete();
    if (_confirmDeleteCallback) _confirmDeleteCallback();
    _confirmDeleteCallback = null;
  };
}

function hideConfirmDelete() {
  document.getElementById('confirm-delete-overlay').style.display = 'none';
}

// ============================================================
// Tab 2: Data Sources
// ============================================================
function renderDsList() {
  const list = document.getElementById('ds-list');
  if (STATE.dataSources.length === 0) {
    list.innerHTML = '<p style="color:var(--text-muted);padding:12px 0">No data sources.</p>';
    return;
  }
  let html = '';
  STATE.dataSources.forEach((ds, i) => {
    const typeLabel = dsTypeLabel(ds.type);
    const active = STATE.editingDsIdx === i ? ' active' : '';
    html += `<div class="list-item${active}" onclick="editDataSource(${i})">
      <span class="list-item-body">
        <strong>${escHtml(ds.name)}</strong>
        <span class="item-type">${typeLabel}</span>
      </span>
      <button class="btn-delete-row" onclick="event.stopPropagation();removeDsItem(${i})" title="删除此数据源">&times;</button>
    </div>`;
  });
  html += `<button class="btn btn-outline btn-xs" style="margin-top:8px;width:100%" onclick="newDataSource()">+ 新建</button>`;
  list.innerHTML = html;
}

function removeDsItem(idx) {
  const name = STATE.dataSources[idx]?.name || 'Unnamed';
  showConfirmDelete(
    `确定删除数据源 "${name}"？`,
    () => {
      STATE.dataSources.splice(idx, 1);
      if (STATE.editingDsIdx === idx) {
        STATE.editingDsIdx = -1;
        document.getElementById('ds-cancel').style.display = 'none';
        document.getElementById('ds-name').value = '';
        document.getElementById('ds-content').value = '';
      } else if (STATE.editingDsIdx > idx) {
        STATE.editingDsIdx--;
      }
      renderDsList();
      updateBadges();
    }
  );
}

// dsTypeLabel() 已上移至类型注册表区域（全局辅助函数）

function newDataSource() {
  STATE.editingDsIdx = -1;
  document.getElementById('ds-name').value = '';
  document.getElementById('ds-type').value = '1';
  document.getElementById('ds-content').value = '';
  document.getElementById('ds-cancel').style.display = 'inline-flex';
  renderDsList();
}

function editDataSource(idx) {
  STATE.editingDsIdx = idx;
  const ds = STATE.dataSources[idx];
  document.getElementById('ds-name').value = ds.name;
  document.getElementById('ds-type').value = String(ds.type);
  document.getElementById('ds-content').value = JSON.stringify(ds.raw, null, 2);
  document.getElementById('ds-cancel').style.display = 'inline-flex';
  renderDsList();
}

function cancelDsEdit() {
  STATE.editingDsIdx = -1;
  document.getElementById('ds-name').value = '';
  document.getElementById('ds-type').value = '1';
  document.getElementById('ds-content').value = '';
  document.getElementById('ds-cancel').style.display = 'none';
  renderDsList();
}

function saveDataSource() {
  const name = document.getElementById('ds-name').value.trim();
  const type = parseInt(document.getElementById('ds-type').value);
  const contentStr = document.getElementById('ds-content').value.trim();
  if (!name) { showToast('Data source name is required', 'error'); return; }
  let raw;
  try { raw = contentStr ? JSON.parse(contentStr) : {}; }
  catch (e) { showToast('Invalid JSON: ' + e.message, 'error'); return; }

  if (STATE.editingDsIdx >= 0) {
    STATE.dataSources[STATE.editingDsIdx] = { name, type, raw };
  } else {
    STATE.dataSources.push({ name, type, raw });
  }
  STATE.editingDsIdx = -1;
  document.getElementById('ds-cancel').style.display = 'none';
  renderDsList();
  updateBadges();
  showToast('Data source saved', 'success');
}

function deleteDataSource() {
  if (STATE.editingDsIdx < 0) { showToast('请先在左侧选择一个数据源', 'error'); return; }
  const name = STATE.dataSources[STATE.editingDsIdx].name;
  showConfirmDelete(
    `确定删除数据源 "${name}"？`,
    () => {
      STATE.dataSources.splice(STATE.editingDsIdx, 1);
      STATE.editingDsIdx = -1;
      document.getElementById('ds-cancel').style.display = 'none';
      renderDsList();
      updateBadges();
    }
  );
}


function applyDsTemplate(typeId) {
  // JSON key 均为字符串，用 String() 兼容数字和字符串查找
  const dt = DS_TYPES[String(typeId)];
  if (!dt) return;
  const tmpl = JSON.parse(JSON.stringify(dt.template)); // 深拷贝
  if (STATE.editingDsIdx >= 0) tmpl.dataSourceName = STATE.dataSources[STATE.editingDsIdx].name;
  document.getElementById('ds-content').value = JSON.stringify(tmpl, null, 2);
}

// 自动获取数据源 JSON（预留对接 auto_fetch_datasource 脚本）
// 当前版本：根据已填写的名称+类型，自动生成模板 JSON
function autoFetchDsContent() {
  const name = document.getElementById('ds-name').value.trim();
  const type = parseInt(document.getElementById('ds-type').value);
  if (!name) { showToast('请先填写数据源名称', 'error'); return; }

  const dt = DS_TYPES[String(type)];
  if (!dt) { showToast(`未知的数据源类型: ${type}`, 'error'); return; }

  if (document.getElementById('ds-content').value.trim() !== '') {
    if (!confirm('当前已有 JSON 内容，是否覆盖？')) return;
  }

  const tmpl = JSON.parse(JSON.stringify(dt.template)); // 深拷贝
  tmpl.dataSourceName = name;
  document.getElementById('ds-content').value = JSON.stringify(tmpl, null, 2);
  showToast(`已根据 ${dt.label} 类型生成 JSON 模板 — 请修改连接信息后保存`, 'success');
}

// ============================================================
// Tab 1: Auto Fetch Params（预留对接 auto_fetch_params 脚本）
// 当前版本：一键填充已知固定配置项
// ============================================================
function autoFetchParams() {
  if (Object.keys(STATE.publicInfo).length > 0) {
    if (!confirm('当前已有配置参数，是否覆盖？')) return;
  }

  // 固定配置项列表（后续替换为 auto_fetch_params 脚本调用）
  const defaultParams = {
    nodePid: '33357',
    yarnResourceName: 'default',
  };

  STATE.publicInfo = { ...defaultParams };
  renderPublicInfo();
  updateBadges();
  showToast('参数已自动填充（5 项）', 'success');
}

// ============================================================
// Tab 3: Task Schedules — Handsontable
// ============================================================

const SCHEDULE_COLUMNS = [
  { data: 'task_name', title: '任务名称' },
  { data: 'task_type', title: '任务类型', editor: 'autocomplete',
    source: ['数据同步', '虚节点', 'SparkSql', 'FlinkSql', 'ODPS SQL', 'HiveSql'],
    strict: false },
  { data: 'dependency', title: '上游依赖' },
  { data: 'schedule_time', title: '调度时间' },
  { data: 'schedule_type', title: '调度类型', editor: 'autocomplete',
    source: ['天', '小时', '周', '月'],
    strict: false },
];

function renderScheduleHot() {
  const container = document.getElementById('schedule-hot');
  container.innerHTML = '';

  const data = STATE.taskSchedules.map((s, i) => ({
    task_name: s.task_name,
    task_type: s.task_type,
    dependency: s.dependency,
    schedule_time: s.schedule_time,
    schedule_type: s.schedule_type,
    _idx: i,
  }));

  hotInstance = new Handsontable(container, {
    data: data,
    columns: SCHEDULE_COLUMNS,
    rowHeaders: true,
    colHeaders: ['任务名称', '任务类型', '上游依赖', '调度时间', '调度类型'],
    height: 'auto',
    minRows: 4,
    minSpareRows: 0,
    licenseKey: 'non-commercial-and-evaluation',
    contextMenu: {
      items: {
        'remove_row': { name: '删除此行' },
      }
    },
    afterChange: function (changes, source) {
      if (!changes || source === 'loadData' || source === 'updateData') return;
      syncHotToState();
      updateBadges();
    },
    afterRemoveRow: function () {
      setTimeout(() => {
        syncHotToState();
        updateBadges();
      }, 50);
    },
    afterCreateRow: function () {
      setTimeout(() => syncHotToState(), 50);
    },
    stretchH: 'all',
    colWidths: undefined,
    autoColumnSize: { samplingRatio: 23 },
  });

  // 面板首次可见时 refresh
  setTimeout(() => {
    if (hotInstance) hotInstance.render();
  }, 150);
}

function syncHotToState() {
  if (!hotInstance) return;
  const raw = hotInstance.getData();
  const headers = hotInstance.getColHeader();
  const colMap = { 0: 'task_name', 1: 'task_type', 2: 'dependency', 3: 'schedule_time', 4: 'schedule_type' };

  const newSchedules = [];
  for (let r = 0; r < raw.length; r++) {
    const row = raw[r];
    // 跳过全空行
    if (!row || row.every(c => c === null || c === '' || c === undefined)) continue;
    newSchedules.push({
      task_name: String(row[0] || ''),
      task_type: String(row[1] || '数据同步'),
      dependency: String(row[2] || '无'),
      schedule_time: String(row[3] || '00:00'),
      schedule_type: String(row[4] || '天'),
    });
  }
  STATE.taskSchedules = newSchedules;
}

function hotAddRow() {
  if (!hotInstance) return;
  const rowCount = hotInstance.countRows();
  hotInstance.alter('insert_row_below', rowCount - 1);
  // 滚动到底部
  hotInstance.scrollViewportTo(rowCount);
}

function showDeleteRowDialog() {
  if (!hotInstance || hotInstance.countRows() === 0) {
    showToast('没有可删除的行', 'error');
    return;
  }
  document.getElementById('delete-row-input').value = '';
  document.getElementById('delete-row-error').style.display = 'none';
  document.getElementById('delete-row-overlay').style.display = 'flex';
  document.getElementById('delete-row-input').focus();
}

function hideDeleteRowDialog() {
  document.getElementById('delete-row-overlay').style.display = 'none';
}

function confirmDeleteRow() {
  const input = document.getElementById('delete-row-input');
  const rowNum = parseInt(input.value, 10);
  const err = document.getElementById('delete-row-error');
  const totalRows = hotInstance.countRows();

  if (isNaN(rowNum) || rowNum < 1) {
    err.textContent = '请输入有效的行号';
    err.style.display = 'block';
    return;
  }
  if (rowNum > totalRows) {
    err.textContent = `行号超出范围（共 ${totalRows} 行）`;
    err.style.display = 'block';
    return;
  }

  hideDeleteRowDialog();
  showConfirmDelete(
    `确定删除第 ${rowNum} 行？`,
    () => {
      hotInstance.alter('remove_row', rowNum - 1);
      setTimeout(() => {
        syncHotToState();
        updateBadges();
      }, 50);
    }
  );
}

// ---- 上传/下载模板 ----
function showUploadTemplateDialog() {
  document.getElementById('upload-template-msg').style.display = 'none';
  document.getElementById('upload-template-overlay').style.display = 'flex';
}

function hideUploadTemplateDialog() {
  document.getElementById('upload-template-overlay').style.display = 'none';
}

function downloadTemplate() {
  if (!hotInstance) return;
  const data = hotInstance.getData();
  const headers = hotInstance.getColHeader();
  const wsData = [headers];
  for (const row of data) {
    const filtered = [];
    for (let c = 0; c < 5; c++) filtered.push(row[c] || '');
    wsData.push(filtered);
  }
  const ws = XLSX.utils.aoa_to_sheet(wsData);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, '任务调度');
  XLSX.writeFile(wb, 'taskSchedule_template.xlsx');
  const msg = document.getElementById('upload-template-msg');
  msg.textContent = '模板已下载: taskSchedule_template.xlsx';
  msg.style.color = 'var(--success)';
  msg.style.display = 'block';
}

function uploadTemplate() {
  const fileInput = document.getElementById('template-file-input');
  const file = fileInput.files[0];
  const msg = document.getElementById('upload-template-msg');
  if (!file) return;
  const reader = new FileReader();
  reader.onload = function (e) {
    try {
      const wb = XLSX.read(new Uint8Array(e.target.result), { type: 'array' });
      const firstSheet = wb.SheetNames[0];
      const ws = wb.Sheets[firstSheet];
      const raw = XLSX.utils.sheet_to_json(ws, { header: 1 });
      const rows = [];
      for (let i = 1; i < raw.length; i++) {
        const r = raw[i];
        if (!r || r.every(c => c === undefined || c === null || String(c).trim() === '')) continue;
        rows.push({
          task_name: String(r[0] || ''),
          task_type: String(r[1] || ''),
          dependency: String(r[2] || ''),
          schedule_time: String(r[3] || ''),
          schedule_type: String(r[4] || ''),
        });
      }
      STATE.taskSchedules = rows;
      renderScheduleHot();
      syncHotToState();
      updateBadges();
      msg.textContent = `成功导入 ${rows.length} 条任务`;
      msg.style.color = 'var(--success)';
      msg.style.display = 'block';
    } catch (err) {
      msg.textContent = '解析失败: ' + err.message;
      msg.style.color = 'var(--danger)';
      msg.style.display = 'block';
    }
  };
  reader.readAsArrayBuffer(file);
}

// ============================================================
// Tab 4: Task Scripts
// ============================================================
function renderScriptList() {
  const list = document.getElementById('script-list');
  if (STATE.taskScripts.length === 0) {
    list.innerHTML = '<p style="color:var(--text-muted);padding:12px 0">No scripts.</p>';
    return;
  }
  let html = '';
  STATE.taskScripts.forEach((s, i) => {
    const active = STATE.editingScriptIdx === i ? ' active' : '';
    const fmtLabel = scriptFormatLabel(s.format);
    html += `<div class="list-item${active}" onclick="editScript(${i})">
      <span class="list-item-body">
        <strong>${escHtml(s.task_name)}</strong>
        <span class="item-type">${fmtLabel} | ${escHtml(s.target_project)}</span>
      </span>
      <button class="btn-delete-row" onclick="event.stopPropagation();removeScriptItem(${i})" title="删除此脚本">&times;</button>
    </div>`;
  });
  html += `<button class="btn btn-outline btn-xs" style="margin-top:8px;width:100%" onclick="newScript()">+ 新建</button>`;
  list.innerHTML = html;
}

function removeScriptItem(idx) {
  const name = STATE.taskScripts[idx]?.task_name || 'Unnamed';
  showConfirmDelete(
    `确定删除脚本 "${name}"？`,
    () => {
      STATE.taskScripts.splice(idx, 1);
      if (STATE.editingScriptIdx === idx) {
        STATE.editingScriptIdx = -1;
        document.getElementById('script-cancel').style.display = 'none';
        document.getElementById('script-name').value = '';
        document.getElementById('script-project').value = '';
        document.getElementById('script-fields').value = '';
        document.getElementById('script-partition').value = '';
        document.getElementById('script-sqltext').value = '';
        document.getElementById('script-taskparams').value = '';
      } else if (STATE.editingScriptIdx > idx) {
        STATE.editingScriptIdx--;
      }
      renderScriptList();
      updateBadges();
    }
  );
}

function newScript() {
  STATE.editingScriptIdx = -1;
  document.getElementById('script-name').value = '';
  // 新建脚本默认填充已选定的目标项目（来自数栈初始化-项目选择）
  document.getElementById('script-project').value = STATE.publicInfo.projectName || '';
  document.getElementById('script-format').value = 'data_sync';
  document.getElementById('script-newfmt').value = '1';
  document.getElementById('script-fields').value = '';
  document.getElementById('script-partition').value = '';
  document.getElementById('script-sqltext').value = '';
  document.getElementById('script-taskparams').value = '';
  document.getElementById('script-cancel').style.display = 'inline-flex';
  onScriptFormatChange();
  renderScriptList();
}

function editScript(idx) {
  STATE.editingScriptIdx = idx;
  const s = STATE.taskScripts[idx];
  document.getElementById('script-name').value = s.task_name;
  document.getElementById('script-project').value = s.target_project;
  document.getElementById('script-format').value = s.format || 'data_sync';
  document.getElementById('script-newfmt').value = s.is_new_format ? '1' : '0';
  document.getElementById('script-fields').value = s.mappings ? JSON.stringify(s.mappings, null, 2) : '';
  document.getElementById('script-partition').value = s.partition ? JSON.stringify(s.partition, null, 2) : '';
  document.getElementById('script-sqltext').value = s.sqlText || '';
  document.getElementById('script-taskparams').value = s.taskParams || '';
  document.getElementById('script-cancel').style.display = 'inline-flex';
  onScriptFormatChange();
  renderScriptList();
}

function cancelScriptEdit() {
  STATE.editingScriptIdx = -1;
  document.getElementById('script-name').value = '';
  document.getElementById('script-project').value = '';
  document.getElementById('script-fields').value = '';
  document.getElementById('script-partition').value = '';
  document.getElementById('script-sqltext').value = '';
  document.getElementById('script-taskparams').value = '';
  document.getElementById('script-cancel').style.display = 'none';
  renderScriptList();
}

function onScriptFormatChange() {
  const fmt = document.getElementById('script-format').value;
  // 先全部隐藏
  document.querySelectorAll('.script-format-section').forEach(el => el.style.display = 'none');
  // 按注册表显示对应分区
  const cfg = SCRIPT_FORMATS[fmt];
  if (cfg && cfg.sections) {
    cfg.sections.forEach(id => {
      const el = document.getElementById(id);
      if (el) el.style.display = 'block';
    });
  }
}

function saveScript() {
  const name = document.getElementById('script-name').value.trim();
  let project = document.getElementById('script-project').value.trim();
  const format = document.getElementById('script-format').value;
  if (!name) { showToast('Task name is required', 'error'); return; }
  // 目标项目为空时，自动填充数栈初始化-项目选择的项目名
  if (!project && STATE.publicInfo.projectName) {
    project = STATE.publicInfo.projectName;
    document.getElementById('script-project').value = project;
  }

  const entry = { task_name: name, target_project: project, format };
  // 按格式读取对应表单字段
  if (format === 'data_sync') {
    entry.is_new_format = document.getElementById('script-newfmt').value === '1';
    try { entry.mappings = document.getElementById('script-fields').value.trim() ? JSON.parse(document.getElementById('script-fields').value) : []; }
    catch (e) { showToast('Invalid mappings JSON', 'error'); return; }
    try { entry.partition = document.getElementById('script-partition').value.trim() ? JSON.parse(document.getElementById('script-partition').value) : {}; }
    catch (e) { showToast('Invalid partition JSON', 'error'); return; }
  } else if (format === 'sql' || SCRIPT_FORMATS[format]?.sections?.includes('script-sql-section')) {
    // 脚本类格式（sql / Shell / Python / SparkSql / HiveSql / FlinkSql / MySQL...）共用 sqlText 表单
    entry.sqlText = document.getElementById('script-sqltext').value;
    entry.taskParams = document.getElementById('script-taskparams').value;
  } else if (format === 'virtual_node') {
    // 虚节点无额外字段
  }

  if (STATE.editingScriptIdx >= 0) {
    STATE.taskScripts[STATE.editingScriptIdx] = entry;
  } else {
    STATE.taskScripts.push(entry);
  }
  STATE.editingScriptIdx = -1;
  document.getElementById('script-cancel').style.display = 'none';
  renderScriptList();
  updateBadges();
  showToast('Script saved', 'success');
}

function deleteScript() {
  if (STATE.editingScriptIdx < 0) { showToast('请先在左侧选择一个脚本', 'error'); return; }
  const name = STATE.taskScripts[STATE.editingScriptIdx].task_name;
  showConfirmDelete(
    `确定删除脚本 "${name}"？`,
    () => {
      STATE.taskScripts.splice(STATE.editingScriptIdx, 1);
      STATE.editingScriptIdx = -1;
      document.getElementById('script-cancel').style.display = 'none';
      renderScriptList();
      updateBadges();
    }
  );
}

function applyScriptTemplate(type) {
  const templates = {
    data_sync_new: {
      mappings: [
        { "源名称": "红狼mysql", "源表类型": "mysql", "源表表名": "t_dtinsight_test", "源表字段": "name", "源表字段类型": "varchar(255)", "是否映射": "是", "目标名称": "zy_postgresql", "目标表类型": "postgresql", "目标表表名": "t_dtinsight_test", "目标表字段": "name", "目标表字段类型": "varchar(255)" },
      ],
      format: 'data_sync',
    },
    data_sync_old: {
      fields: [
        { "源字段": "id", "目标字段": "id", "源类型": "int", "目标类型": "int", "是否映射": "1" },
        { "源字段": "name", "目标字段": "name", "源类型": "varchar", "目标类型": "string", "是否映射": "1" },
      ],
      partition: { "分区字段": "dt", "分区格式": "yyyyMMdd" },
      format: 'data_sync',
    },
    sql: {
      sqlText: "SELECT * FROM source_table WHERE dt = '${dt}'",
      taskParams: "",
      format: 'sql',
    },
  };
  const tmpl = templates[type];
  if (!tmpl) return;
  document.getElementById('script-format').value = tmpl.format;
  onScriptFormatChange();
  if (tmpl.format === 'data_sync') {
    document.getElementById('script-newfmt').value = type.includes('new') ? '1' : '0';
    document.getElementById('script-fields').value = JSON.stringify(tmpl.mappings || tmpl.fields, null, 2);
    document.getElementById('script-partition').value = JSON.stringify(tmpl.partition || {}, null, 2);
  } else if (tmpl.format === 'sql') {
    document.getElementById('script-sqltext').value = tmpl.sqlText;
    document.getElementById('script-taskparams').value = tmpl.taskParams;
  }
  // 新格式扩展：在此添加 else if (tmpl.format === 'xxx') { ... }
}

// ============================================================
// Preview Modal
// ============================================================
function showPreview() {
  // 先同步 Handsontable 数据
  syncHotToState();
  updateBadges();
  renderPublicInfo();

  previewMode = null; // 仅预览

  const body = document.getElementById('preview-body');
  body.innerHTML = buildPreviewHTML();

  document.getElementById('preview-confirm-generate').style.display = 'none';
  document.getElementById('preview-confirm-run').style.display = 'none';
  document.getElementById('preview-overlay').style.display = 'flex';
}

function showPreviewBefore(mode) {
  // 先同步 Handsontable 数据
  syncHotToState();
  updateBadges();
  renderPublicInfo();

  previewMode = mode;
  const body = document.getElementById('preview-body');
  body.innerHTML = buildPreviewHTML();

  if (mode === 'generate') {
    document.getElementById('preview-confirm-generate').style.display = 'inline-flex';
    document.getElementById('preview-confirm-run').style.display = 'none';
  } else {
    document.getElementById('preview-confirm-generate').style.display = 'none';
    document.getElementById('preview-confirm-run').style.display = 'inline-flex';
  }

  document.getElementById('preview-overlay').style.display = 'flex';
}

function hidePreview() {
  document.getElementById('preview-overlay').style.display = 'none';
  previewMode = null;
}

function confirmGenerate() {
  hidePreview();
  doGenerateXlsx();
}

function confirmRun() {
  hidePreview();
  // 先弹出目录选择框，而非直接执行
  showDirSelect();
}

// ============================================================
// Flowchart Modal
// ============================================================
function showFlowchart() {
  document.getElementById('flowchart-overlay').style.display = 'flex';
}

function hideFlowchart() {
  document.getElementById('flowchart-overlay').style.display = 'none';
}

// ============================================================
// Guide Modal — 流程指南
// ============================================================

// 打开独立分页面（带 hash 跳转到对应 Tab）
function openGuidePage(tabId) {
  var guideUrl = '/static/guide/index.html#' + tabId;
  window.open(guideUrl, '_blank');
}

const GUIDE_STEPS = {
  0: {
    title: '数栈初始化 — 脚本获取流程指南',
    paramTable: [
      ['tenantId', '租户对应唯一 ID', '通过脚本获取'],
      ['projectId', '项目对应唯一 ID', '通过脚本获取'],
      ['nodePid', '当前项目下目录对应唯一 ID', '通过脚本获取'],
      ['yarnResourceName', '资源组对应名称', '通过脚本获取'],
    ],
    steps: [
      { color: '#4285f4', label: 'Step 1', desc: '在当前项目对应目录下新建一个<strong>向导化的数据同步任务</strong>', images: ['1'] },
      { color: '#0d904f', label: 'Step 2', desc: '点击<strong>提交</strong>和<strong>发布</strong>', images: ['2'] },
      { color: '#e37400', label: 'Step 3', desc: '将刚才提交的任务选中，点击<strong>打包</strong>', images: ['3'] },
      { color: '#d93025', label: 'Step 4', desc: '将打包好的内容点击<strong>导出</strong>', images: ['4'] },
      { color: '#8e24aa', label: 'Step 5', desc: '打开压缩包，找到 <code>task</code> 目录下的 JSON 脚本文件，打开即可获取 <code>projectId</code> 等参数', images: ['5'] },
    ],
    result: [
      ['tenantId', '10719'], ['projectId', '695'], ['nodePid', '33357'], ['yarnResourceName', 'default'],
    ],
  },
  1: {
    title: '数据源初始化 — 接口获取流程指南',
    paramTable: [
      ['数据源名称', '数据源唯一名称', '通过接口获取'],
      ['数据源类型', '数据源对应类型', '通过接口获取'],
      ['内容', '以 JSON 格式存储数据源详情信息', '页面 + 接口获取'],
    ],
    steps: [
      { color: '#4285f4', label: 'Step 1', desc: '进入<strong>数据源中心</strong>，新建数据源（如 MySQL），填写<strong>名称</strong>、<strong>JDBC 连接地址</strong>、<strong>用户名/密码</strong>', images: ['6', '7'], layout: 'double' },
      { color: '#0d904f', label: 'Step 2', desc: '<strong>F12</strong> 打开开发者工具，从接口中获取 <code>dtCenterSourceId</code>', images: ['8'] },
      { color: '#e37400', label: 'Step 3', desc: '进入具体项目 → 点击<strong>数据源</strong> → F12 获取 <code>sourceIds</code>、<code>dataSourceType</code>', images: ['9'] },
      { color: '#d93025', label: 'Step 4 — 特殊处理', desc: '特殊类 <strong>HDFS 数据源</strong>：新建 MySQL→Hive 同步脚本 → <strong>向导转脚本</strong> → 获取 <code>hadoopConfig</code> 值', images: ['9'] },
    ],
  },
  2: {
    title: '任务列表清单 — 参数获取指南',
    paramTable: [
      ['任务名称', '任务唯一名称', '通过待迁移的系统上获取'],
      ['任务类型', '项目类型', '通过待迁移的系统上获取'],
      ['上游依赖', '任务直接上游依赖，多个通过逗号分隔', '通过待迁移的系统上获取'],
      ['调度时间', '任务在上游系统的具体起调时间', '通过待迁移的系统上获取'],
      ['调度类型', '任务在上游系统的调度类型', '通过待迁移的系统上获取'],
    ],
    exampleTasks: [
      { name: 'root', type: '虚节点', typeClass: 'gray', dep: '无', time: '00:00', sched: '天', schedClass: 'blue' },
      { name: 'mysql2hive_01', type: '数据同步', typeClass: 'green', dep: 'root', time: '01:30', sched: '天', schedClass: 'blue' },
      { name: 'mysql2hive_02', type: '数据同步', typeClass: 'green', dep: 'root', time: '1', sched: '小时', schedClass: 'orange' },
      { name: 'test_sparksql', type: 'SparkSql', typeClass: 'purple', dep: 'mysql2hive_01, mysql2hive_02', time: '05:00', sched: '天', schedClass: 'blue' },
    ],
    deps: [
      { from: 'root', to: 'mysql2hive_01' },
      { from: 'root', to: 'mysql2hive_02' },
      { from: 'mysql2hive_01', to: 'test_sparksql' },
      { from: 'mysql2hive_02', to: 'test_sparksql' },
    ],
  },
  3: {
    title: '任务脚本清单 — 内容参数获取指南',
    paramTable: [
      ['任务名称', '和任务列表清单中任务名称一一对应', '通过待迁移的系统上获取'],
      ['目标项目', '迁移到数栈目标项目的名称', '通过待迁移的系统上获取'],
      ['脚本内容', '以 JSON 格式存储字段映射或 SQL 等脚本内容', '通过待迁移的系统上获取'],
    ],
    scripts: [
      {
        name: 'mysql2hive_01', type: '数据同步', typeClass: 'green',
        desc: '源：ZY_test_MYSQL (MySQL) → 目标：ZY_test_HADOOP (HDFS) · 表名：students',
        fields: [
          ['age', 'int', 'id', 'int', 'yes'],
          ['name', 'varchar(100)', 'name', 'string', 'yes'],
          ['id', 'int', 'age', 'int', 'yes'],
        ],
        partition: { name: 'pt', type: 'string' },
      },
      {
        name: 'mysql2hive_02', type: '数据同步', typeClass: 'green',
        desc: '源：MySQL (student_sex) → 目标：HDFS (students_zwq)',
        fields: [
          ['id', 'int', 'id', 'int', 'yes'],
          ['name', 'varchar(255)', 'name', 'string', 'yes'],
          ['age', 'int', 'age', 'int', 'yes'],
          ['sex', 'int', '-', '-', 'no'],
        ],
        partition: { name: 'pt', type: 'string' },
      },
      {
        name: 'test_sparksql', type: 'SparkSql', typeClass: 'purple',
        sql: 'select * from students',
        params: 'spark.executor.cores=2\nspark.executor.memory=2g',
      },
    ],
  },
};

function showGuide() {
  const activePanel = document.querySelector('.panel.active');
  if (!activePanel) return;
  const tabIdx = parseInt(activePanel.getAttribute('data-panel'));
  const guide = GUIDE_STEPS[tabIdx];
  if (!guide) return;

  document.getElementById('guide-title').textContent = guide.title;

  let html = '';

  // 参数表格
  if (guide.paramTable && guide.paramTable.length) {
    html += '<div class="guide-param-section"><h4>参数说明</h4>';
    html += '<table class="guide-param-table"><thead><tr><th>参数名</th><th>说明</th><th>获取方式</th></tr></thead><tbody>';
    guide.paramTable.forEach(r => {
      html += `<tr><td><code>${escHtml(r[0])}</code></td><td>${escHtml(r[1])}</td><td>${escHtml(r[2])}</td></tr>`;
    });
    html += '</tbody></table></div>';
  }

  // 步骤流程（Tab 0, 1）
  if (guide.steps && guide.steps.length) {
    html += '<div class="guide-flow-title">操作步骤</div>';
    guide.steps.forEach((step, i) => {
      const isLast = i === guide.steps.length - 1;
      html += `<div class="guide-step-item">
        <div class="guide-step-left">
          <div class="guide-step-num" style="background:${step.color}">${i + 1}</div>
          ${isLast ? '' : `<div class="guide-step-connector" style="background:${step.color}"></div>`}
        </div>
        <div class="guide-step-card" style="border-left-color:${step.color}">
          <div class="guide-step-label" style="color:${step.color}">${step.label}</div>
          <div class="guide-step-desc">${step.desc}</div>`;
      if (step.images && step.images.length) {
        const layoutClass = step.layout === 'double' ? 'double' : 'single';
        html += `<div class="guide-step-images ${layoutClass}">`;
        step.images.forEach(imgId => {
          html += `<img src="/static/images/guide/image${imgId}.png" alt="${step.label}" onclick="openGuideImage(this.src)">`;
        });
        html += '</div>';
      }
      html += '</div></div>';
    });

    // 结果展示（仅 Tab 0）
    if (guide.result && guide.result.length) {
      html += '<div class="guide-config-card" style="margin-top:20px"><h4>获取到的参数值</h4>';
      html += '<div class="guide-config-kv">';
      guide.result.forEach(r => {
        html += `<div class="guide-kv-item"><div class="gkv-label">${escHtml(r[0])}</div><div class="gkv-value">${escHtml(r[1])}</div></div>`;
      });
      html += '</div></div>';
    }
  }

  // 任务列表示例（Tab 2）
  if (guide.exampleTasks && guide.exampleTasks.length) {
    html += '<div class="guide-flow-title">任务列表示例</div>';
    html += '<table class="guide-task-table"><thead><tr><th>任务名称</th><th>任务类型</th><th>上游依赖</th><th>调度时间</th><th>调度类型</th></tr></thead><tbody>';
    guide.exampleTasks.forEach(t => {
      html += `<tr>
        <td><strong>${escHtml(t.name)}</strong></td>
        <td><span class="guide-badge ${t.typeClass}">${escHtml(t.type)}</span></td>
        <td>${escHtml(t.dep)}</td><td>${escHtml(t.time)}</td>
        <td><span class="guide-badge ${t.schedClass}">${escHtml(t.sched)}</span></td>
      </tr>`;
    });
    html += '</tbody></table>';

    // 依赖关系图
    if (guide.deps && guide.deps.length) {
      html += '<div class="guide-flow-title">任务依赖关系</div>';
      html += '<div class="guide-dep-svg-wrap">';
      html += `<svg width="680" height="300" viewBox="0 0 680 300">
        <defs><marker id="gArrow" markerWidth="10" markerHeight="7" refX="10" refY="3.5" orient="auto">
          <polygon points="0 0, 10 3.5, 0 7" fill="#5f6368"/>
        </marker></defs>
        <rect x="280" y="20" width="120" height="46" rx="23" fill="#f3f4f6" stroke="#6b7280" stroke-width="2"/>
        <text x="340" y="48" text-anchor="middle" font-size="14" font-weight="600" fill="#6b7280">root (虚节点)</text>
        <line x1="310" y1="66" x2="170" y2="130" stroke="#5f6368" stroke-width="2" marker-end="url(#gArrow)"/>
        <line x1="370" y1="66" x2="510" y2="130" stroke="#5f6368" stroke-width="2" marker-end="url(#gArrow)"/>
        <rect x="60" y="135" width="220" height="46" rx="23" fill="#f0fdf4" stroke="#16a34a" stroke-width="2"/>
        <text x="170" y="163" text-anchor="middle" font-size="14" font-weight="600" fill="#16a34a">mysql2hive_01 (天)</text>
        <rect x="400" y="135" width="220" height="46" rx="23" fill="#fffbeb" stroke="#d97706" stroke-width="2"/>
        <text x="510" y="163" text-anchor="middle" font-size="14" font-weight="600" fill="#d97706">mysql2hive_02 (小时)</text>
        <line x1="170" y1="181" x2="310" y2="235" stroke="#5f6368" stroke-width="2" marker-end="url(#gArrow)"/>
        <line x1="510" y1="181" x2="370" y2="235" stroke="#5f6368" stroke-width="2" marker-end="url(#gArrow)"/>
        <rect x="240" y="240" width="200" height="46" rx="23" fill="#faf5ff" stroke="#9333ea" stroke-width="2"/>
        <text x="340" y="268" text-anchor="middle" font-size="14" font-weight="600" fill="#9333ea">test_sparksql (天)</text>
      </svg>`;
      html += '</div>';
    }
  }

  // 脚本示例（Tab 3）
  if (guide.scripts && guide.scripts.length) {
    html += '<div class="guide-flow-title">任务脚本示例</div>';
    guide.scripts.forEach((s, si) => {
      html += `<div class="guide-config-card" style="border-left-color:${si === 0 ? '#16a34a' : si === 1 ? '#d97706' : '#9333ea'}">
        <h4>${escHtml(s.name)} <span class="guide-badge ${s.typeClass}" style="margin-left:6px">${escHtml(s.type)}</span></h4>`;
      if (s.desc) {
        html += `<p style="font-size:12px;color:#6b7280;margin-bottom:10px">${escHtml(s.desc)}</p>`;
      }
      if (s.fields) {
        html += '<table class="guide-mapping-table"><thead><tr><th>源字段</th><th>源类型</th><th></th><th>目标字段</th><th>目标类型</th><th>是否映射</th></tr></thead><tbody>';
        s.fields.forEach(f => {
          html += `<tr>
            <td><code>${escHtml(f[0])}</code></td><td>${escHtml(f[1])}</td>
            <td class="arrow-cell">→</td>
            <td><code>${escHtml(f[2])}</code></td><td>${escHtml(f[3])}</td>
            <td><span class="${f[4] === 'yes' ? 'guide-tag-yes' : 'guide-tag-no'}">${f[4] === 'yes' ? '是' : '否'}</span></td>
          </tr>`;
        });
        if (s.partition) {
          html += `<tr style="background:#fffbeb"><td colspan="2"><strong>分区字段</strong></td><td class="arrow-cell">→</td><td><code>${escHtml(s.partition.name)}</code></td><td>${escHtml(s.partition.type)}</td><td>-</td></tr>`;
        }
        html += '</tbody></table>';
      }
      if (s.sql) {
        html += `<div class="guide-kv-item" style="margin-bottom:10px"><div class="gkv-label">SQL 语句</div><div class="gkv-value" style="font-size:14px"><code>${escHtml(s.sql)}</code></div></div>`;
      }
      if (s.params) {
        html += `<div><div class="gkv-label" style="font-size:10px;margin-bottom:6px">Spark 任务参数</div><div class="guide-code-block">${escHtml(s.params)}</div></div>`;
      }
      html += '</div>';
    });
  }

  document.getElementById('guide-body').innerHTML = html;
  document.getElementById('guide-overlay').style.display = 'flex';
}

function hideGuide() {
  document.getElementById('guide-overlay').style.display = 'none';
  document.getElementById('imgZoom').classList.remove('active');
}

function openGuideImage(src) {
  document.getElementById('imgZoomSrc').src = src;
  document.getElementById('imgZoom').classList.add('active');
  event.stopPropagation();
}

function closeGuideImage() {
  document.getElementById('imgZoom').classList.remove('active');
}

// Close modals on Escape
document.addEventListener('keydown', function(e) {
  if (e.key === 'Escape') {
    hideGuide();
    hideFlowchart();
    hidePreview();
    hideDirSelect();
    closeGuideImage();
  }
});

// ============================================================
// Directory Selection Modal
// ============================================================
async function showDirSelect() {
  const now = new Date();
  const pad = n => String(n).padStart(2, '0');
  const defaultName = `${now.getFullYear()}${pad(now.getMonth()+1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;

  document.getElementById('dir-name').value = '';
  document.getElementById('dir-name').placeholder = defaultName;
  document.getElementById('dir-default-name').textContent = defaultName;
  document.getElementById('dir-path-display').textContent = defaultName + '/';
  document.getElementById('dir-select-overlay').style.display = 'flex';

  // 加载版本列表
  const vs = document.getElementById('dir-version-select');
  vs.innerHTML = '<option value="">最新版本（默认）</option>';
  try {
    const resp = await fetch('/api/versions');
    const data = await resp.json();
    if (!data.error && data.length > 0) {
      data.forEach(v => {
        vs.innerHTML += `<option value="${v.filename}">${v.filename}</option>`;
      });
    }
  } catch (e) {}

  // 实时预览
  const input = document.getElementById('dir-name');
  input.oninput = () => {
    const val = input.value.trim() || defaultName;
    document.getElementById('dir-path-display').textContent = val + '/';
  };
}

function hideDirSelect() {
  document.getElementById('dir-select-overlay').style.display = 'none';
}

function confirmDirAndRun() {
  const now = new Date();
  const pad = n => String(n).padStart(2, '0');
  const defaultName = `${now.getFullYear()}${pad(now.getMonth()+1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;

  let batchName = document.getElementById('dir-name').value.trim();
  if (!batchName) batchName = defaultName;

  // 获取选中版本
  const verSel = document.getElementById('dir-version-select');
  window._selectedVersion = verSel.value;

  hideDirSelect();
  window._batchName = batchName;
  doGenerateAndRun();
}

function buildPreviewHTML() {
  // Tab 1: 数栈初始化
  let html = '<div class="preview-section"><h3>1. 数栈初始化</h3>';
  const pubKeys = Object.keys(STATE.publicInfo);
  if (pubKeys.length === 0) {
    html += '<p class="preview-empty">无参数</p>';
  } else {
    html += '<table class="preview-table"><tr><th>Key</th><th>Value</th></tr>';
    pubKeys.forEach(k => {
      html += `<tr><td>${escHtml(k)}</td><td>${escHtml(STATE.publicInfo[k] || '')}</td></tr>`;
    });
    html += '</table>';
  }
  html += '</div>';

  // Tab 2: 数据源
  html += '<div class="preview-section"><h3>2. 数据源 (' + STATE.dataSources.length + ')</h3>';
  if (STATE.dataSources.length === 0) {
    html += '<p class="preview-empty">无数据源</p>';
  } else {
    html += '<div class="preview-cards">';
    STATE.dataSources.forEach(ds => {
      const rawKeys = Object.keys(ds.raw);
      html += `<div class="preview-card">
        <strong>${escHtml(ds.name)}</strong>
        <span class="preview-tag">${dsTypeLabel(ds.type)}</span>
        <span class="preview-meta">${rawKeys.length} 个配置项: ${rawKeys.slice(0,5).join(', ')}${rawKeys.length > 5 ? '...' : ''}</span>
      </div>`;
    });
    html += '</div>';
  }
  html += '</div>';

  // Tab 3: 任务调度
  html += '<div class="preview-section"><h3>3. 任务调度 (' + STATE.taskSchedules.length + ')</h3>';
  if (STATE.taskSchedules.length === 0) {
    html += '<p class="preview-empty">无任务</p>';
  } else {
    html += '<table class="preview-table"><tr><th>任务名称</th><th>任务类型</th><th>上游依赖</th><th>调度</th></tr>';
    STATE.taskSchedules.forEach(s => {
      html += `<tr>
        <td>${escHtml(s.task_name || '(unnamed)')}</td>
        <td><span class="preview-tag">${escHtml(s.task_type)}</span></td>
        <td>${escHtml(s.dependency || '无')}</td>
        <td>${escHtml(s.schedule_type)} / ${escHtml(s.schedule_time)}</td>
      </tr>`;
    });
    html += '</table>';
  }
  html += '</div>';

  // Tab 4: 任务脚本
  html += '<div class="preview-section"><h3>4. 任务脚本 (' + STATE.taskScripts.length + ')</h3>';
  if (STATE.taskScripts.length === 0) {
    html += '<p class="preview-empty">无脚本</p>';
  } else {
    html += '<div class="preview-cards">';
    STATE.taskScripts.forEach(s => {
      const fmtLabel = scriptFormatLabel(s.format);
      let detail = '';
      if (s.format === 'data_sync') {
        detail = (s.mappings || s.fields || []).length + ' 个字段映射' + (s.is_new_format ? ' (新格式)' : ' (旧格式)');
      } else if (s.format === 'sql') {
        const sqlPreview = (s.sqlText || '').substring(0, 60);
        detail = 'SQL: ' + escHtml(sqlPreview) + (s.sqlText && s.sqlText.length > 60 ? '...' : '');
      }
      html += `<div class="preview-card">
        <strong>${escHtml(s.task_name || '(unnamed)')}</strong>
        <span class="preview-tag">${fmtLabel}</span>
        <span class="preview-meta">目标项目: ${escHtml(s.target_project || '-')} | ${detail}</span>
      </div>`;
    });
    html += '</div>';
  }
  html += '</div>';

  // 汇总
  html += '<div class="preview-summary"><strong>汇总:</strong> ';
  html += Object.keys(STATE.publicInfo).length + ' 参数 | ';
  html += STATE.dataSources.length + ' 数据源 | ';
  html += STATE.taskSchedules.length + ' 任务 | ';
  html += STATE.taskScripts.length + ' 脚本';
  html += '</div>';

  return html;
}

// ============================================================
// Import Dialog (合并上传 + 生成模板)
// ============================================================
let _importSelectedFile = null;

// Migrate Dialog (外部中台迁移导入)
// ============================================================
let _migrateSelectedFile = null;

function showMigrateDialog() {
  document.getElementById('migrate-overlay').style.display = 'flex';
  _migrateSelectedFile = null;
  document.getElementById('migrate-platform').value = 'auto';
  document.getElementById('migrate-file-name').textContent = '点击选择导出 JSON 文件';
  document.getElementById('migrate-file-input').value = '';
  document.getElementById('btn-migrate-confirm').disabled = true;
}

function closeMigrateDialog() {
  document.getElementById('migrate-overlay').style.display = 'none';
}

function onMigrateFileSelect(input) {
  const file = input.files[0];
  if (!file) return;
  _migrateSelectedFile = file;
  document.getElementById('migrate-file-name').textContent = file.name;
  document.getElementById('btn-migrate-confirm').disabled = false;
}

async function confirmMigrate() {
  if (!_migrateSelectedFile) return;
  const btn = document.getElementById('btn-migrate-confirm');
  const platform = document.getElementById('migrate-platform').value;
  btn.disabled = true; btn.textContent = '解析中...';
  try {
    const rawText = await _migrateSelectedFile.text();
    const data = JSON.parse(rawText);
    const res = await fetch('/api/migrate', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ platform, data }),
    });
    const result = await res.json();
    if (!res.ok || result.error) {
      showToast(result.error || '解析失败', 'error');
      return;
    }
    applyMigrateState(result);
    closeMigrateDialog();
    showToast(`解析完成：${result.state.task_schedules.length} 个任务，${result.state.task_scripts.length} 个脚本`, 'success');
  } catch (e) {
    showToast('解析失败: ' + e.message, 'error');
  } finally {
    btn.disabled = false; btn.textContent = '开始解析';
  }
}

function applyMigrateState(result) {
  const state = result.state || {};
  STATE.publicInfo = state.public_info || {};
  STATE.dataSources = (state.data_sources || []).map(ds => ({
    name: ds.name || '', type: ds.type || 1, raw: ds.raw || {},
  }));
  STATE.taskSchedules = (state.task_schedules || []).map(s => ({
    task_name: s.task_name || '',
    task_type: s.task_type || '数据同步',
    dependency: s.dependency || '无',
    schedule_time: s.schedule_time || '00:00',
    schedule_type: s.schedule_type || '天',
  }));
  STATE.taskScripts = (state.task_scripts || []).map(s => {
    const entry = { task_name: s.task_name || '', target_project: s.target_project || '', format: s.format || 'empty' };
    if (s.format === 'sql' || SCRIPT_FORMATS[s.format]?.sections?.includes('script-sql-section')) { entry.sqlText = s.sqlText || ''; entry.taskParams = s.taskParams || ''; }
    else if (s.format === 'data_sync') { entry.mappings = s.mappings || s.fields || []; entry.partition = s.partition || {}; entry.is_new_format = s.is_new_format || true; }
    return entry;
  });
  // 若已选择项目（数栈初始化 tab），自动填充目标项目
  if (STATE.publicInfo.projectName) {
    STATE.taskScripts.forEach(s => { if (!s.target_project) s.target_project = STATE.publicInfo.projectName; });
  }
  renderAll();
  updateBadges();
  initQuickSelect();
  // 若有告警提示
  if (result.warnings && result.warnings.length > 0) {
    console.warn('[Migrate] 适配器告警:', result.warnings);
    showToast(`解析完成，${result.warnings.length} 条告警（见控制台）`, 'info');
  }
}

function showImportDialog() {
  document.getElementById('import-overlay').style.display = 'flex';
  _importSelectedFile = null;
  document.getElementById('import-file-name').textContent = '点击选择文件，或拖拽到此处';
  document.getElementById('import-file-name').style.display = '';
  document.getElementById('import-file-info').style.display = 'none';
  document.getElementById('import-upload-zone').classList.remove('has-file');
  document.getElementById('btn-import-confirm').disabled = true;
  document.getElementById('import-file-input').value = '';
}

function closeImportDialog() {
  document.getElementById('import-overlay').style.display = 'none';
}

async function generateAndDownload() {
  syncHotToState();
  const payload = buildPayload();
  try {
    const res = await fetch('/api/generate', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.success) {
      // 直接通过模板下载接口下载
      const a = document.createElement('a');
      a.href = '/api/template/download';
      a.download = 'publicService_info.xlsx';
      document.body.appendChild(a); a.click(); document.body.removeChild(a);
      showToast('模板已下载', 'success');
    } else {
      showToast(data.error || '生成失败', 'error');
    }
  } catch (e) {
    showToast('生成失败: ' + e.message, 'error');
  }
}

function onImportFileSelect(input) {
  const file = input.files[0];
  if (!file) return;
  _importSelectedFile = file;
  document.getElementById('import-file-name').textContent = file.name;
  document.getElementById('import-upload-zone').classList.add('has-file');
  document.getElementById('btn-import-confirm').disabled = false;
}

async function confirmImport() {
  if (!_importSelectedFile) return;
  const btn = document.getElementById('btn-import-confirm');
  btn.disabled = true; btn.textContent = '导入中...';
  try {
    await loadXlsx(_importSelectedFile);
    closeImportDialog();
  } catch (e) {
    showToast('导入失败: ' + e.message, 'error');
  } finally {
    btn.disabled = false; btn.textContent = '确认导入';
  }
}

// ============================================================
// Generate xlsx
// ============================================================
async function generateXlsx() {
  // 先弹出预览
  syncHotToState();
  showPreviewBefore('generate');
}

async function doGenerateXlsx() {
  const btn = document.getElementById('btn-generate');
  if (btn) { btn.disabled = true; btn.textContent = '生成中...'; }

  const payload = buildPayload();

  try {
    const res = await fetch('/api/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.error) {
      showToast(data.error, 'error');
    } else {
      showToast(data.message || 'Excel generated', 'success');
      appendLog('success', data.message + '\n');
      if (data.batch_ts) {
        appendLog('info', '批次: ' + data.batch_ts + '\n');
      }
    }
  } catch (e) {
    showToast('Generation failed: ' + e.message, 'error');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '生成 xlsx'; }
  }
}

async function doGenerateAndRun() {
  openLogPanel();
  // 先生成 xlsx
  appendLog('info', 'Step 1/2: Generating xlsx...\n');
  const payload = buildPayload();
  const btnRun = document.getElementById('btn-run');
  if (btnRun) { btnRun.disabled = true; btnRun.textContent = '生成中...'; }

  try {
    const res = await fetch('/api/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.error) {
      showToast(data.error, 'error');
      appendLog('error', data.error + '\n');
      return;
    }
    showToast(data.message || 'Excel generated', 'success');
    appendLog('success', data.message + '\n');
  } catch (e) {
    showToast('Generation failed: ' + e.message, 'error');
    appendLog('error', 'Generation failed: ' + e.message + '\n');
    return;
  } finally {
    if (btnRun) { btnRun.disabled = false; btnRun.textContent = '生成发布包'; }
  }

  // 再执行流水线
  appendLog('info', 'Step 2/2: Running pipeline...\n');
  doRunPipeline();
}

// ============================================================
// Run Pipeline
// ============================================================
async function runPipeline() {
  syncHotToState();

  // 先确保已生成 xlsx
  showPreviewBefore('run');
}

async function doRunPipeline() {
  const btn = document.getElementById('btn-run');
  const logOutput = document.getElementById('log-output');
  const batchName = window._batchName || '';

  btn.disabled = true;
  btn.textContent = '执行中...';
  logOutput.innerHTML = '';
  openLogPanel();
  appendLog('info', '正在启动流水线...\n');
  if (batchName) {
    appendLog('info', '输出目录: output/' + batchName + '/\n');
  }
  if (window._selectedVersion) {
    appendLog('info', '使用版本: ' + window._selectedVersion + '\n');
  }

  try {
    const res = await fetch('/api/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        batch_name: batchName,
        version_file: window._selectedVersion || '',
      }),
    });
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop();
      for (const line of lines) {
        if (line.startsWith('data: ')) {
          try {
            const data = JSON.parse(line.slice(6));
            appendLog(data.level || 'output', data.message);
          } catch (e) {
            appendLog('output', line);
          }
        }
      }
    }
  } catch (e) {
    appendLog('error', 'Pipeline failed: ' + e.message + '\n');
  } finally {
    btn.disabled = false;
    btn.textContent = '执行流水线';
    window._selectedVersion = '';
  }
}

function appendLog(level, text) {
  const output = document.getElementById('log-output');
  const span = document.createElement('span');
  span.className = 'log-' + level;
  span.textContent = text;
  output.appendChild(span);
  output.scrollTop = output.scrollHeight;
}

function clearLogs() {
  document.getElementById('log-output').innerHTML = '';
}

function toggleLogCollapse() {
  const panel = document.getElementById('log-panel');
  const btn = document.getElementById('btn-toggle-log');
  panel.classList.toggle('collapsed');
  btn.textContent = panel.classList.contains('collapsed') ? '展开' : '收起';
}

function closeLogPanel() {
  const panel = document.getElementById('log-panel');
  panel.classList.remove('visible');
}

function openLogPanel() {
  const panel = document.getElementById('log-panel');
  panel.classList.remove('collapsed');
  panel.classList.add('visible');
  document.getElementById('btn-toggle-log').textContent = '收起';
}

// ============================================================
// Build Payload
// ============================================================
function buildPayload() {
  return {
    public_info: STATE.publicInfo,
    data_sources: STATE.dataSources,
    task_schedules: STATE.taskSchedules,
    task_scripts: STATE.taskScripts.map(s => {
      const entry = { task_name: s.task_name, target_project: s.target_project, format: s.format };
      // 按格式附加特定字段
      if (s.format === 'sql' || SCRIPT_FORMATS[s.format]?.sections?.includes('script-sql-section')) {
        // 脚本类格式（sql / Shell / Python / SparkSql / HiveSql / FlinkSql / MySQL...）共用 sqlText
        entry.sqlText = s.sqlText || '';
        entry.taskParams = s.taskParams || '';
      } else if (s.format === 'data_sync') {
        entry.mappings = s.mappings || s.fields || [];
        entry.is_new_format = s.is_new_format || !!(s.mappings && s.mappings.length);
        entry.partition = s.partition || {};
      }
      // 新格式扩展：在此添加 else if (s.format === 'xxx') { ... }
      return entry;
    }),
  };
}

// ============================================================
// Default Data
// ============================================================
function loadDefaults() {
  STATE.publicInfo = {
    tenantId: '',
    projectId: '',
    nodePid: '33357',
    yarnResourceName: 'default',
  };
  STATE.dataSources = [
    { name: 'zy_test_MYSQL', type: 1, raw: {
      dataSourceName: 'zy_test_MYSQL', dataSourceType: 1, sourceIds: 1, dtCenterSourceId: 1,
      jdbc: 'jdbc:mysql://172.16.114.43:3306/zy_test?useUnicode=true&characterEncoding=utf8',
      username: 'root', password: ''
    }},
    { name: 'zy_test_HADOOP', type: 45, raw: {
      dataSourceName: 'zy_test_HADOOP', dataSourceType: 45, sourceIds: 1, dtCenterSourceId: 1,
      defaultFS: 'hdfs://ns1', hadoopConfig: '{}', path: '/user/hive/warehouse', fileType: 'orc'
    }},
  ];
  STATE.taskSchedules = [
    { task_name: 'root', task_type: '虚节点', dependency: '无', schedule_time: '00:00', schedule_type: '天' },
    { task_name: 'mysql_pg_1', task_type: '数据同步', dependency: 'root', schedule_time: '01:30', schedule_type: '天' },
    { task_name: 'mysql_pg_2', task_type: '数据同步', dependency: 'root', schedule_time: '每1小时', schedule_type: '小时' },
    { task_name: 'test_sparksql', task_type: 'SparkSql', dependency: 'mysql_pg_1,mysql_pg_2', schedule_time: '05:00', schedule_type: '天' },
  ];
  STATE.taskScripts = [
    { task_name: 'mysql_pg_1', target_project: 'zy_test001', format: 'data_sync', is_new_format: true,
      mappings: [
        { "源名称": "红狼mysql", "源表类型": "mysql", "源表表名": "t_dtinsight_test", "源表字段": "name", "源表字段类型": "varchar(255)", "是否映射": "是", "目标名称": "zy_postgresql", "目标表类型": "postgresql", "目标表表名": "t_dtinsight_test", "目标表字段": "name", "目标表字段类型": "varchar(255)" },
      ],
    },
    { task_name: 'mysql_pg_2', target_project: 'zy_test001', format: 'data_sync', is_new_format: true,
      mappings: [
        { "源名称": "红狼mysql", "源表类型": "mysql", "源表表名": "customer", "源表字段": "customer_name", "源表字段类型": "varchar(100)", "是否映射": "是", "目标名称": "zy_postgresql", "目标表类型": "postgresql", "目标表表名": "customer_info", "目标表字段": "customer_name", "目标表字段类型": "varchar(255)" },
      ],
    },
    { task_name: 'test_sparksql', target_project: 'zy_test001', format: 'sql',
      sqlText: "SELECT * FROM students WHERE dt = '${dt}'",
      taskParams: '',
    },
  ];
  renderAll();
  updateBadges();
}

// ============================================================
// Toast
// ============================================================
function showToast(msg, type) {
  const existing = document.querySelector('.toast');
  if (existing) existing.remove();
  const toast = document.createElement('div');
  toast.className = 'toast toast-' + type;
  toast.textContent = msg;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 3000);
}

// ============================================================
// Tab2: 从数据库获取数据源
// ============================================================
let _dsFetchTenants = [];
let _dsFetchProjects = [];

async function initDsFetchDropdowns() {
  try {
    const resp = await fetch('/api/fetch/tenants');
    if (resp.ok) {
      _dsFetchTenants = await resp.json();
      const sel = document.getElementById('ds-fetch-tenant');
      sel.innerHTML = '<option value="">选择租户</option>';
      _dsFetchTenants.forEach(t => {
        sel.innerHTML += `<option value="${t.tenantId}">${t.tenantName} (${t.tenantId})</option>`;
      });
    }
  } catch (e) { console.error('Failed to load tenants for DS tab:', e); }
  const tid = STATE.publicInfo.tenantId;
  if (tid) {
    document.getElementById('ds-fetch-tenant').value = tid;
    await onDsFetchTenantChange();
  }
}

async function onDsFetchTenantChange() {
  const tid = document.getElementById('ds-fetch-tenant').value;
  const projSel = document.getElementById('ds-fetch-project');
  projSel.innerHTML = '<option value="">选择项目</option>';
  if (!tid) return;
  try {
    const resp = await fetch(`/api/fetch/projects?tenantId=${tid}`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    _dsFetchProjects = await resp.json();
    _dsFetchProjects.forEach(p => {
      projSel.innerHTML += `<option value="${p.projectId}">${p.projectName} (${p.projectId})</option>`;
    });
    const pid = STATE.publicInfo.projectId;
    if (pid && _dsFetchProjects.find(p => String(p.projectId) === String(pid))) {
      projSel.value = pid;
    }
  } catch (e) { console.error('Failed to load projects for DS tab:', e); }
}

async function fetchDsFromDB() {
  const tid = document.getElementById('ds-fetch-tenant').value;
  const pid = document.getElementById('ds-fetch-project').value;
  if (!tid || !pid) { showToast('请先选择租户和项目', 'error'); return; }
  try {
    const resp = await fetch('/api/fetch/datasource', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tenantId: tid, projectId: pid }),
    });
    const data = await resp.json();
    if (data.error) { showToast(data.error, 'error'); return; }
    const sources = data.data_sources || [];
    if (sources.length === 0) { showToast('未找到数据源', 'warning'); return; }
    sources.forEach(src => {
      const idx = STATE.dataSources.findIndex(ds => ds.name === src.name);
      if (idx >= 0) STATE.dataSources[idx] = src;
      else STATE.dataSources.push(src);
    });
    renderDsList();
    updateBadges();
    showToast(`从数据库获取到 ${sources.length} 个数据源`, 'success');
  } catch (e) {
    showToast('获取失败: ' + e.message, 'error');
  }
}

// ============================================================
// DB Config — 数据库连接配置
// ============================================================
async function showDbConfig() {
  document.getElementById('db-config-overlay').style.display = 'flex';
  document.getElementById('dbcfg-msg').style.display = 'none';
  try {
    const resp = await fetch('/api/db-config');
    const cfg = await resp.json();
    document.getElementById('dbcfg-host').value = cfg.host || '';
    document.getElementById('dbcfg-port').value = cfg.port || 3306;
    document.getElementById('dbcfg-user').value = cfg.user || '';
    document.getElementById('dbcfg-password').value = cfg.password || '';
  } catch (e) {}
}

function closeDbConfig() {
  document.getElementById('db-config-overlay').style.display = 'none';
}

async function saveDbConfig() {
  const cfg = {
    host: document.getElementById('dbcfg-host').value.trim(),
    port: parseInt(document.getElementById('dbcfg-port').value) || 3306,
    user: document.getElementById('dbcfg-user').value.trim(),
    password: document.getElementById('dbcfg-password').value,
  };
  if (!cfg.host) { showToast('主机地址不能为空', 'error'); return; }

  const resp = await fetch('/api/db-config', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cfg),
  });
  const data = await resp.json();
  if (data.error) { showToast(data.error, 'error'); return; }

  // 测试连接
  try {
    const testResp = await fetch('/api/fetch/tenants');
    if (!testResp.ok) throw new Error('连接失败');
    const tenants = await testResp.json();
    const msg = document.getElementById('dbcfg-msg');
    msg.textContent = `连接成功！获取到 ${tenants.length} 个租户`;
    msg.style.background = 'var(--success-light)';
    msg.style.color = 'var(--success)';
    msg.style.display = 'block';
    showToast('数据库配置已保存并验证', 'success');
  } catch (e) {
    const msg = document.getElementById('dbcfg-msg');
    msg.textContent = '配置已保存，但连接测试失败: ' + e.message;
    msg.style.background = 'var(--danger-light)';
    msg.style.color = 'var(--danger)';
    msg.style.display = 'block';
  }
}

// ============================================================
// Version Management
// ============================================================
let _vmVersions = [];
let _vmSelected = new Set();

async function showVersionMgr() {
  document.getElementById('version-mgr-overlay').style.display = 'flex';
  document.getElementById('compare-result').style.display = 'none';
  _vmSelected.clear();
  await refreshVersionList();
}

function closeVersionMgr() {
  document.getElementById('version-mgr-overlay').style.display = 'none';
}

async function refreshVersionList() {
  const status = document.getElementById('vm-status');
  status.textContent = '加载中...';
  try {
    const resp = await fetch('/api/versions');
    const data = await resp.json();
    if (data.error) { status.textContent = data.error; return; }
    _vmVersions = data;
    renderVersionTable();
    status.textContent = `共 ${data.length} 个版本`;
  } catch (e) {
    status.textContent = '加载失败: ' + e.message;
  }
}

function renderVersionTable() {
  const tbody = document.getElementById('version-tbody');
  const allCheck = document.getElementById('vm-select-all');
  allCheck.checked = false;
  _vmSelected.clear();
  document.getElementById('btn-compare').disabled = true;

  if (_vmVersions.length === 0) {
    tbody.innerHTML = '<tr><td colspan="8" style="padding:16px;text-align:center;color:var(--text-muted)">暂无版本记录</td></tr>';
    return;
  }

  tbody.innerHTML = _vmVersions.map((v, i) => {
    const mtime = new Date(v.mtime * 1000).toLocaleString('zh-CN');
    const size = (v.size / 1024).toFixed(1) + 'KB';
    return `<tr style="border-bottom:1px solid var(--border);${i%2===0?'background:var(--bg-card)':''}">
      <td style="padding:8px;text-align:center"><input type="checkbox" value="${v.filename}" onchange="onVmCheck(this)"></td>
      <td style="padding:8px;word-break:break-all" title="${v.filename}">${v.filename}</td>
      <td style="padding:8px;font-size:11px">${mtime}</td>
      <td style="padding:8px">${size}</td>
      <td style="padding:8px">${v.tenantId||'-'}</td>
      <td style="padding:8px">${v.projectId||'-'}</td>
      <td style="padding:8px">${v.taskCount||0}</td>
      <td style="padding:4px">
        <button class="btn btn-xs" style="color:var(--danger);background:none;border:none;cursor:pointer" onclick="deleteVersion('${v.filename}')" title="删除">✕</button>
      </td>
    </tr>`;
  }).join('');
}

function onVmCheck(cb) {
  if (cb.checked) _vmSelected.add(cb.value);
  else _vmSelected.delete(cb.value);
  document.getElementById('btn-compare').disabled = _vmSelected.size !== 2;
  document.getElementById('vm-select-all').checked = _vmSelected.size === _vmVersions.length;
}

function toggleAllVersion(cb) {
  if (cb.checked) _vmVersions.forEach(v => _vmSelected.add(v.filename));
  else _vmSelected.clear();
  document.querySelectorAll('#version-tbody input[type=checkbox]').forEach(c => {
    c.checked = cb.checked;
  });
  document.getElementById('btn-compare').disabled = _vmSelected.size !== 2;
}

async function compareVersions() {
  const arr = [..._vmSelected];
  if (arr.length !== 2) return;
  const file1 = _vmVersions.find(v => v.filename === arr[0]);
  const file2 = _vmVersions.find(v => v.filename === arr[1]);
  // Older = file1, Newer = file2
  if (file1 && file2 && file1.mtime > file2.mtime) {
    [arr[0], arr[1]] = [arr[1], arr[0]];
  }
  try {
    const resp = await fetch('/api/versions/compare', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ file1: arr[0], file2: arr[1] }),
    });
    const data = await resp.json();
    if (data.error) { showToast(data.error, 'error'); return; }
    renderCompareResult(arr[0], arr[1], data);
  } catch (e) {
    showToast('对比失败: ' + e.message, 'error');
  }
}

function renderCompareResult(f1, f2, diff) {
  const container = document.getElementById('compare-result');
  const content = document.getElementById('compare-content');
  container.style.display = 'block';

  function fmtSection(title, d) {
    let html = `<div style="margin-bottom:12px"><b>${title}</b><br>`;
    if (Object.keys(d.added).length) {
      html += `<span style="color:var(--success)">+ 新增 ${Object.keys(d.added).length} 项: ${Object.keys(d.added).join(', ')}</span><br>`;
    }
    if (Object.keys(d.removed).length) {
      html += `<span style="color:var(--danger)">- 删除 ${Object.keys(d.removed).length} 项: ${Object.keys(d.removed).join(', ')}</span><br>`;
    }
    if (Object.keys(d.changed).length) {
      html += `<span style="color:var(--warning)">~ 修改 ${Object.keys(d.changed).length} 项:</span><br>`;
      for (const [k, [oldV, newV]] of Object.entries(d.changed)) {
        html += `&nbsp;&nbsp;${k}: <span style="color:var(--danger)">${oldV}</span> → <span style="color:var(--success)">${newV}</span><br>`;
      }
    }
    if (!Object.keys(d.added).length && !Object.keys(d.removed).length && !Object.keys(d.changed).length) {
      html += '<span style="color:var(--text-muted)">无变化</span><br>';
    }
    html += '</div>';
    return html;
  }

  content.innerHTML =
    `<p style="margin-bottom:8px"><b>${f1}</b> ↔ <b>${f2}</b></p>` +
    fmtSection('数栈初始化', diff.publicInfo || {}) +
    fmtSection('数据源配置', diff.dataSources || {}) +
    fmtSection('任务调度', diff.taskSchedules || {}) +
    fmtSection('任务脚本', diff.taskScripts || {});
}

function runWithVersion(filename) {
  closeVersionMgr();
  window._selectedVersion = filename;
  showPreviewBefore('run');
}

async function deleteVersion(filename) {
  if (!confirm(`确定删除 ${filename}？此操作不可恢复。`)) return;
  try {
    const resp = await fetch('/api/versions/delete', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filename }),
    });
    const data = await resp.json();
    if (data.error) { showToast(data.error, 'error'); return; }
    showToast(data.message, 'success');
    await refreshVersionList();
  } catch (e) {
    showToast('删除失败: ' + e.message, 'error');
  }
}

// ============================================================
// Helpers
// ============================================================
function escHtml(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
