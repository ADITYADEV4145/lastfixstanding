import { defineConfig, globalIgnores } from "eslint/config";
import vitals from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

export default defineConfig([
  ...vitals,
  ...typescript,
  globalIgnores([".next/**", "out/**", "out-fixtures/**", "next-env.d.ts", "src/api/schema.d.ts"]),
]);
