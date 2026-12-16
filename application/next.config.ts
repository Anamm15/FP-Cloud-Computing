import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Self-contained server.js + minimal node_modules: small image, low RAM (PaaS replica = 128 MB).
  output: "standalone",
  poweredByHeader: false,
  serverExternalPackages: ["pg"],
};

export default nextConfig;
