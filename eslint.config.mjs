import nextCoreWebVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

const config = [
  ...nextCoreWebVitals,
  ...nextTypescript,
  {
    ignores: [
      "node_modules/**",
      ".next/**",
      "out/**",
      ".venv/**",
      "next-env.d.ts",
      "api/**",
      "src/**",
      "tests/**",
      "scripts/**",
    ],
  },
];

export default config;
