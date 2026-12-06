import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { expect, test } from "vitest";
import { readSecretFile } from "../src/secret-file.js";

test.skipIf(process.geteuid === undefined)("requires protected real secret files and trusted parents", () => {
  const directory = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), "gryphon-secret-"));
  try {
    const parent = path.join(directory, "clients");
    fs.mkdirSync(parent, { mode: 0o750 });
    const token = path.join(parent, "client.token");
    fs.writeFileSync(token, "fixture\n", { mode: 0o600 });
    expect(readSecretFile(token)).toBe("fixture\n");
    fs.chmodSync(token, 0o640);
    expect(readSecretFile(token)).toBe("fixture\n");
    for (const mode of [0o644, 0o660, 0o666]) {
      fs.chmodSync(token, mode);
      expect(() => readSecretFile(token)).toThrow("unsafe_secret_file");
    }
    fs.chmodSync(token, 0o640);
    const symlink = path.join(parent, "linked.token");
    fs.symlinkSync(token, symlink);
    expect(() => readSecretFile(symlink)).toThrow();
    const linkedParent = path.join(directory, "linked-clients");
    fs.symlinkSync(parent, linkedParent);
    expect(() => readSecretFile(path.join(linkedParent, "client.token"))).toThrow("unsafe_secret_path");
    fs.chmodSync(parent, 0o770);
    expect(() => readSecretFile(token)).toThrow("unsafe_secret_path");
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});
