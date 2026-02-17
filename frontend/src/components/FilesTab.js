import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';

function FilesTab({ apiUrl }) {
  const [dataFiles, setDataFiles] = useState([]);
  const [outputFiles, setOutputFiles] = useState([]);
  const [selectedFile, setSelectedFile] = useState(null);
  const [content, setContent] = useState('');
  const [loading, setLoading] = useState(false);

  const loadFiles = useCallback(async () => {
    setLoading(true);
    try {
      const [dataRes, outputRes] = await Promise.all([
        axios.get(`${apiUrl}/files`),
        axios.get(`${apiUrl}/output`)
      ]);
      setDataFiles(dataRes.data.files);
      setOutputFiles(outputRes.data.files);
    } catch (err) {
      console.error('Ошибка загрузки файлов:', err);
    } finally {
      setLoading(false);
    }
  }, [apiUrl]);

  useEffect(() => {
    loadFiles();
  }, [loadFiles]);

  const loadFileContent = async (filename, type) => {
    setLoading(true);
    try {
      const endpoint = type === 'data' ? 'files' : 'output';
      const res = await axios.get(`${apiUrl}/${endpoint}/${filename}`);
      setContent(res.data.content);
      setSelectedFile({ filename, type });
    } catch (err) {
      console.error('Ошибка загрузки файла:', err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
          <h2 style={{ margin: 0 }}>Файлы</h2>
          <button className="btn btn-small" onClick={loadFiles}>
            Обновить
          </button>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1.5rem' }}>
          <div>
            <h3 style={{ color: '#00ff88', marginBottom: '1rem' }}>Исходные данные (data/)</h3>
            {loading && <div className="loading">Загрузка...</div>}
            {dataFiles.length === 0 ? (
              <p style={{ color: '#666' }}>Файлы не найдены</p>
            ) : (
              <ul className="file-list">
                {dataFiles.map(f => (
                  <li key={f.name}>
                    <span>{f.name} ({(f.size / 1024).toFixed(1)} KB)</span>
                    <button
                      className="btn btn-small btn-secondary"
                      onClick={() => loadFileContent(f.name, 'data')}
                    >
                      Открыть
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div>
            <h3 style={{ color: '#00ff88', marginBottom: '1rem' }}>Результаты (output/)</h3>
            {outputFiles.length === 0 ? (
              <p style={{ color: '#666' }}>Результаты отсутствуют</p>
            ) : (
              <ul className="file-list">
                {outputFiles.map(f => (
                  <li key={f.name}>
                    <span>{f.name} ({(f.size / 1024).toFixed(1)} KB)</span>
                    <button
                      className="btn btn-small btn-secondary"
                      onClick={() => loadFileContent(f.name, 'output')}
                    >
                      Открыть
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>

      {selectedFile && (
        <div className="card">
          <h2>
            {selectedFile.filename}
            <span style={{ fontSize: '0.8rem', color: '#666', marginLeft: '1rem' }}>
              ({selectedFile.type === 'data' ? 'Исходный' : 'Результат'})
            </span>
          </h2>
          <div className="result">{content}</div>
        </div>
      )}
    </div>
  );
}

export default FilesTab;
