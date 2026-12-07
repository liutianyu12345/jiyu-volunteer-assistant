import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const target = "http://127.0.0.1:" + (process.env.APP_PORT || 8000);

export default defineConfig({
  plugins: [react()],
  build: { assetsDir: "pilotdeck-assets" },
  server: { host: "127.0.0.1", proxy: { "/api": target, "/mock": target, "/assets": target } },
});
