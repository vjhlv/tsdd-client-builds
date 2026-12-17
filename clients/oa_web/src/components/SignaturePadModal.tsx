import React, { useEffect, useRef, useState } from "react";
import { PenTool, RotateCcw, X } from "lucide-react";

interface Props {
  title?: string;
  onClose: () => void;
  onConfirm: (dataUrl: string) => void;
}

export const SignaturePadModal: React.FC<Props> = ({
  title = "请手写签署您的电子签名",
  onClose,
  onConfirm,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const drawingRef = useRef(false);
  const [hasStroke, setHasStroke] = useState(false);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.fillStyle = "#FFFFFF";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.strokeStyle = "#172A3E";
    ctx.lineWidth = 2.8;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
  }, []);

  const getPoint = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current!;
    const rect = canvas.getBoundingClientRect();
    return {
      x: ((e.clientX - rect.left) * canvas.width) / rect.width,
      y: ((e.clientY - rect.top) * canvas.height) / rect.height,
    };
  };

  const onPointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const ctx = canvasRef.current?.getContext("2d");
    if (!ctx) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    drawingRef.current = true;
    const pt = getPoint(e);
    ctx.beginPath();
    ctx.moveTo(pt.x, pt.y);
  };

  const onPointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!drawingRef.current) return;
    const ctx = canvasRef.current?.getContext("2d");
    if (!ctx) return;
    const pt = getPoint(e);
    ctx.lineTo(pt.x, pt.y);
    ctx.stroke();
    setHasStroke(true);
  };

  const onPointerUp = () => {
    drawingRef.current = false;
  };

  const clearCanvas = () => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    ctx.fillStyle = "#FFFFFF";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    setHasStroke(false);
  };

  const handleConfirm = () => {
    if (!hasStroke || !canvasRef.current) return;
    onConfirm(canvasRef.current.toDataURL("image/png"));
  };

  return (
    <div className="oa-modal-mask" onClick={onClose}>
      <div className="oa-modal" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
        <div className="oa-modal-header">
          <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <PenTool size={18} color="#4A90E2" />
            {title}
          </span>
          <button className="oa-btn oa-btn-sm" onClick={onClose}>
            <X size={15} />
          </button>
        </div>
        <div className="oa-modal-body">
          <div style={{ fontSize: 13, color: "#52657A", marginBottom: 8 }}>
            请在下方白色签名框内使用手指或鼠标正楷签署姓名：
          </div>
          <canvas
            ref={canvasRef}
            width={560}
            height={220}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            style={{
              width: "100%",
              height: 190,
              border: "1.5px dashed #94A3B8",
              borderRadius: 10,
              background: "#FFFFFF",
              touchAction: "none",
              cursor: "crosshair",
            }}
          />
        </div>
        <div className="oa-modal-footer">
          <button className="oa-btn" onClick={clearCanvas} style={{ marginRight: "auto" }}>
            <RotateCcw size={14} /> 重写
          </button>
          <button className="oa-btn" onClick={onClose}>
            取消
          </button>
          <button className="oa-btn oa-btn-primary" disabled={!hasStroke} onClick={handleConfirm}>
            确认签署
          </button>
        </div>
      </div>
    </div>
  );
};
