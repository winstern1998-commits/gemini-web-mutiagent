// ==UserScript==
// @name         Gemini Web Swarm Runner
// @namespace    https://github.com/winstern1998-commits/gemini-web-mutiagent
// @version      0.3.3
// @description  Multi-agent swarm orchestrator runner for Gemini Web Task Mode (polls /swarm/pending_spawns, spawns isolated Task tabs, injects prompts, auto-closes on DONE).
// @author       winstern1998-commits
// @match        https://gemini.google.com/*
// @grant        GM_xmlhttpRequest
// @grant        GM_openInTab
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @grant        window.close
// @connect      *
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  const DEFAULT_CONFIG = {
    baseUrl: '',
    token: '',
    pollIntervalMs: 4000,
    openActive: false, // false = background tab, true = foreground tab (Phase 2 experiment toggle)
    masterEnabled: true,
    autoCloseOnDone: true,
  };

  const STORAGE_KEY_CFG = 'gemini_swarm_runner_cfg_v1';
  const STORAGE_KEY_LOCK = 'gemini_swarm_master_lock_v1';
  const SESSION_KEY_WORKER = 'gemini_swarm_worker_task_v1';
  const LOCK_TTL_MS = 12000;

  const TAB_ID = 'tab_' + Math.random().toString(36).slice(2, 10);

  function loadConfig() {
    try {
      const raw = GM_getValue(STORAGE_KEY_CFG, null);
      if (raw) {
        return Object.assign({}, DEFAULT_CONFIG, JSON.parse(raw));
      }
    } catch (e) {
      console.warn('[SwarmRunner] Failed to parse config:', e);
    }
    return Object.assign({}, DEFAULT_CONFIG);
  }

  function saveConfig(cfg) {
    GM_setValue(STORAGE_KEY_CFG, JSON.stringify(cfg));
  }

  function parseWorkerContext() {
    // 1. Check URL hash first: #swarm_task_id=<id>&role=<role>
    const hash = (window.location.hash || '').replace(/^#/, '');
    if (hash) {
      const params = new URLSearchParams(hash);
      const taskId = params.get('swarm_task_id');
      if (taskId) {
        const ctx = {
          taskId,
          role: params.get('role') || 'worker',
          injected: false,
        };
        try {
          const prev = JSON.parse(sessionStorage.getItem(SESSION_KEY_WORKER) || 'null');
          if (prev && prev.taskId === taskId) {
            ctx.injected = Boolean(prev.injected);
          }
          sessionStorage.setItem(SESSION_KEY_WORKER, JSON.stringify(ctx));
        } catch (_) {}
        return ctx;
      }
    }
    // 2. Fallback to sessionStorage (Gemini SPA rewrites URL to /app/<chat_id> after sending)
    try {
      const saved = JSON.parse(sessionStorage.getItem(SESSION_KEY_WORKER) || 'null');
      if (saved && saved.taskId) {
        return saved;
      }
    } catch (_) {}
    return null;
  }

  function saveWorkerContext(ctx) {
    try {
      sessionStorage.setItem(SESSION_KEY_WORKER, JSON.stringify(ctx));
    } catch (_) {}
  }

  function clearWorkerContext() {
    try {
      sessionStorage.removeItem(SESSION_KEY_WORKER);
    } catch (_) {}
  }

  function apiRequest(method, path, body) {
    const cfg = loadConfig();
    const url = cfg.baseUrl.replace(/\/+$/, '') + path;
    return new Promise((resolve, reject) => {
      const headers = {};
      if (cfg.token) {
        headers['Authorization'] = 'Bearer ' + cfg.token;
      }
      if (body !== undefined && body !== null) {
        headers['Content-Type'] = 'application/json';
      }
      GM_xmlhttpRequest({
        method,
        url,
        headers,
        data: body !== undefined && body !== null ? JSON.stringify(body) : undefined,
        timeout: 15000,
        onload: (resp) => {
          let json = null;
          try {
            json = JSON.parse(resp.responseText);
          } catch (_) {}
          resolve({ status: resp.status, json, text: resp.responseText });
        },
        onerror: (err) => reject(err),
        ontimeout: () => reject(new Error('Request timeout: ' + path)),
      });
    });
  }

  function sleep(ms) {
    return new Promise((r) => setTimeout(r, ms));
  }

  function isVisible(el) {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  // Verified DOM Anchor 1: Find visible button with text "Task" and click it
  async function ensureTaskModeSelected(timeoutMs = 15000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const candidates = Array.from(document.querySelectorAll('button, [role="button"]'));
      for (const btn of candidates) {
        if (!isVisible(btn)) continue;
        const text = (btn.innerText || btn.textContent || '').trim();
        if (text === 'Task') {
          const ariaPressed = btn.getAttribute('aria-pressed');
          const ariaSelected = btn.getAttribute('aria-selected');
          if (ariaPressed !== 'true' && ariaSelected !== 'true') {
            btn.click();
            console.log('[SwarmRunner] Clicked Task mode button');
            await sleep(600);
          } else {
            console.log('[SwarmRunner] Task mode already active');
          }
          return true;
        }
      }
      await sleep(500);
    }
    console.warn('[SwarmRunner] Task button not found within timeout; continuing with current mode');
    return false;
  }

  // Verified DOM Anchor 2: Wait for [contenteditable="true"], textarea
  async function waitForInputBox(timeoutMs = 45000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const el = document.querySelector('[contenteditable="true"], textarea');
      if (el && isVisible(el)) {
        return el;
      }
      await sleep(500);
    }
    throw new Error('Gemini input box not found within timeout');
  }

  function getEditorText(el) {
    if (!el) return '';
    if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') return el.value || '';
    return el.innerText || el.textContent || '';
  }

  function dispatchEditorEvents(inputEl, text) {
    try {
      inputEl.dispatchEvent(
        new InputEvent('beforeinput', {
          bubbles: true,
          cancelable: true,
          inputType: 'insertText',
          data: text,
        })
      );
    } catch (_) {}
    try {
      inputEl.dispatchEvent(
        new InputEvent('input', {
          bubbles: true,
          cancelable: true,
          inputType: 'insertText',
          data: text,
        })
      );
    } catch (_) {
      inputEl.dispatchEvent(new Event('input', { bubbles: true }));
    }
    inputEl.dispatchEvent(new Event('change', { bubbles: true }));
    inputEl.dispatchEvent(new KeyboardEvent('keyup', { bubbles: true, key: ' ' }));
  }

  // Verified DOM Anchor 2b: Focus + execCommand('insertText') + background-safe DOM fallback
  async function injectPromptText(inputEl, prompt) {
    inputEl.focus();
    await sleep(150);

    if (inputEl.tagName === 'TEXTAREA' || inputEl.tagName === 'INPUT') {
      inputEl.value = '';
    } else {
      try {
        const sel = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents(inputEl);
        sel.removeAllRanges();
        sel.addRange(range);
      } catch (_) {}
    }

    let ok = false;
    try {
      ok = document.execCommand('insertText', false, prompt);
    } catch (_) {
      ok = false;
    }

    // Background tabs (active:false) often ignore focus()/execCommand('insertText')!
    // Verify text actually landed; if not, write directly into editor DOM and fire Angular/Quill events.
    if (!ok || getEditorText(inputEl).trim().length < Math.min(20, prompt.trim().length)) {
      console.log('[SwarmRunner] execCommand did not populate background editor; using direct DOM fallback');
      if (inputEl.tagName === 'TEXTAREA' || inputEl.tagName === 'INPUT') {
        const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
        if (setter) setter.call(inputEl, prompt);
        else inputEl.value = prompt;
      } else {
        // Quill / rich-textarea expects <p> lines inside contenteditable
        inputEl.innerHTML = '';
        const lines = prompt.split('\n');
        for (const line of lines) {
          const p = document.createElement('p');
          if (line.length === 0) {
            p.appendChild(document.createElement('br'));
          } else {
            p.textContent = line;
          }
          inputEl.appendChild(p);
        }
      }
    }

    dispatchEditorEvents(inputEl, prompt);
    await sleep(350);
  }

  // Verified DOM Anchor 3: Strictly single-shot Send click (never double-injects in background tabs)
  async function waitAndClickSend(inputEl, prompt, workerCtx, timeoutMs = 25000) {
    const deadline = Date.now() + timeoutMs;
    let attempt = 0;
    while (Date.now() < deadline) {
      attempt += 1;
      const btn = document.querySelector('button[aria-label="Send message"][aria-disabled="false"]');
      if (btn && !btn.disabled) {
        // Persist injected=true BEFORE clicking so tab discard/reload can never re-send
        workerCtx.injected = true;
        saveWorkerContext(workerCtx);
        btn.click();
        console.log('[SwarmRunner] Clicked Send message button once (attempt ' + attempt + ')');
        // Wait up to 3s for Gemini to accept the submission, without ever clicking a 2nd time
        for (let i = 0; i < 6; i++) {
          await sleep(500);
          if (getEditorText(inputEl).trim().length === 0) break;
        }
        return true;
      }
      // Only nudge Angular BEFORE Send has been clicked
      if (attempt % 7 === 0) {
        if (getEditorText(inputEl).trim().length === 0) {
          await injectPromptText(inputEl, prompt);
        } else {
          dispatchEditorEvents(inputEl, '');
        }
      }
      await sleep(450);
    }
    throw new Error('Send message button did not become enabled within timeout');
  }

  // ---------- Minimal Floating HUD ----------
  function createHud(isWorker, workerCtx) {
    const existing = document.getElementById('gemini-swarm-hud');
    if (existing) existing.remove();

    const el = document.createElement('div');
    el.id = 'gemini-swarm-hud';
    Object.assign(el.style, {
      position: 'fixed',
      left: '14px',
      bottom: '14px',
      zIndex: '2147483647',
      background: 'rgba(17, 24, 39, 0.92)',
      color: '#f3f4f6',
      border: '1px solid rgba(99, 102, 241, 0.55)',
      borderRadius: '10px',
      padding: '8px 10px',
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
      fontSize: '11px',
      lineHeight: '1.4',
      boxShadow: '0 6px 20px rgba(0,0,0,0.35)',
      display: 'flex',
      flexDirection: 'column',
      gap: '6px',
      maxWidth: '340px',
    });

    const titleRow = document.createElement('div');
    titleRow.style.display = 'flex';
    titleRow.style.alignItems = 'center';
    titleRow.style.justifyContent = 'space-between';
    titleRow.style.gap = '8px';

    const statusSpan = document.createElement('span');
    statusSpan.id = 'gemini-swarm-hud-status';
    statusSpan.textContent = isWorker
      ? `SWARM WORKER [${workerCtx.role}] ${workerCtx.taskId}`
      : 'SWARM MASTER';
    statusSpan.style.fontWeight = '700';
    statusSpan.style.color = isWorker ? '#34d399' : '#a5b4fc';
    titleRow.appendChild(statusSpan);

    const detailDiv = document.createElement('div');
    detailDiv.id = 'gemini-swarm-hud-detail';
    detailDiv.style.color = '#d1d5db';
    detailDiv.textContent = 'Initializing...';

    el.appendChild(titleRow);
    el.appendChild(detailDiv);

    if (!isWorker) {
      const btnRow = document.createElement('div');
      btnRow.style.display = 'flex';
      btnRow.style.flexWrap = 'wrap';
      btnRow.style.gap = '5px';

      const makeBtn = (label, onClick) => {
        const b = document.createElement('button');
        b.textContent = label;
        Object.assign(b.style, {
          background: '#1f2937',
          color: '#e5e7eb',
          border: '1px solid #374151',
          borderRadius: '6px',
          padding: '3px 7px',
          fontSize: '11px',
          cursor: 'pointer',
        });
        b.addEventListener('click', onClick);
        return b;
      };

      const cfg = loadConfig();

      const btnMaster = makeBtn(cfg.masterEnabled ? 'Poll: ON' : 'Poll: OFF', () => {
        const c = loadConfig();
        c.masterEnabled = !c.masterEnabled;
        saveConfig(c);
        btnMaster.textContent = c.masterEnabled ? 'Poll: ON' : 'Poll: OFF';
        setHudDetail(c.masterEnabled ? 'Polling enabled' : 'Polling paused');
      });

      const btnActive = makeBtn(cfg.openActive ? 'Tab: FG (active:true)' : 'Tab: BG (active:false)', () => {
        const c = loadConfig();
        c.openActive = !c.openActive;
        saveConfig(c);
        btnActive.textContent = c.openActive ? 'Tab: FG (active:true)' : 'Tab: BG (active:false)';
      });

      const btnCfg = makeBtn('Config', () => promptConfigDialog());

      const btnBoard = makeBtn('Board', () => {
        const c = loadConfig();
        const url = c.baseUrl.replace(/\/+$/, '') + '/board' + (c.token ? '?token=' + encodeURIComponent(c.token) : '');
        GM_openInTab(url, { active: true });
      });

      const btnOrch = makeBtn('+ Orchestrator', async () => {
        const c = loadConfig();
        if (!c.baseUrl || !c.token) {
          setHudDetail('Click [Config] to set Swarm URL & Token first', '#fbbf24');
          return;
        }
        try {
          setHudDetail('Fetching Orchestrator prefix...');
          const resp = await apiRequest('GET', '/swarm/orchestrator_prompt');
          if (resp.status !== 200 || !resp.json || !resp.json.prompt) {
            setHudDetail(`Orchestrator fetch HTTP ${resp.status}`, '#f87171');
            return;
          }
          await ensureTaskModeSelected(8000);
          const inputEl = await waitForInputBox(15000);
          await injectPromptText(inputEl, resp.json.prompt);
          inputEl.focus();
          setHudDetail('Orchestrator prefix injected — type your goal & press Enter!', '#34d399');
        } catch (err) {
          setHudDetail('Inject error: ' + (err && err.message ? err.message : String(err)), '#f87171');
        }
      });
      btnOrch.style.background = '#312e81';
      btnOrch.style.borderColor = '#6366f1';

      btnRow.appendChild(btnOrch);
      btnRow.appendChild(btnMaster);
      btnRow.appendChild(btnActive);
      btnRow.appendChild(btnCfg);
      btnRow.appendChild(btnBoard);
      el.appendChild(btnRow);
    }

    document.body.appendChild(el);
  }

  function setHudDetail(msg, color = '#d1d5db') {
    const d = document.getElementById('gemini-swarm-hud-detail');
    if (d) {
      d.textContent = msg;
      d.style.color = color;
    }
  }

  function promptConfigDialog() {
    const cfg = loadConfig();
    const newUrl = window.prompt('Swarm Server Base URL:', cfg.baseUrl);
    if (newUrl === null) return;
    const newToken = window.prompt('Swarm Bearer Token:', cfg.token);
    if (newToken === null) return;
    cfg.baseUrl = newUrl.trim() || DEFAULT_CONFIG.baseUrl;
    cfg.token = newToken.trim();
    saveConfig(cfg);
    setHudDetail('Config saved. Token len=' + cfg.token.length, '#34d399');
  }

  // ---------- Master Tab Leader Election & Poller ----------
  function acquireOrRenewMasterLock() {
    const now = Date.now();
    let lock = null;
    try {
      lock = JSON.parse(GM_getValue(STORAGE_KEY_LOCK, 'null'));
    } catch (_) {}
    if (!lock || lock.id === TAB_ID || now - lock.ts > LOCK_TTL_MS) {
      GM_setValue(STORAGE_KEY_LOCK, JSON.stringify({ id: TAB_ID, ts: now }));
      return true;
    }
    return false;
  }

  const spawnedTabs = new Map();

  async function reapFinishedTabs() {
    const cfg = loadConfig();
    if (!cfg.autoCloseOnDone || !cfg.token || spawnedTabs.size === 0) return;
    for (const [taskId, handle] of Array.from(spawnedTabs.entries())) {
      if (!handle || handle.closed) {
        spawnedTabs.delete(taskId);
        continue;
      }
      try {
        const resp = await apiRequest('GET', `/swarm/task/${encodeURIComponent(taskId)}`);
        if (resp.status === 200 && resp.json) {
          const st = resp.json.state;
          if (st === 'DONE' || st === 'FAILED' || st === 'CANCELLED') {
            console.log('[SwarmRunner] Master closing finished worker tab:', taskId, st);
            try {
              handle.close();
            } catch (e) {
              console.warn('[SwarmRunner] handle.close() error:', e);
            }
            spawnedTabs.delete(taskId);
            setHudDetail(`Closed finished tab: ${taskId} (${st})`, '#34d399');
          }
        }
      } catch (_) {}
    }
  }

  async function masterPollOnce() {
    await reapFinishedTabs();
    const cfg = loadConfig();
    if (!cfg.masterEnabled) {
      setHudDetail('Master polling paused');
      return;
    }
    if (!cfg.baseUrl || !cfg.token) {
      setHudDetail('Click [Config] to set Swarm URL & Token', '#fbbf24');
      return;
    }
    if (!acquireOrRenewMasterLock()) {
      setHudDetail('Standby (another Gemini tab is Master)', '#9ca3af');
      return;
    }

    try {
      const resp = await apiRequest(
        'GET',
        `/swarm/pending_spawns?claim=true&limit=2&runner_id=${encodeURIComponent(TAB_ID)}`
      );
      if (resp.status === 401) {
        setHudDetail('401 Unauthorized — check Swarm Token', '#f87171');
        return;
      }
      if (resp.status !== 200 || !resp.json) {
        setHudDetail(`Poll HTTP ${resp.status}`, '#f87171');
        return;
      }
      const tasks = resp.json.tasks || [];
      if (tasks.length === 0) {
        const ts = new Date().toLocaleTimeString();
        setHudDetail(`Idle (${ts}) | active:${cfg.openActive}`);
        return;
      }
      for (const t of tasks) {
        const targetUrl = `https://gemini.google.com/app#swarm_task_id=${encodeURIComponent(
          t.task_id
        )}&role=${encodeURIComponent(t.role || 'worker')}`;
        console.log('[SwarmRunner] Spawning tab:', targetUrl, 'active=', cfg.openActive);
        const handle = GM_openInTab(targetUrl, {
          active: Boolean(cfg.openActive),
          insert: true,
          setParent: true,
        });
        if (handle) {
          spawnedTabs.set(t.task_id, handle);
          handle.onclose = () => spawnedTabs.delete(t.task_id);
        }
        setHudDetail(`Spawned ${t.role}: ${t.task_id} (active:${cfg.openActive})`, '#34d399');
      }
    } catch (err) {
      console.error('[SwarmRunner] Poll error:', err);
      setHudDetail('Poll error: ' + (err && err.message ? err.message : String(err)), '#f87171');
    }
  }

  function startMasterMode() {
    createHud(false, null);
    GM_registerMenuCommand('Configure Swarm URL & Token', promptConfigDialog);
    GM_registerMenuCommand('Toggle Open Tab Active (FG/BG)', () => {
      const cfg = loadConfig();
      cfg.openActive = !cfg.openActive;
      saveConfig(cfg);
      window.alert('GM_openInTab active = ' + cfg.openActive);
    });
    masterPollOnce();
    const cfg = loadConfig();
    setInterval(masterPollOnce, Math.max(2500, cfg.pollIntervalMs || 4000));
  }

  // ---------- Worker Tab Lifecycle ----------
  async function startWorkerMode(workerCtx) {
    createHud(true, workerCtx);
    const cfg = loadConfig();
    if (!cfg.baseUrl || !cfg.token) {
      setHudDetail('Missing Swarm Token! Set it in Master tab Config.', '#f87171');
      return;
    }

    if (!workerCtx.injected) {
      try {
        setHudDetail('Fetching synthesized prompt...');
        const resp = await apiRequest('GET', `/swarm/task/${encodeURIComponent(workerCtx.taskId)}/prompt`);
        if (resp.status !== 200 || !resp.json || !resp.json.prompt) {
          setHudDetail(`Failed to fetch prompt (HTTP ${resp.status})`, '#f87171');
          return;
        }
        const prompt = resp.json.prompt;
        const currentState = resp.json.state;
        if (currentState === 'DONE' || currentState === 'FAILED' || currentState === 'CANCELLED') {
          setHudDetail(`Task already ${currentState}; closing...`, '#fbbf24');
          attemptCloseTab();
          return;
        }
        const isExistingChatUrl = /^\/app\/[A-Za-z0-9_-]{6,}/.test(window.location.pathname);
        // Strictly check Gemini conversation messages, NEVER document.body (which contains our own #gemini-swarm-hud!)
        const alreadyInDom = Array.from(
          document.querySelectorAll('user-query, .user-query, [data-message-author-role="user"], message-content')
        ).some((el) => !el.closest('#gemini-swarm-hud') && (el.innerText || '').includes(workerCtx.taskId));
        if (currentState === 'RUNNING' || isExistingChatUrl || alreadyInDom) {
          workerCtx.injected = true;
          saveWorkerContext(workerCtx);
          setHudDetail('Already sent — watching for DONE...', '#34d399');
        } else {

        setHudDetail('Waiting for Gemini editor...');
        const inputEl = await waitForInputBox(45000);

        setHudDetail('Switching to Task mode...');
        await ensureTaskModeSelected(12000);

        // Re-query inputEl in case switching to Task mode re-rendered the DOM
        const freshInput = await waitForInputBox(15000);
        setHudDetail(`Injecting prompt (${prompt.length} chars)...`);
        await injectPromptText(freshInput, prompt);

          setHudDetail('Waiting for Send button...');
          await waitAndClickSend(freshInput, prompt, workerCtx, 25000);

          await apiRequest('POST', `/swarm/task/${encodeURIComponent(workerCtx.taskId)}/running`, {
            runner_id: TAB_ID,
            tab_url: window.location.href,
          });
          setHudDetail('RUNNING — watching for DONE...', '#34d399');
        }
      } catch (err) {
        console.error('[SwarmRunner] Worker bootstrap failed:', err);
        setHudDetail('Bootstrap error: ' + (err && err.message ? err.message : String(err)), '#f87171');
        return;
      }
    } else {
      setHudDetail('RUNNING (resumed watcher) — waiting for DONE...', '#34d399');
    }

    // Helper: inspect Gemini worker DOM and send lightweight liveness heartbeat every ~30s
    let lastDomChars = 0;
    let tickCount = 0;
    async function sendTabHeartbeat() {
      try {
        const stopBtn = document.querySelector(
          'button[aria-label*="Stop"], button[aria-label*="停止"], mat-progress-spinner, mat-progress-bar, .thinking-indicator, [aria-busy="true"]'
        );
        const isGenerating = Boolean(stopBtn && (document.hidden || isVisible(stopBtn)));

        // Use textContent (works reliably even in background tabs without layout/reflow)
        const hudEl = document.getElementById('gemini-swarm-hud');
        const hudLen = hudEl ? (hudEl.textContent || '').length : 0;
        const msgNodes = document.querySelectorAll('user-query, model-response, message-content');
        let sampledText = '';
        if (msgNodes.length > 0) {
          for (const node of msgNodes) {
            if (node.closest('#gemini-swarm-hud')) continue;
            sampledText += node.textContent || '';
          }
        } else {
          sampledText = (document.body && document.body.textContent) || '';
        }
        const domChars = Math.max(0, sampledText.length - (msgNodes.length > 0 ? 0 : hudLen));
        const grew = domChars > lastDomChars;
        lastDomChars = domChars;
        const hasErr = sampledText.includes('出了点问题') || sampledText.includes('Something went wrong');
        const statusTag = hasErr
          ? 'ui_error_detected'
          : isGenerating
            ? 'generating'
            : grew
              ? 'output_growing'
              : 'idle_or_waiting_tool';
        await apiRequest('POST', `/swarm/task/${encodeURIComponent(workerCtx.taskId)}/heartbeat`, {
          source: 'tab',
          runner_id: TAB_ID,
          is_generating: isGenerating,
          dom_chars: domChars,
          note: `${statusTag} (dom_chars=${domChars}, nodes=${msgNodes.length})`,
        });
      } catch (_) {}
    }

    // Send an immediate initial heartbeat once watching starts
    sendTabHeartbeat();

    // Watch for DONE / FAILED / CANCELLED to harvest and close tab
    const watchTimer = setInterval(async () => {
      try {
        tickCount += 1;
        const resp = await apiRequest('GET', `/swarm/task/${encodeURIComponent(workerCtx.taskId)}`);
        if (resp.status !== 200 || !resp.json) return;
        const state = resp.json.state;
        if (state === 'DONE' || state === 'FAILED' || state === 'CANCELLED') {
          clearInterval(watchTimer);
          clearWorkerContext();
          setHudDetail(`Task ${state} — closing tab...`, '#34d399');
          if (loadConfig().autoCloseOnDone) {
            attemptCloseTab();
          }
          return;
        }
        if (tickCount % 6 === 0) {
          await sendTabHeartbeat();
        }
      } catch (_) {}
    }, 5000);
  }

  function attemptCloseTab() {
    setTimeout(() => {
      try {
        window.close();
      } catch (e) {
        console.warn('[SwarmRunner] window.close() error:', e);
      }
      // If still alive after 2s, report clearly for Phase 2 diagnostics
      setTimeout(() => {
        setHudDetail('Task finished. window.close() was blocked by browser — safe to close tab.', '#fbbf24');
      }, 2000);
    }, 1500);
  }

  // ---------- Entry Point ----------
  const workerCtx = parseWorkerContext();
  if (workerCtx) {
    console.log('[SwarmRunner] Starting in WORKER mode:', workerCtx);
    startWorkerMode(workerCtx);
  } else {
    console.log('[SwarmRunner] Starting in MASTER mode:', TAB_ID);
    startMasterMode();
  }
})();
