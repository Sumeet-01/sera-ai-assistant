import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        sera: {
          cyan:    "#00f5ff",
          blue:    "#0066ff",
          purple:  "#7c3aed",
          pink:    "#ec4899",
          glass:   "rgba(255,255,255,0.05)",
          border:  "rgba(0,245,255,0.25)",
          glow:    "rgba(0,245,255,0.15)",
        },
      },
      fontFamily: {
        mono:  ["'JetBrains Mono'", "monospace"],
        sans:  ["'Inter'", "sans-serif"],
        orbi:  ["'Orbitron'", "sans-serif"],
      },
      animation: {
        "pulse-glow":  "pulseGlow 2s ease-in-out infinite",
        "scan-line":   "scanLine 3s linear infinite",
        "hud-enter":   "hudEnter 0.4s cubic-bezier(0.16,1,0.3,1) forwards",
        "float":       "float 4s ease-in-out infinite",
        "wave":        "wave 1.2s ease-in-out infinite",
        "orbit":       "orbit 8s linear infinite",
      },
      keyframes: {
        pulseGlow: {
          "0%,100%": { boxShadow: "0 0 5px #00f5ff33, 0 0 20px #00f5ff22" },
          "50%":     { boxShadow: "0 0 20px #00f5ff88, 0 0 60px #00f5ff44" },
        },
        scanLine: {
          "0%":   { transform: "translateY(-100%)" },
          "100%": { transform: "translateY(100vh)" },
        },
        hudEnter: {
          "0%":   { opacity: "0", transform: "translateY(10px) scale(0.97)" },
          "100%": { opacity: "1", transform: "translateY(0) scale(1)" },
        },
        float: {
          "0%,100%": { transform: "translateY(0px)" },
          "50%":     { transform: "translateY(-8px)" },
        },
        wave: {
          "0%,100%": { transform: "scaleY(1)" },
          "50%":     { transform: "scaleY(2.5)" },
        },
        orbit: {
          "0%":   { transform: "rotate(0deg)" },
          "100%": { transform: "rotate(360deg)" },
        },
      },
      backdropBlur: {
        glass: "20px",
      },
    },
  },
  plugins: [],
};

export default config;
