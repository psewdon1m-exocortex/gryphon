import { nativeFetch } from "./http-transport.js";
import { readSecretFile } from "./secret-file.js";
import type { GryphonConfig } from "./config.js";

type KernelDiscoveryCode = `kernel_http_${number}` | "kernel_dns_failed" | "kernel_tls_failed"
  | "kernel_timeout" | "kernel_connection_failed" | "kernel_redirect_rejected"
  | "kernel_response_invalid" | "kernel_origin_invalid";

export class KernelDiscoveryError extends Error {
  constructor(readonly code: KernelDiscoveryCode) {
    super(code);
  }
}

function transportFailure(error: unknown, signal: AbortSignal): KernelDiscoveryError {
  const code = (error as NodeJS.ErrnoException | undefined)?.code ?? "";
  if (signal.aborted || code === "ETIMEDOUT" || (error instanceof Error && error.message === "http_timeout")) {
    return new KernelDiscoveryError("kernel_timeout");
  }
  if (["ENOTFOUND", "EAI_AGAIN", "EAI_FAIL", "ENODATA"].includes(code)) {
    return new KernelDiscoveryError("kernel_dns_failed");
  }
  if (/^(ERR_TLS_|ERR_SSL_|CERT_|DEPTH_ZERO_|SELF_SIGNED_CERT_|UNABLE_TO_(GET_ISSUER|VERIFY_LEAF))/.test(code)) {
    return new KernelDiscoveryError("kernel_tls_failed");
  }
  if (error instanceof Error && error.message === "http_redirect_rejected") {
    return new KernelDiscoveryError("kernel_redirect_rejected");
  }
  if (error instanceof Error && error.message === "http_response_too_large") {
    return new KernelDiscoveryError("kernel_response_invalid");
  }
  return new KernelDiscoveryError("kernel_connection_failed");
}

export async function registeredOrigin(config: GryphonConfig, service: string, fetchImpl = nativeFetch): Promise<string> {
  if (!/^[a-z][a-z0-9-]{0,63}$/.test(service) || !config.kernelOrigin || !config.kernelTokenFile) throw new Error("kernel_not_configured");
  let token: string;
  try { token = readSecretFile(config.kernelTokenFile).trim(); }
  catch { throw new Error("kernel_token_unavailable"); }
  if (!token || token.length > 8192) throw new Error("kernel_token_invalid");
  const hostKey = `services.${service}.sni`, portKey = `services.${service}.port`;
  const signal = AbortSignal.timeout(config.providerTimeoutMs);
  let result: Response;
  try {
    result = await fetchImpl(new URL("/api/v1/register/resolve", config.kernelOrigin), {
      method: "POST", redirect: "error", signal,
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify({ keys: [hostKey, portKey] }),
    });
  } catch (error) {
    throw transportFailure(error, signal);
  }
  if (!result.ok) throw new KernelDiscoveryError(`kernel_http_${result.status}`);
  const reader = result.body?.getReader();
  if (!reader) throw new KernelDiscoveryError("kernel_response_invalid");
  const chunks: Uint8Array[] = []; let size = 0;
  try {
    for (;;) {
      const item = await reader.read(); if (item.done) break;
      const value: unknown = item.value;
      if (!(value instanceof Uint8Array) || (size += value.byteLength) > 16384) throw new KernelDiscoveryError("kernel_response_invalid");
      chunks.push(value);
    }
  } catch (error) {
    throw error instanceof KernelDiscoveryError ? error : transportFailure(error, signal);
  } finally { await reader.cancel().catch(() => undefined); }
  let body: { schema?: string; values?: Record<string, { value?: unknown }> } | null;
  try {
    body = JSON.parse(Buffer.concat(chunks).toString("utf8")) as typeof body;
  } catch {
    throw new KernelDiscoveryError("kernel_response_invalid");
  }
  if (body?.schema !== "exocortex.register.resolution.v1") throw new KernelDiscoveryError("kernel_response_invalid");
  const host = body.values?.[hostKey]?.value, port = body.values?.[portKey]?.value;
  if (typeof host !== "string" || host.length > 253 || !/^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$/.test(host)
    || typeof port !== "string" || !/^\d{1,5}$/.test(port) || Number(port) < 1 || Number(port) > 65535) {
    throw new KernelDiscoveryError("kernel_origin_invalid");
  }
  try {
    return new URL(`https://${host}:${port}`).origin;
  } catch {
    throw new KernelDiscoveryError("kernel_origin_invalid");
  }
}
