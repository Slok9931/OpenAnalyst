import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Must match the backend's CORS_ORIGINS, so fail instead of picking another port.
  server: { port: 5173, strictPort: true },
});
