import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Dev: đặt CT_PUBLIC_URL=http://localhost:5173 cho backend để Origin khớp.
    proxy: { "/api": "http://localhost:8000" },
  },
});
