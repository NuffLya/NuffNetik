import React, { useState, useEffect, useCallback } from 'react';
import { logger, logUserAction } from '../utils/logger';

function IPLoggerTab({ apiUrl }) {
  const [sessions, setSessions] = useState([]);
  const [selectedSession, setSelectedSession] = useState(null);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  
  const [formData, setFormData] = useState({
    title: '',
    content: ''
  });

  const loadSessions = useCallback(async () => {
    try {
      setLoading(true);
      const response = await fetch(`${apiUrl}/iplogger/sessions`);
      const data = await response.json();
      setSessions(data.sessions || []);
      logger.info('IP_LOGGER', `Загружено ${data.sessions?.length || 0} сессий`);
    } catch (error) {
      logger.error('IP_LOGGER', 'Ошибка загрузки сессий', error);
    } finally {
      setLoading(false);
    }
  }, [apiUrl]);

  const loadSessionDetails = useCallback(async (sessionId) => {
    try {
      const response = await fetch(`${apiUrl}/iplogger/session/${sessionId}`);
      const data = await response.json();
      setSelectedSession(data);
      logger.info('IP_LOGGER', `Загружены детали сессии ${sessionId}`);
    } catch (error) {
      logger.error('IP_LOGGER', 'Ошибка загрузки деталей сессии', error);
    }
  }, [apiUrl]);

  useEffect(() => {
    loadSessions();
    
    const interval = setInterval(() => {
      loadSessions();
    }, 2000);
    
    return () => clearInterval(interval);
  }, [loadSessions]);

  useEffect(() => {
    if (!selectedSession) return;
    
    const interval = setInterval(() => {
      loadSessionDetails(selectedSession.session_id);
    }, 2000);
    
    return () => clearInterval(interval);
  }, [selectedSession, loadSessionDetails]);


  const createIPLogger = async (e) => {
    e.preventDefault();
    
    if (!formData.title || !formData.content) {
      alert('Заполните заголовок и контент');
      return;
    }

    try {
      setCreating(true);
      logUserAction('IP_LOGGER_CREATE', { title: formData.title });
      
      const requestBody = {
        title: formData.title,
        content: formData.content
      };
      
      const response = await fetch(`${apiUrl}/iplogger/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(requestBody)
      });

      const result = await response.json();
      
      if (result.success) {
        logger.info('IP_LOGGER', 'Страница создана', result);
        
        setFormData({ title: '', content: '' });
        loadSessions();
      } else {
        alert('Ошибка создания страницы');
      }
    } catch (error) {
      logger.error('IP_LOGGER', 'Ошибка создания IP-логгера', error);
      alert(`Ошибка: ${error.message}`);
    } finally {
      setCreating(false);
    }
  };

  const copyToClipboard = (text) => {
    navigator.clipboard.writeText(text);
    alert('Скопировано в буфер обмена!');
  };

  const deleteSession = async (sessionId, title) => {
    if (!window.confirm(`Удалить сессию "${title}"? Это действие нельзя отменить.`)) {
      return;
    }

    try {
      const response = await fetch(`${apiUrl}/iplogger/session/${sessionId}`, {
        method: 'DELETE'
      });

      const result = await response.json();
      
      if (result.success) {
        logger.info('IP_LOGGER', `Сессия удалена: ${sessionId}`);
        loadSessions();
      } else {
        alert('Ошибка удаления сессии');
      }
    } catch (error) {
      logger.error('IP_LOGGER', 'Ошибка удаления сессии', error);
      alert(`Ошибка: ${error.message}`);
    }
  };

  return (
    <div className="ip-logger-tab">
      <div className="ip-logger-container">
        
        {/* Форма создания */}
        <div className="ip-logger-create">
          <h2>Создать IP Logger</h2>
          
          <form onSubmit={createIPLogger}>
            <div className="form-group">
              <label>Заголовок статьи:</label>
              <input
                type="text"
                value={formData.title}
                onChange={(e) => setFormData({...formData, title: e.target.value})}
                placeholder="Важная новость"
                disabled={creating}
              />
            </div>
            
            <div className="form-group">
              <label>Контент статьи:</label>
              <textarea
                value={formData.content}
                onChange={(e) => setFormData({...formData, content: e.target.value})}
                placeholder="Текст статьи (можно многострочный)"
                rows="6"
                disabled={creating}
              />
            </div>
            
            <button type="submit" disabled={creating} className="btn-primary">
              {creating ? 'Создание...' : 'Создать Telegraph страницу'}
            </button>
          </form>
        </div>

        {/* Список сессий */}
        <div className="ip-logger-sessions">
          <div className="sessions-header">
            <h2>Сессии IP Logger ({sessions.length})</h2>
            <button onClick={loadSessions} disabled={loading} className="btn-secondary">
              {loading ? 'Загрузка...' : '🔄 Обновить'}
            </button>
          </div>

          {loading ? (
            <div className="loading">Загрузка сессий...</div>
          ) : sessions.length === 0 ? (
            <div className="no-sessions">Нет созданных сессий</div>
          ) : (
            <div className="sessions-list">
              {sessions.map(session => (
                <div key={session.session_id} className="session-card">
                  <div className="session-info">
                    <h3>{session.title}</h3>
                    <div className="session-meta">
                      <span>📊 Посещений: {session.total_hits}</span>
                      <span>📅 {new Date(session.created_at).toLocaleString('ru-RU')}</span>
                      <span style={{color: '#ff4444'}}>⏱️ Автоудаление через 1 час</span>
                    </div>
                    <div className="session-url">
                      <a href={session.page_url} target="_blank" rel="noopener noreferrer">
                        {session.page_url}
                      </a>
                      <button 
                        onClick={() => copyToClipboard(session.page_url)}
                        className="btn-copy-text"
                        title="Скопировать в буфер обмена"
                      >
                        Скопировать в буфер обмена
                      </button>
                    </div>
                  </div>
                  <div className="session-actions">
                    <button 
                      onClick={() => window.open(session.page_url, '_blank')}
                      className="btn-open"
                      title="Открыть в браузере"
                    >
                      🔗 Открыть
                    </button>
                    <button 
                      onClick={() => loadSessionDetails(session.session_id)}
                      className="btn-details"
                    >
                      Подробнее
                    </button>
                    <button 
                      onClick={() => deleteSession(session.session_id, session.title)}
                      className="btn-delete"
                      title="Удалить сессию"
                    >
                      🗑️
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Детали сессии */}
        {selectedSession && (
          <div className="session-details-modal" onClick={() => setSelectedSession(null)}>
            <div className="session-details-content" onClick={(e) => e.stopPropagation()}>
              <div className="details-header">
                <h2>{selectedSession.title}</h2>
                <button onClick={() => setSelectedSession(null)} className="btn-close">✕</button>
              </div>
              
              <div className="details-stats">
                <div className="stat-card">
                  <div className="stat-value">{selectedSession.total_hits}</div>
                  <div className="stat-label">Всего посещений</div>
                </div>
                <div className="stat-card">
                  <div className="stat-value">{selectedSession.unique_ips}</div>
                  <div className="stat-label">Уникальных IP</div>
                </div>
              </div>

              <div className="details-hits">
                <h3>История посещений:</h3>
                {selectedSession.hits.length === 0 ? (
                  <div className="no-hits">Пока нет посещений</div>
                ) : (
                  <div className="hits-list">
                    {selectedSession.hits.map((hit, index) => (
                      <div key={index} className="hit-card">
                        <div className="hit-ip">
                          <strong>IP:</strong> {hit.ip}
                          <button 
                            onClick={() => copyToClipboard(hit.ip)}
                            className="btn-copy-small"
                          >
                            📋
                          </button>
                        </div>
                        <div className="hit-ua"><strong>User-Agent:</strong> {hit.user_agent}</div>
                        {hit.referer && (
                          <div className="hit-referer"><strong>Referer:</strong> {hit.referer}</div>
                        )}
                        <div className="hit-time">
                          <strong>Время:</strong> {new Date(hit.timestamp).toLocaleString('ru-RU')}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      <style jsx>{`
        .ip-logger-tab {
          padding: 20px;
        }

        .ip-logger-container {
          max-width: 1200px;
          margin: 0 auto;
        }

        .ip-logger-create {
          background: #1e1e1e;
          padding: 20px;
          border-radius: 8px;
          margin-bottom: 30px;
        }

        .ip-logger-create h2 {
          margin-top: 0;
          color: #00ff88;
        }

        .form-group {
          margin-bottom: 15px;
        }

        .form-group label {
          display: block;
          margin-bottom: 5px;
          color: #ccc;
          font-weight: 500;
        }

        .form-group input,
        .form-group textarea {
          width: 100%;
          padding: 10px;
          background: #2a2a2a;
          border: 1px solid #444;
          border-radius: 4px;
          color: #fff;
          font-family: inherit;
        }

        .form-group small {
          display: block;
          margin-top: 5px;
          color: #888;
          font-size: 12px;
        }

        .btn-primary {
          background: #00ff88;
          color: #000;
          padding: 12px 24px;
          border: none;
          border-radius: 4px;
          font-weight: bold;
          cursor: pointer;
          font-size: 14px;
        }

        .btn-primary:hover:not(:disabled) {
          background: #00dd77;
        }

        .btn-primary:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }

        .ip-logger-sessions {
          background: #1e1e1e;
          padding: 20px;
          border-radius: 8px;
        }

        .sessions-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          margin-bottom: 20px;
        }

        .sessions-header h2 {
          margin: 0;
          color: #00ff88;
        }

        .btn-secondary {
          background: #444;
          color: #fff;
          padding: 8px 16px;
          border: none;
          border-radius: 4px;
          cursor: pointer;
        }

        .btn-secondary:hover:not(:disabled) {
          background: #555;
        }

        .sessions-list {
          display: grid;
          gap: 15px;
        }

        .session-card {
          background: #2a2a2a;
          padding: 15px;
          border-radius: 6px;
          display: flex;
          justify-content: space-between;
          align-items: center;
        }

        .session-actions {
          display: flex;
          gap: 10px;
        }

        .session-info {
          flex: 1;
        }

        .session-info h3 {
          margin: 0 0 10px 0;
          color: #fff;
        }

        .session-meta {
          display: flex;
          gap: 20px;
          margin-bottom: 10px;
          color: #888;
          font-size: 14px;
        }

        .session-url {
          display: flex;
          align-items: center;
          gap: 10px;
        }

        .session-url a {
          color: #00aaff;
          text-decoration: none;
          font-size: 14px;
        }

        .btn-copy, .btn-copy-small {
          background: transparent;
          border: none;
          cursor: pointer;
          font-size: 16px;
          padding: 4px;
        }

        .btn-copy-text {
          background: #00ff88;
          color: #000;
          border: none;
          cursor: pointer;
          font-size: 13px;
          padding: 6px 12px;
          border-radius: 4px;
          font-weight: 500;
          transition: background 0.2s;
        }

        .btn-copy-text:hover {
          background: #00dd77;
        }

        .btn-open {
          background: #00aaff;
          color: #fff;
          padding: 10px 20px;
          border: none;
          border-radius: 4px;
          cursor: pointer;
          font-weight: bold;
        }

        .btn-open:hover {
          background: #0088cc;
        }

        .btn-details {
          background: #00ff88;
          color: #000;
          padding: 10px 20px;
          border: none;
          border-radius: 4px;
          cursor: pointer;
          font-weight: bold;
        }

        .btn-delete {
          background: #ff4444;
          color: #fff;
          padding: 10px 15px;
          border: none;
          border-radius: 4px;
          cursor: pointer;
          font-weight: bold;
          font-size: 16px;
        }

        .btn-delete:hover {
          background: #cc0000;
        }

        .session-details-modal {
          position: fixed;
          top: 0;
          left: 0;
          right: 0;
          bottom: 0;
          background: rgba(0, 0, 0, 0.8);
          display: flex;
          align-items: center;
          justify-content: center;
          z-index: 1000;
        }

        .session-details-content {
          background: #1e1e1e;
          padding: 30px;
          border-radius: 8px;
          max-width: 800px;
          max-height: 80vh;
          overflow-y: auto;
          width: 90%;
        }

        .details-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          margin-bottom: 20px;
        }

        .details-header h2 {
          margin: 0;
          color: #00ff88;
        }

        .btn-close {
          background: #ff4444;
          color: #fff;
          border: none;
          width: 30px;
          height: 30px;
          border-radius: 50%;
          cursor: pointer;
          font-size: 18px;
        }

        .details-stats {
          display: grid;
          grid-template-columns: repeat(2, 1fr);
          gap: 15px;
          margin-bottom: 30px;
        }

        .stat-card {
          background: #2a2a2a;
          padding: 20px;
          border-radius: 6px;
          text-align: center;
        }

        .stat-value {
          font-size: 32px;
          font-weight: bold;
          color: #00ff88;
        }

        .stat-label {
          color: #888;
          margin-top: 5px;
        }

        .details-hits h3 {
          color: #fff;
          margin-bottom: 15px;
        }

        .hits-list {
          display: grid;
          gap: 10px;
        }

        .hit-card {
          background: #2a2a2a;
          padding: 15px;
          border-radius: 6px;
          font-size: 14px;
        }

        .hit-card > div {
          margin-bottom: 8px;
        }

        .hit-card > div:last-child {
          margin-bottom: 0;
        }

        .hit-ip {
          display: flex;
          align-items: center;
          gap: 10px;
          color: #00aaff;
        }

        .hit-ua, .hit-referer, .hit-time {
          color: #ccc;
        }

        .loading, .no-sessions, .no-hits {
          text-align: center;
          padding: 40px;
          color: #888;
        }
      `}</style>
    </div>
  );
}

export default IPLoggerTab;
