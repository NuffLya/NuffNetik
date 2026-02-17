const LOG_STORAGE_KEY = 'osint_frontend_logs';
const MAX_LOGS = 1000;

class FrontendLogger {
  constructor() {
    this.logs = this.loadLogs();
  }

  loadLogs() {
    try {
      const stored = localStorage.getItem(LOG_STORAGE_KEY);
      return stored ? JSON.parse(stored) : [];
    } catch {
      return [];
    }
  }

  saveLogs() {
    try {
      if (this.logs.length > MAX_LOGS) {
        this.logs = this.logs.slice(-MAX_LOGS);
      }
      localStorage.setItem(LOG_STORAGE_KEY, JSON.stringify(this.logs));
    } catch (e) {
      console.error('Failed to save logs:', e);
    }
  }

  formatMessage(level, category, message, data = null) {
    return {
      timestamp: new Date().toISOString(),
      level,
      category,
      message,
      data: data ? JSON.stringify(data).substring(0, 500) : null
    };
  }

  log(level, category, message, data = null) {
    const logEntry = this.formatMessage(level, category, message, data);
    this.logs.push(logEntry);
    this.saveLogs();
    
    const logMethod = level === 'ERROR' ? 'error' : level === 'WARN' ? 'warn' : 'info';
    console[logMethod](`[${category}] ${message}`, data || '');
  }

  info(category, message, data = null) {
    this.log('INFO', category, message, data);
  }

  warn(category, message, data = null) {
    this.log('WARN', category, message, data);
  }

  error(category, message, data = null) {
    this.log('ERROR', category, message, data);
  }

  debug(category, message, data = null) {
    this.log('DEBUG', category, message, data);
  }

  getLogs(limit = 100) {
    return this.logs.slice(-limit);
  }

  clearLogs() {
    this.logs = [];
    this.saveLogs();
  }

  exportLogs() {
    return JSON.stringify(this.logs, null, 2);
  }
}

export const logger = new FrontendLogger();

export const logApiCall = (method, url, data = null) => {
  logger.info('API', `${method} ${url}`, data);
};

export const logApiResponse = (method, url, status, data = null) => {
  if (status >= 400) {
    logger.error('API', `${method} ${url} | Status: ${status}`, data);
  } else {
    logger.info('API', `${method} ${url} | Status: ${status}`, data);
  }
};

export const logUserAction = (action, details = null) => {
  logger.info('USER_ACTION', action, details);
};

export const logError = (error, context = null) => {
  logger.error('ERROR', error.message || String(error), { context, stack: error.stack });
};
