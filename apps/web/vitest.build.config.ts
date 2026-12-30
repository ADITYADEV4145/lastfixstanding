import { mergeConfig } from "vitest/config";
import base from "./vitest.config.ts";

const config = mergeConfig(base, {});
config.test = { include: ["test/build/**/*.test.ts"], testTimeout: 60_000, hookTimeout: 60_000 };

export default config;
