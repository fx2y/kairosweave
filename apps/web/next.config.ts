import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Transpile workspace SDK package (TypeScript source, no dist)
  transpilePackages: ["@kairosweave/sdk"],
};

export default nextConfig;
