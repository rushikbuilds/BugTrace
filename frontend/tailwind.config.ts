import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        surface: {
          950: "#090d16",
          900: "#0f1624",
          800: "#172033",
          700: "#24314a",
        },
      },
    },
  },
  plugins: [],
};

export default config;
