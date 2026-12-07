import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// En dev : `GARNISON_API=http://my-server:8740 npm run dev` (le cookie de session passe
// par le proxy, même origine). En prod : servi par l'API sur /ui.
export default defineConfig({
  base: "/ui/",
  plugins: [react()],
  server: {
    proxy: { "/v1": { target: process.env.GARNISON_API ?? "http://127.0.0.1:8740", changeOrigin: true } },
  },
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 800 },
});
