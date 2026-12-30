import type { NextConfig } from "next";

const fixtures = process.env.NEXT_PUBLIC_FIXTURES === "1";

// The two builds differ only in where #transport points. Nothing under src imports the fixtures
// folder, so sample data cannot reach a production build.
const config: NextConfig = {
  output: "export",
  distDir: fixtures ? "out-fixtures" : undefined,
  reactStrictMode: true,
  poweredByHeader: false,
  typescript: { tsconfigPath: fixtures ? "tsconfig.fixtures.json" : "tsconfig.json" },
  turbopack: { root: import.meta.dirname },
};

export default config;
