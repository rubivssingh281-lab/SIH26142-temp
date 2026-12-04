import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: [
    "./src/app/**/*.{ts,tsx}",
    "./src/components/**/*.{ts,tsx}",
    "./src/lib/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // Warm off-white (light) / obsidian slate (dark) via CSS custom properties
        canvas: "rgb(var(--color-canvas) / <alpha-value>)",
        surface: "rgb(var(--color-surface) / <alpha-value>)",
        line: "rgb(var(--color-line) / <alpha-value>)",
        "line-strong": "rgb(var(--color-line-strong) / <alpha-value>)",

        // Text
        ink: "rgb(var(--color-ink) / <alpha-value>)",
        "ink-soft": "rgb(var(--color-ink-soft) / <alpha-value>)",
        muted: "rgb(var(--color-muted) / <alpha-value>)",

        // Brand — rust / orange
        primary: {
          DEFAULT: "#D6532B",
          50: "rgb(var(--color-primary-50) / <alpha-value>)",
          100: "rgb(var(--color-primary-100) / <alpha-value>)",
          600: "#C4491F",
          700: "#A63C19",
        },
        // Teal — system charts / accents
        teal: {
          DEFAULT: "#0F8C7F",
          50: "rgb(var(--color-teal-50) / <alpha-value>)",
          600: "rgb(var(--color-teal-600) / <alpha-value>)",
        },
        // Status
        success: {
          DEFAULT: "rgb(var(--color-success) / <alpha-value>)",
          bg: "rgb(var(--color-success-bg) / <alpha-value>)",
          soft: "#1CA150",
        },
        warning: {
          DEFAULT: "rgb(var(--color-warning) / <alpha-value>)",
          bg: "rgb(var(--color-warning-bg) / <alpha-value>)",
          soft: "#E0902B",
        },
        danger: {
          DEFAULT: "rgb(var(--color-danger) / <alpha-value>)",
          bg: "rgb(var(--color-danger-bg) / <alpha-value>)",
          soft: "#DC5757",
        },
      },
      fontFamily: {
        sans: [
          "var(--font-inter)",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "sans-serif",
        ],
      },
      borderRadius: {
        card: "14px",
      },
      boxShadow: {
        card: "0 1px 2px rgba(24,20,15,0.04), 0 1px 3px rgba(24,20,15,0.03)",
        pop: "0 8px 28px rgba(24,20,15,0.10)",
      },
    },
  },
  plugins: [],
};

export default config;
