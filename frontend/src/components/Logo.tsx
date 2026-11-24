import { useId } from "react";
import { cn } from "./ui";
import { PHYNOMA_LOGO_CONFIG } from "../brand/logoConfig";

/**
 * Phynoma 品牌标识（Golden Phi / Unfold）
 * 几何参数与配色由 logo/brand.config.json 经 scripts/generate_logo.py 同步生成。
 */
export function PhynomaMark({
  size = 18,
  mono = false,
  className,
}: {
  size?: number;
  mono?: boolean;
  className?: string;
}) {
  const uid = useId().replace(/:/g, "");
  const gradId = `phynoma-brand-${uid}`;
  const { geometry, optical, colors, paths } = PHYNOMA_LOGO_CONFIG;
  const strokeBoost =
    size <= optical.smallSizeMax
      ? optical.smallStrokeBoost
      : size <= optical.mediumSizeMax
        ? optical.mediumStrokeBoost
        : 1.0;
  const coreBoost = size <= optical.smallSizeMax ? optical.smallCoreBoost : 1.0;
  const strokeWidth = +(geometry.strokeWidth * strokeBoost).toFixed(2);
  const coreRadius = +(geometry.coreRadius * coreBoost).toFixed(2);
  const paint = mono ? "currentColor" : `url(#${gradId})`;

  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${geometry.viewBox} ${geometry.viewBox}`}
      fill="none"
      className={cn("shrink-0", className)}
      aria-hidden
    >
      {!mono && (
        <defs>
          <linearGradient
            id={gradId}
            x1={colors.gradient.x1}
            y1={colors.gradient.y1}
            x2={colors.gradient.x2}
            y2={colors.gradient.y2}
            gradientUnits="userSpaceOnUse"
          >
            <stop offset={colors.gradient.darkStops[0].offset} stopColor="var(--logo-grad-start)" />
            <stop offset={colors.gradient.darkStops[1].offset} stopColor="var(--logo-grad-mid)" />
            <stop offset={colors.gradient.darkStops[2].offset} stopColor="var(--logo-grad-end)" />
          </linearGradient>
        </defs>
      )}
      <circle cx={paths.cx} cy={paths.cy} r={coreRadius} fill={paint} />
      <path
        d={paths.inner}
        stroke={paint}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d={paths.outerMain}
        stroke={paint}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
      />
      {geometry.echoSweepDeg > 0 && (
        <path
          d={paths.outerEcho}
          stroke={paint}
          strokeWidth={strokeWidth}
          strokeLinecap="round"
        />
      )}
    </svg>
  );
}

export function Logo({ size = 18, className }: { size?: number; className?: string }) {
  const pad = size >= 30 ? 12 : 7;
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-[26%] border border-line/80 bg-panel shadow-sm dark:border-white/10 dark:bg-[#0D1017]",
        className,
      )}
      style={{ width: size + pad, height: size + pad }}
      aria-hidden
    >
      <PhynomaMark size={size} />
    </span>
  );
}
