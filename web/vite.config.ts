import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// In development the API (dashboard/, FastAPI) runs on :8000; /api is proxied to it, so the app
// always calls relative URLs and the same build works through the SSH tunnel in production.
export default defineConfig({
    plugins: [react(), tailwindcss()],
    resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
    server: {
        port: 5173,
        strictPort: true,
        proxy: { "/api": "http://127.0.0.1:8000" },
        watch: { ignored: ["**/src-tauri/**"] },
    },
    build: {
        target: "es2022",
        rollupOptions: {
            output: {
                manualChunks(id: string) {
                    if (id.includes("lightweight-charts")) return "charts";
                    if (id.includes("node_modules/react") || id.includes("react-router")) return "react";
                    return undefined;
                },
            },
        },
    },
    test: { environment: "node" },
});
