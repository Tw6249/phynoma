// 自动生成自 logo/brand.config.json，请勿手工编辑；修改参数或配色后运行 python scripts/generate_logo.py
export const PHYNOMA_LOGO_CONFIG = {
  "brand": {
    "name": "Phynoma",
    "wordmark": "PHYNOMA",
    "tagline": "Natural Intelligence",
    "taglineZh": "自然智能"
  },
  "scheme": "golden-phi",
  "geometry": {
    "viewBox": 100,
    "centerX": 45,
    "centerY": 48,
    "stemX": 24,
    "stemBottomY": 85,
    "innerRadius": 21,
    "outerRadius": 34,
    "outerStartDeg": 232,
    "strokeWidth": 5,
    "unfoldSweep": 174,
    "coreRadius": 6,
    "echoGapDeg": 18,
    "echoSweepDeg": 22,
    "opticalOffsetX": -1.5,
    "opticalOffsetY": 0.5
  },
  "optical": {
    "smallSizeMax": 20,
    "mediumSizeMax": 30,
    "smallStrokeBoost": 1.32,
    "mediumStrokeBoost": 1.14,
    "smallCoreBoost": 1.08,
    "appIconStrokeWidth": 5.6,
    "appIconCoreRadius": 6.2,
    "activityBarStrokeWidth": 6.4,
    "activityBarCoreRadius": 6.4,
    "activityBarShowEcho": true,
    "faviconStrokeWidth": 6.8,
    "faviconCoreRadius": 6.5,
    "faviconShowEcho": true
  },
  "colors": {
    "gradient": {
      "x1": 14,
      "y1": 86,
      "x2": 86,
      "y2": 14,
      "darkStops": [
        {
          "offset": "0%",
          "color": "#6366F1"
        },
        {
          "offset": "52%",
          "color": "#14B8A6"
        },
        {
          "offset": "100%",
          "color": "#10B981"
        }
      ],
      "lightStops": [
        {
          "offset": "0%",
          "color": "#4F46E5"
        },
        {
          "offset": "52%",
          "color": "#0D9488"
        },
        {
          "offset": "100%",
          "color": "#059669"
        }
      ]
    },
    "appIcon": {
      "style": "porcelain-glacier",
      "bgStops": [
        {
          "offset": "0%",
          "color": "#EDF1FF"
        },
        {
          "offset": "50%",
          "color": "#F4FDFA"
        },
        {
          "offset": "100%",
          "color": "#DFFAF0"
        }
      ],
      "bgGradient": {
        "x1": 10,
        "y1": 90,
        "x2": 90,
        "y2": 10
      },
      "highlightColor": "#FFFFFF",
      "highlightOpacity": 0.5,
      "markColor": "light-gradient",
      "borderColor": "#0F766E",
      "borderOpacity": 0.16,
      "cornerRadiusRatio": 0.23,
      "markScale": 0.8
    },
    "monoDark": "#F4F5F7",
    "monoLight": "#0E1015"
  },
  "paths": {
    "cx": 43.5,
    "cy": 48.5,
    "inner": "M 22.50 85.50 L 22.50 48.50 A 21 21 0 1 1 43.50 69.50",
    "outerMain": "M 22.57 21.71 A 34 34 0 0 1 67.12 72.96",
    "outerEcho": "M 58.40 79.06 A 34 34 0 0 1 45.87 82.42"
  }
} as const;
