import React from 'react';

function ProgressIndicator({ message, progress = null }) {
  return (
    <div style={{
      position: 'fixed',
      top: '80px',
      right: '20px',
      background: '#1a1a1a',
      border: '2px solid #00ff88',
      borderRadius: '8px',
      padding: '1rem',
      minWidth: '250px',
      zIndex: 1000,
      boxShadow: '0 4px 12px rgba(0, 0, 0, 0.5)'
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
        <div className="spinner" style={{
          width: '20px',
          height: '20px',
          border: '3px solid #333',
          borderTop: '3px solid #00ff88',
          borderRadius: '50%',
          animation: 'spin 1s linear infinite'
        }}></div>
        <div>
          <div style={{ color: '#00ff88', fontWeight: 'bold', marginBottom: '0.25rem' }}>
            {message}
          </div>
          {progress !== null && (
            <div style={{ color: '#888', fontSize: '0.85rem' }}>
              {progress}
            </div>
          )}
        </div>
      </div>
      <style>{`
        @keyframes spin {
          0% { transform: rotate(0deg); }
          100% { transform: rotate(360deg); }
        }
      `}</style>
    </div>
  );
}

export default ProgressIndicator;
