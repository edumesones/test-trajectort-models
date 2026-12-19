import { registerOTel } from "@vercel/otel";

/**
 * OpenTelemetry via @vercel/otel. Safe by default: on Vercel, spans go to whatever
 * trace drain / observability integration the project has (none = nothing exported);
 * elsewhere nothing is exported unless OTEL_EXPORTER_OTLP_ENDPOINT is set.
 * Set OTEL_SDK_DISABLED=true to skip registration entirely.
 */
export function register() {
  if (process.env.OTEL_SDK_DISABLED === "true") return;
  registerOTel({ serviceName: "trajectory-eval-web" });
}
