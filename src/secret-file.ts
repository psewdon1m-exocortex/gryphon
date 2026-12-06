import fs from "node:fs";
import path from "node:path";

const MAX_SECRET_BYTES = 8192;

export function readSecretFile(filename: string): string {
  const uid = process.geteuid?.();
  const absolute = path.resolve(filename);
  if (uid !== undefined) {
    const root = path.parse(absolute).root;
    let parent = path.dirname(absolute);
    while (true) {
      const stat = fs.lstatSync(parent);
      // A trusted sticky directory, such as /tmp, protects existing child entries.
      if (!stat.isDirectory() || (stat.uid !== 0 && stat.uid !== uid)
        || ((stat.mode & 0o022) !== 0 && (stat.mode & 0o1000) === 0)) {
        throw new Error("unsafe_secret_path");
      }
      if (parent === root) break;
      parent = path.dirname(parent);
    }
  } else if (!fs.lstatSync(absolute).isFile()) {
    throw new Error("unsafe_secret_file");
  }

  const flags = uid === undefined ? fs.constants.O_RDONLY :
    fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK;
  const descriptor = fs.openSync(absolute, flags);
  try {
    const stat = fs.fstatSync(descriptor);
    const mode = stat.mode & 0o7777;
    if (!stat.isFile() || stat.size > MAX_SECRET_BYTES || (uid !== undefined && (
      (stat.uid !== 0 && stat.uid !== uid) || (mode & ~0o640) !== 0 || (mode & 0o400) === 0
      || ((mode & 0o040) !== 0 && !process.getgroups?.().includes(stat.gid))
    ))) {
      throw new Error("unsafe_secret_file");
    }
    return fs.readFileSync(descriptor, "utf8");
  } finally {
    fs.closeSync(descriptor);
  }
}
