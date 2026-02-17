import React, { useState, useEffect, useCallback } from 'react';
import './App.css';
import FilesTab from './components/FilesTab';
import SearchTab from './components/SearchTab';
import LogsTab from './components/LogsTab';
import IPLoggerTab from './components/IPLoggerTab';
import SettingsTab from './components/SettingsTab';
import { getApiUrl } from './utils/api';
import { logger, logUserAction } from './utils/logger';

function App() {
  const [activeTab, setActiveTab] = useState('search');
  const [apiUrl, setApiUrl] = useState(getApiUrl());

  useEffect(() => {
    logger.info('APP', 'Application started');
    logUserAction('APP_START');
  }, []);

  const handleApiUrlChange = useCallback((newUrl) => {
    setApiUrl(newUrl);
    logger.info('APP', `API URL изменён на: ${newUrl}`);
  }, []);

  const tabs = [
    { id: 'search', label: 'Поиск' },
    { id: 'files', label: 'Файлы' },
    { id: 'logs', label: 'Логи' },
    { id: 'iplogger', label: 'IP Logger' },
    { id: 'settings', label: 'Настройки' }
  ];

  return (
    <div className="App">
      <header className="App-header">
        <h1>NuffNetik</h1>
      </header>
      <nav className="tabs">
        {tabs.map(tab => (
          <button
            key={tab.id}
            className={activeTab === tab.id ? 'active' : ''}
            onClick={() => {
              logUserAction('TAB_SWITCH', { from: activeTab, to: tab.id });
              setActiveTab(tab.id);
            }}
          >
            {tab.label}
          </button>
        ))}
      </nav>
      <main className="content">
        <div style={{ display: activeTab === 'search' ? 'block' : 'none' }}>
          <SearchTab apiUrl={apiUrl} />
        </div>
        <div style={{ display: activeTab === 'files' ? 'block' : 'none' }}>
          <FilesTab apiUrl={apiUrl} />
        </div>
        <div style={{ display: activeTab === 'logs' ? 'block' : 'none' }}>
          <LogsTab />
        </div>
        <div style={{ display: activeTab === 'iplogger' ? 'block' : 'none' }}>
          <IPLoggerTab apiUrl={apiUrl} />
        </div>
        <div style={{ display: activeTab === 'settings' ? 'block' : 'none' }}>
          <SettingsTab onApiUrlChange={handleApiUrlChange} />
        </div>
      </main>
    </div>
  );
}

export default App;
