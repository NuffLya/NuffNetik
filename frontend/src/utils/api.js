import axios from 'axios';
import { logError } from './logger';

const STORAGE_KEY = 'nuffnetic_api_url';
const DEFAULT_API_URL = 'http://localhost:8000/api';

/**
 * Получить текущий API URL из localStorage или вернуть дефолтный.
 * @returns {string} URL бэкенда (с суффиксом /api)
 */
export const getApiUrl = () => {
  return localStorage.getItem(STORAGE_KEY) || DEFAULT_API_URL;
};

/**
 * Сохранить новый API URL в localStorage.
 * @param {string} url — полный URL бэкенда (с суффиксом /api)
 */
export const setApiUrl = (url) => {
  const normalized = url.replace(/\/+$/, '');
  localStorage.setItem(STORAGE_KEY, normalized);
};

/**
 * Получить base URL бэкенда (без /api).
 * @returns {string}
 */
export const getBackendBaseUrl = () => {
  const apiUrl = getApiUrl();
  return apiUrl.replace(/\/api\/?$/, '');
};

/**
 * Создать axios instance с текущим API URL.
 */
const createApiInstance = () => {
  const instance = axios.create({
    baseURL: getApiUrl(),
    timeout: 300000,
    headers: {
      'Content-Type': 'application/json'
    }
  });

  instance.interceptors.request.use(
    (config) => {
      config.baseURL = getApiUrl();
      return config;
    },
    (error) => {
      logError(error, { context: 'API_REQUEST' });
      return Promise.reject(error);
    }
  );

  instance.interceptors.response.use(
    (response) => response,
    (error) => {
      if (error.code === 'ECONNABORTED') {
        logError(new Error('Request timeout'), { context: 'API_TIMEOUT', url: error.config?.url });
      } else if (error.message === 'Network Error') {
        const currentUrl = getBackendBaseUrl();
        logError(new Error(`Backend недоступен. Проверьте, что сервер запущен на ${currentUrl}`), {
          context: 'API_NETWORK_ERROR',
          url: error.config?.url
        });
      }
      return Promise.reject(error);
    }
  );

  return instance;
};

const api = createApiInstance();

/**
 * Проверить доступность бэкенда.
 * @returns {Promise<boolean>}
 */
export const checkBackendHealth = async () => {
  try {
    const baseUrl = getBackendBaseUrl();
    const response = await axios.get(`${baseUrl}/`, { timeout: 3000 });
    return response.status === 200;
  } catch (error) {
    if (error.code === 'ECONNABORTED' || error.message?.includes('timeout')) {
      return true;
    }
    return false;
  }
};

export default api;
