import { existsSync } from "node:fs";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const certPath = path.resolve(__dirname, "certs/cert.pem");
const keyPath = path.resolve(__dirname, "certs/key.pem");
const hasCerts = existsSync(certPath) && existsSync(keyPath);

if (!hasCerts) {
  console.warn(
    "HTTPS certs not found - falling back to HTTP, mobile camera/mic access will not work. Run scripts/generate-certs to enable HTTPS."
  );
}

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    https: hasCerts
      ? {
          key: fs.readFileSync(keyPath),
          cert: fs.readFileSync(certPath),
        }
      : undefined,
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        ws: true,
      },
    },
  },
});
