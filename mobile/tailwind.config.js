/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./App.{js,jsx,ts,tsx}", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {
      colors: {
        sera: {
          bg: "#000000",
          "bg-light": "#0a0a0a",
          accent: "#ffffff",
          text: "#fafafa",
          "text-secondary": "#888888",
          muted: "#555555",
          border: "rgba(255,255,255,0.08)",
        },
      },
    },
  },
  plugins: [],
};
