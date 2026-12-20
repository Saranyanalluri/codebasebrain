import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const api = process.env.CODEBASEBRAIN_VITE_API_URL || "http://127.0.0.1:8000";
const proxy = { target: api, changeOrigin: false };

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": proxy,
      "/health": proxy,
      "/ready": proxy,
    },
  },
});
