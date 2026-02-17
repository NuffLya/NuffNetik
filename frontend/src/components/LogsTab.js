import React, { useState, useEffect } from 'react';
import { logger } from '../utils/logger';

function LogsTab() {
  const [logs, setLogs] = useState([]);
  const [filter, setFilter] = useState('ALL');
  const [search, setSearch] = useState('');

  useEffect(() => {
    loadLogs();
    const interval = setInterval(loadLogs, 2000);
    return () => clearInterval(interval);
  }, []);

  const loadLogs = () => {
    const allLogs = logger.getLogs(500);
    setLogs(allLogs);
  };

  const filteredLogs = logs.filter(log => {
    if (filter !== 'ALL' && log.level !== filter) return false;
    if (search && !log.message.toLowerCase().includes(search.toLowerCase()) && 
        !log.category.toLowerCase().includes(search.toLowerCase())) return false;
    return true;
  });

  const getLevelColor = (level) => {
    switch(level) {
      case 'ERROR': return '#ff4444';
      case 'WARN': return '#ffaa00';
      case 'INFO': return '#00ff88';
      case 'DEBUG': return '#888';
      default: return '#ccc';
    }
  };

  const exportLogs = () => {
    const data = logger.exportLogs();
    const blob = new Blob([data], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `osint_logs_${new Date().toISOString().split('T')[0]}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const clearLogs = () => {
    if (window.confirm('Очистить все логи?')) {
      logger.clearLogs();
      loadLogs();
    }
  };

  return (
    <div className="card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
        <h2 style={{ margin: 0 }}>Логи системы</h2>
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <button className="btn btn-small btn-secondary" onClick={exportLogs}>
            Экспорт
          </button>
          <button className="btn btn-small btn-secondary" onClick={clearLogs}>
            Очистить
          </button>
          <button className="btn btn-small btn-secondary" onClick={loadLogs}>
            Обновить
          </button>
        </div>
      </div>

      <div style={{ display: 'flex', gap: '1rem', marginBottom: '1rem' }}>
        <select 
          value={filter} 
          onChange={(e) => setFilter(e.target.value)}
          style={{ padding: '0.5rem', background: '#0f0f0f', border: '1px solid #333', color: '#e0e0e0', borderRadius: '4px' }}
        >
          <option value="ALL">Все уровни</option>
          <option value="ERROR">Только ошибки</option>
          <option value="WARN">Предупреждения</option>
          <option value="INFO">Информация</option>
          <option value="DEBUG">Отладка</option>
        </select>
        <input
          type="text"
          placeholder="Поиск в логах..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ flex: 1, padding: '0.5rem', background: '#0f0f0f', border: '1px solid #333', color: '#e0e0e0', borderRadius: '4px' }}
        />
      </div>

      <div style={{ maxHeight: '600px', overflowY: 'auto', background: '#0f0f0f', border: '1px solid #333', borderRadius: '4px', padding: '0.5rem' }}>
        {filteredLogs.length === 0 ? (
          <div style={{ color: '#666', textAlign: 'center', padding: '2rem' }}>Логи не найдены</div>
        ) : (
          filteredLogs.slice().reverse().map((log, idx) => (
            <div 
              key={idx} 
              style={{ 
                padding: '0.75rem', 
                marginBottom: '0.5rem', 
                background: '#1a1a1a', 
                borderLeft: `3px solid ${getLevelColor(log.level)}`,
                borderRadius: '2px',
                fontSize: '0.85rem',
                fontFamily: 'monospace'
              }}
            >
              <div style={{ display: 'flex', gap: '1rem', marginBottom: '0.25rem' }}>
                <span style={{ color: '#888' }}>{new Date(log.timestamp).toLocaleTimeString()}</span>
                <span style={{ color: getLevelColor(log.level), fontWeight: 'bold' }}>{log.level}</span>
                <span style={{ color: '#00ff88' }}>[{log.category}]</span>
              </div>
              <div style={{ color: '#e0e0e0' }}>{log.message}</div>
              {log.data && (
                <div style={{ color: '#888', marginTop: '0.25rem', fontSize: '0.8rem' }}>
                  {log.data.length > 200 ? log.data.substring(0, 200) + '...' : log.data}
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
}

export default LogsTab;
