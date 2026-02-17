import React, { useState, useEffect } from 'react';
import axios from 'axios';
import { logApiCall, logApiResponse, logUserAction, logError } from '../utils/logger';
import { checkBackendHealth } from '../utils/api';
import ProgressIndicator from './ProgressIndicator';
import GraphView from './GraphView';

/**
 * Простой markdown → HTML конвертер для AI-отчётов.
 * Поддерживает: заголовки, жирный, курсив, списки, ссылки, код, таблицы.
 */
function renderMarkdown(text) {
  if (!text) return '';
  let html = text
    // Экранируем HTML
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    // Заголовки (### → h5, ## → h4, # → h3)
    .replace(/^### (.+)$/gm, '<h5 style="color:#00ff88;margin:12px 0 4px">$1</h5>')
    .replace(/^## (.+)$/gm, '<h4 style="color:#00ff88;margin:14px 0 6px">$1</h4>')
    .replace(/^# (.+)$/gm, '<h3 style="color:#00ff88;margin:16px 0 8px">$1</h3>')
    // Жирный и курсив
    .replace(/\*\*(.+?)\*\*/g, '<strong style="color:#fff">$1</strong>')
    .replace(/\*(.+?)\*/g, '<em>$1</em>')
    // Код inline
    .replace(/`([^`]+)`/g, '<code style="background:#1a1a2e;padding:1px 5px;border-radius:3px;color:#00aaff;font-size:13px">$1</code>')
    // Списки
    .replace(/^- (.+)$/gm, '<li style="margin:2px 0;list-style:disc;margin-left:20px">$1</li>')
    .replace(/^\d+\. (.+)$/gm, '<li style="margin:2px 0;list-style:decimal;margin-left:20px">$1</li>')
    // Горизонтальная линия
    .replace(/^---$/gm, '<hr style="border:0;border-top:1px solid #333;margin:12px 0"/>')
    // Таблицы (простые)
    .replace(/^\|(.+)\|$/gm, (match, content) => {
      const cells = content.split('|').map(c => c.trim());
      if (cells.every(c => /^[-:]+$/.test(c))) return ''; // separator row
      const cellHtml = cells.map(c => `<td style="padding:4px 10px;border:1px solid #333">${c}</td>`).join('');
      return `<tr>${cellHtml}</tr>`;
    })
    // Параграфы (пустые строки)
    .replace(/\n\n/g, '</p><p style="margin:8px 0">')
    .replace(/\n/g, '<br/>');

  // Оборачиваем таблицы
  html = html.replace(/(<tr>[\s\S]*?<\/tr>)/g, '<table style="border-collapse:collapse;width:100%;margin:8px 0;font-size:13px">$1</table>');

  return `<p style="margin:8px 0">${html}</p>`;
}

function SearchTab({ apiUrl }) {
  const [query, setQuery] = useState('');
  const [searchType, setSearchType] = useState('web');
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [webWaybackEnabled, setWebWaybackEnabled] = useState(false);
  const [webWaybackYears, setWebWaybackYears] = useState(5);
  const [useSherlock, setUseSherlock] = useState(false);
  const [progressMessage, setProgressMessage] = useState('');
  const [progressDetails, setProgressDetails] = useState('');
  const [backendStatus, setBackendStatus] = useState(null);
  const [showGraph, setShowGraph] = useState(false);  
  const [selectedNode, setSelectedNode] = useState(null);
  const [leakosintToken, setLeakosintToken] = useState('');
  const [searchHistory, setSearchHistory] = useState([]);
  const [showHistory, setShowHistory] = useState(false);
  const [aiMaxIterations, setAiMaxIterations] = useState(5);

  useEffect(() => {
    const checkBackend = async () => {
      // Не проверяем здоровье во время активного запроса
      if (loading) {
        return;
      }
      
      const isOnline = await checkBackendHealth();
      setBackendStatus(isOnline);
      // Очищаем ошибку если backend стал доступен
      if (isOnline) {
        setError(prevError => {
          if (prevError && prevError.includes('Backend недоступен')) {
            return '';
          }
          return prevError;
        });
      }
    };
    checkBackend();
    const interval = setInterval(checkBackend, 10000);
    return () => clearInterval(interval);
  }, [loading]);


  // Загружаем токен LeakOSINT из localStorage при монтировании
  useEffect(() => {
    const savedToken = localStorage.getItem('leakosint_token');
    if (savedToken) {
      setLeakosintToken(savedToken);
    }
  }, []);

  // Сохраняем токен в localStorage при изменении
  useEffect(() => {
    if (leakosintToken) {
      localStorage.setItem('leakosint_token', leakosintToken);
    } else {
      localStorage.removeItem('leakosint_token');
    }
  }, [leakosintToken]);

  // Загружаем историю поиска при монтировании
  useEffect(() => {
    const savedHistory = localStorage.getItem('search_history');
    if (savedHistory) {
      try {
        const history = JSON.parse(savedHistory);
        setSearchHistory(history);
      } catch (e) {
        console.error('Ошибка загрузки истории:', e);
      }
    }
  }, []);

  // Сохраняем результат поиска в историю
  const saveSearchToHistory = (searchData) => {
    let graphData = null;
    if (searchType === 'leakosint') {
      if (searchData && searchData.results && Array.isArray(searchData.results)) {
        const nodes = [];
        const links = [];
        const nodeMap = new Map();
        const queryNodeId = `query_${searchData.query}`;
        nodes.push({
          id: queryNodeId,
          label: searchData.query,
          type: 'query',
          group: 'query'
        });
        nodeMap.set(queryNodeId, nodes.length - 1);
        const dbNodes = new Map();
        searchData.results.forEach((result, idx) => {
          const dbName = result.database;
          const dbNodeId = `db_${dbName}`;
          if (!dbNodes.has(dbNodeId)) {
            nodes.push({
              id: dbNodeId,
              label: dbName,
              type: 'database',
              group: 'database'
            });
            dbNodes.set(dbNodeId, nodes.length - 1);
            links.push({
              source: queryNodeId,
              target: dbNodeId,
              label: 'found_in'
            });
          }
        });
        graphData = { nodes, links };
      }
    } else if (searchData.connections?.connection_graph) {
      graphData = searchData.connections.connection_graph;
    }

    const historyItem = {
      id: Date.now(),
      timestamp: new Date().toISOString(),
      query: query.trim(),
      searchType: searchType,
      result: searchData,
      graphData: graphData
    };

    const updatedHistory = [historyItem, ...searchHistory].slice(0, 50);
    setSearchHistory(updatedHistory);
    localStorage.setItem('search_history', JSON.stringify(updatedHistory));
  };

  // Загружаем сохраненный поиск
  const loadSearchFromHistory = (historyItem) => {
    setQuery(historyItem.query);
    setSearchType(historyItem.searchType);
    const resultWithGraph = {
      ...historyItem.result,
      savedGraphData: historyItem.graphData
    };
    setResult(resultWithGraph);
    setShowGraph(false);
    setShowHistory(false);
    if (historyItem.graphData) {
      setShowGraph(true);
    }
  };

  // Удаляем запись из истории
  const deleteHistoryItem = (id) => {
    const updatedHistory = searchHistory.filter(item => item.id !== id);
    setSearchHistory(updatedHistory);
    localStorage.setItem('search_history', JSON.stringify(updatedHistory));
  };

  // Очищаем всю историю
  const clearHistory = () => {
    if (window.confirm('Очистить всю историю поиска?')) {
      setSearchHistory([]);
      localStorage.removeItem('search_history');
    }
  };

  const [aiSteps, setAiSteps] = useState([]);
  const [aiSummary, setAiSummary] = useState('');

  const searchTypes = [
    { value: 'web', label: '🌐 Веб-поиск (DuckDuckGo)' },
    { value: 'ai', label: '🤖 AI Поиск (итеративный)' },
    { value: 'ip', label: '📍 IP геолокация' },
    { value: 'leakosint', label: '🔐 LeakOSINT (Базы утечек)' }
  ];

  const handleSearch = async (e) => {
    e.preventDefault();
    if (!query.trim()) return;

    if (backendStatus === false) {
      setError(`Backend недоступен. Проверьте подключение к серверу (${apiUrl})`);
      return;
    }

    logUserAction('SEARCH_START', { type: searchType, query: query.trim() });
    setLoading(true);
    setError('');
    setResult(null);
    setAiSteps([]);
    setAiSummary('');
    
    let progressInterval = null; // Объявляем переменную для интервала

    try {
      // AI-поиск: SSE стриминг
      if (searchType === 'ai') {
        setProgressMessage('AI-агент запущен...');
        setProgressDetails('Инициализация...');

        const baseUrl = apiUrl.replace(/\/api\/?$/, '');
        const resp = await fetch(`${apiUrl}/search/ai`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query: query.trim(), target_type: 'auto', max_iterations: aiMaxIterations })
        });

        if (!resp.ok) {
          const errData = await resp.json().catch(() => ({}));
          throw new Error(errData.error || errData.hint || `HTTP ${resp.status}`);
        }

        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        const steps = [];
        let allResults = [];

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() || '';

          for (const line of lines) {
            if (!line.startsWith('data: ')) continue;
            const payload = line.slice(6).trim();
            if (payload === '[DONE]') break;

            try {
              const event = JSON.parse(payload);

              if (event.type === 'start') {
                setProgressMessage(`AI-агент v2: цель "${event.target}" (${event.target_type})`);
                setProgressDetails(`Макс. итераций: ${event.max_iterations}`);
              } else if (event.type === 'search') {
                const iterLabel = event.iteration >= 0 ? `Итерация ${event.iteration + 1}` : 'Разведка';
                setProgressMessage(`${iterLabel}: поиск...`);
                setProgressDetails(`Запросов: ${event.queries?.length || 0}`);
              } else if (event.type === 'results') {
                setProgressMessage(`Итерация ${event.iteration + 1}: найдено ${event.new_results} новых`);
                setProgressDetails(`Всего: ${event.total_results} результатов`);
                if (event.results) {
                  allResults = [...allResults, ...event.results];
                }
              } else if (event.type === 'scraping') {
                setProgressMessage(`Итерация ${event.iteration + 1}: скрейпинг ${event.urls?.length || 0} страниц...`);
                setProgressDetails(event.urls?.[0]?.slice(0, 60) || '');
              } else if (event.type === 'scraped') {
                const scraped = event.data || {};
                const info = [scraped.bio, scraped.full_name, ...(scraped.emails || [])].filter(Boolean).join(', ');
                setProgressDetails(`Скрейпнуто: ${info.slice(0, 100) || event.url}`);
              } else if (event.type === 'thinking') {
                setProgressMessage(`Итерация ${event.iteration + 1}: AI анализирует...`);
                setProgressDetails('LLM обрабатывает все данные');
              } else if (event.type === 'analysis') {
                steps.push(event);
                setAiSteps([...steps]);
                const scrapedInfo = event.scraped_count ? ` | скрейпнуто: ${event.scraped_count}` : '';
                setProgressMessage(`Итерация ${event.iteration + 1}: уверенность ${Math.round((event.confidence || 0) * 100)}%${scrapedInfo}`);
                setProgressDetails(event.analysis?.slice(0, 150) || '');
              } else if (event.type === 'complete') {
                allResults = event.results || allResults;
                setAiSummary(event.summary || '');
                setResult({
                  query: query.trim(),
                  results: allResults,
                  ai_summary: event.summary,
                  ai_entities: event.entities,
                  ai_iterations: event.iterations,
                  total_results: event.total_results,
                  scraped_profiles: event.scraped_profiles || [],
                  github_profile: event.github_profile || null
                });
              } else if (event.type === 'warning') {
                setProgressMessage(event.message || 'Предупреждение');
                setProgressDetails('Агент продолжает работу без LLM');
              } else if (event.type === 'error') {
                setError(event.error || 'Ошибка AI-агента');
              }
            } catch (parseErr) {
              // Пропускаем невалидные строки
            }
          }
        }

        setProgressMessage('');
        setProgressDetails('');
        saveSearchToHistory({
          query: query.trim(),
          results: allResults,
          ai_summary: aiSummary,
          total_results: allResults.length
        });
        logUserAction('SEARCH_SUCCESS', { type: 'ai', query: query.trim(), results: allResults.length });
      } else if (searchType === 'web') {
        logApiCall('POST', `${apiUrl}/search/web`, { query: query.trim() });
        setProgressMessage('Веб-поиск...');
        setProgressDetails('Подключение...');
        
        const startTime = Date.now();
        const res = await axios.post(`${apiUrl}/search/web`, {
          query: query.trim(),
          max_results: 10,
          use_wayback: webWaybackEnabled,
          wayback_years: webWaybackYears,
          use_sherlock: useSherlock
        }, {
          timeout: 120000
        });
        
        const elapsed = ((Date.now() - startTime) / 1000).toFixed(1);
        setProgressDetails(`Найдено за ${elapsed}с`);
        
        logApiResponse('POST', `${apiUrl}/search/web`, res.status, { 
          results_count: res.data.results?.length || 0,
          debug: res.data.debug 
        });
        
        if (res.data.error) {
          setError(`${res.data.error}${res.data.debug ? ` (${res.data.debug})` : ''}`);
        }
        
        setResult(res.data);
        saveSearchToHistory(res.data);
        setProgressMessage('');
        setProgressDetails('');
        logUserAction('SEARCH_SUCCESS', { type: 'web', query: query.trim(), results: res.data.results?.length || 0, elapsed });
      } else if (searchType === 'ip') {
        const endpoint = searchType;
        const res = await axios.post(`${apiUrl}/search/${endpoint}`, {
          query: query.trim(),
          search_type: searchType
        }, {
          timeout: 60000
        });
        setResult(res.data);
        saveSearchToHistory(res.data);
      } else if (searchType === 'leakosint') {
        if (!leakosintToken.trim()) {
          setError('Пожалуйста, введите токен LeakOSINT в поле выше');
          setLoading(false);
          return;
        }
        
        logApiCall('POST', `${apiUrl}/search/leakosint`, { query: query.trim() });
        setProgressMessage('🔐 Поиск в базах утечек...');
        setProgressDetails('LeakOSINT API...');
        
        const res = await axios.post(`${apiUrl}/search/leakosint`, {
          query: query.trim(),
          limit: 100,
          lang: 'ru',
          token: leakosintToken.trim()
        }, {
          timeout: 60000
        });
        setResult(res.data);
        saveSearchToHistory(res.data);
        setProgressMessage('');
        setProgressDetails('');
        logUserAction('SEARCH_SUCCESS', { type: 'leakosint', query: query.trim(), databases: res.data.databases_count || 0, records: res.data.records_count || 0 });
      }
    } catch (err) {
      let errorMsg = err.response?.data?.detail || err.message || 'Ошибка поиска';
      
      if (err.message === 'Network Error' || err.code === 'ECONNABORTED') {
        errorMsg = `Backend недоступен или не отвечает. Проверьте:\n1. Запущен ли backend (${apiUrl})\n2. Нет ли блокировки файрвола\n3. Доступен ли интернет для веб-поиска`;
      } else if (err.response?.status === 503) {
        errorMsg = 'Сервис временно недоступен.';
      }
      
      logError(err, { searchType, query: query.trim(), status: err.response?.status, code: err.code });
      logUserAction('SEARCH_ERROR', { type: searchType, query: query.trim(), error: errorMsg });
      setError(errorMsg);
      setProgressMessage('');
      setProgressDetails('');
    } finally {
      setLoading(false);
      // Очищаем интервал прогресса если он был установлен
      if (progressInterval) {
        clearInterval(progressInterval);
        progressInterval = null;
      }
    }
  };

  const buildLeakOSINTGraph = (data) => {
    if (!data || !data.results || !Array.isArray(data.results)) return null;
    
    const nodes = [];
    const links = [];
    const nodeMap = new Map();
    
    const queryNodeId = `query_${data.query}`;
    nodes.push({
      id: queryNodeId,
      label: data.query,
      type: 'query',
      group: 'query'
    });
    nodeMap.set(queryNodeId, nodes.length - 1);
    
    const dbNodes = new Map();
    const fieldNodes = new Map();
    const valueNodes = new Map();
    
    data.results.forEach((result, idx) => {
      const dbName = result.database;
      const dbNodeId = `db_${dbName}`;
      
      if (!dbNodes.has(dbNodeId)) {
        nodes.push({
          id: dbNodeId,
          label: dbName,
          type: 'database',
          group: 'database',
          info: result.info
        });
        dbNodes.set(dbNodeId, nodes.length - 1);
        
        links.push({
          source: queryNodeId,
          target: dbNodeId,
          label: 'found_in'
        });
      }
      
      const recordNodeId = `record_${idx}`;
      nodes.push({
        id: recordNodeId,
        label: `Запись ${idx + 1}`,
        type: 'record',
        group: 'record',
        data: result.data
      });
      
      links.push({
        source: dbNodeId,
        target: recordNodeId,
        label: 'contains'
      });
      
      if (result.data) {
        Object.entries(result.data).forEach(([field, value]) => {
          if (!value) return;
          
          const fieldNodeId = `field_${field}`;
          const valueNodeId = `value_${String(value).substring(0, 30)}_${field}`;
          
          if (!fieldNodes.has(fieldNodeId)) {
            nodes.push({
              id: fieldNodeId,
              label: field,
              type: 'field',
              group: 'field'
            });
            fieldNodes.set(fieldNodeId, nodes.length - 1);
          }
          
          if (!valueNodes.has(valueNodeId)) {
            nodes.push({
              id: valueNodeId,
              label: String(value).substring(0, 50),
              type: 'value',
              group: 'value',
              originalValue: String(value)
            });
            valueNodes.set(valueNodeId, nodes.length - 1);
          }
          
          links.push({
            source: recordNodeId,
            target: fieldNodeId,
            label: 'has_field'
          });
          
          links.push({
            source: fieldNodeId,
            target: valueNodeId,
            label: 'equals'
          });
        });
      }
    });
    
    const duplicateConnections = new Set();
    data.results.forEach((r1, idx1) => {
      if (!r1.data) return;
      data.results.forEach((r2, idx2) => {
        if (idx1 >= idx2 || !r2.data) return;
        Object.entries(r1.data).forEach(([field, value1]) => {
          if (!value1) return;
          Object.entries(r2.data).forEach(([field2, value2]) => {
            if (!value2 || field !== field2) return;
            if (String(value1).toLowerCase() === String(value2).toLowerCase() && String(value1).length > 3) {
              const linkKey = `record_${idx1}_record_${idx2}_${field}`;
              if (!duplicateConnections.has(linkKey)) {
                duplicateConnections.add(linkKey);
                links.push({
                  source: `record_${idx1}`,
                  target: `record_${idx2}`,
                  label: `same_${field}`,
                  value: field
                });
              }
            }
          });
        });
      });
    });
    
    return { nodes, links };
  };

  // Функция для скачивания данных LeakOSINT в формате JSON
  const downloadLeakOSINTJSON = (data) => {
    if (!data || !data.results) {
      alert('Нет данных для сохранения');
      return;
    }

    const exportData = {
      query: data.query,
      generated_at: new Date().toISOString(),
      statistics: {
        databases_count: data.databases_count || 0,
        records_count: data.records_count || 0,
        cost: data.cost,
        complexity: data.complexity,
        limit: data.limit
      },
      results: data.results,
      raw_response: data.raw_response
    };

    const jsonString = JSON.stringify(exportData, null, 2);
    const blob = new Blob([jsonString], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `leakosint_${data.query.replace(/[^a-z0-9]/gi, '_')}_${new Date().toISOString().split('T')[0]}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    
    logUserAction('LEAKOSINT_DOWNLOAD_JSON', { query: data.query, records: data.records_count });
  };

  // Функция для скачивания данных LeakOSINT в формате HTML
  const downloadLeakOSINTHTML = (data) => {
    if (!data || !data.results) {
      alert('Нет данных для сохранения');
      return;
    }

    const dbStats = {};
    data.results.forEach(r => {
      dbStats[r.database] = (dbStats[r.database] || 0) + 1;
    });

    let htmlContent = `<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>LeakOSINT Отчет: ${data.query}</title>
    <style>
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: #0a0a0a;
            color: #e0e0e0;
            margin: 0;
            padding: 20px;
            line-height: 1.6;
        }
        .container {
            max-width: 1200px;
            margin: 0 auto;
            background: #1a1a1a;
            padding: 30px;
            border-radius: 8px;
            border: 1px solid #333;
        }
        h1 {
            color: #00ff88;
            border-bottom: 2px solid #00ff88;
            padding-bottom: 10px;
        }
        h2 {
            color: #00ccff;
            margin-top: 30px;
        }
        h3 {
            color: #ffaa00;
        }
        .stats {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 15px;
            margin: 20px 0;
        }
        .stat-card {
            background: #0f0f0f;
            padding: 15px;
            border-radius: 6px;
            border: 1px solid #333;
        }
        .stat-label {
            color: #888;
            font-size: 0.9em;
            margin-bottom: 5px;
        }
        .stat-value {
            color: #00ff88;
            font-size: 1.5em;
            font-weight: bold;
        }
        .database-section {
            margin: 30px 0;
            padding: 20px;
            background: #0f0f0f;
            border-radius: 6px;
            border-left: 4px solid #00ff88;
        }
        .record {
            background: #1a1a1a;
            padding: 15px;
            margin: 10px 0;
            border-radius: 4px;
            border: 1px solid #333;
        }
        .field {
            margin: 8px 0;
            padding: 8px;
            background: #0a0a0a;
            border-radius: 4px;
        }
        .field-name {
            color: #00ccff;
            font-weight: bold;
        }
        .field-value {
            color: #e0e0e0;
            margin-left: 10px;
        }
        .info {
            color: #888;
            font-style: italic;
            margin-top: 10px;
        }
        .timestamp {
            color: #666;
            font-size: 0.9em;
            text-align: right;
            margin-top: 30px;
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>🔐 LeakOSINT Отчет</h1>
        <h2>Запрос: ${data.query}</h2>
        <div class="timestamp">Сгенерировано: ${new Date().toLocaleString('ru-RU')}</div>
        
        <h2>📊 Статистика</h2>
        <div class="stats">
            <div class="stat-card">
                <div class="stat-label">Базы данных</div>
                <div class="stat-value">${data.databases_count || 0}</div>
            </div>
            <div class="stat-card">
                <div class="stat-label">Записей найдено</div>
                <div class="stat-value">${data.records_count || 0}</div>
            </div>
            ${data.cost !== undefined ? `
            <div class="stat-card">
                <div class="stat-label">Стоимость</div>
                <div class="stat-value">$${data.cost.toFixed(6)}</div>
            </div>
            <div class="stat-card">
                <div class="stat-label">Сложность</div>
                <div class="stat-value">${data.complexity}</div>
            </div>
            ` : ''}
        </div>

        <h2>📋 Результаты по базам данных</h2>`;

    // Группируем результаты по базам данных
    const resultsByDb = {};
    data.results.forEach(result => {
      if (!resultsByDb[result.database]) {
        resultsByDb[result.database] = [];
      }
      resultsByDb[result.database].push(result);
    });

    Object.entries(resultsByDb).forEach(([dbName, results]) => {
      htmlContent += `
        <div class="database-section">
            <h3>📦 ${dbName}</h3>
            <div class="info">Найдено записей: ${results.length}</div>
            ${results[0].info ? `<div class="info">${results[0].info}</div>` : ''}
      `;

      results.forEach((result, idx) => {
        htmlContent += `
            <div class="record">
                <h4>Запись ${idx + 1}</h4>
        `;
        
        if (result.data) {
          Object.entries(result.data).forEach(([field, value]) => {
            htmlContent += `
                <div class="field">
                    <span class="field-name">${field}:</span>
                    <span class="field-value">${String(value || '').replace(/</g, '&lt;').replace(/>/g, '&gt;')}</span>
                </div>
            `;
          });
        }
        
        htmlContent += `
            </div>
        `;
      });

      htmlContent += `
        </div>
      `;
    });

    htmlContent += `
    </div>
</body>
</html>`;

    const blob = new Blob([htmlContent], { type: 'text/html' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `leakosint_${data.query.replace(/[^a-z0-9]/gi, '_')}_${new Date().toISOString().split('T')[0]}.html`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    
    logUserAction('LEAKOSINT_DOWNLOAD_HTML', { query: data.query, records: data.records_count });
  };

  const renderResult = (data) => {
    if (!data) return null;

    if (searchType === 'leakosint' && data.success !== undefined) {
      if (!data.success || !data.results || data.results.length === 0) {
        return (
          <div>
            <div className="error" style={{ marginTop: '1rem' }}>
              {data.error || 'Результаты не найдены в базах утечек.'}
            </div>
          </div>
        );
      }
      
      const graphData = data.savedGraphData || buildLeakOSINTGraph(data);
      const dbStats = {};
      data.results.forEach(r => {
        dbStats[r.database] = (dbStats[r.database] || 0) + 1;
      });
      
      return (
        <div>
          <div style={{ marginBottom: '1.5rem', padding: '1rem', background: '#0f2a1a', border: '1px solid #00ff88', borderRadius: '4px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem', flexWrap: 'wrap', gap: '1rem' }}>
              <h3 style={{ color: '#00ff88', margin: 0 }}>📊 Статистика поиска</h3>
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  onClick={() => downloadLeakOSINTJSON(data)}
                  className="btn btn-secondary"
                  style={{
                    padding: '0.5rem 1rem',
                    fontSize: '0.85rem',
                    borderColor: '#00ff88',
                    background: '#0a2a1a',
                    color: '#00ff88'
                  }}
                  title="Скачать данные в формате JSON"
                >
                  💾 Скачать JSON
                </button>
                <button
                  type="button"
                  onClick={() => downloadLeakOSINTHTML(data)}
                  className="btn btn-secondary"
                  style={{
                    padding: '0.5rem 1rem',
                    fontSize: '0.85rem',
                    borderColor: '#00ccff',
                    background: '#0a1a2a',
                    color: '#00ccff'
                  }}
                  title="Скачать отчет в формате HTML"
                >
                  📄 Скачать HTML
                </button>
              </div>
              {data.cost !== undefined && (
                <div style={{ color: '#888', fontSize: '0.9rem' }}>
                  Стоимость: ${data.cost.toFixed(6)} | Сложность: {data.complexity} | Лимит: {data.limit}
                </div>
              )}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))', gap: '1rem', marginTop: '1rem' }}>
              <div style={{ padding: '0.75rem', background: '#1a1a1a', borderRadius: '4px', border: '1px solid #333' }}>
                <div style={{ color: '#888', fontSize: '0.85rem', marginBottom: '0.25rem' }}>Базы данных</div>
                <div style={{ color: '#00ff88', fontSize: '1.5rem', fontWeight: 'bold' }}>{data.databases_count || 0}</div>
              </div>
              <div style={{ padding: '0.75rem', background: '#1a1a1a', borderRadius: '4px', border: '1px solid #333' }}>
                <div style={{ color: '#888', fontSize: '0.85rem', marginBottom: '0.25rem' }}>Записей найдено</div>
                <div style={{ color: '#ffaa00', fontSize: '1.5rem', fontWeight: 'bold' }}>{data.records_count || 0}</div>
              </div>
              {data.raw_response && data.raw_response.free_requests_left !== undefined && (
                <div style={{ padding: '0.75rem', background: '#1a1a1a', borderRadius: '4px', border: '1px solid #333' }}>
                  <div style={{ color: '#888', fontSize: '0.85rem', marginBottom: '0.25rem' }}>Бесплатных запросов</div>
                  <div style={{ color: '#00ccff', fontSize: '1.5rem', fontWeight: 'bold' }}>{data.raw_response.free_requests_left}</div>
                </div>
              )}
            </div>
            
            <div style={{ marginTop: '1rem', padding: '0.75rem', background: '#1a1a1a', borderRadius: '4px' }}>
              <div style={{ color: '#888', fontSize: '0.85rem', marginBottom: '0.5rem' }}>Распределение по базам:</div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
                {Object.entries(dbStats).map(([db, count]) => (
                  <span key={db} style={{ padding: '0.5rem 0.75rem', background: '#0f0f0f', border: '1px solid #444', borderRadius: '4px', fontSize: '0.85rem' }}>
                    <span style={{ color: '#00ff88' }}>{db}</span>: <span style={{ color: '#ffaa00' }}>{count}</span>
                  </span>
                ))}
              </div>
            </div>
          </div>
          
          <div style={{ marginBottom: '1.5rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h3 style={{ color: '#00ff88', margin: 0 }}>🔗 Граф связей</h3>
            <button
              type="button"
              onClick={() => setShowGraph(!showGraph)}
              className="btn btn-secondary"
              style={{
                padding: '0.5rem 1.25rem',
                fontSize: '0.9rem',
                borderColor: '#00ff88'
              }}
            >
              {showGraph ? 'Скрыть граф' : 'Показать граф'}
            </button>
          </div>
          
          {showGraph && graphData && graphData.nodes && graphData.nodes.length > 0 && (
            <div style={{ marginBottom: '1.5rem' }}>
              <div style={{ display: 'flex', gap: '1rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
                <div style={{ padding: '0.75rem', background: '#1a1a1a', border: '1px solid #333', borderRadius: '4px', fontSize: '0.85rem' }}>
                  <div style={{ color: '#888', marginBottom: '0.5rem', fontWeight: 'bold' }}>Легенда:</div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '12px', height: '12px', borderRadius: '50%', background: '#ff4444' }}></div>
                      <span style={{ color: '#ccc' }}>Запрос</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '12px', height: '12px', borderRadius: '50%', background: '#00ff88' }}></div>
                      <span style={{ color: '#ccc' }}>База данных</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '12px', height: '12px', borderRadius: '50%', background: '#ffaa00' }}></div>
                      <span style={{ color: '#ccc' }}>Запись</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '12px', height: '12px', borderRadius: '50%', background: '#00ccff' }}></div>
                      <span style={{ color: '#ccc' }}>Поле</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '12px', height: '12px', borderRadius: '50%', background: '#8888ff' }}></div>
                      <span style={{ color: '#ccc' }}>Значение</span>
                    </div>
                  </div>
                </div>
                <div style={{ padding: '0.75rem', background: '#1a1a1a', border: '1px solid #333', borderRadius: '4px', fontSize: '0.85rem' }}>
                  <div style={{ color: '#888', marginBottom: '0.5rem', fontWeight: 'bold' }}>Связи:</div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '20px', height: '2px', background: '#00ff88' }}></div>
                      <span style={{ color: '#ccc' }}>найдено в</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '20px', height: '2px', background: '#ffaa00' }}></div>
                      <span style={{ color: '#ccc' }}>содержит</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '20px', height: '2px', background: '#00ccff' }}></div>
                      <span style={{ color: '#ccc' }}>имеет поле</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <div style={{ width: '20px', height: '2px', background: '#ff4444' }}></div>
                      <span style={{ color: '#ccc' }}>одинаковое значение</span>
                    </div>
                  </div>
                </div>
                <div style={{ padding: '0.75rem', background: '#1a1a1a', border: '1px solid #333', borderRadius: '4px', fontSize: '0.85rem', flex: 1 }}>
                  <div style={{ color: '#888', marginBottom: '0.5rem', fontWeight: 'bold' }}>Управление:</div>
                  <div style={{ color: '#aaa', fontSize: '0.8rem', lineHeight: '1.6' }}>
                    • Клик на узел - просмотр деталей<br/>
                    • Перетащите узел на другой - создание связи через порты<br/>
                    • Порты на углах клеток - точки крепления линий<br/>
                    • G0-GN - поколения (от корня к потомкам)<br/>
                    • ⚠ - разорванный цикл (пунктирная линия)<br/>
                    • ПКМ на узле - освободить позицию
                  </div>
                </div>
              </div>
              <div style={{ height: '600px', border: '1px solid #333', borderRadius: '4px', background: '#0a0a0a' }}>
                <GraphView
                  graphData={graphData}
                  onNodeClick={(node) => {
                    setSelectedNode(node);
                    logUserAction('LEAKOSINT_GRAPH_NODE_CLICK', { nodeId: node.id, nodeType: node.type });
                    
                    if (node.type === 'record' && node.id) {
                      const recordIdx = parseInt(node.id.replace('record_', ''));
                      const recordElement = document.getElementById(`leakosint-record-${recordIdx}`);
                      if (recordElement) {
                        recordElement.style.boxShadow = '0 0 10px rgba(255, 170, 68, 0.5)';
                        setTimeout(() => {
                          recordElement.style.boxShadow = '';
                        }, 2000);
                      }
                    }
                  }}
                  onNodeHover={null}
                  onLinkAdd={(sourceNode, targetNode, sourcePort, targetPort) => {
                    if (sourceNode && targetNode && sourceNode.id !== targetNode.id) {
                      const newLink = {
                        source: sourceNode.id,
                        target: targetNode.id,
                        label: 'manual_link',
                        sourcePort: sourcePort,
                        targetPort: targetPort
                      };
                      
                      const linkExists = graphData.links.some(l => {
                        const sId = typeof l.source === 'object' ? l.source.id : l.source;
                        const tId = typeof l.target === 'object' ? l.target.id : l.target;
                        return (sId === sourceNode.id && tId === targetNode.id) || 
                               (sId === targetNode.id && tId === sourceNode.id);
                      });
                      
                      if (!linkExists) {
                        graphData.links.push(newLink);
                        setResult(prev => ({
                          ...prev,
                          graphData: { ...graphData }
                        }));
                        logUserAction('LEAKOSINT_GRAPH_LINK_ADDED', { 
                          source: sourceNode.id, 
                          target: targetNode.id,
                          sourcePort: sourcePort,
                          targetPort: targetPort
                        });
                      }
                    }
                  }}
                />
              </div>
            </div>
          )}
          
          {selectedNode && (
            <div style={{ marginBottom: '1rem', padding: '0.75rem', background: '#0f0f0f', border: '1px solid #00ff88', borderRadius: '4px' }}>
              <strong style={{ color: '#00ff88' }}>Выбранный узел:</strong> {selectedNode.label || selectedNode.id}
              {selectedNode.type && <span style={{ color: '#888', marginLeft: '0.5rem' }}>({selectedNode.type})</span>}
              {selectedNode.info && (
                <div style={{ marginTop: '0.5rem', padding: '0.5rem', background: '#1a1a1a', borderRadius: '4px', fontSize: '0.85rem', color: '#aaa' }}>
                  {selectedNode.info}
                </div>
              )}
              {selectedNode.data && (
                <div style={{ marginTop: '0.5rem', padding: '0.5rem', background: '#1a1a1a', borderRadius: '4px', fontSize: '0.85rem' }}>
                  <strong style={{ color: '#00ff88' }}>Данные:</strong>
                  <pre style={{ margin: '0.5rem 0 0 0', color: '#ccc', whiteSpace: 'pre-wrap', fontSize: '0.8rem' }}>
                    {JSON.stringify(selectedNode.data, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          )}
          
          <h3 style={{ color: '#00ff88', marginBottom: '1rem', marginTop: '1.5rem' }}>📋 Найденные записи ({data.results.length}):</h3>
          
          {data.results.map((result, idx) => (
            <div 
              id={`leakosint-record-${idx}`}
              key={idx} 
              style={{ 
                marginBottom: '1.5rem', 
                padding: '1rem', 
                background: '#0f0f0f', 
                border: '1px solid #333', 
                borderRadius: '4px',
                transition: 'box-shadow 0.3s ease'
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '0.75rem' }}>
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
                    <span style={{ padding: '0.25rem 0.5rem', background: '#2a1a00', border: '1px solid #ffaa00', borderRadius: '4px', fontSize: '0.75rem', color: '#ffaa00', fontWeight: 'bold' }}>
                      🗄️ {result.database}
                    </span>
                  </div>
                  {result.info && (
                    <div style={{ color: '#888', fontSize: '0.85rem', marginTop: '0.5rem', fontStyle: 'italic', lineHeight: '1.4' }}>
                      {result.info}
                    </div>
                  )}
                </div>
              </div>
              
              {result.data && Object.keys(result.data).length > 0 && (
                <div style={{ marginTop: '1rem', padding: '0.75rem', background: '#1a1a1a', border: '1px solid #444', borderRadius: '4px' }}>
                  {Object.entries(result.data).map(([field, value], fieldIdx) => (
                    <div key={field} style={{ marginBottom: fieldIdx < Object.keys(result.data).length - 1 ? '0.75rem' : 0, paddingBottom: fieldIdx < Object.keys(result.data).length - 1 ? '0.75rem' : 0, borderBottom: fieldIdx < Object.keys(result.data).length - 1 ? '1px solid #333' : 'none' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
                        <span style={{ color: '#00ccff', fontSize: '0.85rem', fontWeight: 'bold' }}>
                          {field === 'NickName' ? '👤' : field === 'Email' ? '📧' : field === 'Url' ? '🔗' : field === 'Phone' ? '📱' : field === 'Password' ? '🔒' : '📝'} {field}:
                        </span>
                      </div>
                      <div style={{ 
                        color: field === 'Password' ? '#ff6666' : '#e0e0e0', 
                        fontSize: '0.9rem', 
                        wordBreak: 'break-word', 
                        padding: '0.5rem', 
                        background: field === 'Password' ? '#2a1a1a' : '#0f0f0f', 
                        borderRadius: '4px', 
                        fontFamily: 'monospace',
                        border: field === 'Password' ? '1px solid #ff4444' : 'none'
                      }}>
                        {field === 'Url' && String(value).startsWith('http') ? (
                          <a href={String(value)} target="_blank" rel="noopener noreferrer" style={{ color: '#00ff88', textDecoration: 'underline' }}>
                            {String(value)}
                          </a>
                        ) : (
                          String(value)
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      );
    }

    // AI-поиск: отображение результатов
    if (searchType === 'ai' && data) {
      return (
        <div>
          {/* AI Отчёт */}
          {(data.ai_summary || aiSummary) && (
            <div style={{ marginBottom: '1.5rem', padding: '1rem', background: '#0a2a15', border: '1px solid #00ff88', borderRadius: '6px' }}>
              <h3 style={{ color: '#00ff88', marginTop: 0, marginBottom: '0.5rem' }}>AI-отчёт</h3>
              <div
                style={{ color: '#ddd', lineHeight: '1.6', fontSize: '14px' }}
                dangerouslySetInnerHTML={{ __html: renderMarkdown(data.ai_summary || aiSummary) }}
              />
              {data.ai_iterations && (
                <div style={{ marginTop: '0.5rem', color: '#888', fontSize: '13px' }}>
                  Итераций: {data.ai_iterations} | Результатов: {data.total_results || data.results?.length || 0}
                </div>
              )}
            </div>
          )}

          {/* GitHub профиль */}
          {data.github_profile && (
            <div style={{ marginBottom: '1.5rem', padding: '1rem', background: '#0d1117', border: '1px solid #30363d', borderRadius: '6px' }}>
              <h3 style={{ color: '#58a6ff', marginTop: 0, marginBottom: '0.75rem', display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span style={{ fontSize: '18px' }}>GitHub</span>
                <a href={`https://github.com/${data.github_profile.login}`} target="_blank" rel="noreferrer"
                  style={{ color: '#58a6ff', fontSize: '13px' }}>@{data.github_profile.login}</a>
              </h3>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', fontSize: '13px' }}>
                {data.github_profile.name && <div><span style={{color:'#8b949e'}}>Имя:</span> <span style={{color:'#c9d1d9'}}>{data.github_profile.name}</span></div>}
                {data.github_profile.email && <div><span style={{color:'#8b949e'}}>Email:</span> <span style={{color:'#f0883e'}}>{data.github_profile.email}</span></div>}
                {data.github_profile.bio && <div style={{gridColumn:'1/-1'}}><span style={{color:'#8b949e'}}>Био:</span> <span style={{color:'#c9d1d9'}}>{data.github_profile.bio}</span></div>}
                {data.github_profile.location && <div><span style={{color:'#8b949e'}}>Локация:</span> <span style={{color:'#c9d1d9'}}>{data.github_profile.location}</span></div>}
                {data.github_profile.blog && <div><span style={{color:'#8b949e'}}>Сайт:</span> <a href={data.github_profile.blog.startsWith('http') ? data.github_profile.blog : `https://${data.github_profile.blog}`} target="_blank" rel="noreferrer" style={{color:'#58a6ff'}}>{data.github_profile.blog}</a></div>}
                {data.github_profile.twitter_username && <div><span style={{color:'#8b949e'}}>Twitter:</span> <a href={`https://twitter.com/${data.github_profile.twitter_username}`} target="_blank" rel="noreferrer" style={{color:'#58a6ff'}}>@{data.github_profile.twitter_username}</a></div>}
                {data.github_profile.company && <div><span style={{color:'#8b949e'}}>Компания:</span> <span style={{color:'#c9d1d9'}}>{data.github_profile.company}</span></div>}
              </div>
              {/* Email из git-коммитов */}
              {data.github_profile.commit_emails && data.github_profile.commit_emails.length > 0 && (
                <div style={{ marginTop: '10px', padding: '8px 12px', background: '#1a1a00', border: '1px solid #f0883e', borderRadius: '6px' }}>
                  <div style={{ color: '#f0883e', fontSize: '12px', fontWeight: 'bold', marginBottom: '4px' }}>Email из git-коммитов:</div>
                  {data.github_profile.commit_emails.map((email, i) => (
                    <div key={i} style={{ color: '#f0883e', fontSize: '13px' }}>
                      <a href={`mailto:${email}`} style={{ color: '#f0883e', textDecoration: 'underline' }}>{email}</a>
                    </div>
                  ))}
                </div>
              )}
              {/* Имена из коммитов */}
              {data.github_profile.commit_names && data.github_profile.commit_names.length > 0 && (
                <div style={{ marginTop: '6px', fontSize: '12px', color: '#8b949e' }}>
                  Имена из коммитов: <span style={{ color: '#c9d1d9' }}>{data.github_profile.commit_names.join(', ')}</span>
                </div>
              )}
              {/* Таймзона */}
              {data.github_profile.timezone_hint && (
                <div style={{ marginTop: '4px', fontSize: '12px', color: '#8b949e' }}>
                  Часовой пояс: <span style={{ color: '#c9d1d9' }}>{data.github_profile.timezone_hint}</span>
                </div>
              )}
              {data.github_profile.repos && data.github_profile.repos.length > 0 && (
                <div style={{ marginTop: '12px' }}>
                  <div style={{ color: '#8b949e', fontSize: '12px', marginBottom: '6px' }}>Репозитории ({data.github_profile.repos.length}):</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                    {data.github_profile.repos.slice(0, 10).map((repo, i) => (
                      <a key={i} href={repo.url} target="_blank" rel="noreferrer"
                        style={{ padding: '4px 10px', background: '#161b22', border: '1px solid #30363d', borderRadius: '16px', color: '#58a6ff', fontSize: '12px', textDecoration: 'none' }}>
                        {repo.name} {repo.language && <span style={{color:'#8b949e'}}>({repo.language})</span>}
                      </a>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Скрейпнутые профили */}
          {data.scraped_profiles && data.scraped_profiles.length > 0 && (
            <div style={{ marginBottom: '1.5rem', padding: '1rem', background: '#1a1520', border: '1px solid #6a3aaa', borderRadius: '6px' }}>
              <h3 style={{ color: '#b388ff', marginTop: 0, marginBottom: '0.75rem' }}>Скрейпнутые профили ({data.scraped_profiles.length})</h3>
              {data.scraped_profiles.map((profile, idx) => (
                <div key={idx} style={{ marginBottom: '10px', padding: '8px', background: '#120e18', borderRadius: '4px', fontSize: '13px' }}>
                  <a href={profile.url} target="_blank" rel="noreferrer" style={{ color: '#b388ff', wordBreak: 'break-all' }}>{profile.url}</a>
                  {profile.full_name && <div style={{color:'#ddd', marginTop:'4px'}}>Имя: {profile.full_name}</div>}
                  {profile.bio && <div style={{color:'#aaa', marginTop:'2px'}}>{profile.bio.slice(0, 200)}</div>}
                  {profile.emails?.length > 0 && <div style={{color:'#f0883e', marginTop:'4px'}}>Email: {profile.emails.join(', ')}</div>}
                  {profile.usernames?.length > 0 && <div style={{color:'#58a6ff', marginTop:'2px'}}>Ники: {profile.usernames.join(', ')}</div>}
                </div>
              ))}
            </div>
          )}

          {/* Найденные сущности */}
          {data.ai_entities && Object.keys(data.ai_entities).some(k => data.ai_entities[k]?.length > 0) && (
            <div style={{ marginBottom: '1.5rem', padding: '1rem', background: '#1a1a2e', border: '1px solid #4a4aff', borderRadius: '6px' }}>
              <h3 style={{ color: '#6a6aff', marginTop: 0, marginBottom: '0.75rem' }}>Найденные сущности</h3>
              {Object.entries(data.ai_entities).map(([key, values]) => (
                values && values.length > 0 && (
                  <div key={key} style={{ marginBottom: '0.5rem' }}>
                    <strong style={{ color: '#aaa', textTransform: 'capitalize' }}>{key}:</strong>{' '}
                    <span style={{ color: '#ddd' }}>{values.join(', ')}</span>
                  </div>
                )
              ))}
            </div>
          )}

          {/* Шаги агента */}
          {aiSteps.length > 0 && (
            <div style={{ marginBottom: '1.5rem' }}>
              <h3 style={{ color: '#ffaa00', marginBottom: '0.75rem' }}>Шаги AI-агента ({aiSteps.length})</h3>
              {aiSteps.map((step, idx) => (
                <details key={idx} style={{ marginBottom: '0.5rem', background: '#1a1a1a', border: '1px solid #333', borderRadius: '4px' }}>
                  <summary style={{ padding: '0.5rem 0.75rem', cursor: 'pointer', color: '#ccc' }}>
                    Итерация {step.iteration + 1} — уверенность: {Math.round((step.confidence || 0) * 100)}%
                  </summary>
                  <div style={{ padding: '0.5rem 0.75rem', color: '#aaa', fontSize: '13px' }}>
                    <p>{step.analysis}</p>
                    {step.next_queries?.length > 0 && (
                      <div style={{ marginTop: '0.5rem' }}>
                        <strong>Следующие запросы:</strong>
                        <ul style={{ margin: '0.25rem 0', paddingLeft: '1.25rem' }}>
                          {step.next_queries.map((q, i) => (
                            <li key={i} style={{ marginBottom: '0.2rem' }}>
                              <code style={{ color: '#00aaff' }}>{q}</code>
                              {step.next_reasons?.[i] && <span style={{ color: '#666' }}> — {step.next_reasons[i]}</span>}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                </details>
              ))}
            </div>
          )}

          {/* Список результатов (как в web-поиске) */}
          {data.results && data.results.length > 0 && (
            <div>
              <h3 style={{ color: '#00ff88', marginBottom: '1rem' }}>Все результаты ({data.results.length}):</h3>
              {data.results.map((item, idx) => (
                <div key={idx} style={{ marginBottom: '0.75rem', padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                  <a href={item.url} target="_blank" rel="noopener noreferrer" style={{ color: '#00aaff', textDecoration: 'none', fontWeight: 500 }}>
                    {item.title || item.url}
                  </a>
                  {item.source && <span style={{ color: '#666', fontSize: '12px', marginLeft: '0.5rem' }}>[{item.source}]</span>}
                  <div style={{ color: '#999', fontSize: '12px', marginTop: '0.2rem' }}>{item.url}</div>
                  {item.snippet && <div style={{ color: '#aaa', fontSize: '13px', marginTop: '0.3rem' }}>{item.snippet?.slice(0, 200)}</div>}
                </div>
              ))}
            </div>
          )}
        </div>
      );
    }

    if (searchType === 'web' && data.results !== undefined && Array.isArray(data.results)) {
      if (data.results.length === 0) {
        return (
          <div>
            <div className="error" style={{ marginTop: '1rem' }}>
              {data.error || 'Результаты не найдены. Попробуйте другой запрос.'}
            </div>
          </div>
        );
      }
      return (
        <div>
          <h3 style={{ color: '#00ff88', marginBottom: '1rem' }}>Результаты поиска ({data.results.length}):</h3>
          {data.results.map((item, idx) => (
            <div key={idx} style={{ marginBottom: '1rem', padding: '1rem', background: '#0f0f0f', border: item.source === 'wayback' ? '1px solid #ffaa00' : '1px solid #333', borderRadius: '4px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
                {item.source === 'wayback' && (
                  <span style={{ padding: '0.25rem 0.5rem', background: '#2a1a00', border: '1px solid #ffaa00', borderRadius: '4px', fontSize: '0.75rem', color: '#ffaa00', fontWeight: 'bold' }}>
                    📦 Wayback Machine
                  </span>
                )}
                {item.source === 'maigret' && (
                  <span style={{ padding: '0.25rem 0.5rem', background: '#0f2a1a', border: '1px solid #00ff88', borderRadius: '4px', fontSize: '0.75rem', color: '#00ff88', fontWeight: 'bold' }}>
                    🔍 Maigret
                  </span>
                )}
              </div>
              <a href={item.url} target="_blank" rel="noopener noreferrer" style={{ color: '#00ff88', textDecoration: 'none', fontSize: '1.1rem', fontWeight: 'bold' }}>
                {item.title || item.url}
              </a>
              <div style={{ color: '#888', fontSize: '0.85rem', marginTop: '0.25rem' }}>
                {item.domain}
                {item.date && <span style={{ marginLeft: '0.5rem', color: '#ffaa00' }}>📅 {item.date}</span>}
                {item.original_url && (
                  <div style={{ marginTop: '0.25rem', fontSize: '0.8rem' }}>
                    Оригинал: <a href={item.original_url} target="_blank" rel="noopener noreferrer" style={{ color: '#888', textDecoration: 'underline' }}>{item.original_url}</a>
                  </div>
                )}
              </div>
              {item.snippet && <div style={{ color: '#ccc', marginTop: '0.5rem' }}>{item.snippet}</div>}
              
              {/* Отображаем извлеченные данные из глубокого парсинга */}
              {(item.extracted_emails || item.extracted_usernames || item.full_name || item.location || item.avatar_url) && (
                <div style={{ marginTop: '0.75rem', padding: '0.75rem', background: '#1a1a1a', border: '1px solid #444', borderRadius: '4px' }}>
                  {item.avatar_url && (
                    <div style={{ marginBottom: '0.5rem' }}>
                      <img src={item.avatar_url} alt="Avatar" style={{ maxWidth: '100px', maxHeight: '100px', borderRadius: '4px' }} onError={(e) => e.target.style.display = 'none'} />
                    </div>
                  )}
                  {item.full_name && (
                    <div style={{ color: '#00ff88', fontWeight: 'bold', marginBottom: '0.25rem' }}>
                      👤 {item.full_name}
                    </div>
                  )}
                  {item.location && (
                    <div style={{ color: '#888', fontSize: '0.9rem', marginBottom: '0.5rem' }}>
                      📍 {item.location}
                    </div>
                  )}
                  {item.extracted_emails && item.extracted_emails.length > 0 && (
                    <div style={{ marginTop: '0.5rem', marginBottom: '0.5rem' }}>
                      <div style={{ color: '#ffaa00', fontSize: '0.85rem', fontWeight: 'bold', marginBottom: '0.25rem' }}>📧 Email:</div>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
                        {item.extracted_emails.map((email, emailIdx) => (
                          <span key={emailIdx} style={{ padding: '0.25rem 0.5rem', background: '#2a1a00', border: '1px solid #ffaa00', borderRadius: '4px', fontSize: '0.8rem', color: '#ffaa00' }}>
                            {email}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  {item.extracted_usernames && item.extracted_usernames.length > 0 && (
                    <div style={{ marginTop: '0.5rem', marginBottom: '0.5rem' }}>
                      <div style={{ color: '#00ccff', fontSize: '0.85rem', fontWeight: 'bold', marginBottom: '0.25rem' }}>🔖 Usernames:</div>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
                        {item.extracted_usernames.map((username, userIdx) => (
                          <span key={userIdx} style={{ padding: '0.25rem 0.5rem', background: '#001a2a', border: '1px solid #00ccff', borderRadius: '4px', fontSize: '0.8rem', color: '#00ccff' }}>
                            {username}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  {item.bio && (
                    <div style={{ marginTop: '0.5rem', color: '#aaa', fontSize: '0.85rem', fontStyle: 'italic' }}>
                      {item.bio}
                    </div>
                  )}
                  {item.activity_dates && item.activity_dates.length > 0 && (
                    <div style={{ marginTop: '0.5rem', color: '#888', fontSize: '0.8rem' }}>
                      📅 Активность: {item.activity_dates.join(', ')}
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      );
    }

    if (false) {
      const stats = data.stats || {};
      const total = (stats.web_found || 0) + (stats.github_found || 0) + (stats.pastebin_found || 0) + (stats.social_found || 0);
      const confidenceSummary = data.confidence_summary || {};
      const foundEntities = data.found_entities || [];
      
      return (
        <div>
          <div style={{ display: 'flex', gap: '1rem', marginBottom: '1.5rem', flexWrap: 'wrap' }}>
            <div style={{ padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
              <div style={{ color: '#888', fontSize: '0.85rem' }}>Всего найдено</div>
              <div style={{ color: '#00ff88', fontSize: '1.5rem', fontWeight: 'bold' }}>{total}</div>
            </div>
            {confidenceSummary.total > 0 && (
              <>
                <div style={{ padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                  <div style={{ color: '#888', fontSize: '0.85rem' }}>Сущностей</div>
                  <div style={{ color: '#00ff88', fontSize: '1.2rem' }}>{confidenceSummary.total}</div>
                </div>
                <div style={{ padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                  <div style={{ color: '#888', fontSize: '0.85rem' }}>Высокая достоверность</div>
                  <div style={{ color: '#00ff88', fontSize: '1.2rem' }}>{confidenceSummary.high_confidence || 0}</div>
                </div>
              </>
            )}
            {stats.web_found > 0 && (
              <div style={{ padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                <div style={{ color: '#888', fontSize: '0.85rem' }}>Веб</div>
                <div style={{ color: '#00ff88', fontSize: '1.2rem' }}>{stats.web_found}</div>
              </div>
            )}
            {stats.github_found > 0 && (
              <div style={{ padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                <div style={{ color: '#888', fontSize: '0.85rem' }}>GitHub</div>
                <div style={{ color: '#00ff88', fontSize: '1.2rem' }}>{stats.github_found}</div>
              </div>
            )}
            {stats.social_found > 0 && (
              <div style={{ padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                <div style={{ color: '#888', fontSize: '0.85rem' }}>Соцсети</div>
                <div style={{ color: '#00ff88', fontSize: '1.2rem' }}>{stats.social_found}</div>
              </div>
            )}
          </div>

          <h3 style={{ color: '#00ff88', marginBottom: '1rem' }}>Отчёт по собранным данным:</h3>
          <div style={{ padding: '1rem', background: '#0f0f0f', border: '1px solid #00ff88', borderRadius: '4px', marginBottom: '1.5rem', whiteSpace: 'pre-wrap', lineHeight: '1.6' }}>
            {data.summary}
          </div>

          {data.web_results && data.web_results.length > 0 && (
            <div style={{ marginBottom: '1rem' }}>
              <h4 style={{ color: '#00ff88' }}>Веб-результаты ({data.web_results.length}):</h4>
              {data.web_results.slice(0, 5).map((item, idx) => (
                <div key={idx} style={{ marginBottom: '0.5rem', padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                  <a href={item.url} target="_blank" rel="noopener noreferrer" style={{ color: '#00ff88', textDecoration: 'none', fontWeight: 'bold' }}>
                    {item.title || item.url}
                  </a>
                  <div style={{ color: '#888', fontSize: '0.85rem', marginTop: '0.25rem' }}>{item.domain}</div>
                  {item.snippet && <div style={{ color: '#ccc', marginTop: '0.5rem', fontSize: '0.9rem' }}>{item.snippet}</div>}
                </div>
              ))}
            </div>
          )}

          {data.github && data.github.length > 0 && (
            <div style={{ marginBottom: '1rem' }}>
              <h4 style={{ color: '#00ff88' }}>GitHub ({data.github.length}):</h4>
              {data.github.slice(0, 3).map((repo, idx) => (
                <div key={idx} style={{ marginBottom: '0.5rem', padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                  <a href={repo.url} target="_blank" rel="noopener noreferrer" style={{ color: '#00ff88', textDecoration: 'none' }}>{repo.full_name}</a>
                  {repo.description && <div style={{ color: '#ccc', marginTop: '0.25rem', fontSize: '0.9rem' }}>{repo.description}</div>}
                </div>
              ))}
            </div>
          )}

          {data.social && data.social.results && (
            <div style={{ marginBottom: '1rem' }}>
              <h4 style={{ color: '#00ff88' }}>Соцсети:</h4>
              {Object.entries(data.social.results).map(([site, info]) => (
                info.exists && (
                  <div key={site} style={{ marginBottom: '0.5rem', padding: '0.5rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                    <a href={info.url} target="_blank" rel="noopener noreferrer" style={{ color: '#00ff88' }}>✓ {site}</a>
                  </div>
                )
              ))}
            </div>
          )}

          {foundEntities.length > 0 && (
            <div style={{ marginBottom: '1rem' }}>
              <h4 style={{ color: '#00ff88', marginBottom: '0.5rem' }}>Найденные сущности ({foundEntities.length}):</h4>
              <div style={{ maxHeight: '300px', overflowY: 'auto', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px', padding: '0.5rem' }}>
                {foundEntities.slice(0, 20).map((entity, idx) => {
                  const confidence = entity.confidence || 0;
                  const confidenceColor = confidence >= 80 ? '#00ff88' : confidence >= 50 ? '#ffaa00' : '#ff4444';
                  return (
                    <div key={idx} style={{ padding: '0.5rem', marginBottom: '0.25rem', background: '#1a1a1a', borderRadius: '4px', fontSize: '0.85rem' }}>
                      <strong style={{ color: '#00ff88' }}>{entity.value}</strong>
                      <div style={{ color: '#888', fontSize: '0.8rem', marginTop: '0.25rem' }}>
                        Тип: {entity.type} | Источник: {entity.source} | 
                        Достоверность: <span style={{ color: confidenceColor }}>{confidence}%</span> | 
                        Уровень: {entity.discovered_at}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {((data.connections && data.connections.connection_graph) || data.savedGraphData) && 
           ((data.connections?.connection_graph?.nodes || data.savedGraphData?.nodes)?.length > 0) && (
            <div style={{ marginBottom: '1rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                <h4 style={{ color: '#00ff88', margin: 0 }}>Граф связей:</h4>
                <button
                  type="button"
                  onClick={() => setShowGraph(!showGraph)}
                  className="btn btn-secondary"
                  style={{
                    padding: '0.5rem 1.25rem',
                    fontSize: '0.9rem',
                    borderColor: '#00ff88'
                  }}
                >
                  {showGraph ? 'Скрыть граф' : 'Показать граф'}
                </button>
              </div>
              {showGraph && (
                <div style={{ height: '500px', marginTop: '1rem' }}>
                  <GraphView
                    graphData={data.savedGraphData || data.connections.connection_graph}
                    onNodeClick={(node) => {
                      setSelectedNode(node);
                      logUserAction('GRAPH_NODE_CLICK', { nodeId: node.id, nodeType: node.type });
                    }}
                    onNodeHover={(node) => {
                      if (node) {
                        setSelectedNode(node);
                      }
                    }}
                  />
                </div>
              )}
              {selectedNode && (
                <div style={{ marginTop: '0.5rem', padding: '0.75rem', background: '#0f0f0f', border: '1px solid #00ff88', borderRadius: '4px' }}>
                  <strong style={{ color: '#00ff88' }}>Выбранный узел:</strong> {selectedNode.label || selectedNode.id}
                  {selectedNode.type && <span style={{ color: '#888', marginLeft: '0.5rem' }}>({selectedNode.type})</span>}
                  <button
                    type="button"
                    onClick={() => {
                      setQuery(selectedNode.id);
                      setSearchType('web');
                      logUserAction('GRAPH_NODE_SEARCH', { nodeId: selectedNode.id });
                    }}
                    className="btn btn-small"
                    style={{
                      marginLeft: '1rem',
                      fontSize: '0.85rem'
                    }}
                  >
                    Поиск по этому узлу
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      );
    }

    return (
      <div className="result">
        <h3 style={{ color: '#00ff88', marginBottom: '1rem' }}>Результат:</h3>
        <pre style={{ margin: 0, whiteSpace: 'pre-wrap' }}>{JSON.stringify(data, null, 2)}</pre>
      </div>
    );
  };

  return (
    <div>
      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
          <h2 style={{ margin: 0 }}>OSINT Поиск</h2>
          <div style={{ display: 'flex', gap: '1rem', alignItems: 'center' }}>
            <button
              type="button"
              onClick={() => setShowHistory(!showHistory)}
              className="btn btn-secondary"
              style={{
                padding: '0.5rem 1rem',
                fontSize: '0.9rem',
                position: 'relative'
              }}
            >
              📜 История поиска
              {searchHistory.length > 0 && (
                <span style={{
                  position: 'absolute',
                  top: '-5px',
                  right: '-5px',
                  background: '#ff4444',
                  color: '#fff',
                  borderRadius: '50%',
                  width: '20px',
                  height: '20px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: '0.7rem',
                  fontWeight: 'bold'
                }}>
                  {searchHistory.length}
                </span>
              )}
            </button>
            {backendStatus !== null && (
              <div style={{ 
                padding: '0.5rem 1rem', 
                background: (backendStatus || loading) ? '#0f2a1a' : '#2a1a1a',
                border: `1px solid ${(backendStatus || loading) ? '#00ff88' : '#ff4444'}`,
                borderRadius: '4px',
                fontSize: '0.85rem',
                color: (backendStatus || loading) ? '#00ff88' : '#ff6666'
              }}>
                {loading ? '⏳ Backend обрабатывает запрос...' : (backendStatus ? '✓ Backend онлайн' : '✗ Backend офлайн')}
              </div>
            )}
          </div>
        </div>
        <form onSubmit={handleSearch}>
          <div className="form-group">
            <label>Тип поиска</label>
            <select value={searchType} onChange={(e) => setSearchType(e.target.value)}>
              {searchTypes.map(type => (
                <option key={type.value} value={type.value}>{type.label}</option>
              ))}
            </select>
          </div>

          {searchType === 'web' && (
            <div className="form-group">
              <div style={{ padding: '0.75rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
                <label style={{ display: 'flex', alignItems: 'center', cursor: 'pointer', marginBottom: '0.5rem', userSelect: 'none' }}>
                  <input
                    type="checkbox"
                    checked={webWaybackEnabled}
                    onChange={(e) => setWebWaybackEnabled(e.target.checked)}
                  />
                  <span style={{ color: webWaybackEnabled ? '#00ff88' : '#ccc', transition: 'color 0.3s' }}>
                    Wayback Machine (поиск архивных версий профилей)
                  </span>
                </label>
                {webWaybackEnabled && (
                  <div style={{ marginTop: '0.5rem', marginLeft: '1.5rem' }}>
                    <label style={{ fontSize: '0.9rem', color: '#888' }}>
                      Период поиска (лет):
                      <input
                        type="number"
                        min="1"
                        max="10"
                        value={webWaybackYears}
                        onChange={(e) => setWebWaybackYears(parseInt(e.target.value) || 5)}
                        style={{ marginLeft: '0.5rem', width: '60px', padding: '0.25rem', background: '#1a1a1a', border: '1px solid #333', color: '#e0e0e0', borderRadius: '4px' }}
                      />
                    </label>
                    <div style={{ fontSize: '0.8rem', color: '#666', marginTop: '0.25rem' }}>
                      Поиск архивных версий профилей на популярных сайтах (GitHub, Twitter, Instagram и др.)
                    </div>
                  </div>
                )}
                <label style={{ display: 'flex', alignItems: 'center', cursor: 'pointer', marginTop: '0.75rem', userSelect: 'none' }}>
                  <input
                    type="checkbox"
                    checked={useSherlock}
                    onChange={(e) => setUseSherlock(e.target.checked)}
                  />
                  <span style={{ color: useSherlock ? '#00ff88' : '#ccc', transition: 'color 0.3s' }}>
                    Sherlock (дополнительный поиск username на сотнях сайтов)
                  </span>
                </label>
                <div style={{ fontSize: '0.8rem', color: '#666', marginTop: '0.25rem' }}>
                  Дополнительно к Maigret, ищет username на более чем 300 сайтах (может занять больше времени)
                </div>
              </div>
            </div>
          )}

          {searchType === 'leakosint' && (
            <div className="form-group">
              <label>Токен LeakOSINT API:</label>
              <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                <input
                  type="password"
                  value={leakosintToken}
                  onChange={(e) => setLeakosintToken(e.target.value)}
                  placeholder="Введите токен из Telegram бота LeakOSINT (/api)"
                  style={{
                    flex: 1,
                    padding: '0.75rem',
                    background: '#0f0f0f',
                    border: leakosintToken ? '1px solid #00ff88' : '1px solid #333',
                    borderRadius: '4px',
                    color: '#e0e0e0',
                    fontSize: '0.95rem',
                    fontFamily: 'inherit'
                  }}
                />
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => {
                    setLeakosintToken('');
                    localStorage.removeItem('leakosint_token');
                  }}
                  style={{
                    padding: '0.75rem 1rem',
                    fontSize: '0.85rem',
                    whiteSpace: 'nowrap'
                  }}
                >
                  Очистить
                </button>
              </div>
              <div style={{ fontSize: '0.8rem', color: '#666', marginTop: '0.25rem' }}>
                Получите токен в Telegram боте LeakOSINT, отправив команду /api. 
                Токен сохраняется локально в браузере.
              </div>
              {!leakosintToken && (
                <div style={{ 
                  fontSize: '0.85rem', 
                  color: '#ffaa00', 
                  marginTop: '0.5rem',
                  padding: '0.5rem',
                  background: '#2a1a00',
                  border: '1px solid #ffaa00',
                  borderRadius: '4px'
                }}>
                  ⚠️ Токен обязателен для работы LeakOSINT API
                </div>
              )}
            </div>
          )}


          {searchType === 'ai' && (
            <div className="form-group">
              <label>Глубина поиска (итерации): {aiMaxIterations}</label>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                <input
                  type="range"
                  min="1"
                  max="15"
                  value={aiMaxIterations}
                  onChange={(e) => setAiMaxIterations(parseInt(e.target.value, 10))}
                  style={{ flex: 1, accentColor: '#00ff88' }}
                />
                <span style={{
                  minWidth: '80px',
                  textAlign: 'center',
                  padding: '4px 8px',
                  background: '#1a1a2e',
                  borderRadius: '4px',
                  fontSize: '0.85rem',
                  color: aiMaxIterations <= 3 ? '#00ff88' : aiMaxIterations <= 7 ? '#ffaa00' : '#ff4444'
                }}>
                  {aiMaxIterations <= 3 ? 'быстро' : aiMaxIterations <= 7 ? 'средне' : aiMaxIterations <= 12 ? 'глубоко' : 'макс'}
                </span>
              </div>
              <div style={{ fontSize: '0.8rem', color: '#666', marginTop: '0.25rem' }}>
                Больше итераций = глубже поиск, но дольше. Рекомендуется 5-7 для обычных задач.
              </div>
            </div>
          )}

          <div className="form-group">
            <label>
              {searchType === 'ip' ? 'IP адрес' :
               'Запрос'}
            </label>
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={
                searchType === 'web' ? 'Что искать в интернете...' :
                searchType === 'ip' ? '8.8.8.8' :
                searchType === 'leakosint' ? 'email, телефон, имя или никнейм' :
                searchType === 'ai' ? 'Никнейм, email, имя или телефон' :
                'Введите запрос'
              }
              required
            />
          </div>
          <button type="submit" className="btn" disabled={loading || !query.trim()}>
            {loading ? 'Поиск...' : 'Поиск'}
          </button>
        </form>

        {error && <div className="error">{error}</div>}
        {loading && <div className="loading">Выполняется поиск...</div>}
        {progressMessage && <ProgressIndicator message={progressMessage} progress={progressDetails} />}
        
        {showHistory && (
          <div style={{ marginTop: '1.5rem', padding: '1rem', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
              <h3 style={{ color: '#00ff88', margin: 0 }}>📜 История поиска ({searchHistory.length})</h3>
              {searchHistory.length > 0 && (
                <button
                  type="button"
                  onClick={clearHistory}
                  className="btn btn-secondary"
                  style={{ padding: '0.5rem 1rem', fontSize: '0.85rem' }}
                >
                  Очистить всё
                </button>
              )}
            </div>
            {searchHistory.length === 0 ? (
              <div style={{ color: '#888', textAlign: 'center', padding: '2rem' }}>
                История поиска пуста
              </div>
            ) : (
              <div style={{ maxHeight: '600px', overflowY: 'auto' }}>
                {searchHistory.map((item) => {
                  const date = new Date(item.timestamp);
                  const searchTypeLabel = searchTypes.find(t => t.value === item.searchType)?.label || item.searchType;
                  return (
                    <div
                      key={item.id}
                      style={{
                        padding: '1rem',
                        marginBottom: '0.75rem',
                        background: '#1a1a1a',
                        border: '1px solid #333',
                        borderRadius: '4px',
                        cursor: 'pointer',
                        transition: 'all 0.2s'
                      }}
                      onMouseEnter={(e) => e.currentTarget.style.borderColor = '#00ff88'}
                      onMouseLeave={(e) => e.currentTarget.style.borderColor = '#333'}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '0.5rem' }}>
                        <div style={{ flex: 1 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.5rem' }}>
                            <span style={{ color: '#00ff88', fontWeight: 'bold' }}>{item.query}</span>
                            <span style={{ color: '#888', fontSize: '0.85rem' }}>{searchTypeLabel}</span>
                          </div>
                          <div style={{ color: '#666', fontSize: '0.8rem' }}>
                            {date.toLocaleString('ru-RU')}
                          </div>
                          {item.result && (
                            <div style={{ marginTop: '0.5rem', fontSize: '0.85rem', color: '#aaa' }}>
                              {item.searchType === 'leakosint' && item.result.records_count !== undefined && (
                                <span>Записей: {item.result.records_count} | Баз: {item.result.databases_count || 0}</span>
                              )}
                              {item.searchType === 'web' && item.result.results && (
                                <span>Результатов: {item.result.results.length}</span>
                              )}
                              {item.graphData && item.graphData.nodes && (
                                <span style={{ marginLeft: '1rem', color: '#00ccff' }}>
                                  Граф: {item.graphData.nodes.length} узлов
                                </span>
                              )}
                            </div>
                          )}
                        </div>
                        <div style={{ display: 'flex', gap: '0.5rem' }}>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              loadSearchFromHistory(item);
                            }}
                            className="btn btn-small"
                            style={{ padding: '0.4rem 0.8rem', fontSize: '0.85rem' }}
                          >
                            Загрузить
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              deleteHistoryItem(item.id);
                            }}
                            className="btn btn-secondary btn-small"
                            style={{ padding: '0.4rem 0.8rem', fontSize: '0.85rem' }}
                          >
                            ✕
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
        
        {result && renderResult(result)}
      </div>
    </div>
  );
}

export default SearchTab;
