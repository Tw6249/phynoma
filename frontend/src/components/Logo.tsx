import { useId } from "react";
import { cn } from "./ui";

/**
 * Phynoma 数学标识（Golden-Powers Phi-Genesis）
 *
 * 全部几何参数唯一由黄金比例 φ = (1 + √5) / 2 的幂次序列导出：
 * - Phenomena 外视界圆：x² + y² = φ⁰ = 1
 * - Nomos 双演化圆：(x ∓ φ⁻²)² + y² = (φ⁻¹)²（由 φ⁻¹ + φ⁻² = 1 在 (±1, 0) 精确内切）
 * - 中央 Φ 纺锤：由 φ⁻¹ − φ⁻² = φ⁻³ 自动涌现，顶点在 (0, ±φ⁻³/²)
 * - Physis 初始奇点：x² + y² ≤ (φ⁻⁴)²（与内圆自然保持 φ⁻⁵ 黄金留白）
 */
const PHI = (1 + Math.sqrt(5)) / 2;
const INV1 = PHI ** -1;
const INV2 = PHI ** -2;
const INV4 = PHI ** -4;
const INV5 = PHI ** -5;
const INV15 = PHI ** -1.5;

const CENTER = 50;
const RADIUS_OUTER = 41;
const RADIUS_INNER = RADIUS_OUTER * INV1;
const OFFSET_INNER = RADIUS_OUTER * INV2;
const RADIUS_SEED = RADIUS_OUTER * INV4;
const VESICA_HALF_H = RADIUS_OUTER * INV15;

const VESICA_PATH = `M ${CENTER} ${(CENTER - VESICA_HALF_H).toFixed(3)} A ${RADIUS_INNER.toFixed(3)} ${RADIUS_INNER.toFixed(3)} 0 0 1 ${CENTER} ${(CENTER + VESICA_HALF_H).toFixed(3)} A ${RADIUS_INNER.toFixed(3)} ${RADIUS_INNER.toFixed(3)} 0 0 1 ${CENTER} ${(CENTER - VESICA_HALF_H).toFixed(3)} Z`;

export function PhynomaMark({
  size = 18,
  className,
}: {
  size?: number;
  className?: string;
}) {
  const uid = useId().replace(/:/g, "");
  const ringId = `phynoma-ring-${uid}`;
  const innerId = `phynoma-inner-${uid}`;
  const seedId = `phynoma-seed-${uid}`;
  const boost = size <= 20 ? 1.24 : size <= 30 ? 1.1 : 1.0;
  const outerStroke = RADIUS_OUTER * INV4 * 0.9 * boost;
  const innerStroke = RADIUS_OUTER * INV5 * 1.12 * boost;

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 100 100"
      fill="none"
      className={cn("shrink-0", className)}
      aria-hidden
    >
      <defs>
        <linearGradient id={ringId} x1="14" y1="14" x2="86" y2="86" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="var(--logo-ring-from)" />
          <stop offset="100%" stopColor="var(--logo-ring-to)" />
        </linearGradient>
        <linearGradient id={innerId} x1="14" y1="14" x2="86" y2="86" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="var(--logo-inner-from)" />
          <stop offset="100%" stopColor="var(--logo-inner-to)" />
        </linearGradient>
        <linearGradient id={seedId} x1="44" y1="43" x2="56" y2="57" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="var(--logo-seed-from)" />
          <stop offset="100%" stopColor="var(--logo-seed-to)" />
        </linearGradient>
      </defs>
      <path d={VESICA_PATH} fill="var(--logo-vesica)" />
      <circle
        cx={CENTER - OFFSET_INNER}
        cy={CENTER}
        r={RADIUS_INNER}
        stroke={`url(#${innerId})`}
        strokeOpacity="0.88"
        strokeWidth={innerStroke}
      />
      <circle
        cx={CENTER + OFFSET_INNER}
        cy={CENTER}
        r={RADIUS_INNER}
        stroke={`url(#${innerId})`}
        strokeOpacity="0.88"
        strokeWidth={innerStroke}
      />
      <circle
        cx={CENTER}
        cy={CENTER}
        r={RADIUS_OUTER}
        stroke={`url(#${ringId})`}
        strokeWidth={outerStroke}
      />
      <circle
        cx={CENTER}
        cy={CENTER}
        r={RADIUS_SEED}
        fill={`url(#${seedId})`}
      />
    </svg>
  );
}

export function Logo({ size = 18, className }: { size?: number; className?: string }) {
  const pad = size >= 30 ? 12 : 7;
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-[28%] border border-line/80 bg-panel shadow-sm dark:border-white/10 dark:bg-[#131823]",
        className,
      )}
      style={{ width: size + pad, height: size + pad }}
      aria-hidden
    >
      <PhynomaMark size={size} />
    </span>
  );
}
