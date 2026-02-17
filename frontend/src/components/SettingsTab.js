import React, { useState, useEffect, useCallback } from 'react';
import { getApiUrl, setApiUrl } from '../utils/api';
import { logger } from '../utils/logger';

/**
 * Вкладка настроек: Backend URL, Public URL, OSINT-токены, AI-провайдеры с множеством ключей.
 * Backend URL → localStorage.
 * Остальное → PUT /api/config → data/config.json на сервере.
 */
function SettingsTab({ onApiUrlChange }) {
  const [backendUrl, setBackendUrl] = useState(getApiUrl());
  const [backendStatus, setBackendStatus] = useState(null);

  const [publicUrl, setPublicUrl] = useState('');
  const [publicUrlStatus, setPublicUrlStatus] = useState(null);

  // OSINT-токены (одиночные)
  const [tokens, setTokens] = useState({
    ipinfo_token: '',
    leakosint_token: '',
    pipl_api_key: '',
    osint_industries_api_key: ''
  });

  // AI-настройки: множество ключей + модели
  const [aiProvider, setAiProvider] = useState('groq');
  const [maxIterations, setMaxIterations] = useState(5);

  // Groq
  const [groqKeys, setGroqKeys] = useState('');
  const [groqModel, setGroqModel] = useState('llama-3.3-70b-versatile');
  const [groqModelFast, setGroqModelFast] = useState('llama-3.1-8b-instant');

  // HuggingFace
  const [hfKeys, setHfKeys] = useState('');
  const [hfModels, setHfModels] = useState('Qwen/Qwen2.5-72B-Instruct\nQwen/Qwen2.5-7B-Instruct');

  // OpenRouter
  const [orKeys, setOrKeys] = useState('');
  const [orModels, setOrModels] = useState('mistralai/mistral-7b-instruct:free');

  // Ollama
  const [ollamaUrl, setOllamaUrl] = useState('http://localhost:11434');
  const [ollamaModel, setOllamaModel] = useState('qwen2.5:14b');
  const [ollamaModelFast, setOllamaModelFast] = useState('qwen2.5:7b');

  const [saving, setSaving] = useState(false);
  const [saveResult, setSaveResult] = useState(null);
  const [loadError, setLoadError] = useState(null);

  /**
   * Загрузка конфигурации с бэкенда.
   * API-ключи приходят замаскированными — отображаем количество, не сами ключи.
   */
  const loadConfig = useCallback(async () => {
    try {
      setLoadError(null);
      const baseUrl = getApiUrl();
      const resp = await fetch(`${baseUrl}/config`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();

      setPublicUrl(data.public_url || '');
      setTokens({
        ipinfo_token: data.tokens?.ipinfo_token || '',
        leakosint_token: data.tokens?.leakosint_token || '',
        pipl_api_key: data.tokens?.pipl_api_key || '',
        osint_industries_api_key: data.tokens?.osint_industries_api_key || ''
      });

      if (data.ai) {
        setAiProvider(data.ai.provider || 'groq');
        setMaxIterations(data.ai.max_iterations || 5);

        // Groq
        const groq = data.ai.groq || {};
        setGroqModel(groq.model || 'llama-3.3-70b-versatile');
        setGroqModelFast(groq.model_fast || 'llama-3.1-8b-instant');
        // Замаскированные ключи: показываем placeholder
        if (groq._keys_count > 0) {
          setGroqKeys(`[${groq._keys_count} ключ(ей) сохранено — введите новые для замены]`);
        } else {
          setGroqKeys('');
        }

        // HuggingFace
        const hf = data.ai.huggingface || {};
        if (hf.models && hf.models.length) setHfModels(hf.models.join('\n'));
        if (hf._keys_count > 0) {
          setHfKeys(`[${hf._keys_count} ключ(ей) сохранено — введите новые для замены]`);
        } else {
          setHfKeys('');
        }

        // OpenRouter
        const or_ = data.ai.openrouter || {};
        if (or_.models && or_.models.length) setOrModels(or_.models.join('\n'));
        if (or_._keys_count > 0) {
          setOrKeys(`[${or_._keys_count} ключ(ей) сохранено — введите новые для замены]`);
        } else {
          setOrKeys('');
        }

        // Ollama
        const oll = data.ai.ollama || {};
        setOllamaUrl(oll.url || 'http://localhost:11434');
        setOllamaModel(oll.model || 'qwen2.5:14b');
        setOllamaModelFast(oll.model_fast || 'qwen2.5:7b');
      }

      logger.info('SETTINGS', 'Конфигурация загружена');
    } catch (err) {
      setLoadError(`Не удалось загрузить конфигурацию: ${err.message}`);
      logger.error('SETTINGS', 'Ошибка загрузки конфигурации', err);
    }
  }, []);

  useEffect(() => {
    loadConfig();
  }, [loadConfig]);

  const checkBackend = async () => {
    setBackendStatus('checking');
    try {
      const testUrl = backendUrl.replace(/\/api\/?$/, '');
      const resp = await fetch(`${testUrl}/`, { method: 'GET', signal: AbortSignal.timeout(5000) });
      setBackendStatus(resp.ok ? 'ok' : 'error');
    } catch {
      setBackendStatus('error');
    }
  };

  const checkPublicUrl = async () => {
    if (!publicUrl) return;
    setPublicUrlStatus('checking');
    try {
      const baseUrl = getApiUrl();
      const resp = await fetch(`${baseUrl}/config/test-connection`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: publicUrl })
      });
      const data = await resp.json();
      setPublicUrlStatus(data.success ? 'ok' : 'error');
    } catch {
      setPublicUrlStatus('error');
    }
  };

  const saveBackendUrl = () => {
    const normalized = backendUrl.replace(/\/+$/, '');
    setApiUrl(normalized);
    setBackendUrl(normalized);
    if (onApiUrlChange) onApiUrlChange(normalized);
    setSaveResult('backend_saved');
    setTimeout(() => setSaveResult(null), 3000);
    logger.info('SETTINGS', `Backend URL обновлён: ${normalized}`);
    loadConfig();
  };

  /**
   * Парсит textarea с ключами/моделями: по строкам или через запятую.
   * Пропускает placeholder-строки вида "[N ключ(ей)...]".
   */
  const parseLines = (text) => {
    if (!text) return [];
    return text
      .split(/[\n,]+/)
      .map(s => s.trim())
      .filter(s => s && !s.startsWith('['));
  };

  /**
   * Сохранить всё в config.json.
   * Ключи отправляются только если пользователь ввёл новые (не placeholder).
   */
  const saveConfig = async () => {
    setSaving(true);
    setSaveResult(null);
    try {
      const baseUrl = getApiUrl();

      // Собираем OSINT-токены (пропускаем замаскированные)
      const cleanTokens = {};
      for (const [key, value] of Object.entries(tokens)) {
        if (value && !value.includes('****')) {
          cleanTokens[key] = value;
        }
      }

      // Собираем AI-конфиг
      const aiPayload = {
        provider: aiProvider,
        max_iterations: maxIterations,
        groq: {
          model: groqModel,
          model_fast: groqModelFast
        },
        huggingface: {
          models: parseLines(hfModels)
        },
        openrouter: {
          models: parseLines(orModels)
        },
        ollama: {
          url: ollamaUrl,
          model: ollamaModel,
          model_fast: ollamaModelFast
        }
      };

      // API-ключи: отправляем только если пользователь ввёл новые
      const parsedGroqKeys = parseLines(groqKeys);
      if (parsedGroqKeys.length > 0) {
        aiPayload.groq.api_keys = parsedGroqKeys;
      }

      const parsedHfKeys = parseLines(hfKeys);
      if (parsedHfKeys.length > 0) {
        aiPayload.huggingface.api_keys = parsedHfKeys;
      }

      const parsedOrKeys = parseLines(orKeys);
      if (parsedOrKeys.length > 0) {
        aiPayload.openrouter.api_keys = parsedOrKeys;
      }

      const payload = {
        public_url: publicUrl,
        tokens: cleanTokens,
        ai: aiPayload
      };

      const resp = await fetch(`${baseUrl}/config`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();

      if (data.success) {
        setSaveResult('ok');
        logger.info('SETTINGS', 'Конфигурация сохранена');
        loadConfig();
      } else {
        setSaveResult('error');
      }
    } catch (err) {
      setSaveResult('error');
      logger.error('SETTINGS', 'Ошибка сохранения', err);
    } finally {
      setSaving(false);
      setTimeout(() => setSaveResult(null), 4000);
    }
  };

  const osintTokenFields = [
    { key: 'ipinfo_token', label: 'IPInfo Token', hint: 'Для геолокации IP-адресов (ipinfo.io)' },
    { key: 'leakosint_token', label: 'LeakOSINT Token', hint: 'Для поиска утечек данных (leakosintapi.com)' },
    { key: 'pipl_api_key', label: 'Pipl API Key', hint: 'Для поиска людей (pipl.com)' },
    { key: 'osint_industries_api_key', label: 'OSINT Industries API Key', hint: 'Для расширенного OSINT поиска' },
  ];

  // Стиль для select в теме
  const selectStyle = {
    width: '100%', padding: '10px 12px', background: '#2a2a2a',
    border: '1px solid #444', borderRadius: '4px', color: '#fff', fontSize: '14px'
  };

  return (
    <div className="settings-tab">
      <div className="settings-container">

        {loadError && (
          <div className="settings-alert settings-alert-error">{loadError}</div>
        )}

        {/* ── Backend URL ── */}
        <div className="settings-section">
          <h2>Подключение к Backend</h2>
          <p className="settings-hint">
            URL вашего бэкенд-сервера. По умолчанию: http://localhost:8000/api
          </p>
          <div className="settings-row">
            <div className="settings-input-group">
              <label>Backend API URL</label>
              <div className="settings-input-with-btn">
                <input
                  type="text"
                  value={backendUrl}
                  onChange={(e) => setBackendUrl(e.target.value)}
                  placeholder="http://localhost:8000/api"
                />
                <button onClick={checkBackend} className="btn-check" disabled={backendStatus === 'checking'}>
                  {backendStatus === 'checking' ? '...' : 'Проверить'}
                </button>
              </div>
              {backendStatus === 'ok' && <span className="status-ok">Подключение успешно</span>}
              {backendStatus === 'error' && <span className="status-error">Не удалось подключиться</span>}
            </div>
          </div>
          <button onClick={saveBackendUrl} className="btn-save-section">
            Сохранить URL
          </button>
        </div>

        {/* ── Public URL ── */}
        <div className="settings-section">
          <h2>Public URL (IP Logger)</h2>
          <p className="settings-hint">
            URL сервера, доступного из интернета. Для IP-логгера и коротких ссылок.
          </p>
          <div className="settings-row">
            <div className="settings-input-group">
              <label>Public URL</label>
              <div className="settings-input-with-btn">
                <input
                  type="text"
                  value={publicUrl}
                  onChange={(e) => setPublicUrl(e.target.value)}
                  placeholder="https://your-server.com"
                />
                <button onClick={checkPublicUrl} className="btn-check" disabled={!publicUrl || publicUrlStatus === 'checking'}>
                  {publicUrlStatus === 'checking' ? '...' : 'Проверить'}
                </button>
              </div>
              {publicUrlStatus === 'ok' && <span className="status-ok">Сервер доступен</span>}
              {publicUrlStatus === 'error' && <span className="status-error">Сервер недоступен</span>}
            </div>
          </div>
        </div>

        {/* ── OSINT-токены ── */}
        <div className="settings-section">
          <h2>OSINT Токены</h2>
          <p className="settings-hint">
            Токены для OSINT-сервисов. Сохраняются в config.json. ENV-переменные имеют приоритет.
          </p>
          {osintTokenFields.map(({ key, label, hint }) => (
            <div className="settings-row" key={key}>
              <div className="settings-input-group">
                <label>{label}</label>
                <input
                  type="password"
                  value={tokens[key]}
                  onChange={(e) => setTokens({ ...tokens, [key]: e.target.value })}
                  placeholder="Введите токен..."
                  autoComplete="off"
                />
                <small>{hint}</small>
              </div>
            </div>
          ))}
        </div>

        {/* ── AI Поиск ── */}
        <div className="settings-section">
          <h2>AI Поиск — LLM Провайдеры</h2>
          <p className="settings-hint">
            AI-агент анализирует результаты поиска и решает куда копать дальше.
            Поддерживается множество ключей (ротация) и 4 провайдера с автоматическим fallback.
          </p>

          {/* Primary провайдер */}
          <div className="settings-row">
            <div className="settings-input-group">
              <label>Основной провайдер</label>
              <select
                value={aiProvider}
                onChange={(e) => setAiProvider(e.target.value)}
                style={selectStyle}
              >
                <option value="groq">Groq (облако, быстро, бесплатно)</option>
                <option value="huggingface">HuggingFace Inference (облако)</option>
                <option value="openrouter">OpenRouter (free models)</option>
                <option value="ollama">Ollama (локально, приватно)</option>
              </select>
              <small>При ошибках автоматически переключается на следующий доступный провайдер.</small>
            </div>
          </div>

          {/* Макс. итераций */}
          <div className="settings-row">
            <div className="settings-input-group">
              <label>Макс. итераций AI-агента</label>
              <input
                type="number"
                value={maxIterations}
                onChange={(e) => setMaxIterations(parseInt(e.target.value) || 5)}
                min="1"
                max="15"
              />
              <small>Сколько раз AI будет углублять поиск (1-15). Больше = дольше, но глубже.</small>
            </div>
          </div>
        </div>

        {/* ── Groq ── */}
        <div className="settings-section settings-provider-section">
          <h3>
            <span className="provider-icon">G</span> Groq
            {aiProvider === 'groq' && <span className="provider-badge">основной</span>}
          </h3>
          <p className="settings-hint">
            Бесплатные ключи: <a href="https://console.groq.com" target="_blank" rel="noreferrer" style={{color:'#00ff88'}}>console.groq.com</a>.
            Несколько ключей = ротация при rate-limit.
          </p>
          <div className="settings-row">
            <div className="settings-input-group">
              <label>API-ключи (по одному на строку)</label>
              <textarea
                value={groqKeys}
                onChange={(e) => setGroqKeys(e.target.value)}
                onFocus={() => { if (groqKeys.startsWith('[')) setGroqKeys(''); }}
                placeholder={'gsk_...\ngsk_...\ngsk_...'}
                rows={4}
                spellCheck={false}
              />
            </div>
          </div>
          <div className="settings-row-inline">
            <div className="settings-input-group" style={{flex:1}}>
              <label>Основная модель</label>
              <select value={groqModel} onChange={(e) => setGroqModel(e.target.value)} style={selectStyle}>
                <option value="llama-3.3-70b-versatile">Llama 3.3 70B (рекомендуется)</option>
                <option value="llama-3.1-8b-instant">Llama 3.1 8B (быстрее)</option>
                <option value="mixtral-8x7b-32768">Mixtral 8x7B</option>
                <option value="gemma2-9b-it">Gemma 2 9B</option>
              </select>
            </div>
            <div className="settings-input-group" style={{flex:1}}>
              <label>Быстрая модель</label>
              <select value={groqModelFast} onChange={(e) => setGroqModelFast(e.target.value)} style={selectStyle}>
                <option value="llama-3.1-8b-instant">Llama 3.1 8B (быстрая)</option>
                <option value="gemma2-9b-it">Gemma 2 9B</option>
                <option value="llama-3.3-70b-versatile">Llama 3.3 70B</option>
              </select>
            </div>
          </div>
        </div>

        {/* ── HuggingFace ── */}
        <div className="settings-section settings-provider-section">
          <h3>
            <span className="provider-icon">HF</span> HuggingFace
            {aiProvider === 'huggingface' && <span className="provider-badge">основной</span>}
          </h3>
          <p className="settings-hint">
            Ключи: <a href="https://huggingface.co/settings/tokens" target="_blank" rel="noreferrer" style={{color:'#00ff88'}}>huggingface.co/settings/tokens</a>.
            Inference API — бесплатно с лимитами.
          </p>
          <div className="settings-row">
            <div className="settings-input-group">
              <label>API-ключи (по одному на строку)</label>
              <textarea
                value={hfKeys}
                onChange={(e) => setHfKeys(e.target.value)}
                onFocus={() => { if (hfKeys.startsWith('[')) setHfKeys(''); }}
                placeholder={'hf_...\nhf_...'}
                rows={3}
                spellCheck={false}
              />
            </div>
          </div>
          <div className="settings-row">
            <div className="settings-input-group">
              <label>Модели (по одной на строку, первая — основная)</label>
              <textarea
                value={hfModels}
                onChange={(e) => setHfModels(e.target.value)}
                placeholder={'Qwen/Qwen2.5-72B-Instruct\nQwen/Qwen2.5-7B-Instruct'}
                rows={3}
                spellCheck={false}
              />
            </div>
          </div>
        </div>

        {/* ── OpenRouter ── */}
        <div className="settings-section settings-provider-section">
          <h3>
            <span className="provider-icon">OR</span> OpenRouter
            {aiProvider === 'openrouter' && <span className="provider-badge">основной</span>}
          </h3>
          <p className="settings-hint">
            Ключи: <a href="https://openrouter.ai/keys" target="_blank" rel="noreferrer" style={{color:'#00ff88'}}>openrouter.ai/keys</a>.
            Есть бесплатные модели.
          </p>
          <div className="settings-row">
            <div className="settings-input-group">
              <label>API-ключи (по одному на строку)</label>
              <textarea
                value={orKeys}
                onChange={(e) => setOrKeys(e.target.value)}
                onFocus={() => { if (orKeys.startsWith('[')) setOrKeys(''); }}
                placeholder={'sk-or-v1-...\nsk-or-v1-...'}
                rows={3}
                spellCheck={false}
              />
            </div>
          </div>
          <div className="settings-row">
            <div className="settings-input-group">
              <label>Модели (по одной на строку, первая — основная)</label>
              <textarea
                value={orModels}
                onChange={(e) => setOrModels(e.target.value)}
                placeholder={'mistralai/mistral-7b-instruct:free'}
                rows={3}
                spellCheck={false}
              />
            </div>
          </div>
        </div>

        {/* ── Ollama ── */}
        <div className="settings-section settings-provider-section">
          <h3>
            <span className="provider-icon" style={{background:'#8b5cf6'}}>OL</span> Ollama (локально)
            {aiProvider === 'ollama' && <span className="provider-badge">основной</span>}
          </h3>
          <p className="settings-hint">
            Локальный LLM — без ключей, полная приватность. Установка: <a href="https://ollama.com" target="_blank" rel="noreferrer" style={{color:'#00ff88'}}>ollama.com</a>
          </p>
          <div className="settings-row-inline">
            <div className="settings-input-group" style={{flex:2}}>
              <label>Ollama URL</label>
              <input
                type="text"
                value={ollamaUrl}
                onChange={(e) => setOllamaUrl(e.target.value)}
                placeholder="http://localhost:11434"
              />
            </div>
            <div className="settings-input-group" style={{flex:1}}>
              <label>Модель (основная)</label>
              <input
                type="text"
                value={ollamaModel}
                onChange={(e) => setOllamaModel(e.target.value)}
                placeholder="qwen2.5:14b"
              />
              <small>ollama pull qwen2.5:14b</small>
            </div>
            <div className="settings-input-group" style={{flex:1}}>
              <label>Модель (быстрая)</label>
              <input
                type="text"
                value={ollamaModelFast}
                onChange={(e) => setOllamaModelFast(e.target.value)}
                placeholder="qwen2.5:7b"
              />
              <small>Используется для лёгких задач</small>
            </div>
          </div>
          <small style={{color:'#8b8b8b', display:'block', marginTop:'6px'}}>
            При недоступности облачных API агент автоматически переключается на Ollama с сохранением контекста.
          </small>
        </div>

        {/* ── Сохранить ── */}
        <div className="settings-actions">
          <button onClick={saveConfig} className="btn-primary" disabled={saving}>
            {saving ? 'Сохранение...' : 'Сохранить настройки'}
          </button>

          {saveResult === 'ok' && <span className="status-ok">Настройки сохранены</span>}
          {saveResult === 'error' && <span className="status-error">Ошибка сохранения</span>}
          {saveResult === 'backend_saved' && <span className="status-ok">Backend URL сохранён</span>}
        </div>
      </div>

      <style>{`
        .settings-tab {
          padding: 20px;
        }
        .settings-container {
          max-width: 800px;
          margin: 0 auto;
        }
        .settings-section {
          background: #1e1e1e;
          padding: 24px;
          border-radius: 8px;
          margin-bottom: 20px;
        }
        .settings-provider-section {
          border-left: 3px solid #333;
        }
        .settings-provider-section h3 {
          display: flex;
          align-items: center;
          gap: 10px;
          margin: 0 0 8px 0;
          color: #ddd;
          font-size: 16px;
        }
        .provider-icon {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          width: 28px;
          height: 28px;
          background: #00ff88;
          color: #000;
          border-radius: 6px;
          font-weight: bold;
          font-size: 11px;
        }
        .provider-badge {
          background: #00ff8830;
          color: #00ff88;
          font-size: 11px;
          padding: 2px 10px;
          border-radius: 12px;
          font-weight: 500;
          margin-left: auto;
        }
        .settings-section h2 {
          margin: 0 0 8px 0;
          color: #00ff88;
          font-size: 18px;
        }
        .settings-hint {
          color: #888;
          font-size: 13px;
          margin: 0 0 20px 0;
          line-height: 1.5;
        }
        .settings-hint a {
          text-decoration: none;
        }
        .settings-hint a:hover {
          text-decoration: underline;
        }
        .settings-row {
          margin-bottom: 16px;
        }
        .settings-row-inline {
          display: flex;
          gap: 16px;
          margin-bottom: 16px;
        }
        .settings-input-group {
          display: flex;
          flex-direction: column;
          gap: 6px;
        }
        .settings-input-group label {
          color: #ccc;
          font-weight: 500;
          font-size: 14px;
        }
        .settings-input-group input,
        .settings-input-group textarea {
          width: 100%;
          padding: 10px 12px;
          background: #2a2a2a;
          border: 1px solid #444;
          border-radius: 4px;
          color: #fff;
          font-family: 'JetBrains Mono', 'Fira Code', monospace;
          font-size: 13px;
          box-sizing: border-box;
          resize: vertical;
        }
        .settings-input-group input:focus,
        .settings-input-group textarea:focus {
          border-color: #00ff88;
          outline: none;
        }
        .settings-input-group small {
          color: #666;
          font-size: 12px;
        }
        .settings-input-with-btn {
          display: flex;
          gap: 8px;
        }
        .settings-input-with-btn input {
          flex: 1;
        }
        .btn-check {
          background: #333;
          color: #ccc;
          padding: 10px 16px;
          border: 1px solid #555;
          border-radius: 4px;
          cursor: pointer;
          font-size: 13px;
          white-space: nowrap;
          transition: background 0.2s;
        }
        .btn-check:hover:not(:disabled) {
          background: #444;
          color: #fff;
        }
        .btn-check:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }
        .btn-save-section {
          background: #333;
          color: #00ff88;
          padding: 8px 20px;
          border: 1px solid #00ff88;
          border-radius: 4px;
          cursor: pointer;
          font-size: 13px;
          margin-top: 8px;
          transition: background 0.2s;
        }
        .btn-save-section:hover {
          background: #00ff8820;
        }
        .settings-actions {
          display: flex;
          align-items: center;
          gap: 16px;
          padding: 20px 0;
        }
        .btn-primary {
          background: #00ff88;
          color: #000;
          padding: 12px 32px;
          border: none;
          border-radius: 4px;
          font-weight: bold;
          cursor: pointer;
          font-size: 15px;
          transition: background 0.2s;
        }
        .btn-primary:hover:not(:disabled) {
          background: #00dd77;
        }
        .btn-primary:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }
        .status-ok {
          color: #00ff88;
          font-size: 13px;
          font-weight: 500;
        }
        .status-error {
          color: #ff4444;
          font-size: 13px;
          font-weight: 500;
        }
        .settings-alert {
          padding: 12px 16px;
          border-radius: 6px;
          margin-bottom: 16px;
          font-size: 14px;
        }
        .settings-alert-error {
          background: #ff444420;
          border: 1px solid #ff4444;
          color: #ff6666;
        }

        @media (max-width: 600px) {
          .settings-row-inline {
            flex-direction: column;
          }
        }
      `}</style>
    </div>
  );
}

export default SettingsTab;
