import React from "react";

interface SparklineProps {
  values: number[];
  max?: number;
  height?: number;
  stroke?: string;
  activeIndex?: number | null;
  onSelectIndex?: (idx: number) => void;
}

export const Sparkline: React.FC<SparklineProps> = ({
  values,
  max = 100,
  height = 56,
  stroke = "#56A8C9",
  activeIndex = null,
  onSelectIndex,
}) => {
  const width = 320;
  if (values.length === 0) {
    return (
      <div
        className="w-full rounded-lg border border-[#272727] bg-[#181818]"
        style={{ height }}
      />
    );
  }

  const ceiling = Math.max(max, ...values, 1);
  const stepX = values.length > 1 ? width / (values.length - 1) : width;
  const points = values.map((v, i) => {
    const x = i * stepX;
    const clamped = Math.max(0, Math.min(ceiling, v));
    const y = height - 4 - (clamped / ceiling) * (height - 8);
    return [x, y] as const;
  });

  const pathD = points
    .map(([x, y], idx) => `${idx === 0 ? "M" : "L"} ${x.toFixed(1)} ${y.toFixed(1)}`)
    .join(" ");

  const activePoint =
    activeIndex !== null && activeIndex >= 0 && activeIndex < points.length
      ? points[activeIndex]
      : null;

  const handleMove = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!onSelectIndex || values.length < 2) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const rel = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    onSelectIndex(Math.round(rel * (values.length - 1)));
  };

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      className="w-full overflow-visible select-none"
      style={{ height }}
      onClick={handleMove}
      onMouseMove={(e) => {
        if (e.buttons === 1) handleMove(e);
      }}
    >
      <line x1="0" y1={height - 4} x2={width} y2={height - 4} stroke="#272727" strokeWidth="1" />
      <path d={pathD} fill="none" stroke={stroke} strokeWidth="1.75" strokeLinejoin="round" />
      {activePoint && (
        <>
          <line
            x1={activePoint[0]}
            y1={0}
            x2={activePoint[0]}
            y2={height}
            stroke="#313131"
            strokeWidth="1"
            strokeDasharray="2 2"
          />
          <circle cx={activePoint[0]} cy={activePoint[1]} r="3.5" fill={stroke} />
        </>
      )}
    </svg>
  );
};
