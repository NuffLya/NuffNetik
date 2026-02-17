import React, { useRef, useEffect, useState, useMemo, useCallback } from 'react';
import dagre from 'dagre';

function GraphView({ graphData, onNodeClick, onNodeHover, onLinkAdd }) {
  const canvasRef = useRef(null);
  const containerRef = useRef(null);

  const [transform, setTransform] = useState({ x: 0, y: 0, k: 1 });
  const [hoveredNodeId, setHoveredNodeId] = useState(null);
  const [selectedNodeId, setSelectedNodeId] = useState(null);
  const [isDragging, setIsDragging] = useState(false);
  const [dragStart, setDragStart] = useState({ x: 0, y: 0 });
  const [draggedNode, setDraggedNode] = useState(null);
  const [nodePositions, setNodePositions] = useState(new Map());
  const lastDataId = useRef("");

  const getNodeInfo = (node) => {
    const parts = [];
    
    if (node.label && !node.label.includes('[query]')) {
      parts.push(node.label);
    }

    if (node.data) {
      Object.entries(node.data).forEach(([key, value]) => {
        const val = String(value).trim();
        if (val && !val.toLowerCase().includes('[query]') && key.toLowerCase() !== 'id') {
          if (!node.label || !node.label.includes(val)) {
            parts.push(`${key}: ${val}`);
          }
        }
      });
    }

    return parts.length > 0 ? parts.join(' | ') : (node.id || '');
  };

  const baseLayoutData = useMemo(() => {
    if (!graphData || !graphData.nodes) return { nodes: [], links: [] };

    const g = new dagre.graphlib.Graph();
    g.setGraph({ rankdir: 'TB', nodesep: 60, ranksep: 80, ranker: 'network-simplex' });
    g.setDefaultEdgeLabel(() => ({}));

    graphData.nodes.forEach(n => g.setNode(n.id, { width: 40, height: 20 }));
    const edges = graphData.links || graphData.edges || [];
    edges.forEach(e => {
      const sourceId = typeof e.source === 'object' ? e.source.id : (e.source || e.from);
      const targetId = typeof e.target === 'object' ? e.target.id : (e.target || e.to);
      g.setEdge(sourceId, targetId);
    });

    dagre.layout(g);

    const nodes = graphData.nodes.map(n => {
      const pos = g.node(n.id);
      return { 
        ...n, 
        x: pos?.x || 0, 
        y: pos?.y || 0,
        info: getNodeInfo(n)
      };
    });

    const links = edges.map(e => {
      const sourceId = typeof e.source === 'object' ? e.source.id : (e.source || e.from);
      const targetId = typeof e.target === 'object' ? e.target.id : (e.target || e.to);
      return {
        source: nodes.find(n => n.id === sourceId),
        target: nodes.find(n => n.id === targetId),
        label: e.label || ''
      };
    }).filter(l => l.source && l.target);

    return { nodes, links };
  }, [graphData]);

  const layoutData = useMemo(() => {
    if (nodePositions.size === 0) return baseLayoutData;
    
    const nodes = baseLayoutData.nodes.map(node => {
      const savedPos = nodePositions.get(node.id);
      if (savedPos) {
        return { ...node, x: savedPos.x, y: savedPos.y };
      }
      return node;
    });

    const links = baseLayoutData.links.map(link => ({
      ...link,
      source: nodes.find(n => n.id === link.source.id),
      target: nodes.find(n => n.id === link.target.id)
    })).filter(l => l.source && l.target);

    return { nodes, links };
  }, [baseLayoutData, nodePositions]);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const { width, height } = canvas;

    ctx.clearRect(0, 0, width, height);
    ctx.save();

    ctx.translate(transform.x, transform.y);
    ctx.scale(transform.k, transform.k);

    ctx.strokeStyle = 'rgba(255, 255, 255, 0.2)';
    ctx.lineWidth = 1.5 / transform.k;
    layoutData.links.forEach(link => {
      if (!link.source || !link.target) return;
      const midY = link.source.y + (link.target.y - link.source.y) / 2;
      ctx.beginPath();
      ctx.moveTo(link.source.x, link.source.y);
      ctx.lineTo(link.source.x, midY);
      ctx.lineTo(link.target.x, midY);
      ctx.lineTo(link.target.x, link.target.y);
      ctx.stroke();
    });

    layoutData.nodes.forEach(node => {
      const isHovered = hoveredNodeId === node.id;
      const isSelected = selectedNodeId === node.id;
      const radius = isHovered ? 6 : 4;

      ctx.beginPath();
      ctx.arc(node.x, node.y, radius / transform.k, 0, Math.PI * 2);
      ctx.fillStyle = isHovered ? '#ffffff' : (isSelected ? '#00ffff' : '#ffaa44');
      ctx.fill();

      if (isHovered || isSelected || transform.k > 1.2) {
        const fontSize = 12 / transform.k;
        ctx.font = `${fontSize}px Inter, sans-serif`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'top';
        
        const text = node.info || node.label || node.id;
        const lines = text.split(' | ');
        
        lines.forEach((line, i) => {
          const textWidth = ctx.measureText(line).width;
          const yPos = node.y + (radius / transform.k) + 5 + (i * (fontSize + 2));

          ctx.fillStyle = 'rgba(0, 0, 0, 0.8)';
          ctx.fillRect(node.x - textWidth/2 - 2, yPos - 1, textWidth + 4, fontSize + 2);

          ctx.fillStyle = isHovered ? '#fff' : '#ccc';
          ctx.fillText(line, node.x, yPos);
        });
      }
    });

    ctx.restore();
  }, [layoutData, transform, hoveredNodeId, selectedNodeId]);

  const getNodeAt = (mouseX, mouseY) => {
    const hitRadius = 15 / transform.k;
    for (const node of layoutData.nodes) {
      const dx = node.x - mouseX;
      const dy = node.y - mouseY;
      if (Math.sqrt(dx * dx + dy * dy) < hitRadius) {
        return node;
      }
    }
    return null;
  };

  const handleMouseMove = (e) => {
    const rect = canvasRef.current.getBoundingClientRect();
    const mouseX = (e.clientX - rect.left - transform.x) / transform.k;
    const mouseY = (e.clientY - rect.top - transform.y) / transform.k;

    if (isDragging && draggedNode) {
      e.preventDefault();
      e.stopPropagation();
      draggedNode.x = mouseX;
      draggedNode.y = mouseY;
      draw();
      return;
    }

    if (isDragging) {
      e.preventDefault();
      setTransform(prev => ({
        ...prev,
        x: prev.x + (e.clientX - dragStart.x),
        y: prev.y + (e.clientY - dragStart.y)
      }));
      setDragStart({ x: e.clientX, y: e.clientY });
      return;
    }

    const node = getNodeAt(mouseX, mouseY);
    const nodeId = node ? node.id : null;

    if (nodeId !== hoveredNodeId) {
      setHoveredNodeId(nodeId);
      if (node && onNodeHover) onNodeHover(node);
    }
  };

  const handleMouseDown = (e) => {
    e.preventDefault();
    e.stopPropagation();

    const rect = canvasRef.current.getBoundingClientRect();
    const mouseX = (e.clientX - rect.left - transform.x) / transform.k;
    const mouseY = (e.clientY - rect.top - transform.y) / transform.k;

    const node = getNodeAt(mouseX, mouseY);
    if (node) {
      setIsDragging(true);
      setDraggedNode(node);
      if (canvasRef.current) {
        canvasRef.current.style.userSelect = 'none';
      }
    } else if (e.button === 0) {
      setIsDragging(true);
      setDragStart({ x: e.clientX, y: e.clientY });
    }
  };

  const handleMouseUp = (e) => {
    if (e) {
      e.preventDefault();
      e.stopPropagation();
    }
    if (draggedNode) {
      setNodePositions(prev => {
        const newMap = new Map(prev);
        newMap.set(draggedNode.id, { x: draggedNode.x, y: draggedNode.y });
        return newMap;
      });
    }
    setIsDragging(false);
    setDraggedNode(null);
    if (canvasRef.current) {
      canvasRef.current.style.userSelect = '';
    }
  };

  const handleClick = (e) => {
    e.preventDefault();
    e.stopPropagation();

    if (isDragging && draggedNode) return;
    
    const rect = canvasRef.current.getBoundingClientRect();
    const mouseX = (e.clientX - rect.left - transform.x) / transform.k;
    const mouseY = (e.clientY - rect.top - transform.y) / transform.k;

    const node = getNodeAt(mouseX, mouseY);
    if (node) {
      setSelectedNodeId(node.id);
      if (onNodeClick) onNodeClick(node);
    } else {
      setSelectedNodeId(null);
    }
  };


  const resetCamera = () => {
    if (layoutData.nodes.length > 0 && canvasRef.current) {
      const canvas = canvasRef.current;
      const bounds = layoutData.nodes.reduce((acc, node) => {
        return {
          minX: Math.min(acc.minX, node.x),
          maxX: Math.max(acc.maxX, node.x),
          minY: Math.min(acc.minY, node.y),
          maxY: Math.max(acc.maxY, node.y)
        };
      }, { minX: Infinity, maxX: -Infinity, minY: Infinity, maxY: -Infinity });

      const padding = 100;
      const graphWidth = bounds.maxX - bounds.minX + padding * 2;
      const graphHeight = bounds.maxY - bounds.minY + padding * 2;
      const scaleX = canvas.width / graphWidth;
      const scaleY = canvas.height / graphHeight;
      const scale = Math.min(scaleX, scaleY, 1);

      const centerX = (bounds.minX + bounds.maxX) / 2;
      const centerY = (bounds.minY + bounds.maxY) / 2;

      setTransform({
        x: canvas.width / 2 - centerX * scale,
        y: canvas.height / 2 - centerY * scale,
        k: scale
      });
    }
  };

  useEffect(() => {
    const resize = () => {
      if (containerRef.current && canvasRef.current) {
        canvasRef.current.width = containerRef.current.clientWidth;
        canvasRef.current.height = containerRef.current.clientHeight;
        draw();
      }
    };
    resize();
    window.addEventListener('resize', resize);
    
    const canvas = canvasRef.current;
    if (canvas) {
      const wheelHandler = (e) => {
        e.preventDefault();
        e.stopPropagation();
        
        const rect = canvas.getBoundingClientRect();
        const mouseX = e.clientX - rect.left;
        const mouseY = e.clientY - rect.top;
        
        const delta = -e.deltaY;
        const scaleFactor = Math.pow(1.1, delta / 100);
        
        setTransform(prev => {
          const newScale = Math.min(Math.max(prev.k * scaleFactor, 0.1), 5);
          
          const graphX = (mouseX - prev.x) / prev.k;
          const graphY = (mouseY - prev.y) / prev.k;
          
          const newX = mouseX - graphX * newScale;
          const newY = mouseY - graphY * newScale;
          
          return {
            x: newX,
            y: newY,
            k: newScale
          };
        });
      };
      
      canvas.addEventListener('wheel', wheelHandler, { passive: false });
      
      return () => {
        window.removeEventListener('resize', resize);
        canvas.removeEventListener('wheel', wheelHandler);
      };
    }
    
    return () => window.removeEventListener('resize', resize);
  }, [draw]);

  useEffect(() => {
    if (!isDragging || !draggedNode) return;

    const preventScroll = (e) => {
      e.preventDefault();
      e.stopPropagation();
    };

    const preventSelect = (e) => {
      e.preventDefault();
    };

    document.addEventListener('wheel', preventScroll, { passive: false });
    document.addEventListener('touchmove', preventScroll, { passive: false });
    document.addEventListener('selectstart', preventSelect);
    document.body.style.overflow = 'hidden';

    return () => {
      document.removeEventListener('wheel', preventScroll);
      document.removeEventListener('touchmove', preventScroll);
      document.removeEventListener('selectstart', preventSelect);
      document.body.style.overflow = '';
    };
  }, [isDragging, draggedNode]);

  useEffect(() => { 
    draw(); 
  }, [draw]);

  useEffect(() => {
    if (!graphData?.nodes || graphData.nodes.length === 0 || !canvasRef.current) return;

    const currentDataId = graphData.nodes.map(n => n.id).join(',');
    
    if (currentDataId === lastDataId.current) return;

    const canvas = canvasRef.current;
    const nodes = baseLayoutData.nodes;
    if (nodes.length === 0) return;

    const bounds = nodes.reduce((acc, node) => ({
      minX: Math.min(acc.minX, node.x),
      maxX: Math.max(acc.maxX, node.x),
      minY: Math.min(acc.minY, node.y),
      maxY: Math.max(acc.maxY, node.y)
    }), { minX: Infinity, maxX: -Infinity, minY: Infinity, maxY: -Infinity });

    const padding = 100;
    const graphWidth = bounds.maxX - bounds.minX + padding * 2;
    const graphHeight = bounds.maxY - bounds.minY + padding * 2;
    
    const scaleX = canvas.width / graphWidth;
    const scaleY = canvas.height / graphHeight;
    const scale = Math.min(scaleX, scaleY, 1);

    const centerX = (bounds.minX + bounds.maxX) / 2;
    const centerY = (bounds.minY + bounds.maxY) / 2;

    setTransform({
      x: canvas.width / 2 - centerX * scale,
      y: canvas.height / 2 - centerY * scale,
      k: scale
    });

    lastDataId.current = currentDataId;
  }, [graphData, baseLayoutData]);

  if (!layoutData || !layoutData.nodes || layoutData.nodes.length === 0) {
    return (
      <div style={{ padding: '20px', textAlign: 'center', color: '#666' }}>
        Нет данных для отображения графа
      </div>
    );
  }

  return (
    <div 
      ref={containerRef} 
      style={{ 
        width: '100%', 
        height: '100%', 
        background: '#0a0a0a', 
        overflow: 'hidden', 
        position: 'relative',
        touchAction: 'none'
      }}
    >
      <button
        onClick={resetCamera}
        style={{
          position: 'absolute',
          top: '10px',
          right: '10px',
          zIndex: 10,
          padding: '8px 16px',
          background: 'rgba(255, 170, 68, 0.9)',
          border: '1px solid rgba(255, 255, 255, 0.2)',
          borderRadius: '4px',
          color: '#000',
          cursor: 'pointer',
          fontSize: '12px',
          fontFamily: 'Inter, sans-serif',
          fontWeight: '500',
          transition: 'background 0.2s'
        }}
        onMouseEnter={(e) => e.target.style.background = 'rgba(255, 170, 68, 1)'}
        onMouseLeave={(e) => e.target.style.background = 'rgba(255, 170, 68, 0.9)'}
      >
        Центр
      </button>
      <canvas
        ref={canvasRef}
        tabIndex="-1"
        onMouseMove={handleMouseMove}
        onMouseDown={handleMouseDown}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseUp}
        onClick={handleClick}
        onContextMenu={(e) => e.preventDefault()}
        onDragStart={(e) => e.preventDefault()}
        style={{ 
          display: 'block', 
          outline: 'none',
          cursor: hoveredNodeId ? 'pointer' : (isDragging ? 'grabbing' : 'grab'), 
          userSelect: 'none',
          WebkitUserSelect: 'none'
        }}
      />
    </div>
  );
}

export default GraphView;
