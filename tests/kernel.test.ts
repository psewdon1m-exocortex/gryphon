import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, expect, test } from "vitest";
import { loadConfig } from "../src/config.js";
import { registeredOrigin } from "../src/kernel.js";

let directory: string;
let config: ReturnType<typeof loadConfig>;

beforeEach(() => {
  directory = fs.mkdtempSync(path.join(os.tmpdir(), "gryphon-kernel-"));
  const tokenFile = path.join(directory, "kernel.token");
  fs.writeFileSync(tokenFile, "test-only-kernel-token", { mode: 0o600 });
  config = { ...loadConfig(), kernelOrigin: "https://kernel.test", kernelTokenFile: tokenFile };
});

afterEach(() => fs.rmSync(directory, { recursive: true, force: true }));

test.each([401, 403, 404, 503])("classifies Kernel HTTP %d without returning the upstream body", async (status) => {
  const code = `kernel_http_${status}`;
  await expect(registeredOrigin(config, "gryphon", async () => new Response("upstream detail", { status })))
    .rejects.toMatchObject({ code, message: code });
});

test.each([
  ["ENOTFOUND", "kernel_dns_failed"],
  ["EAI_AGAIN", "kernel_dns_failed"],
  ["ERR_TLS_CERT_ALTNAME_INVALID", "kernel_tls_failed"],
  ["UNABLE_TO_VERIFY_LEAF_SIGNATURE", "kernel_tls_failed"],
  ["ETIMEDOUT", "kernel_timeout"],
  ["ECONNREFUSED", "kernel_connection_failed"],
])("classifies transport %s without returning the upstream error", async (errno, code) => {
  const transport = async () => { throw Object.assign(new Error("private endpoint"), { code: errno }); };
  await expect(registeredOrigin(config, "gryphon", transport)).rejects.toMatchObject({ code, message: code });
});

test("classifies expiry of the actual request deadline", async () => {
  const result = registeredOrigin({ ...config, providerTimeoutMs: 5 }, "gryphon", async (_url, init) =>
    new Promise((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
    }),
  );
  await expect(result).rejects.toMatchObject({ code: "kernel_timeout" });
});

test.each(["upstream detail", "null", '{"schema":"unexpected"}', "x".repeat(16_385)])(
  "rejects a malformed or oversized Register response", async (body) => {
    const code = "kernel_response_invalid";
    await expect(registeredOrigin(config, "gryphon", async () => new Response(body)))
      .rejects.toMatchObject({ code, message: code });
  },
);

test("keeps a valid origin distinct from an invalid resolved hostname", async () => {
  const register = (host: string) => async () => Response.json({
    schema: "exocortex.register.resolution.v1",
    values: { "services.gryphon.sni": { value: host }, "services.gryphon.port": { value: "443" } },
  });
  await expect(registeredOrigin(config, "gryphon", register("gryphon.test"))).resolves.toBe("https://gryphon.test");
  await expect(registeredOrigin(config, "gryphon", register("999.999.999.999")))
    .rejects.toMatchObject({ code: "kernel_origin_invalid" });
});
