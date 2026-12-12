import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { VitePWA } from "vite-plugin-pwa";

// Owner: Darshan. The app installs on a phone and its screens open without a network (D6.1). API answers are never cached.
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: "autoUpdate",
      includeAssets: ["favicon.svg"],
      manifest: {
        name: "Annadata Dhwani FPO agent",
        short_name: "Annadata",
        description: "Verify crops and help farmers",
        start_url: "/agent",
        scope: "/",
        display: "standalone",
        background_color: "#0f172a",
        theme_color: "#166534",
        icons: [
          { src: "icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "icon-512.png", sizes: "512x512", type: "image/png" },
          { src: "icon-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
      workbox: {
        navigateFallback: "/index.html",
        navigateFallbackDenylist: [/^\/(api|tel|audio|media|health|demo|ws|docs|openapi)/],
      },
    }),
  ],
  server: { port: 5173, host: true },
});
