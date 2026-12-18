import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: "./",
  plugins: [react()],
  build: {
    target: "chrome87",
    outDir: "../../server/rtc/web_dist",
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks: {
          "vendor-livekit": ["livekit-client"],
          "vendor-ui": ["react", "react-dom", "lucide-react"],
        },
      },
    },
  },
});
